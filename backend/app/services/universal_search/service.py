"""Workspace-scoped universal search across all 9 entity types + optional ChromaDB semantic hits."""

import logging
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set

from app.core.security import utc_now_iso

logger = logging.getLogger("nexus.search")

ALL_ENTITY_TYPES: Set[str] = {
    "invoice",
    "vendor",
    "document",
    "collection",
    "conversation",
    "task",
    "report",
    "meeting",
    "email",
}

_TYPE_ALIASES = {
    "invoices": "invoice",
    "vendors": "vendor",
    "documents": "document",
    "docs": "document",
    "collections": "collection",
    "conversations": "conversation",
    "chats": "conversation",
    "tasks": "task",
    "reports": "report",
    "meetings": "meeting",
    "emails": "email",
}


def _normalize_types(raw_types: Optional[str]) -> Set[str]:
    if not raw_types or not raw_types.strip():
        return set(ALL_ENTITY_TYPES)
    selected: Set[str] = set()
    for part in raw_types.split(","):
        tok = part.strip().lower()
        if not tok or tok == "all":
            return set(ALL_ENTITY_TYPES)
        canonical = _TYPE_ALIASES.get(tok, tok)
        if canonical in ALL_ENTITY_TYPES:
            selected.add(canonical)
    return selected or set(ALL_ENTITY_TYPES)


def _score_match(query_lower: str, tokens: List[str], primary: str, secondary: str = "") -> float:
    p = (primary or "").lower()
    s = (secondary or "").lower()
    hay = f"{p} {s}"
    if not query_lower:
        return 0.5
    score = 0.0
    if query_lower == p:
        score = 1.0
    elif p.startswith(query_lower):
        score = 0.92
    elif query_lower in p:
        score = 0.85
    elif query_lower in s:
        score = 0.72

    if tokens:
        hits_p = sum(1 for t in tokens if t in p)
        hits_all = sum(1 for t in tokens if t in hay)
        token_score = (0.55 * (hits_all / len(tokens))) + (0.25 * (hits_p / len(tokens)))
        score = max(score, round(min(0.95, token_score), 3))
    return round(score, 3)


def _snippet(text: Optional[str], query_lower: str, max_len: int = 160) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean
    idx = clean.lower().find(query_lower) if query_lower else -1
    if idx < 0:
        return clean[: max_len - 3].rstrip() + "..."
    start = max(0, idx - 55)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end].strip()}{suffix}"


def _build_like_clause(columns: List[str], query: str) -> tuple[str, List[str]]:
    like = f"%{query}%"
    expr = " OR ".join(f"COALESCE({col}, '') LIKE ?" for col in columns)
    return f"({expr})", [like] * len(columns)


def get_search_history(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, query, result_count, created_at
        FROM search_history
        WHERE workspace_id = ? AND user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (workspace_id, user_id, max(1, min(limit, 100))),
    ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "query": str(r["query"]),
            "result_count": int(r["result_count"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def clear_search_history(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
) -> int:
    cur = conn.execute(
        "DELETE FROM search_history WHERE workspace_id = ? AND user_id = ?",
        (workspace_id, user_id),
    )
    conn.commit()
    return int(cur.rowcount or 0)


def universal_search(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    query: str,
    types: Optional[str] = None,
    semantic: bool = True,
    save_history: bool = True,
) -> Dict[str, Any]:
    q = (query or "").strip()
    q_lower = q.lower()
    tokens = [t for t in re.findall(r"[a-z0-9]+", q_lower) if len(t) >= 2]
    enabled = _normalize_types(types)
    results: List[Dict[str, Any]] = []

    if not q:
        recent_hist = get_search_history(conn, workspace_id=workspace_id, user_id=user_id, limit=5)
        suggestions = [h["query"] for h in recent_hist]
        if len(suggestions) < 4:
            v_rows = conn.execute(
                "SELECT name FROM vendors WHERE workspace_id = ? ORDER BY id DESC LIMIT 4",
                (workspace_id,),
            ).fetchall()
            for vr in v_rows:
                if vr["name"] not in suggestions:
                    suggestions.append(str(vr["name"]))
        return {
            "query": "",
            "total": 0,
            "groups": {},
            "results": [],
            "suggestions": suggestions[:8],
        }

    like = f"%{q}%"

    # 1. Invoices (including line item names!)
    if "invoice" in enabled:
        rows = conn.execute(
            """
            SELECT DISTINCT i.id, i.vendor_name, i.invoice_number, i.invoice_date,
                   i.gstin, i.total_amount, i.status, i.category
            FROM invoices i
            LEFT JOIN invoice_items it ON it.invoice_id = i.id
            WHERE i.workspace_id = ? AND (
                COALESCE(i.vendor_name, '') LIKE ? OR
                COALESCE(i.invoice_number, '') LIKE ? OR
                COALESCE(i.gstin, '') LIKE ? OR
                COALESCE(i.category, '') LIKE ? OR
                COALESCE(i.status, '') LIKE ? OR
                COALESCE(i.invoice_date, '') LIKE ? OR
                COALESCE(it.item_name, '') LIKE ?
            )
            ORDER BY i.id DESC
            LIMIT 15
            """,
            (workspace_id, like, like, like, like, like, like, like),
        ).fetchall()
        for r in rows:
            inv_label = r["invoice_number"] or f"Invoice #{r['id']}"
            title = f"{inv_label} — {r['vendor_name'] or 'Unknown Vendor'}"
            subtitle = f"Invoice · {r['status']} · {r['invoice_date'] or 'No date'}"
            meta_text = f"{r['gstin'] or ''} {r['category'] or ''} {r['total_amount'] or ''}"
            amt = f"{float(r['total_amount']):,.2f}" if r["total_amount"] is not None else "N/A"
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "invoice",
                    "title": title,
                    "subtitle": subtitle,
                    "snippet": f"Amount: {amt} | Category: {r['category'] or 'Uncategorized'} | GSTIN: {r['gstin'] or 'N/A'}",
                    "score": _score_match(q_lower, tokens, title, meta_text),
                    "meta": {
                        "invoice_id": int(r["id"]),
                        "status": r["status"],
                        "total_amount": r["total_amount"],
                        "invoice_date": r["invoice_date"],
                    },
                }
            )

    # 2. Vendors
    if "vendor" in enabled:
        cond, params = _build_like_clause(["name", "gstin", "email", "category", "notes"], q)
        rows = conn.execute(
            f"SELECT id, name, gstin, email, category, status, notes FROM vendors WHERE workspace_id = ? AND {cond} LIMIT 12",
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            title = str(r["name"])
            subtitle = f"Vendor · {r['category'] or 'General'} · {r['status']}"
            sec = f"{r['gstin'] or ''} {r['email'] or ''} {r['notes'] or ''}"
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "vendor",
                    "title": title,
                    "subtitle": subtitle,
                    "snippet": _snippet(r["notes"] or f"GSTIN: {r['gstin'] or 'N/A'} | Email: {r['email'] or 'N/A'}", q_lower),
                    "score": _score_match(q_lower, tokens, title, sec),
                    "meta": {"vendor_id": int(r["id"]), "gstin": r["gstin"], "status": r["status"]},
                }
            )

    # 3. Documents (SQL metadata + optional ChromaDB semantic hits)
    doc_ids_seen: Set[str] = set()
    if "document" in enabled:
        cond, params = _build_like_clause(
            ["original_filename", "filename", "doc_type", "summary", "tags_json", "content_preview"], q
        )
        rows = conn.execute(
            f"""
            SELECT id, original_filename, file_type, status, doc_type, summary, content_preview, collection_id, uploaded_at
            FROM documents
            WHERE workspace_id = ? AND {cond}
            LIMIT 12
            """,
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            did = str(r["id"])
            doc_ids_seen.add(did)
            title = str(r["original_filename"])
            subtitle = f"Document · {r['doc_type'] or r['file_type'].upper()} · {r['status']}"
            body = r["summary"] or r["content_preview"] or ""
            results.append(
                {
                    "id": did,
                    "type": "document",
                    "title": title,
                    "subtitle": subtitle,
                    "snippet": _snippet(body, q_lower) or f"Uploaded {str(r['uploaded_at'])[:10]}",
                    "score": _score_match(q_lower, tokens, title, f"{r['doc_type'] or ''} {body}"),
                    "meta": {"document_id": did, "collection_id": r["collection_id"], "status": r["status"]},
                }
            )

        if semantic:
            try:
                from app.api.deps import get_rag_pipeline
                rag = get_rag_pipeline()
                chunks = rag.retrieve(
                    query=q,
                    workspace_id=workspace_id,
                    top_k=8,
                )
                for ch in chunks:
                    did = str(ch.document_id)
                    if did in doc_ids_seen:
                        # Boost existing match if semantic hit is stronger
                        for item in results:
                            if item["type"] == "document" and item["id"] == did:
                                item["score"] = max(item["score"], round(float(ch.similarity_score), 3))
                                if not item["snippet"] or len(item["snippet"]) < 30:
                                    item["snippet"] = _snippet(ch.text, q_lower)
                                break
                        continue
                    doc_ids_seen.add(did)
                    page_lbl = f", p.{ch.page_number}" if ch.page_number is not None else ""
                    results.append(
                        {
                            "id": did,
                            "type": "document",
                            "title": str(ch.document_name),
                            "subtitle": f"Document · Semantic Match{page_lbl}",
                            "snippet": _snippet(ch.text, q_lower),
                            "score": round(float(ch.similarity_score), 3),
                            "meta": {
                                "document_id": did,
                                "collection_id": ch.collection_id,
                                "page": ch.page_number,
                                "semantic": True,
                            },
                        }
                    )
            except Exception as exc:
                logger.debug("Semantic document search skipped: %s", exc)

    # 4. Collections
    if "collection" in enabled:
        cond, params = _build_like_clause(["name", "description"], q)
        rows = conn.execute(
            f"SELECT id, name, description, color FROM collections WHERE workspace_id = ? AND {cond} LIMIT 8",
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "collection",
                    "title": str(r["name"]),
                    "subtitle": "Collection",
                    "snippet": _snippet(r["description"] or "Knowledge collection", q_lower),
                    "score": _score_match(q_lower, tokens, str(r["name"]), str(r["description"] or "")),
                    "meta": {"collection_id": int(r["id"]), "color": r["color"]},
                }
            )

    # 5. Conversations (title or message content)
    if "conversation" in enabled:
        rows = conn.execute(
            """
            SELECT c.conversation_id, c.title, c.scope, c.updated_at,
                   (SELECT content FROM conversation_messages m
                    WHERE m.conversation_id = c.conversation_id AND m.content LIKE ?
                    ORDER BY m.id DESC LIMIT 1) AS matched_msg
            FROM conversations c
            WHERE c.workspace_id = ? AND (
                COALESCE(c.title, '') LIKE ? OR
                EXISTS (
                    SELECT 1 FROM conversation_messages m
                    WHERE m.conversation_id = c.conversation_id AND m.content LIKE ?
                )
            )
            ORDER BY c.updated_at DESC
            LIMIT 10
            """,
            (like, workspace_id, like, like),
        ).fetchall()
        for r in rows:
            title = str(r["title"] or f"Conversation {str(r['conversation_id'])[:8]}")
            msg = str(r["matched_msg"] or "")
            results.append(
                {
                    "id": str(r["conversation_id"]),
                    "type": "conversation",
                    "title": title,
                    "subtitle": f"Conversation · {r['scope'] or 'unified'}",
                    "snippet": _snippet(msg, q_lower) or f"Updated {str(r['updated_at'])[:10]}",
                    "score": _score_match(q_lower, tokens, title, msg),
                    "meta": {"conversation_id": r["conversation_id"], "scope": r["scope"]},
                }
            )

    # 6. Tasks
    if "task" in enabled:
        cond, params = _build_like_clause(["title", "description", "status", "priority", "tags_json"], q)
        rows = conn.execute(
            f"SELECT id, title, description, status, priority, due_date FROM tasks WHERE workspace_id = ? AND {cond} LIMIT 10",
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "task",
                    "title": str(r["title"]),
                    "subtitle": f"Task · {r['priority']} · {r['status']}",
                    "snippet": _snippet(r["description"] or f"Due: {r['due_date'] or 'No due date'}", q_lower),
                    "score": _score_match(q_lower, tokens, str(r["title"]), str(r["description"] or "")),
                    "meta": {"task_id": int(r["id"]), "status": r["status"], "priority": r["priority"]},
                }
            )

    # 7. Saved Reports
    if "report" in enabled:
        cond, params = _build_like_clause(["name", "report_type", "ai_summary"], q)
        rows = conn.execute(
            f"SELECT id, name, report_type, ai_summary, created_at FROM saved_reports WHERE workspace_id = ? AND {cond} LIMIT 10",
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "report",
                    "title": str(r["name"]),
                    "subtitle": f"Report · {str(r['report_type']).replace('_', ' ').title()}",
                    "snippet": _snippet(r["ai_summary"] or f"Generated {str(r['created_at'])[:10]}", q_lower),
                    "score": _score_match(q_lower, tokens, str(r["name"]), str(r["ai_summary"] or "")),
                    "meta": {"report_id": int(r["id"]), "report_type": r["report_type"]},
                }
            )

    # 8. Meetings
    if "meeting" in enabled:
        cond, params = _build_like_clause(["title", "summary", "transcript_text", "decisions_json"], q)
        rows = conn.execute(
            f"SELECT id, title, meeting_date, summary, transcript_text, status FROM meetings WHERE workspace_id = ? AND {cond} LIMIT 10",
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            body = r["summary"] or r["transcript_text"] or ""
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "meeting",
                    "title": str(r["title"]),
                    "subtitle": f"Meeting · {r['meeting_date'] or r['status']}",
                    "snippet": _snippet(body, q_lower),
                    "score": _score_match(q_lower, tokens, str(r["title"]), body),
                    "meta": {"meeting_id": int(r["id"]), "status": r["status"]},
                }
            )

    # 9. Emails
    if "email" in enabled:
        cond, params = _build_like_clause(
            ["subject", "sender_name", "sender_email", "body_text", "ai_summary", "category"], q
        )
        rows = conn.execute(
            f"""
            SELECT id, subject, sender_name, sender_email, body_text, ai_summary, category, status, received_at
            FROM emails
            WHERE workspace_id = ? AND {cond}
            LIMIT 10
            """,
            (workspace_id, *params),
        ).fetchall()
        for r in rows:
            body = r["ai_summary"] or r["body_text"] or ""
            sender = r["sender_name"] or r["sender_email"] or "Unknown"
            results.append(
                {
                    "id": str(r["id"]),
                    "type": "email",
                    "title": str(r["subject"]),
                    "subtitle": f"Email · {sender} · {r['category']}",
                    "snippet": _snippet(body, q_lower),
                    "score": _score_match(q_lower, tokens, str(r["subject"]), f"{sender} {body}"),
                    "meta": {"email_id": int(r["id"]), "status": r["status"], "category": r["category"]},
                }
            )

    results.sort(key=lambda x: x["score"], reverse=True)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in results:
        groups.setdefault(item["type"], []).append(item)

    # Build grounded suggestions from matching history & vendors/categories
    suggestions: List[str] = []
    hist_rows = conn.execute(
        """
        SELECT DISTINCT query FROM search_history
        WHERE workspace_id = ? AND user_id = ? AND LOWER(query) != ? AND query LIKE ?
        ORDER BY id DESC LIMIT 4
        """,
        (workspace_id, user_id, q_lower, like),
    ).fetchall()
    for hr in hist_rows:
        suggestions.append(str(hr["query"]))

    if len(suggestions) < 5:
        v_rows = conn.execute(
            "SELECT DISTINCT name FROM vendors WHERE workspace_id = ? AND name LIKE ? LIMIT 4",
            (workspace_id, like),
        ).fetchall()
        for vr in v_rows:
            nm = str(vr["name"])
            if nm.lower() != q_lower and nm not in suggestions:
                suggestions.append(nm)

    if len(suggestions) < 5 and len(results) == 0:
        fallback_v = conn.execute(
            "SELECT name FROM vendors WHERE workspace_id = ? ORDER BY id DESC LIMIT 3",
            (workspace_id,),
        ).fetchall()
        for vr in fallback_v:
            nm = str(vr["name"])
            if nm not in suggestions:
                suggestions.append(nm)

    # Persist query into search_history
    if save_history and len(q) >= 2:
        try:
            conn.execute(
                """
                INSERT INTO search_history (workspace_id, user_id, query, result_count, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (workspace_id, user_id, q[:200], len(results), utc_now_iso()),
            )
            conn.commit()
        except sqlite3.Error as exc:
            logger.debug("Could not persist search_history: %s", exc)

    return {
        "query": q,
        "total": len(results),
        "groups": groups,
        "results": results,
        "suggestions": suggestions[:8],
    }
