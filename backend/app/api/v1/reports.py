"""Automated Reporting & Export v1 API endpoints."""

import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.reporting import (
    ask_report_question,
    delete_report,
    export_report_excel,
    export_report_pdf,
    generate_report,
    list_reports,
)

router = APIRouter(prefix="/reports", tags=["Reporting"])

ReportType = Literal[
    "financial",
    "invoice",
    "vendor",
    "document_activity",
    "team_productivity",
    "comparison",
]


class ReportGenerateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    report_type: ReportType
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    status: Optional[str] = Field(default=None, max_length=40)
    include_ai_summary: bool = True


class ReportAskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


@router.get("")
def get_reports(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list:
    return list_reports(conn, workspace_id=auth.workspace_id)


@router.post("/generate", status_code=201)
def post_generate_report(
    payload: ReportGenerateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    try:
        report = generate_report(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            currency=auth.currency,
            name=payload.name,
            report_type=payload.report_type,
            year=payload.year,
            status=payload.status,
            include_ai_summary=payload.include_ai_summary,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="reporting",
        action="report.generated",
        entity_type="report",
        entity_id=report["id"],
        summary=f"Generated '{report['name']}' ({report['report_type']}) report.",
    )
    return report


@router.post("/{report_id}/ask")
def post_ask_report(
    report_id: int,
    payload: ReportAskRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    result = ask_report_question(
        conn,
        workspace_id=auth.workspace_id,
        report_id=report_id,
        question=payload.question,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"Report #{report_id} not found.")
    return result


@router.get("/{report_id}/export/pdf")
def get_export_pdf(
    report_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    out = export_report_pdf(
        conn,
        workspace_id=auth.workspace_id,
        report_id=report_id,
        workspace_name=auth.workspace_name,
    )
    if out is None:
        raise HTTPException(status_code=404, detail=f"Report #{report_id} not found.")
    pdf_bytes, filename = out
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="reporting",
        action="report.exported_pdf",
        entity_type="report",
        entity_id=report_id,
        summary=f"Exported report #{report_id} as PDF ({filename}).",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{report_id}/export/excel")
def get_export_excel(
    report_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    out = export_report_excel(
        conn,
        workspace_id=auth.workspace_id,
        report_id=report_id,
    )
    if out is None:
        raise HTTPException(status_code=404, detail=f"Report #{report_id} not found.")
    stream, filename = out
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="reporting",
        action="report.exported_excel",
        entity_type="report",
        entity_id=report_id,
        summary=f"Exported report #{report_id} as Excel ({filename}).",
    )
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/{report_id}")
def remove_report(
    report_id: int,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    deleted = delete_report(conn, workspace_id=auth.workspace_id, report_id=report_id)
    if deleted is None:
        raise HTTPException(status_code=404, detail=f"Report #{report_id} not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="reporting",
        action="report.deleted",
        entity_type="report",
        entity_id=report_id,
        summary=f"Deleted report '{deleted['name']}'.",
    )
    return {"success": True, "deleted_id": report_id}
