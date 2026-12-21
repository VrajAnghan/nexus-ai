"""Notification Center API routes."""

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.notification.service import (
    get_preferences,
    list_notifications,
    list_rules,
    mark_all_read,
    mark_notification_read,
    update_preferences,
    update_rule,
)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class PreferenceItem(BaseModel):
    category: str
    in_app_enabled: bool = True
    email_enabled: bool = False
    min_severity: str = "info"


class PreferencesUpdateRequest(BaseModel):
    preferences: List[PreferenceItem] = Field(default_factory=list)


class RulePatchRequest(BaseModel):
    name: Optional[str] = None
    severity: Optional[str] = None
    target_role: Optional[str] = None
    is_active: Optional[bool] = None


@router.get("")
def get_notifications(
    category: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=300),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    return list_notifications(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        category=category,
        unread_only=unread_only,
        limit=limit,
    )


@router.post("/read-all")
def read_all_notifications(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    updated = mark_all_read(conn, workspace_id=auth.workspace_id, user_id=auth.user_id)
    return {"success": True, "updated_count": updated}


@router.get("/preferences")
def read_preferences(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = get_preferences(conn, workspace_id=auth.workspace_id, user_id=auth.user_id)
    return {"preferences": items}


@router.put("/preferences")
def write_preferences(
    payload: PreferencesUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        items = update_preferences(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            preferences=[p.model_dump() for p in payload.preferences],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"preferences": items}


@router.get("/rules")
def read_rules(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = list_rules(conn, workspace_id=auth.workspace_id)
    return {"items": items, "count": len(items)}


@router.patch("/rules/{rule_id}")
def patch_rule(
    rule_id: int,
    payload: RulePatchRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    updates = {k: getattr(payload, k) for k in payload.model_fields_set}
    try:
        rule = update_rule(
            conn,
            workspace_id=auth.workspace_id,
            rule_id=rule_id,
            updates=updates,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if rule is None:
        raise HTTPException(status_code=404, detail="Notification rule not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="notifications",
        action="rule.updated",
        entity_type="notification_rule",
        entity_id=rule_id,
        summary=f"Updated notification rule '{rule['name']}' (active: {rule['is_active']}).",
    )
    return rule


@router.post("/{notification_id}/read")
def read_single_notification(
    notification_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    item = mark_notification_read(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        notification_id=notification_id,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    return item
