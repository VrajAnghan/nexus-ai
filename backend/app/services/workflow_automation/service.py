"""Workflow Automation: tasks, templates, runs, AI summaries, and event handler."""

from datetime import date, datetime, timedelta
import json
import logging
import sqlite3
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.core.gemini_helper import generate_json
from app.core.security import utc_now_iso

logger = logging.getLogger("nexus.workflows")

ALLOWED_TASK_STATUSES = ("todo", "in_progress", "review", "done", "cancelled")
ALLOWED_TASK_PRIORITIES = ("low", "medium", "high", "critical")
_PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, type(default)) else default
    except (json.JSONDecodeError, TypeError, ValueError):
        return default


def _parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        except ValueError:
            return None


def _compute_is_overdue(due_date: Optional[str], status: str) -> bool:
    if status in ("done", "cancelled"):
        return False
    d = _parse_date(due_date)
    return bool(d and d < date.today())


def _serialize_task(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "title": row["title"],
        "description": row["description"] or "",
        "status": row["status"],
        "priority": row["priority"],
        "assigned_to": row["assigned_to"],
        "assigned_name": row["assigned_name"],
        "created_by": row["created_by"],
        "due_date": row["due_date"],
        "is_overdue": _compute_is_overdue(row["due_date"], row["status"]),
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "workflow_run_id": row["workflow_run_id"],
        "tags": _safe_json_loads(row["tags_json"], []),
        "ai_suggested": bool(row["ai_suggested"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
    }


def _serialize_template(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "name": row["name"],
        "description": row["description"] or "",
        "trigger_event": row["trigger_event"],
        "is_active": bool(row["is_active"]),
        "config": _safe_json_loads(row["config_json"], {}),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_workspace_member(
    conn: sqlite3.Connection, workspace_id: int, user_id: int
) -> bool:
    row = conn.execute(
        "SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ? LIMIT 1",
        (workspace_id, user_id),
    ).fetchone()
    return row is not None


def _get_task_row(
    conn: sqlite3.Connection, *, workspace_id: int, task_id: int
) -> Optional[sqlite3.Row]:
    return conn.execute(
        """
        SELECT t.*, u.full_name AS assigned_name
        FROM tasks t
        LEFT JOIN users u ON u.id = t.assigned_to
        WHERE t.id = ? AND t.workspace_id = ?
        LIMIT 1
        """,
        (task_id, workspace_id),
    ).fetchone()


def list_tasks(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    assigned_to: Optional[int] = None,
) -> List[Dict[str, Any]]:
    clauses = ["t.workspace_id = ?"]
    params: List[Any] = [workspace_id]

    if status and status != "all":
        clauses.append("t.status = ?")
        params.append(status)
    if priority and priority != "all":
        clauses.append("t.priority = ?")
        params.append(priority)
    if assigned_to is not None:
        clauses.append("t.assigned_to = ?")
        params.append(assigned_to)

    rows = conn.execute(
        f"""
        SELECT t.*, u.full_name AS assigned_name
        FROM tasks t
        LEFT JOIN users u ON u.id = t.assigned_to
        WHERE {' AND '.join(clauses)}
        ORDER BY t.id DESC
        """,
        params,
    ).fetchall()

    items = [_serialize_task(r) for r in rows]
    items.sort(
        key=lambda t: (
            t["status"] in ("done", "cancelled"),
            not t["is_overdue"],
            _PRIORITY_ORDER.get(t["priority"], 9),
            t["due_date"] or "9999-12-31",
            -t["id"],
        )
    )
    return items


def create_task(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    created_by: Optional[int],
    title: str,
    description: str = "",
    status: str = "todo",
    priority: str = "medium",
    assigned_to: Optional[int] = None,
    due_date: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    workflow_run_id: Optional[int] = None,
    tags: Optional[List[str]] = None,
    ai_suggested: bool = False,
) -> Dict[str, Any]:
    if status not in ALLOWED_TASK_STATUSES:
        raise ValueError(f"Invalid status. Allowed: {', '.join(ALLOWED_TASK_STATUSES)}.")
    if priority not in ALLOWED_TASK_PRIORITIES:
        raise ValueError(f"Invalid priority. Allowed: {', '.join(ALLOWED_TASK_PRIORITIES)}.")
    if assigned_to is not None and not _validate_workspace_member(conn, workspace_id, assigned_to):
        raise ValueError("assigned_to user is not a member of this workspace.")

    norm_due: Optional[str] = None
    if due_date and due_date.strip():
        parsed = _parse_date(due_date)
        if not parsed:
            raise ValueError("due_date must be a valid YYYY-MM-DD date.")
        norm_due = parsed.isoformat()

    now = utc_now_iso()
    completed_at = now if status == "done" else None
    clean_tags = [str(t).strip().lower()[:40] for t in (tags or []) if str(t).strip()][:10]

    cur = conn.execute(
        """
        INSERT INTO tasks (
            workspace_id, title, description, status, priority,
            assigned_to, created_by, due_date, entity_type, entity_id,
            workflow_run_id, tags_json, ai_suggested, created_at, updated_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            title.strip()[:200],
            (description or "").strip()[:2000],
            status,
            priority,
            assigned_to,
            created_by,
            norm_due,
            entity_type,
            str(entity_id) if entity_id is not None else None,
            workflow_run_id,
            json.dumps(clean_tags, ensure_ascii=False),
            1 if ai_suggested else 0,
            now,
            now,
            completed_at,
        ),
    )
    conn.commit()
    row = _get_task_row(conn, workspace_id=workspace_id, task_id=int(cur.lastrowid))
    assert row is not None
    return _serialize_task(row)


def update_task(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    task_id: int,
    updates: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    existing = _get_task_row(conn, workspace_id=workspace_id, task_id=task_id)
    if existing is None:
        return None

    sql_parts: List[str] = []
    params: List[Any] = []

    if "title" in updates and updates["title"] is not None:
        t = str(updates["title"]).strip()
        if not t:
            raise ValueError("title cannot be empty.")
        sql_parts.append("title = ?")
        params.append(t[:200])

    if "description" in updates and updates["description"] is not None:
        sql_parts.append("description = ?")
        params.append(str(updates["description"]).strip()[:2000])

    if "status" in updates and updates["status"] is not None:
        st = str(updates["status"])
        if st not in ALLOWED_TASK_STATUSES:
            raise ValueError(f"Invalid status. Allowed: {', '.join(ALLOWED_TASK_STATUSES)}.")
        sql_parts.append("status = ?")
        params.append(st)
        if st == "done" and existing["status"] != "done":
            sql_parts.append("completed_at = ?")
            params.append(utc_now_iso())
        elif st != "done" and existing["status"] == "done":
            sql_parts.append("completed_at = NULL")

    if "priority" in updates and updates["priority"] is not None:
        pr = str(updates["priority"])
        if pr not in ALLOWED_TASK_PRIORITIES:
            raise ValueError(f"Invalid priority. Allowed: {', '.join(ALLOWED_TASK_PRIORITIES)}.")
        sql_parts.append("priority = ?")
        params.append(pr)

    if "assigned_to" in updates:
        uid = updates["assigned_to"]
        if uid is not None:
            uid = int(uid)
            if not _validate_workspace_member(conn, workspace_id, uid):
                raise ValueError("assigned_to user is not a member of this workspace.")
        sql_parts.append("assigned_to = ?")
        params.append(uid)

    if "due_date" in updates:
        raw_due = updates["due_date"]
        if raw_due is not None and str(raw_due).strip():
            parsed = _parse_date(str(raw_due))
            if not parsed:
                raise ValueError("due_date must be a valid YYYY-MM-DD date.")
            sql_parts.append("due_date = ?")
            params.append(parsed.isoformat())
        else:
            sql_parts.append("due_date = NULL")

    if "tags" in updates and updates["tags"] is not None:
        clean_tags = [str(t).strip().lower()[:40] for t in updates["tags"] if str(t).strip()][:10]
        sql_parts.append("tags_json = ?")
        params.append(json.dumps(clean_tags, ensure_ascii=False))

    if sql_parts:
        sql_parts.append("updated_at = ?")
        params.append(utc_now_iso())
        params.extend([task_id, workspace_id])
        conn.execute(
            f"UPDATE tasks SET {', '.join(sql_parts)} WHERE id = ? AND workspace_id = ?",
            params,
        )
        conn.commit()

    updated = _get_task_row(conn, workspace_id=workspace_id, task_id=task_id)
    assert updated is not None
    return _serialize_task(updated)


def delete_task(conn: sqlite3.Connection, *, workspace_id: int, task_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM tasks WHERE id = ? AND workspace_id = ?",
        (task_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def generate_tasks_ai_summary(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    tasks = list_tasks(conn, workspace_id=workspace_id)
    active = [t for t in tasks if t["status"] not in ("done", "cancelled")]
    overdue = [t for t in active if t["is_overdue"]]
    critical_high = [t for t in active if t["priority"] in ("critical", "high")]
    unassigned = [t for t in active if t["assigned_to"] is None]

    # Pull real pending invoices / open risks to ground suggestions
    pending_inv = conn.execute(
        """
        SELECT id, vendor_name, invoice_number, status
        FROM invoices
        WHERE workspace_id = ? AND status NOT IN ('Approved', 'Valid', 'Paid')
        ORDER BY id DESC LIMIT 5
        """,
        (workspace_id,),
    ).fetchall()
    open_risks = conn.execute(
        """
        SELECT id, title, severity, entity_type, entity_id
        FROM risk_alerts
        WHERE workspace_id = ? AND status = 'open'
        ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC
        LIMIT 5
        """,
        (workspace_id,),
    ).fetchall()

    # Deterministic fallback summary & suggestions
    suggestions: List[Dict[str, Any]] = []
    if overdue:
        first = overdue[0]
        suggestions.append(
            {
                "title": f"Unblock overdue task: {first['title'][:80]}",
                "priority": "high" if first["priority"] != "critical" else "critical",
                "reason": f"Due {first['due_date']} and still in '{first['status']}' status.",
                "due_date": date.today().isoformat(),
                "entity_type": first["entity_type"],
                "entity_id": first["entity_id"],
            }
        )
    for r in open_risks[:2]:
        suggestions.append(
            {
                "title": f"Investigate risk alert: {r['title'][:80]}",
                "priority": "critical" if r["severity"] == "critical" else "high",
                "reason": f"Open {r['severity']} risk alert requires manager review.",
                "due_date": (date.today() + timedelta(days=1)).isoformat(),
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
            }
        )
    for inv in pending_inv[:2]:
        label = inv["invoice_number"] or f"INV-{inv['id']}"
        vendor = inv["vendor_name"] or "Unknown vendor"
        suggestions.append(
            {
                "title": f"Review invoice {label} ({vendor})",
                "priority": "medium",
                "reason": f"Invoice currently has status '{inv['status']}'.",
                "due_date": (date.today() + timedelta(days=2)).isoformat(),
                "entity_type": "invoice",
                "entity_id": str(inv["id"]),
            }
        )
    if unassigned and len(suggestions) < 4:
        suggestions.append(
            {
                "title": f"Assign owner to {len(unassigned)} unassigned active task(s)",
                "priority": "medium",
                "reason": "Unassigned tasks risk missing deadlines.",
                "due_date": (date.today() + timedelta(days=1)).isoformat(),
                "entity_type": None,
                "entity_id": None,
            }
        )

    if not active:
        fallback_summary = (
            f"No active tasks are currently open ({len(tasks)} total). "
            f"There are {len(pending_inv)} pending/flagged invoice(s) and {len(open_risks)} open risk alert(s) to check."
        )
    else:
        fallback_summary = (
            f"{len(active)} active task(s) tracked: {len(overdue)} overdue, "
            f"{len(critical_high)} critical/high priority, and {len(unassigned)} unassigned. "
            f"Also tracking {len(open_risks)} open risk alert(s) and {len(pending_inv)} pending invoice(s)."
        )

    context = {
        "total_tasks": len(tasks),
        "active_count": len(active),
        "overdue_count": len(overdue),
        "overdue_titles": [f"{t['title']} (due {t['due_date']}, {t['priority']})" for t in overdue[:8]],
        "high_priority_titles": [f"{t['title']} ({t['status']}, {t['priority']})" for t in critical_high[:8]],
        "open_risks": [f"{r['severity']}: {r['title']}" for r in open_risks],
        "pending_invoices": [f"{inv['invoice_number'] or inv['id']} ({inv['status']})" for inv in pending_inv],
    }

    prompt = (
        "Provide a crisp operational summary and up to 4 actionable next-step task suggestions "
        "grounded strictly in the workspace data below. Return JSON with keys:\n"
        '- "summary": string (2-3 concise sentences)\n'
        '- "suggestions": array of {"title": string, "priority": "low"|"medium"|"high"|"critical", "reason": string, "due_date": "YYYY-MM-DD"}\n\n'
        f"Today: {date.today().isoformat()}\nData:\n{json.dumps(context, ensure_ascii=False)}"
    )
    ai_res = generate_json(
        prompt,
        system_instruction="You are an operations lead. Never invent tasks or metrics absent from the data.",
        settings=settings,
        fallback=None,
    )

    final_summary = fallback_summary
    final_suggestions = suggestions[:5]
    if isinstance(ai_res, dict):
        if str(ai_res.get("summary") or "").strip():
            final_summary = str(ai_res["summary"]).strip()[:1000]
        raw_sugg = ai_res.get("suggestions")
        if isinstance(raw_sugg, list) and raw_sugg:
            parsed_sugg: List[Dict[str, Any]] = []
            for s in raw_sugg[:5]:
                if not isinstance(s, dict) or not str(s.get("title") or "").strip():
                    continue
                pr = str(s.get("priority") or "medium").lower()
                if pr not in ALLOWED_TASK_PRIORITIES:
                    pr = "medium"
                dd = _parse_date(s.get("due_date"))
                parsed_sugg.append(
                    {
                        "title": str(s["title"]).strip()[:180],
                        "priority": pr,
                        "reason": str(s.get("reason") or "").strip()[:300],
                        "due_date": dd.isoformat() if dd else None,
                        "entity_type": s.get("entity_type"),
                        "entity_id": str(s["entity_id"]) if s.get("entity_id") is not None else None,
                    }
                )
            if parsed_sugg:
                final_suggestions = parsed_sugg

    return {
        "summary": final_summary,
        "overdue_count": len(overdue),
        "suggestions": final_suggestions,
    }


def list_templates(conn: sqlite3.Connection, *, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM workflow_templates WHERE workspace_id = ? ORDER BY id ASC",
        (workspace_id,),
    ).fetchall()
    return [_serialize_template(r) for r in rows]


def create_template(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    created_by: int,
    name: str,
    description: str = "",
    trigger_event: str,
    is_active: bool = True,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO workflow_templates (
            workspace_id, name, description, trigger_event, is_active,
            config_json, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            name.strip()[:160],
            (description or "").strip()[:600],
            trigger_event.strip()[:80],
            1 if is_active else 0,
            json.dumps(config or {}, ensure_ascii=False),
            created_by,
            now,
            now,
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM workflow_templates WHERE id = ? AND workspace_id = ?",
        (int(cur.lastrowid), workspace_id),
    ).fetchone()
    assert row is not None
    return _serialize_template(row)


def update_template(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    template_id: int,
    updates: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    existing = conn.execute(
        "SELECT * FROM workflow_templates WHERE id = ? AND workspace_id = ?",
        (template_id, workspace_id),
    ).fetchone()
    if existing is None:
        return None

    sql_parts: List[str] = []
    params: List[Any] = []
    if "is_active" in updates and updates["is_active"] is not None:
        sql_parts.append("is_active = ?")
        params.append(1 if updates["is_active"] else 0)
    if "name" in updates and updates["name"] is not None:
        t = str(updates["name"]).strip()
        if t:
            sql_parts.append("name = ?")
            params.append(t[:160])
    if "description" in updates and updates["description"] is not None:
        sql_parts.append("description = ?")
        params.append(str(updates["description"]).strip()[:600])
    if "trigger_event" in updates and updates["trigger_event"] is not None:
        ev = str(updates["trigger_event"]).strip()
        if ev:
            sql_parts.append("trigger_event = ?")
            params.append(ev[:80])
    if "config" in updates and updates["config"] is not None:
        sql_parts.append("config_json = ?")
        params.append(json.dumps(updates["config"], ensure_ascii=False))

    if sql_parts:
        sql_parts.append("updated_at = ?")
        params.append(utc_now_iso())
        params.extend([template_id, workspace_id])
        conn.execute(
            f"UPDATE workflow_templates SET {', '.join(sql_parts)} WHERE id = ? AND workspace_id = ?",
            params,
        )
        conn.commit()

    row = conn.execute(
        "SELECT * FROM workflow_templates WHERE id = ? AND workspace_id = ?",
        (template_id, workspace_id),
    ).fetchone()
    assert row is not None
    return _serialize_template(row)


def list_runs(
    conn: sqlite3.Connection, *, workspace_id: int, limit: int = 50
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            wr.id, wr.workspace_id, wr.template_id, wr.trigger_event,
            wr.entity_type, wr.entity_id, wr.status, wr.summary, wr.created_at,
            wt.name AS template_name
        FROM workflow_runs wr
        LEFT JOIN workflow_templates wt ON wt.id = wr.template_id AND wt.workspace_id = wr.workspace_id
        WHERE wr.workspace_id = ?
        ORDER BY wr.id DESC
        LIMIT ?
        """,
        (workspace_id, max(1, min(limit, 200))),
    ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "workspace_id": int(r["workspace_id"]),
            "template_id": r["template_id"],
            "template_name": r["template_name"],
            "trigger_event": r["trigger_event"],
            "entity_type": r["entity_type"],
            "entity_id": r["entity_id"],
            "status": r["status"],
            "summary": r["summary"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def _default_label(event_type: str, entity_id: Optional[str], payload: Dict[str, Any]) -> str:
    return str(
        payload.get("label")
        or payload.get("filename")
        or payload.get("invoice_number")
        or payload.get("title")
        or (f"{entity_id}" if entity_id else event_type)
    )[:120]


def handle_workflow_event(
    conn: sqlite3.Connection,
    workspace_id: int,
    event_type: str,
    entity_type: Optional[str],
    entity_id: Optional[str],
    payload: Dict[str, Any],
) -> None:
    """Event bus handler creating real workflow_runs and tasks for active templates."""
    supported = {
        "invoice.uploaded",
        "invoice.validation_failed",
        "invoice.approved",
        "document.expiring",
        "document.failed",
    }
    if event_type not in supported:
        return

    templates = conn.execute(
        """
        SELECT * FROM workflow_templates
        WHERE workspace_id = ? AND trigger_event = ? AND is_active = 1
        ORDER BY id ASC
        """,
        (workspace_id, event_type),
    ).fetchall()

    # If no active template, allow a safe built-in fallback ONLY for document.failed
    # when no template for that event was explicitly created & disabled.
    pseudo_configs: List[tuple[Optional[int], str, Dict[str, Any]]] = []
    if templates:
        for t in templates:
            pseudo_configs.append((int(t["id"]), t["name"], _safe_json_loads(t["config_json"], {})))
    elif event_type == "document.failed":
        any_existing = conn.execute(
            "SELECT 1 FROM workflow_templates WHERE workspace_id = ? AND trigger_event = ? LIMIT 1",
            (workspace_id, event_type),
        ).fetchone()
        if any_existing is None:
            pseudo_configs.append(
                (
                    None,
                    "Document Processing Failure Recovery",
                    {"priority": "high", "task_title": "Investigate failed document {label}", "due_days": 1},
                )
            )

    if not pseudo_configs:
        return

    label = _default_label(event_type, entity_id, payload)
    now = utc_now_iso()
    entity_id_str = str(entity_id) if entity_id is not None else None

    for template_id, template_name, cfg in pseudo_configs:
        try:
            if event_type == "invoice.approved":
                closed = 0
                if cfg.get("complete_linked_tasks", True) and entity_id_str:
                    cur = conn.execute(
                        """
                        UPDATE tasks
                        SET status = 'done', completed_at = ?, updated_at = ?
                        WHERE workspace_id = ?
                          AND entity_type = 'invoice'
                          AND entity_id = ?
                          AND status NOT IN ('done', 'cancelled')
                        """,
                        (now, now, workspace_id, entity_id_str),
                    )
                    closed = cur.rowcount
                summary = f"[{template_name}] Invoice {label} approved; auto-completed {closed} linked task(s)."
                conn.execute(
                    """
                    INSERT INTO workflow_runs (
                        workspace_id, template_id, trigger_event, entity_type, entity_id,
                        status, summary, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'completed', ?, ?)
                    """,
                    (workspace_id, template_id, event_type, entity_type or "invoice", entity_id_str, summary, now),
                )
                continue

            raw_title = str(cfg.get("task_title") or f"Action required for {label}")
            task_title = raw_title.replace("{label}", label)[:200]
            priority = str(cfg.get("priority") or "medium").lower()
            if priority not in ALLOWED_TASK_PRIORITIES:
                priority = "medium"
            due_days = int(cfg.get("due_days", 2))
            due_date = (date.today() + timedelta(days=max(0, min(due_days, 365)))).isoformat()
            reason = str(payload.get("reason") or payload.get("error") or payload.get("message") or "").strip()
            desc = f"Auto-created by workflow '{template_name}' on event '{event_type}'."
            if reason:
                desc += f" Details: {reason[:500]}"

            # Idempotency: avoid duplicate open tasks for same entity + title
            if entity_type and entity_id_str:
                dup = conn.execute(
                    """
                    SELECT id FROM tasks
                    WHERE workspace_id = ?
                      AND entity_type = ?
                      AND entity_id = ?
                      AND title = ?
                      AND status NOT IN ('done', 'cancelled')
                    LIMIT 1
                    """,
                    (workspace_id, entity_type, entity_id_str, task_title),
                ).fetchone()
                if dup is not None:
                    continue

            run_cur = conn.execute(
                """
                INSERT INTO workflow_runs (
                    workspace_id, template_id, trigger_event, entity_type, entity_id,
                    status, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, 'completed', ?, ?)
                """,
                (
                    workspace_id,
                    template_id,
                    event_type,
                    entity_type,
                    entity_id_str,
                    f"[{template_name}] Created task '{task_title}' (priority: {priority}, due: {due_date}).",
                    now,
                ),
            )
            run_id = int(run_cur.lastrowid)
            conn.execute(
                """
                INSERT INTO tasks (
                    workspace_id, title, description, status, priority,
                    assigned_to, created_by, due_date, entity_type, entity_id,
                    workflow_run_id, tags_json, ai_suggested, created_at, updated_at
                ) VALUES (?, ?, ?, 'todo', ?, NULL, NULL, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    workspace_id,
                    task_title,
                    desc,
                    priority,
                    due_date,
                    entity_type,
                    entity_id_str,
                    run_id,
                    json.dumps(["automated", event_type.split(".")[0]], ensure_ascii=False),
                    now,
                    now,
                ),
            )
        except Exception as exc:
            logger.warning("Workflow template %s failed on %s: %s", template_name, event_type, exc)
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    workspace_id, template_id, trigger_event, entity_type, entity_id,
                    status, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, 'failed', ?, ?)
                """,
                (
                    workspace_id,
                    template_id,
                    event_type,
                    entity_type,
                    entity_id_str,
                    f"[{template_name}] Failed: {exc}"[:500],
                    now,
                ),
            )

    conn.commit()
