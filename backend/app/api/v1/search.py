"""Universal Search v1 API endpoints."""

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.services.universal_search import (
    clear_search_history,
    get_search_history,
    universal_search,
)

router = APIRouter(prefix="/search", tags=["Universal Search"])


@router.get("")
def search_workspace(
    q: str = Query(default=""),
    types: Optional[str] = Query(default=None, description="Comma-separated entity types"),
    semantic: bool = Query(default=True),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    return universal_search(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        query=q,
        types=types,
        semantic=semantic,
        save_history=True,
    )


@router.get("/history")
def list_search_history(
    limit: int = Query(default=20, ge=1, le=100),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list:
    return get_search_history(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        limit=limit,
    )


@router.delete("/history")
def remove_search_history(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    deleted = clear_search_history(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
    )
    return {"success": True, "deleted_count": deleted}
