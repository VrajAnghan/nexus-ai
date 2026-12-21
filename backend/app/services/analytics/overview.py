"""Unified executive overview aggregating live database metrics across both modules."""

import sqlite3

from app.database.repositories.audit import list_audit_logs
from app.database.repositories.conversations import list_conversations
from app.database.repositories.knowledge import list_collections, list_documents
from app.schemas.analytics import AuditActivityItem, OverviewResponse
from app.services.analytics.invoice_analytics import compute_invoice_analytics


def build_overview(
    conn: sqlite3.Connection, *, workspace_id: int, currency: str = "INR"
) -> OverviewResponse:
    analytics = compute_invoice_analytics(conn, workspace_id=workspace_id, currency=currency)

    status_counts = {p.status: p.count for p in analytics.status_distribution}
    recent_inv_rows = conn.execute(
        """
        SELECT id, vendor_name, invoice_number, invoice_date, total_amount, gst_amount, status, created_at
        FROM invoices
        WHERE workspace_id = ?
        ORDER BY id DESC
        LIMIT 6
        """,
        (workspace_id,),
    ).fetchall()
    recent_invoices = [dict(r) for r in recent_inv_rows]

    doc_stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'indexed' THEN 1 ELSE 0 END) AS indexed,
            SUM(CASE WHEN status = 'processing' THEN 1 ELSE 0 END) AS processing,
            SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
            SUM(COALESCE(chunks_count, 0)) AS chunks
        FROM documents
        WHERE workspace_id = ?
        """,
        (workspace_id,),
    ).fetchone()

    collections = list_collections(conn, workspace_id)
    recent_docs, _ = list_documents(conn, workspace_id=workspace_id, page=1, page_size=6)
    recent_convs = list_conversations(conn, workspace_id=workspace_id, limit=6)
    audit_items, _ = list_audit_logs(conn, workspace_id=workspace_id, page=1, page_size=12)

    return OverviewResponse(
        total_invoices=analytics.invoice_count,
        total_invoice_value=analytics.total_spend,
        total_gst_value=analytics.total_gst,
        approved_invoices=status_counts.get("Approved", 0),
        pending_reviews=status_counts.get("Needs Review", 0),
        rejected_invoices=status_counts.get("Rejected", 0),
        unparsed_date_invoices=analytics.unparsed_date_count,
        recent_invoices=recent_invoices,
        monthly_spending=analytics.monthly_spending,
        top_vendors=analytics.top_vendors,
        gst_summary={
            "total_gst": analytics.total_gst,
            "cgst": analytics.total_cgst,
            "sgst": analytics.total_sgst,
            "igst": analytics.total_igst,
            "taxable_subtotal": analytics.total_subtotal,
        },
        total_documents=int(doc_stats["total"] or 0),
        indexed_documents=int(doc_stats["indexed"] or 0),
        processing_documents=int(doc_stats["processing"] or 0),
        failed_documents=int(doc_stats["failed"] or 0),
        total_collections=len(collections),
        total_chunks=int(doc_stats["chunks"] or 0),
        recent_documents=[d.model_dump() for d in recent_docs],
        recent_conversations=[c.model_dump() for c in recent_convs],
        recent_activity=[
            AuditActivityItem(
                id=a["id"],
                module=a["module"],
                action=a["action"],
                entity_type=a["entity_type"],
                entity_id=a["entity_id"],
                user_name=a["user_name"],
                summary=a["summary"],
                created_at=a["created_at"],
            )
            for a in audit_items
        ],
        currency=currency,
    )
