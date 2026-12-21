"""Knowledge collections CRUD routes."""

import sqlite3
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.database.repositories.knowledge import (
    create_collection,
    delete_collection,
    get_collection_by_id,
    list_collections,
    update_collection,
)
from app.schemas.knowledge import CollectionCreate, CollectionRecord, CollectionUpdate

router = APIRouter(prefix="/collections", tags=["Knowledge Collections"])


@router.get("", response_model=List[CollectionRecord])
def get_all_collections(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[CollectionRecord]:
    return list_collections(conn, auth.workspace_id)


@router.post("", response_model=CollectionRecord, status_code=status.HTTP_201_CREATED)
def add_collection(
    payload: CollectionCreate,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> CollectionRecord:
    try:
        rec = create_collection(
            conn,
            workspace_id=auth.workspace_id,
            name=payload.name,
            description=payload.description,
            color=payload.color,
            created_by=auth.user_id,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail=f"Collection '{payload.name}' already exists.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="knowledge",
        action="collection.created",
        entity_type="collection",
        entity_id=rec.id,
        summary=f"Created collection '{rec.name}'.",
    )
    return rec


@router.patch("/{collection_id}", response_model=CollectionRecord)
def edit_collection(
    collection_id: int,
    payload: CollectionUpdate,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> CollectionRecord:
    try:
        updated = update_collection(
            conn,
            workspace_id=auth.workspace_id,
            collection_id=collection_id,
            name=payload.name,
            description=payload.description,
            color=payload.color,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Another collection already uses that name.")
    if not updated:
        raise HTTPException(status_code=404, detail="Collection not found.")
    return updated


@router.delete("/{collection_id}")
def remove_collection(
    collection_id: int,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = get_collection_by_id(conn, collection_id, workspace_id=auth.workspace_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Collection not found.")
    delete_collection(conn, collection_id, workspace_id=auth.workspace_id)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="knowledge",
        action="collection.deleted",
        entity_type="collection",
        entity_id=collection_id,
        summary=f"Deleted collection '{existing.name}'.",
    )
    return {"success": True, "collection_id": collection_id}
