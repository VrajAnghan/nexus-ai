"""Audit log repository for tracking actions across all NEXUS AI modules."""

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.security import utc_now_iso


def log_audit_event(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: Optional[int],
    user_name: Optional[str],
    module: str,
    action: str,
    summary: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO audit_logs (
            workspace_id, user_id, user_name, module, action,
            entity_type, entity_id, summary, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            user_id,
            user_name,
            module,
            action,
            entity_type,
            str(entity_id) if entity_id is not None else None,
            summary,
            json.dumps(details or {}, ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def list_audit_logs(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    module: Optional[str] = None,
    action: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
) -> Tuple[List[Dict[str, Any]], int]:
    clauses = ["workspace_id = ?"]
    params: List[Any] = [workspace_id]

    if module and module != "all":
        clauses.append("module = ?")
        params.append(module)
    if action:
        clauses.append("action = ?")
        params.append(action)
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(summary LIKE ? OR COALESCE(user_name, '') LIKE ? OR action LIKE ?)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    total = int(
        conn.execute(f"SELECT COUNT(*) AS cnt FROM audit_logs {where_sql}", params).fetchone()["cnt"]
    )
    offset = max(0, (page - 1) * page_size)
    rows = conn.execute(
        f"""
        SELECT id, workspace_id, user_id, user_name, module, action,
               entity_type, entity_id, summary, details_json, created_at
        FROM audit_logs
        {where_sql}
        ORDER BY id DESC
        LIMIT ? OFFSET ?
        """,
        (*params, page_size, offset),
    ).fetchall()

    items: List[Dict[str, Any]] = []
    for r in rows:
        try:
            details = json.loads(r["details_json"] or "{}")
        except json.JSONDecodeError:
            details = {}
        items.append(
            {
                "id": int(r["id"]),
                "workspace_id": int(r["workspace_id"]),
                "user_id": r["user_id"],
                "user_name": r["user_name"],
                "module": r["module"],
                "action": r["action"],
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "summary": r["summary"],
                "details": details,
                "created_at": r["created_at"],
            }
        )
    return items, total
