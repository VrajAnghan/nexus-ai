"""Multi-report Excel export endpoints."""

import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.database.repositories.invoices import get_all_invoices, query_invoices
from app.services.invoice.excel_export import generate_invoices_excel

router = APIRouter(prefix="/exports", tags=["Exports"])


@router.get("/excel")
def download_excel_report(
    report_type: Literal["all", "filtered", "approved", "vendor", "monthly", "gst"] = Query(default="all"),
    search: Optional[str] = Query(default=None),
    vendor: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    if report_type == "approved":
        records = get_all_invoices(conn, workspace_id=auth.workspace_id, status_filter="Approved")
    elif report_type == "filtered":
        records, _ = query_invoices(
            conn,
            workspace_id=auth.workspace_id,
            search=search,
            vendor=vendor,
            status=status,
            category=category,
            start_date=start_date,
            end_date=end_date,
            page=1,
            page_size=5000,
        )
    else:
        records = get_all_invoices(conn, workspace_id=auth.workspace_id)

    stream, filename = generate_invoices_excel(records, report_type=report_type)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="invoice",
        action="invoice.exported",
        entity_type="report",
        summary=f"Exported '{report_type}' Excel report ({len(records)} invoices).",
    )
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
