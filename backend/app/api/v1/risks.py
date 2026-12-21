"""Risk & Anomaly Detection API routes."""

import sqlite3
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.risk_detection.service import (
    list_risk_alerts,
    run_risk_scan,
    update_risk_status,
)

router = APIRouter(prefix="/risks", tags=["Risk Detection"])


class RiskStatusPatchRequest(BaseModel):
    status: str = Field(min_length=1)


@router.get("")
def get_risk_alerts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    return list_risk_alerts(
        conn,
        workspace_id=auth.workspace_id,
        status=status_filter,
        severity=severity,
        category=category,
    )


@router.post("/scan")
def trigger_risk_scan(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    result = run_risk_scan(conn, workspace_id=auth.workspace_id)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="risks",
        action="risk.scan_completed",
        entity_type="workspace",
        entity_id=auth.workspace_id,
        summary=(
            f"Completed deterministic risk scan: {result['newly_detected']} new alert(s), "
            f"{result['counts']['open']} currently open."
        ),
        details={
            "newly_detected": result["newly_detected"],
            "open_count": result["counts"]["open"],
        },
    )
    return result


@router.patch("/{alert_id}")
def patch_risk_alert(
    alert_id: int,
    payload: RiskStatusPatchRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        updated = update_risk_status(
            conn,
            workspace_id=auth.workspace_id,
            alert_id=alert_id,
            status=payload.status,
            user_id=auth.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if updated is None:
        raise HTTPException(status_code=404, detail="Risk alert not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="risks",
        action="risk.status_updated",
        entity_type="risk_alert",
        entity_id=alert_id,
        summary=f"Marked risk alert '{updated['title']}' as '{updated['status']}'.",
        details={"status": updated["status"]},
    )
    return updated
