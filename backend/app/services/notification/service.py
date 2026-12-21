"""Notification Center service: alerts, read state, preferences, rules, and event handler."""

import logging
import sqlite3
from typing import Any, Dict, List, Optional

from app.core.security import ROLE_RANK, utc_now_iso

logger = logging.getLogger("nexus.notifications")

NOTIFICATION_CATEGORIES = (
    "invoice",
    "document",
    "workflow",
    "risk",
    "email",
    "meeting",
    "system",
)
NOTIFICATION_SEVERITIES = ("info", "warning", "critical")
_SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}


def _serialize_notification(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "user_id": row["user_id"],
        "category": row["category"],
        "severity": row["severity"],
        "title": row["title"],
        "message": row["message"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "is_read": bool(row["is_read"]),
        "created_at": row["created_at"],
        "read_at": row["read_at"],
    }


def _serialize_rule(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "name": row["name"],
        "event_type": row["event_type"],
        "category": row["category"],
        "severity": row["severity"],
        "target_role": row["target_role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def _should_deliver_in_app(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    category: str,
    severity: str,
) -> bool:
    pref = conn.execute(
        """
        SELECT in_app_enabled, min_severity
        FROM notification_preferences
        WHERE user_id = ? AND workspace_id = ? AND category = ?
        LIMIT 1
        """,
        (user_id, workspace_id, category),
    ).fetchone()
    if pref is None:
        return True
    if not pref["in_app_enabled"]:
        return False
    min_rank = _SEVERITY_RANK.get(str(pref["min_severity"] or "info"), 1)
    sev_rank = _SEVERITY_RANK.get(severity, 1)
    return sev_rank >= min_rank


def create_notification(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    title: str,
    message: str,
    category: str = "system",
    severity: str = "info",
    user_id: Optional[int] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    check_preferences: bool = True,
    dedupe_unread: bool = False,
) -> Optional[Dict[str, Any]]:
    cat = category if category in NOTIFICATION_CATEGORIES else "system"
    sev = severity if severity in NOTIFICATION_SEVERITIES else "info"
    clean_title = (title or "Notification").strip()[:180]
    clean_msg = (message or "").strip()[:1000]
    ent_id = str(entity_id) if entity_id is not None else None

    if user_id is not None and check_preferences:
        if not _should_deliver_in_app(
            conn, workspace_id=workspace_id, user_id=user_id, category=cat, severity=sev
        ):
            return None

    if dedupe_unread and entity_type and ent_id:
        existing = conn.execute(
            """
            SELECT id FROM notifications
            WHERE workspace_id = ?
              AND COALESCE(user_id, -1) = COALESCE(?, -1)
              AND entity_type = ?
              AND entity_id = ?
              AND title = ?
              AND is_read = 0
            LIMIT 1
            """,
            (workspace_id, user_id, entity_type, ent_id, clean_title),
        ).fetchone()
        if existing is not None:
            return None

    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO notifications (
            workspace_id, user_id, category, severity, title, message,
            entity_type, entity_id, is_read, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (workspace_id, user_id, cat, sev, clean_title, clean_msg, entity_type, ent_id, now),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM notifications WHERE id = ?",
        (int(cur.lastrowid),),
    ).fetchone()
    return _serialize_notification(row) if row else None


def list_notifications(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    category: Optional[str] = None,
    unread_only: bool = False,
    limit: int = 100,
) -> Dict[str, Any]:
    clauses = ["workspace_id = ?", "(user_id IS NULL OR user_id = ?)"]
    params: List[Any] = [workspace_id, user_id]

    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)
    if unread_only:
        clauses.append("is_read = 0")

    rows = conn.execute(
        f"""
        SELECT * FROM notifications
        WHERE {' AND '.join(clauses)}
        ORDER BY id DESC
        LIMIT ?
        """,
        (*params, max(1, min(limit, 300))),
    ).fetchall()

    unread_count = int(
        conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM notifications
            WHERE workspace_id = ? AND (user_id IS NULL OR user_id = ?) AND is_read = 0
            """,
            (workspace_id, user_id),
        ).fetchone()["cnt"]
    )
    return {
        "items": [_serialize_notification(r) for r in rows],
        "unread_count": unread_count,
    }


def mark_notification_read(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    notification_id: int,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM notifications
        WHERE id = ? AND workspace_id = ? AND (user_id IS NULL OR user_id = ?)
        LIMIT 1
        """,
        (notification_id, workspace_id, user_id),
    ).fetchone()
    if row is None:
        return None
    if not row["is_read"]:
        conn.execute(
            "UPDATE notifications SET is_read = 1, read_at = ? WHERE id = ?",
            (utc_now_iso(), notification_id),
        )
        conn.commit()
    updated = conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    assert updated is not None
    return _serialize_notification(updated)


def mark_all_read(
    conn: sqlite3.Connection, *, workspace_id: int, user_id: int
) -> int:
    cur = conn.execute(
        """
        UPDATE notifications
        SET is_read = 1, read_at = ?
        WHERE workspace_id = ? AND (user_id IS NULL OR user_id = ?) AND is_read = 0
        """,
        (utc_now_iso(), workspace_id, user_id),
    )
    conn.commit()
    return int(cur.rowcount)


def get_preferences(
    conn: sqlite3.Connection, *, workspace_id: int, user_id: int
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT category, in_app_enabled, email_enabled, min_severity
        FROM notification_preferences
        WHERE workspace_id = ? AND user_id = ?
        """,
        (workspace_id, user_id),
    ).fetchall()
    by_cat = {r["category"]: r for r in rows}

    prefs: List[Dict[str, Any]] = []
    for cat in NOTIFICATION_CATEGORIES:
        existing = by_cat.get(cat)
        if existing:
            prefs.append(
                {
                    "category": cat,
                    "in_app_enabled": bool(existing["in_app_enabled"]),
                    "email_enabled": bool(existing["email_enabled"]),
                    "min_severity": existing["min_severity"]
                    if existing["min_severity"] in NOTIFICATION_SEVERITIES
                    else "info",
                }
            )
        else:
            prefs.append(
                {
                    "category": cat,
                    "in_app_enabled": True,
                    "email_enabled": False,
                    "min_severity": "info",
                }
            )
    return prefs


def update_preferences(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    preferences: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    for item in preferences:
        cat = str(item.get("category") or "").strip().lower()
        if cat not in NOTIFICATION_CATEGORIES:
            raise ValueError(f"Invalid category '{cat}'. Allowed: {', '.join(NOTIFICATION_CATEGORIES)}.")
        min_sev = str(item.get("min_severity") or "info").strip().lower()
        if min_sev not in NOTIFICATION_SEVERITIES:
            raise ValueError(f"Invalid min_severity '{min_sev}'. Allowed: {', '.join(NOTIFICATION_SEVERITIES)}.")
        in_app = 1 if item.get("in_app_enabled", True) else 0
        email = 1 if item.get("email_enabled", False) else 0

        conn.execute(
            """
            INSERT INTO notification_preferences (
                user_id, workspace_id, category, in_app_enabled, email_enabled, min_severity
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, workspace_id, category) DO UPDATE SET
                in_app_enabled = excluded.in_app_enabled,
                email_enabled = excluded.email_enabled,
                min_severity = excluded.min_severity
            """,
            (user_id, workspace_id, cat, in_app, email, min_sev),
        )
    conn.commit()
    return get_preferences(conn, workspace_id=workspace_id, user_id=user_id)


def list_rules(conn: sqlite3.Connection, *, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM notification_rules WHERE workspace_id = ? ORDER BY id ASC",
        (workspace_id,),
    ).fetchall()
    return [_serialize_rule(r) for r in rows]


def update_rule(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    rule_id: int,
    updates: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    existing = conn.execute(
        "SELECT * FROM notification_rules WHERE id = ? AND workspace_id = ?",
        (rule_id, workspace_id),
    ).fetchone()
    if existing is None:
        return None

    sql_parts: List[str] = []
    params: List[Any] = []
    if "is_active" in updates and updates["is_active"] is not None:
        sql_parts.append("is_active = ?")
        params.append(1 if updates["is_active"] else 0)
    if "severity" in updates and updates["severity"] is not None:
        sev = str(updates["severity"]).lower()
        if sev not in NOTIFICATION_SEVERITIES:
            raise ValueError(f"Invalid severity. Allowed: {', '.join(NOTIFICATION_SEVERITIES)}.")
        sql_parts.append("severity = ?")
        params.append(sev)
    if "target_role" in updates and updates["target_role"] is not None:
        role = str(updates["target_role"])
        if role not in ROLE_RANK:
            raise ValueError("target_role must be Member, Manager, or Admin.")
        sql_parts.append("target_role = ?")
        params.append(role)
    if "name" in updates and updates["name"] is not None:
        n = str(updates["name"]).strip()
        if n:
            sql_parts.append("name = ?")
            params.append(n[:160])

    if sql_parts:
        params.extend([rule_id, workspace_id])
        conn.execute(
            f"UPDATE notification_rules SET {', '.join(sql_parts)} WHERE id = ? AND workspace_id = ?",
            params,
        )
        conn.commit()

    row = conn.execute(
        "SELECT * FROM notification_rules WHERE id = ? AND workspace_id = ?",
        (rule_id, workspace_id),
    ).fetchone()
    assert row is not None
    return _serialize_rule(row)


def _format_event_copy(
    event_type: str, entity_id: Optional[str], payload: Dict[str, Any]
) -> tuple[str, str]:
    label = str(
        payload.get("label")
        or payload.get("filename")
        or payload.get("invoice_number")
        or payload.get("title")
        or entity_id
        or event_type
    )
    if payload.get("title") and payload.get("message"):
        return str(payload["title"])[:180], str(payload["message"])[:1000]

    if event_type == "invoice.approved":
        return f"Invoice approved: {label}", f"Invoice {label} was approved in this workspace."
    if event_type == "invoice.validation_failed":
        reason = payload.get("reason") or payload.get("error") or "Deterministic validation checks failed."
        return f"Invoice validation failed: {label}", f"{label}: {reason}"
    if event_type == "invoice.uploaded":
        return f"New invoice uploaded: {label}", f"Invoice {label} was uploaded and queued for review."
    if event_type == "document.failed":
        err = payload.get("error") or payload.get("message") or "Document processing failed."
        return f"Document processing failed: {label}", f"{label}: {err}"
    if event_type == "document.expiring":
        days_rem = payload.get("days_remaining")
        exp = payload.get("expires_at") or "soon"
        if isinstance(days_rem, int) and days_rem < 0:
            return f"Document expired: {label}", f"{label} expired {abs(days_rem)} day(s) ago (on {exp})."
        return f"Document expiring soon: {label}", f"{label} expires on {exp}" + (
            f" ({days_rem} day(s) remaining)." if isinstance(days_rem, int) else "."
        )
    if event_type == "risk.detected":
        sev = str(payload.get("severity") or "high").upper()
        reason = payload.get("reason") or "Potential anomaly flagged by deterministic scanner."
        return f"[{sev}] Risk detected: {label}", str(reason)
    return f"Event: {event_type}", f"{label}"


def handle_notification_event(
    conn: sqlite3.Connection,
    workspace_id: int,
    event_type: str,
    entity_type: Optional[str],
    entity_id: Optional[str],
    payload: Dict[str, Any],
) -> None:
    """Event handler translating workspace business events into persisted notifications."""
    rules = conn.execute(
        """
        SELECT * FROM notification_rules
        WHERE workspace_id = ? AND event_type = ? AND is_active = 1
        """,
        (workspace_id, event_type),
    ).fetchall()
    if not rules:
        return

    title, message = _format_event_copy(event_type, entity_id, payload)
    dedupe = event_type in ("document.expiring", "risk.detected")

    for rule in rules:
        try:
            min_rank = ROLE_RANK.get(rule["target_role"], 1)
            members = conn.execute(
                "SELECT user_id, role FROM memberships WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchall()
            targets = [int(m["user_id"]) for m in members if ROLE_RANK.get(m["role"], 0) >= min_rank]

            sev = rule["severity"]
            if event_type == "risk.detected" and payload.get("severity") == "critical":
                sev = "critical"

            if targets:
                for uid in targets:
                    create_notification(
                        conn,
                        workspace_id=workspace_id,
                        user_id=uid,
                        category=rule["category"],
                        severity=sev,
                        title=title,
                        message=message,
                        entity_type=entity_type,
                        entity_id=entity_id,
                        check_preferences=True,
                        dedupe_unread=dedupe,
                    )
            else:
                create_notification(
                    conn,
                    workspace_id=workspace_id,
                    user_id=None,
                    category=rule["category"],
                    severity=sev,
                    title=title,
                    message=message,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    check_preferences=False,
                    dedupe_unread=dedupe,
                )
        except Exception as exc:
            logger.warning("Notification rule %s failed on %s: %s", rule["name"], event_type, exc)
