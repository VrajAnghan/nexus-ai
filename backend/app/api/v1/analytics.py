"""Invoice financial analytics endpoints."""

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.schemas.analytics import InvoiceAnalyticsResponse
from app.services.analytics.invoice_analytics import compute_invoice_analytics

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/invoices", response_model=InvoiceAnalyticsResponse)
def get_invoice_analytics(
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    status: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceAnalyticsResponse:
    return compute_invoice_analytics(
        conn,
        workspace_id=auth.workspace_id,
        currency=auth.currency,
        year=year,
        status=status,
    )
