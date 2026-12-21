"""Users, workspaces, memberships, and workspace settings repository."""

import re
import sqlite3
from typing import Any, Dict, List, Optional

from app.core.security import utc_now_iso


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "workspace"


def count_users(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"])


def get_default_workspace(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM workspaces WHERE slug = 'default' LIMIT 1").fetchone()
    if row is not None:
        return row
    now = utc_now_iso()
    conn.execute(
        "INSERT INTO workspaces (name, slug, currency, created_at) VALUES (?, 'default', 'INR', ?)",
        ("Default Workspace", now),
    )
    conn.commit()
    ws = conn.execute("SELECT * FROM workspaces WHERE slug = 'default' LIMIT 1").fetchone()
    assert ws is not None
    ensure_workspace_defaults(conn, int(ws["id"]), "Default Workspace")
    return ws


def ensure_workspace_defaults(conn: sqlite3.Connection, workspace_id: int, name: str) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO workspace_settings (workspace_id, company_name, default_currency, updated_at)
        VALUES (?, ?, 'INR', ?)
        """,
        (workspace_id, name, now),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO collections (workspace_id, name, description, color, created_at, updated_at)
        VALUES (?, 'General', 'General organizational knowledge documents.', '#38BDF8', ?, ?)
        """,
        (workspace_id, now, now),
    )
    conn.commit()


def create_workspace(
    conn: sqlite3.Connection, name: str, currency: str = "INR"
) -> sqlite3.Row:
    base_slug = slugify(name)
    slug = base_slug
    idx = 2
    while conn.execute("SELECT 1 FROM workspaces WHERE slug = ?", (slug,)).fetchone() is not None:
        slug = f"{base_slug}-{idx}"
        idx += 1
    now = utc_now_iso()
    cur = conn.execute(
        "INSERT INTO workspaces (name, slug, currency, created_at) VALUES (?, ?, ?, ?)",
        (name.strip(), slug, currency.upper(), now),
    )
    ws_id = int(cur.lastrowid)
    conn.commit()
    ensure_workspace_defaults(conn, ws_id, name.strip())
    return conn.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()


def get_user_by_email(conn: sqlite3.Connection, email: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM users WHERE LOWER(email) = LOWER(?) LIMIT 1",
        (email.strip(),),
    ).fetchone()


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM users WHERE id = ? LIMIT 1", (user_id,)).fetchone()


def create_user(
    conn: sqlite3.Connection, email: str, full_name: str, password_hash: str
) -> sqlite3.Row:
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO users (email, full_name, password_hash, is_active, created_at, updated_at)
        VALUES (?, ?, ?, 1, ?, ?)
        """,
        (email.strip().lower(), full_name.strip(), password_hash, now, now),
    )
    conn.commit()
    return get_user_by_id(conn, int(cur.lastrowid))


def add_membership(
    conn: sqlite3.Connection, workspace_id: int, user_id: int, role: str
) -> None:
    conn.execute(
        """
        INSERT INTO memberships (workspace_id, user_id, role, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(workspace_id, user_id) DO UPDATE SET role = excluded.role
        """,
        (workspace_id, user_id, role, utc_now_iso()),
    )
    conn.commit()


def get_user_workspaces(conn: sqlite3.Connection, user_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT w.id, w.name, w.slug, w.currency, m.role
        FROM memberships m
        JOIN workspaces w ON w.id = m.workspace_id
        WHERE m.user_id = ?
        ORDER BY w.id ASC
        """,
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_workspace_members(conn: sqlite3.Connection, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT u.id AS user_id, u.email, u.full_name, u.is_active,
               m.role, m.created_at AS joined_at
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.workspace_id = ?
        ORDER BY m.created_at ASC
        """,
        (workspace_id,),
    ).fetchall()
    return [
        {
            "user_id": int(r["user_id"]),
            "email": r["email"],
            "full_name": r["full_name"],
            "role": r["role"],
            "is_active": bool(r["is_active"]),
            "joined_at": r["joined_at"],
        }
        for r in rows
    ]


def get_membership(
    conn: sqlite3.Connection, workspace_id: int, user_id: int
) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM memberships WHERE workspace_id = ? AND user_id = ? LIMIT 1",
        (workspace_id, user_id),
    ).fetchone()


def remove_membership(conn: sqlite3.Connection, workspace_id: int, user_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM memberships WHERE workspace_id = ? AND user_id = ?",
        (workspace_id, user_id),
    )
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE workspace_id = ? AND user_id = ? AND revoked_at IS NULL",
        (utc_now_iso(), workspace_id, user_id),
    )
    conn.commit()
    return cur.rowcount > 0


def get_workspace_settings(conn: sqlite3.Connection, workspace_id: int) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM workspace_settings WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if row is None:
        ws = conn.execute("SELECT name, currency FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        name = ws["name"] if ws else "Workspace"
        ensure_workspace_defaults(conn, workspace_id, name)
        row = conn.execute(
            "SELECT * FROM workspace_settings WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
    return {
        "workspace_id": int(row["workspace_id"]),
        "company_name": row["company_name"],
        "default_currency": row["default_currency"],
        "gst_enabled": bool(row["gst_enabled"]),
        "chunk_size": int(row["chunk_size"]),
        "chunk_overlap": int(row["chunk_overlap"]),
        "top_k": int(row["top_k"]),
        "similarity_threshold": float(row["similarity_threshold"]),
        "confirmation_ttl_seconds": int(row["confirmation_ttl_seconds"]),
        "updated_at": row["updated_at"],
    }


def update_workspace_settings(
    conn: sqlite3.Connection, workspace_id: int, updates: Dict[str, Any]
) -> Dict[str, Any]:
    current = get_workspace_settings(conn, workspace_id)
    merged = {**current, **{k: v for k, v in updates.items() if v is not None}}
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE workspace_settings
        SET company_name = ?, default_currency = ?, gst_enabled = ?,
            chunk_size = ?, chunk_overlap = ?, top_k = ?,
            similarity_threshold = ?, confirmation_ttl_seconds = ?, updated_at = ?
        WHERE workspace_id = ?
        """,
        (
            merged["company_name"],
            merged["default_currency"].upper(),
            1 if merged["gst_enabled"] else 0,
            int(merged["chunk_size"]),
            int(merged["chunk_overlap"]),
            int(merged["top_k"]),
            float(merged["similarity_threshold"]),
            int(merged["confirmation_ttl_seconds"]),
            now,
            workspace_id,
        ),
    )
    if "company_name" in updates and updates["company_name"]:
        conn.execute(
            "UPDATE workspaces SET name = ?, currency = ? WHERE id = ?",
            (merged["company_name"], merged["default_currency"].upper(), workspace_id),
        )
    elif "default_currency" in updates and updates["default_currency"]:
        conn.execute(
            "UPDATE workspaces SET currency = ? WHERE id = ?",
            (merged["default_currency"].upper(), workspace_id),
        )
    conn.commit()
    return get_workspace_settings(conn, workspace_id)
