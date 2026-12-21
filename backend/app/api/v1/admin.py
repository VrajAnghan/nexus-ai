"""Administration routes: team members, RBAC, activity logs, and workspace settings."""

import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.security import AuthContext, get_current_auth, hash_password, require_role
from app.database.connection import get_db
from app.database.repositories.audit import list_audit_logs, log_audit_event
from app.database.repositories.users import (
    add_membership,
    create_user,
    get_membership,
    get_user_by_email,
    get_workspace_settings,
    list_workspace_members,
    remove_membership,
    update_workspace_settings,
)
from app.schemas.admin import (
    AddMemberRequest,
    AuditLogListResponse,
    MemberRecord,
    UpdateMemberRoleRequest,
    WorkspaceSettingsRecord,
    WorkspaceSettingsUpdateRequest,
)

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get("/members", response_model=List[MemberRecord])
def get_members(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[MemberRecord]:
    return [MemberRecord(**m) for m in list_workspace_members(conn, auth.workspace_id)]


@router.post("/members", response_model=MemberRecord, status_code=status.HTTP_201_CREATED)
def add_member(
    payload: AddMemberRequest,
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemberRecord:
    existing = get_user_by_email(conn, payload.email)
    if existing is None:
        if not payload.password:
            raise HTTPException(status_code=400, detail="Password (min 8 chars) is required for a new user account.")
        user = create_user(conn, payload.email, payload.full_name, hash_password(payload.password))
    else:
        user = existing

    add_membership(conn, auth.workspace_id, int(user["id"]), payload.role)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="admin",
        action="member.added",
        entity_type="user",
        entity_id=user["id"],
        summary=f"Added {user['email']} as {payload.role}.",
    )
    members = list_workspace_members(conn, auth.workspace_id)
    for m in members:
        if m["user_id"] == int(user["id"]):
            return MemberRecord(**m)
    raise HTTPException(status_code=500, detail="Member creation failed.")


@router.patch("/members/{user_id}", response_model=MemberRecord)
def update_member_role(
    user_id: int,
    payload: UpdateMemberRoleRequest,
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemberRecord:
    mem = get_membership(conn, auth.workspace_id, user_id)
    if mem is None:
        raise HTTPException(status_code=404, detail="Member not found in workspace.")
    if user_id == auth.user_id and payload.role != "Admin":
        raise HTTPException(status_code=400, detail="You cannot demote yourself from Admin.")
    add_membership(conn, auth.workspace_id, user_id, payload.role)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="admin",
        action="member.role_updated",
        entity_type="user",
        entity_id=user_id,
        summary=f"Updated member #{user_id} role to {payload.role}.",
    )
    for m in list_workspace_members(conn, auth.workspace_id):
        if m["user_id"] == user_id:
            return MemberRecord(**m)
    raise HTTPException(status_code=404, detail="Member not found.")


@router.delete("/members/{user_id}")
def delete_member(
    user_id: int,
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    if user_id == auth.user_id:
        raise HTTPException(status_code=400, detail="You cannot remove yourself from the workspace.")
    ok = remove_membership(conn, auth.workspace_id, user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Member not found in workspace.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="admin",
        action="member.removed",
        entity_type="user",
        entity_id=user_id,
        summary=f"Removed member #{user_id} from workspace.",
    )
    return {"success": True, "user_id": user_id}


@router.get("/activity", response_model=AuditLogListResponse)
def get_activity_logs(
    module: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuditLogListResponse:
    items, total = list_audit_logs(
        conn,
        workspace_id=auth.workspace_id,
        module=module,
        search=search,
        page=page,
        page_size=page_size,
    )
    return AuditLogListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/settings", response_model=WorkspaceSettingsRecord)
def read_settings(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> WorkspaceSettingsRecord:
    return WorkspaceSettingsRecord(**get_workspace_settings(conn, auth.workspace_id))


@router.patch("/settings", response_model=WorkspaceSettingsRecord)
def patch_settings(
    payload: WorkspaceSettingsUpdateRequest,
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> WorkspaceSettingsRecord:
    updates = payload.model_dump(exclude_none=True)
    updated = update_workspace_settings(conn, auth.workspace_id, updates)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="admin",
        action="settings.updated",
        entity_type="workspace",
        entity_id=auth.workspace_id,
        summary="Updated workspace settings.",
        details={"keys": list(updates.keys())},
    )
    return WorkspaceSettingsRecord(**updated)
