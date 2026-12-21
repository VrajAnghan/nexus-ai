"""Workflow Automation & Tasks API routes."""

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.workflow_automation.service import (
    create_task,
    create_template,
    delete_task,
    generate_tasks_ai_summary,
    list_runs,
    list_tasks,
    list_templates,
    update_task,
    update_template,
)

router = APIRouter(prefix="/workflows", tags=["Workflow Automation"])


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    status: str = Field(default="todo")
    priority: str = Field(default="medium")
    assigned_to: Optional[int] = None
    due_date: Optional[str] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    ai_suggested: bool = False


class TaskPatchRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    assigned_to: Optional[int] = None
    due_date: Optional[str] = None
    tags: Optional[List[str]] = None


class TemplateCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=600)
    trigger_event: str = Field(min_length=1, max_length=80)
    is_active: bool = True
    config: Dict[str, Any] = Field(default_factory=dict)


class TemplatePatchRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    trigger_event: Optional[str] = None
    is_active: Optional[bool] = None
    config: Optional[Dict[str, Any]] = None


@router.get("/tasks")
def get_tasks(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = Query(default=None),
    assigned_to: Optional[int] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = list_tasks(
        conn,
        workspace_id=auth.workspace_id,
        status=status_filter,
        priority=priority,
        assigned_to=assigned_to,
    )
    overdue_count = sum(1 for t in items if t["is_overdue"])
    return {"items": items, "count": len(items), "overdue_count": overdue_count}


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
def add_task(
    payload: TaskCreateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        task = create_task(
            conn,
            workspace_id=auth.workspace_id,
            created_by=auth.user_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            priority=payload.priority,
            assigned_to=payload.assigned_to,
            due_date=payload.due_date,
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            tags=payload.tags,
            ai_suggested=payload.ai_suggested,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="workflows",
        action="task.created",
        entity_type="task",
        entity_id=task["id"],
        summary=f"Created task '{task['title']}' ({task['priority']}).",
    )
    return task


@router.post("/tasks/ai-summary")
def get_tasks_ai_summary(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    return generate_tasks_ai_summary(
        conn, workspace_id=auth.workspace_id, settings=settings
    )


@router.patch("/tasks/{task_id}")
def edit_task(
    task_id: int,
    payload: TaskPatchRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    updates = {k: getattr(payload, k) for k in payload.model_fields_set}
    try:
        task = update_task(
            conn,
            workspace_id=auth.workspace_id,
            task_id=task_id,
            updates=updates,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="workflows",
        action="task.updated",
        entity_type="task",
        entity_id=task_id,
        summary=f"Updated task '{task['title']}' (status: {task['status']}).",
        details={"fields": sorted(updates.keys())},
    )
    return task


@router.delete("/tasks/{task_id}")
def remove_task(
    task_id: int,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    deleted = delete_task(conn, workspace_id=auth.workspace_id, task_id=task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="workflows",
        action="task.deleted",
        entity_type="task",
        entity_id=task_id,
        summary=f"Deleted task #{task_id}.",
    )
    return {"success": True, "task_id": task_id}


@router.get("/templates")
def get_templates(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = list_templates(conn, workspace_id=auth.workspace_id)
    return {"items": items, "count": len(items)}


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def add_template(
    payload: TemplateCreateRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    tpl = create_template(
        conn,
        workspace_id=auth.workspace_id,
        created_by=auth.user_id,
        name=payload.name,
        description=payload.description,
        trigger_event=payload.trigger_event,
        is_active=payload.is_active,
        config=payload.config,
    )
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="workflows",
        action="template.created",
        entity_type="workflow_template",
        entity_id=tpl["id"],
        summary=f"Created workflow template '{tpl['name']}' for '{tpl['trigger_event']}'.",
    )
    return tpl


@router.patch("/templates/{template_id}")
def edit_template(
    template_id: int,
    payload: TemplatePatchRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    updates = {k: getattr(payload, k) for k in payload.model_fields_set}
    tpl = update_template(
        conn,
        workspace_id=auth.workspace_id,
        template_id=template_id,
        updates=updates,
    )
    if tpl is None:
        raise HTTPException(status_code=404, detail="Workflow template not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="workflows",
        action="template.updated",
        entity_type="workflow_template",
        entity_id=template_id,
        summary=f"Updated workflow template '{tpl['name']}' (active: {tpl['is_active']}).",
    )
    return tpl


@router.get("/runs")
def get_runs(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = list_runs(conn, workspace_id=auth.workspace_id, limit=limit)
    return {"items": items, "count": len(items)}
