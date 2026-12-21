"""Central read-only AI tool registry exposing all NEXUS AI ecosystem modules."""

import sqlite3
from typing import Any, Dict, List, Optional

from google.genai import types
from pydantic import BaseModel, Field

from app.services.document_intelligence.service import get_expiring_documents
from app.services.email_intelligence.service import list_emails
from app.services.financial_intelligence.service import compute_finance_summary
from app.services.meeting_intelligence.service import list_meetings
from app.services.risk_detection.service import list_risk_alerts
from app.services.universal_search.service import universal_search
from app.services.vendor_intelligence.service import list_vendors
from app.services.workflow_automation.service import list_tasks


class EmptyArgs(BaseModel):
    pass


class FinanceSummaryArgs(BaseModel):
    year: Optional[int] = Field(default=None, ge=1900, le=2100)


class ListVendorsArgs(BaseModel):
    search: Optional[str] = None
    limit: int = Field(default=15, ge=1, le=50)


class ListRisksArgs(BaseModel):
    status: Optional[str] = "open"
    severity: Optional[str] = None
    limit: int = Field(default=20, ge=1, le=50)


class ListTasksArgs(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None


class ExpiringDocsArgs(BaseModel):
    days: int = Field(default=60, ge=1, le=365)


class ListEmailsArgs(BaseModel):
    search: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None


class ListMeetingsArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=30)


class SearchAllArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)


def _exec_pulse(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: EmptyArgs) -> Dict[str, Any]:
    inv_stats = conn.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status='Approved' THEN 1 ELSE 0 END) AS approved,
               SUM(CASE WHEN status='Needs Review' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN status='Rejected' THEN 1 ELSE 0 END) AS rejected,
               COALESCE(SUM(total_amount), 0) AS spend,
               COALESCE(SUM(gst_amount), 0) AS gst
        FROM invoices WHERE workspace_id = ?
        """,
        (ws_id,),
    ).fetchone()
    doc_cnt = conn.execute("SELECT COUNT(*) FROM documents WHERE workspace_id = ?", (ws_id,)).fetchone()[0]
    vendor_cnt = conn.execute("SELECT COUNT(*) FROM vendors WHERE workspace_id = ?", (ws_id,)).fetchone()[0]
    open_risks = conn.execute("SELECT COUNT(*) FROM risk_alerts WHERE workspace_id = ? AND status = 'open'", (ws_id,)).fetchone()[0]
    open_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE workspace_id = ? AND status NOT IN ('done','cancelled')", (ws_id,)).fetchone()[0]
    unread_notif = conn.execute("SELECT COUNT(*) FROM notifications WHERE workspace_id = ? AND is_read = 0", (ws_id,)).fetchone()[0]
    needs_reply = conn.execute("SELECT COUNT(*) FROM emails WHERE workspace_id = ? AND status = 'needs_reply'", (ws_id,)).fetchone()[0]
    meetings_cnt = conn.execute("SELECT COUNT(*) FROM meetings WHERE workspace_id = ?", (ws_id,)).fetchone()[0]
    return {
        "source_type": "verified_database",
        "currency": currency,
        "invoices": {
            "total": int(inv_stats["total"] or 0),
            "approved": int(inv_stats["approved"] or 0),
            "needs_review": int(inv_stats["pending"] or 0),
            "rejected": int(inv_stats["rejected"] or 0),
            "total_spend": round(float(inv_stats["spend"] or 0), 2),
            "total_gst": round(float(inv_stats["gst"] or 0), 2),
        },
        "vendors_count": int(vendor_cnt),
        "documents_count": int(doc_cnt),
        "open_risk_alerts": int(open_risks),
        "open_tasks": int(open_tasks),
        "unread_notifications": int(unread_notif),
        "emails_needing_reply": int(needs_reply),
        "meetings_count": int(meetings_cnt),
    }


def _fin_summary(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: FinanceSummaryArgs) -> Dict[str, Any]:
    s = compute_finance_summary(conn, workspace_id=ws_id, currency=currency, year=args.year)
    s["source_type"] = "verified_database"
    return s


def _vendors(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ListVendorsArgs) -> Dict[str, Any]:
    items = list_vendors(conn, workspace_id=ws_id, search=args.search)[: args.limit]
    return {"source_type": "verified_database", "count": len(items), "vendors": items}


def _risks(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ListRisksArgs) -> Dict[str, Any]:
    res = list_risk_alerts(conn, workspace_id=ws_id, status=args.status, severity=args.severity)
    return {
        "source_type": "verified_database",
        "note": "Risk alerts are human-review recommendations, not determinations of fraud.",
        "counts": res.get("counts", {}),
        "alerts": (res.get("items") or [])[: args.limit],
    }


def _tasks(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ListTasksArgs) -> Dict[str, Any]:
    items = list_tasks(conn, workspace_id=ws_id, status=args.status, priority=args.priority)
    overdue = [t for t in items if t.get("is_overdue")]
    return {"source_type": "verified_database", "total": len(items), "overdue_count": len(overdue), "tasks": items[:30]}


def _expiring(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ExpiringDocsArgs) -> Dict[str, Any]:
    items = get_expiring_documents(conn, workspace_id=ws_id, days=args.days)
    return {"source_type": "verified_database", "days_window": args.days, "documents": items}


def _emails(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ListEmailsArgs) -> Dict[str, Any]:
    items = list_emails(conn, workspace_id=ws_id, search=args.search, category=args.category, status=args.status)
    return {
        "source_type": "verified_database",
        "count": len(items),
        "emails": [
            {
                "id": e["id"],
                "subject": e["subject"],
                "sender_email": e.get("sender_email"),
                "category": e.get("category"),
                "status": e.get("status"),
                "due_date": e.get("due_date"),
                "ai_summary": e.get("ai_summary"),
                "linked_invoice_id": e.get("linked_invoice_id"),
            }
            for e in items[:20]
        ],
    }


def _meetings(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: ListMeetingsArgs) -> Dict[str, Any]:
    items = list_meetings(conn, workspace_id=ws_id)[: args.limit]
    return {
        "source_type": "verified_database",
        "count": len(items),
        "meetings": [
            {
                "id": m["id"],
                "title": m["title"],
                "meeting_date": m.get("meeting_date"),
                "summary": m.get("summary"),
                "decisions": m.get("decisions", []),
                "action_items": m.get("action_items", []),
            }
            for m in items
        ],
    }


def _search(conn: sqlite3.Connection, ws_id: int, currency: str, rag, args: SearchAllArgs) -> Dict[str, Any]:
    res = universal_search(conn, workspace_id=ws_id, user_id=0, query=args.query, semantic=True, save_history=False)
    return {"source_type": "hybrid", "total": res["total"], "results": res["results"][:20]}


ECOSYSTEM_TOOL_REGISTRY = {
    "get_executive_pulse": (EmptyArgs, _exec_pulse),
    "get_financial_summary": (FinanceSummaryArgs, _fin_summary),
    "list_vendors": (ListVendorsArgs, _vendors),
    "list_risk_alerts": (ListRisksArgs, _risks),
    "list_tasks": (ListTasksArgs, _tasks),
    "get_expiring_documents": (ExpiringDocsArgs, _expiring),
    "list_emails": (ListEmailsArgs, _emails),
    "list_meetings": (ListMeetingsArgs, _meetings),
    "universal_search": (SearchAllArgs, _search),
}


def ecosystem_tool_declarations() -> List[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="get_executive_pulse",
            description="Get live workspace-wide executive counts across invoices, vendors, documents, risk alerts, tasks, notifications, emails, and meetings.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="get_financial_summary",
            description="Retrieve verified financial intelligence: spend, GST/tax breakdown, cash flow, category breakdown, budgets, anomalies, and 3-month forecast.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"year": types.Schema(type=types.Type.INTEGER)}),
        ),
        types.FunctionDeclaration(
            name="list_vendors",
            description="List vendor profiles ranked with spend, GST, invoice count, and validation pass rate.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"search": types.Schema(type=types.Type.STRING), "limit": types.Schema(type=types.Type.INTEGER)},
            ),
        ),
        types.FunctionDeclaration(
            name="list_risk_alerts",
            description="Retrieve open or filtered Risk & Anomaly alerts for human review.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "status": types.Schema(type=types.Type.STRING),
                    "severity": types.Schema(type=types.Type.STRING),
                    "limit": types.Schema(type=types.Type.INTEGER),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="list_tasks",
            description="Retrieve workspace workflow tasks including overdue status and priorities.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"status": types.Schema(type=types.Type.STRING), "priority": types.Schema(type=types.Type.STRING)},
            ),
        ),
        types.FunctionDeclaration(
            name="get_expiring_documents",
            description="List knowledge documents expiring within N days (or overdue).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"days": types.Schema(type=types.Type.INTEGER)}),
        ),
        types.FunctionDeclaration(
            name="list_emails",
            description="Search or list imported business emails, payment reminders, and items needing reply.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "search": types.Schema(type=types.Type.STRING),
                    "category": types.Schema(type=types.Type.STRING),
                    "status": types.Schema(type=types.Type.STRING),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="list_meetings",
            description="List meeting notes, summaries, extracted decisions, and action items.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"limit": types.Schema(type=types.Type.INTEGER)}),
        ),
        types.FunctionDeclaration(
            name="universal_search",
            description="Search across all NEXUS AI entities (invoices, vendors, docs, collections, conversations, tasks, reports, meetings, emails).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"query": types.Schema(type=types.Type.STRING)},
                required=["query"],
            ),
        ),
    ]
