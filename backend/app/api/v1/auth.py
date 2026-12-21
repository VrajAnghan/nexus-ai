"""Authentication, first-run Admin bootstrap, and workspace switching routes."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.core.config import Settings, get_settings
from app.core.rate_limit import client_ip, rate_limiter
from app.core.security import (
    AuthContext,
    create_session,
    extract_request_token,
    get_current_auth,
    hash_password,
    revoke_session,
    verify_password,
)
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.database.repositories.users import (
    add_membership,
    count_users,
    create_user,
    create_workspace,
    get_default_workspace,
    get_membership,
    get_user_by_email,
    get_user_workspaces,
)
from app.schemas.auth import (
    AuthResponse,
    AuthStatusResponse,
    CreateWorkspaceRequest,
    LoginRequest,
    RegisterRequest,
    SwitchWorkspaceRequest,
    UserProfile,
    WorkspaceSummary,
)
from app.schemas.common import MessageResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _build_profile(conn: sqlite3.Connection, auth_user_id: int, email: str, full_name: str, ws_id: int, ws_name: str, ws_slug: str, role: str, currency: str) -> UserProfile:
    workspaces = [WorkspaceSummary(**w) for w in get_user_workspaces(conn, auth_user_id)]
    return UserProfile(
        id=auth_user_id,
        email=email,
        full_name=full_name,
        role=role,
        workspace_id=ws_id,
        workspace_name=ws_name,
        workspace_slug=ws_slug,
        currency=currency,
        workspaces=workspaces,
    )


def _set_auth_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.SESSION_TTL_HOURS * 3600,
        path="/",
    )


@router.get("/status", response_model=AuthStatusResponse)
def auth_status(
    request: Request,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthStatusResponse:
    needs_setup = count_users(conn) == 0
    authenticated = False
    try:
        get_current_auth(request, settings, conn)
        authenticated = True
    except HTTPException:
        authenticated = False
    return AuthStatusResponse(
        needs_setup=needs_setup,
        allow_registration=settings.ALLOW_PUBLIC_REGISTRATION or needs_setup,
        authenticated=authenticated,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthResponse:
    rate_limiter.check(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MIN)

    is_first_user = count_users(conn) == 0
    if not is_first_user and not settings.ALLOW_PUBLIC_REGISTRATION:
        raise HTTPException(status_code=403, detail="Public registration is disabled. Ask an Admin to add your account.")

    if get_user_by_email(conn, payload.email) is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = create_user(conn, payload.email, payload.full_name, hash_password(payload.password))
    if is_first_user:
        # First registered user claims the migrated Default Workspace (30 invoices + 9 docs)
        ws = get_default_workspace(conn)
        if payload.workspace_name and payload.workspace_name.strip():
            conn.execute("UPDATE workspaces SET name = ? WHERE id = ?", (payload.workspace_name.strip(), int(ws["id"])))
            conn.execute("UPDATE workspace_settings SET company_name = ? WHERE workspace_id = ?", (payload.workspace_name.strip(), int(ws["id"])))
            conn.commit()
            ws = conn.execute("SELECT * FROM workspaces WHERE id = ?", (int(ws["id"]),)).fetchone()
    else:
        ws = create_workspace(conn, payload.workspace_name or f"{payload.full_name}'s Workspace")

    ws_id = int(ws["id"])
    add_membership(conn, ws_id, int(user["id"]), "Admin")

    raw_token, expires_at = create_session(
        conn,
        user_id=int(user["id"]),
        workspace_id=ws_id,
        ttl_hours=settings.SESSION_TTL_HOURS,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip(request),
    )
    _set_auth_cookie(response, settings, raw_token)
    log_audit_event(
        conn,
        workspace_id=ws_id,
        user_id=int(user["id"]),
        user_name=user["full_name"],
        module="auth",
        action="user.registered",
        entity_type="user",
        entity_id=user["id"],
        summary=f"{'Initial Admin' if is_first_user else 'User'} registered: {user['email']}.",
    )
    profile = _build_profile(
        conn, int(user["id"]), user["email"], user["full_name"],
        ws_id, ws["name"], ws["slug"], "Admin", ws["currency"] or "INR",
    )
    return AuthResponse(token=raw_token, expires_at=expires_at, user=profile)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthResponse:
    rate_limiter.check(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MIN)

    user = get_user_by_email(conn, payload.email)
    if user is None or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="This account has been deactivated.")

    workspaces = get_user_workspaces(conn, int(user["id"]))
    if not workspaces:
        raise HTTPException(status_code=403, detail="No workspace membership found for this account.")
    active_ws = workspaces[0]

    raw_token, expires_at = create_session(
        conn,
        user_id=int(user["id"]),
        workspace_id=int(active_ws["id"]),
        ttl_hours=settings.SESSION_TTL_HOURS,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip(request),
    )
    _set_auth_cookie(response, settings, raw_token)
    log_audit_event(
        conn,
        workspace_id=int(active_ws["id"]),
        user_id=int(user["id"]),
        user_name=user["full_name"],
        module="auth",
        action="user.login",
        entity_type="user",
        entity_id=user["id"],
        summary=f"{user['full_name']} signed in.",
    )
    profile = _build_profile(
        conn, int(user["id"]), user["email"], user["full_name"],
        int(active_ws["id"]), active_ws["name"], active_ws["slug"], active_ws["role"], active_ws["currency"] or "INR",
    )
    return AuthResponse(token=raw_token, expires_at=expires_at, user=profile)


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> MessageResponse:
    token = extract_request_token(request, settings.SESSION_COOKIE_NAME)
    if token:
        revoke_session(conn, token)
    response.delete_cookie(key=settings.SESSION_COOKIE_NAME, path="/")
    return MessageResponse(message="Signed out successfully.")


@router.get("/me", response_model=UserProfile)
def me(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> UserProfile:
    return _build_profile(
        conn, auth.user_id, auth.email, auth.full_name,
        auth.workspace_id, auth.workspace_name, auth.workspace_slug, auth.role, auth.currency,
    )


@router.post("/switch-workspace", response_model=UserProfile)
def switch_workspace(
    payload: SwitchWorkspaceRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> UserProfile:
    mem = get_membership(conn, payload.workspace_id, auth.user_id)
    if mem is None:
        raise HTTPException(status_code=403, detail="You do not have access to this workspace.")
    ws = conn.execute("SELECT * FROM workspaces WHERE id = ?", (payload.workspace_id,)).fetchone()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    conn.execute(
        "UPDATE sessions SET workspace_id = ? WHERE id = ?",
        (payload.workspace_id, auth.session_id),
    )
    conn.commit()
    return _build_profile(
        conn, auth.user_id, auth.email, auth.full_name,
        int(ws["id"]), ws["name"], ws["slug"], mem["role"], ws["currency"] or "INR",
    )


@router.post("/workspaces", response_model=WorkspaceSummary, status_code=status.HTTP_201_CREATED)
def create_new_workspace(
    payload: CreateWorkspaceRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> WorkspaceSummary:
    ws = create_workspace(conn, payload.name, payload.currency)
    add_membership(conn, int(ws["id"]), auth.user_id, "Admin")
    return WorkspaceSummary(
        id=int(ws["id"]), name=ws["name"], slug=ws["slug"], currency=ws["currency"], role="Admin"
    )
