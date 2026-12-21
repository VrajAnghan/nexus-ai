"""Unified workspace-scoped conversation and message history repository."""

import json
import sqlite3
from typing import Any, Dict, List, Optional

from app.core.security import utc_now_iso
from app.schemas.ai import (
    ConversationMessageRecord,
    ConversationSummary,
    InvoiceRefSummary,
)
from app.schemas.knowledge import SourceCitation


def ensure_conversation(
    conn: sqlite3.Connection,
    *,
    conversation_id: str,
    workspace_id: int,
    user_id: Optional[int],
    title: str = "New Conversation",
    scope: str = "unified",
    collection_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM conversations WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    if row is not None:
        # Strict workspace isolation: prevent cross-workspace hijack of conversation IDs
        row_ws = row["workspace_id"]
        if row_ws is not None and int(row_ws) != workspace_id:
            raise PermissionError("Conversation belongs to a different workspace.")
        try:
            return json.loads(row["last_context_json"] or "{}")
        except json.JSONDecodeError:
            return {}

    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO conversations (
            conversation_id, workspace_id, user_id, title, scope,
            collection_ids_json, last_context_json, is_archived, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, '{}', 0, ?, ?)
        """,
        (
            conversation_id,
            workspace_id,
            user_id,
            title.strip()[:160] or "New Conversation",
            scope,
            json.dumps(collection_ids or []),
            now,
            now,
        ),
    )
    conn.commit()
    return {}


def get_conversation_meta(
    conn: sqlite3.Connection, conversation_id: str, *, workspace_id: int
) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM conversations WHERE conversation_id = ? AND workspace_id = ?",
        (conversation_id, workspace_id),
    ).fetchone()


def list_conversations(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    scope: Optional[str] = None,
    limit: int = 50,
) -> List[ConversationSummary]:
    clauses = ["c.workspace_id = ?", "COALESCE(c.is_archived, 0) = 0"]
    params: List[Any] = [workspace_id]
    if scope and scope != "all":
        clauses.append("c.scope = ?")
        params.append(scope)
    where_sql = f"WHERE {' AND '.join(clauses)}"
    rows = conn.execute(
        f"""
        SELECT c.conversation_id, c.title, c.scope, c.created_at, c.updated_at,
               (SELECT COUNT(*) FROM conversation_messages m WHERE m.conversation_id = c.conversation_id) AS message_count,
               (SELECT m2.content FROM conversation_messages m2 WHERE m2.conversation_id = c.conversation_id ORDER BY m2.id DESC LIMIT 1) AS last_msg
        FROM conversations c
        {where_sql}
        ORDER BY c.updated_at DESC
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    return [
        ConversationSummary(
            conversation_id=r["conversation_id"],
            title=r["title"] or "Conversation",
            scope=r["scope"] or "unified",
            message_count=int(r["message_count"] or 0),
            last_message_preview=(r["last_msg"] or "")[:120] if r["last_msg"] else None,
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def rename_conversation(
    conn: sqlite3.Connection, conversation_id: str, *, workspace_id: int, title: str
) -> bool:
    cur = conn.execute(
        "UPDATE conversations SET title = ?, updated_at = ? WHERE conversation_id = ? AND workspace_id = ?",
        (title.strip()[:160], utc_now_iso(), conversation_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def delete_conversation(
    conn: sqlite3.Connection, conversation_id: str, *, workspace_id: int
) -> bool:
    cur = conn.execute(
        "DELETE FROM conversations WHERE conversation_id = ? AND workspace_id = ?",
        (conversation_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def update_conversation_context(
    conn: sqlite3.Connection,
    *,
    conversation_id: str,
    workspace_id: int,
    context: Dict[str, Any],
    title: Optional[str] = None,
) -> None:
    if title:
        conn.execute(
            "UPDATE conversations SET last_context_json = ?, title = ?, updated_at = ? WHERE conversation_id = ? AND workspace_id = ?",
            (json.dumps(context), title[:160], utc_now_iso(), conversation_id, workspace_id),
        )
    else:
        conn.execute(
            "UPDATE conversations SET last_context_json = ?, updated_at = ? WHERE conversation_id = ? AND workspace_id = ?",
            (json.dumps(context), utc_now_iso(), conversation_id, workspace_id),
        )
    conn.commit()


def append_message(
    conn: sqlite3.Connection,
    *,
    conversation_id: str,
    workspace_id: int,
    role: str,
    content: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
    tool_results: Optional[List[Dict[str, Any]]] = None,
    sources: Optional[List[Dict[str, Any]]] = None,
    invoice_refs: Optional[List[Dict[str, Any]]] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> int:
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO conversation_messages (
            conversation_id, role, content, tool_calls_json, tool_results_json,
            sources_json, invoice_refs_json, meta_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            conversation_id,
            role,
            content,
            json.dumps(tool_calls) if tool_calls is not None else None,
            json.dumps(tool_results) if tool_results is not None else None,
            json.dumps(sources) if sources is not None else None,
            json.dumps(invoice_refs) if invoice_refs is not None else None,
            json.dumps(meta) if meta is not None else None,
            now,
        ),
    )
    conn.execute(
        "UPDATE conversations SET updated_at = ? WHERE conversation_id = ? AND workspace_id = ?",
        (now, conversation_id, workspace_id),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_messages(
    conn: sqlite3.Connection, conversation_id: str, *, limit: int = 100
) -> List[ConversationMessageRecord]:
    rows = conn.execute(
        """
        SELECT * FROM conversation_messages
        WHERE conversation_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (conversation_id, limit),
    ).fetchall()

    items: List[ConversationMessageRecord] = []
    for r in reversed(rows):
        keys = set(r.keys())

        def _parse(col: str, default: Any):
            if col not in keys or not r[col]:
                return default
            try:
                return json.loads(r[col])
            except json.JSONDecodeError:
                return default

        raw_sources = _parse("sources_json", []) or []
        raw_refs = _parse("invoice_refs_json", []) or []
        sources = []
        for s in raw_sources:
            try:
                sources.append(SourceCitation(**s))
            except Exception:
                continue
        inv_refs = []
        for ir in raw_refs:
            try:
                inv_refs.append(InvoiceRefSummary(**ir))
            except Exception:
                continue

        items.append(
            ConversationMessageRecord(
                id=int(r["id"]),
                conversation_id=r["conversation_id"],
                role=r["role"],
                content=r["content"],
                tool_calls=_parse("tool_calls_json", None),
                tool_results=_parse("tool_results_json", None),
                sources=sources,
                invoice_refs=inv_refs,
                feedback=r["feedback"] if "feedback" in keys else None,
                created_at=r["created_at"],
            )
        )
    return items


def set_message_feedback(
    conn: sqlite3.Connection,
    *,
    message_id: int,
    workspace_id: int,
    feedback: str,
) -> bool:
    cur = conn.execute(
        """
        UPDATE conversation_messages
        SET feedback = ?
        WHERE id = ?
          AND conversation_id IN (
              SELECT conversation_id FROM conversations WHERE workspace_id = ?
          )
        """,
        (feedback, message_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0
