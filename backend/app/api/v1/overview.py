"""Executive overview endpoint aggregating live database metrics."""

import sqlite3

from fastapi import APIRouter, Depends

from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.schemas.analytics import OverviewResponse
from app.services.analytics.overview import build_overview

router = APIRouter(prefix="/overview", tags=["Overview"])


@router.get("", response_model=OverviewResponse)
def get_overview(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> OverviewResponse:
    return build_overview(conn, workspace_id=auth.workspace_id, currency=auth.currency)
