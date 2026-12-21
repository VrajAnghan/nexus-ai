"""Cryptographic password hashing, revocable sessions, and RBAC dependencies."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
import sqlite3
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.database.connection import get_db

# Strong stdlib scrypt parameters (memory-hard, zero external C-wheel fragility)
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32

ROLE_RANK = {
    "Member": 1,
    "Manager": 2,
    "Admin": 3,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted scrypt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a password against a stored scrypt hash."""
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        _, n_s, r_s, p_s, salt_hex, expected_hex = parts
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
        computed = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(computed, expected)
    except Exception:
        return False


def generate_session_token() -> str:
    """Generate a cryptographically secure opaque session token."""
    return secrets.token_urlsafe(48)


def hash_session_token(raw_token: str) -> str:
    """Store only SHA-256 hashes of session tokens in SQLite."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclass
class AuthContext:
    """Authenticated user, active workspace, role, and session info."""

    session_id: int
    user_id: int
    email: str
    full_name: str
    workspace_id: int
    workspace_name: str
    workspace_slug: str
    role: str
    currency: str


def create_session(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    workspace_id: int,
    ttl_hours: int = 24,
    user_agent: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> tuple[str, str]:
    """Create a persisted revocable session and return (raw_token, expires_at_iso)."""
    raw_token = generate_session_token()
    token_hash = hash_session_token(raw_token)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(hours=ttl_hours)).isoformat()
    conn.execute(
        """
        INSERT INTO sessions (user_id, workspace_id, token_hash, expires_at, created_at, user_agent, ip_address)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            workspace_id,
            token_hash,
            expires_at,
            now.isoformat(),
            (user_agent or "")[:255],
            (ip_address or "")[:64],
        ),
    )
    conn.commit()
    return raw_token, expires_at


def revoke_session(conn: sqlite3.Connection, raw_token: str) -> None:
    """Revoke an active session token."""
    token_hash = hash_session_token(raw_token)
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (utc_now_iso(), token_hash),
    )
    conn.commit()


def extract_request_token(request: Request, cookie_name: str) -> Optional[str]:
    """Read session token from Authorization Bearer header or HttpOnly cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if candidate:
            return candidate
    cookie_token = request.cookies.get(cookie_name)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_current_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthContext:
    """FastAPI dependency that strictly validates session, active user, and workspace membership."""
    raw_token = extract_request_token(request, settings.SESSION_COOKIE_NAME)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_hash = hash_session_token(raw_token)
    row = conn.execute(
        """
        SELECT
            s.id AS session_id,
            s.user_id,
            s.workspace_id,
            s.expires_at,
            s.revoked_at,
            u.email,
            u.full_name,
            u.is_active,
            w.name AS workspace_name,
            w.slug AS workspace_slug,
            w.currency,
            m.role
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        JOIN workspaces w ON w.id = s.workspace_id
        JOIN memberships m ON m.user_id = s.user_id AND m.workspace_id = s.workspace_id
        WHERE s.token_hash = ?
        LIMIT 1
        """,
        (token_hash,),
    ).fetchone()

    if row is None or row["revoked_at"] is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked session.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        )

    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) >= expires_at:
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE id = ?",
            (utc_now_iso(), row["session_id"]),
        )
        conn.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthContext(
        session_id=int(row["session_id"]),
        user_id=int(row["user_id"]),
        email=row["email"],
        full_name=row["full_name"],
        workspace_id=int(row["workspace_id"]),
        workspace_name=row["workspace_name"],
        workspace_slug=row["workspace_slug"],
        role=row["role"],
        currency=row["currency"] or "INR",
    )


def require_role(min_role: str) -> Callable[..., AuthContext]:
    """Dependency factory enforcing minimum workspace role (Member < Manager < Admin)."""
    required_rank = ROLE_RANK.get(min_role, 1)

    def _checker(auth: AuthContext = Depends(get_current_auth)) -> AuthContext:
        current_rank = ROLE_RANK.get(auth.role, 0)
        if current_rank < required_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This action requires {min_role} role or higher (your role: {auth.role}).",
            )
        return auth

    return _checker


def has_role(role: str, min_role: str) -> bool:
    return ROLE_RANK.get(role, 0) >= ROLE_RANK.get(min_role, 99)
