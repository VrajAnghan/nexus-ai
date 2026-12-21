"""Vendor Intelligence v1 API endpoints."""

import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.vendor_intelligence import (
    create_vendor,
    find_duplicate_vendors,
    generate_vendor_ai_summary,
    get_vendor_detail,
    list_vendors,
    sync_vendors_from_invoices,
    update_vendor,
)

router = APIRouter(prefix="/vendors", tags=["Vendor Intelligence"])


class VendorCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    gstin: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=64)
    address: Optional[str] = Field(default=None, max_length=500)
    website: Optional[str] = Field(default=None, max_length=255)
    category: Optional[str] = Field(default=None, max_length=80)
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    status: Literal["active", "inactive", "flagged"] = "active"
    notes: str = Field(default="", max_length=2000)
    performance_score: Optional[float] = Field(default=None, ge=0, le=100)


class VendorUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    gstin: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=64)
    address: Optional[str] = Field(default=None, max_length=500)
    website: Optional[str] = Field(default=None, max_length=255)
    category: Optional[str] = Field(default=None, max_length=80)
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=365)
    status: Optional[Literal["active", "inactive", "flagged"]] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    performance_score: Optional[float] = Field(default=None, ge=0, le=100)


@router.get("")
def get_vendors(
    search: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list:
    return list_vendors(
        conn,
        workspace_id=auth.workspace_id,
        search=search,
        status=status,
        category=category,
    )


@router.get("/duplicates")
def get_vendor_duplicates(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list:
    return find_duplicate_vendors(conn, workspace_id=auth.workspace_id)


@router.post("/sync")
def post_vendor_sync(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    result = sync_vendors_from_invoices(conn, workspace_id=auth.workspace_id)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="vendor",
        action="vendor.synced",
        entity_type="vendor",
        summary=f"Synced {result['synced']} invoice(s) into vendor registry ({result['created_vendors']} new vendor(s)).",
        details=result,
    )
    return {"synced": result["synced"]}


@router.get("/{vendor_id}")
def get_vendor_by_id(
    vendor_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    detail = get_vendor_detail(conn, workspace_id=auth.workspace_id, vendor_id=vendor_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Vendor #{vendor_id} not found.")
    return detail


@router.post("", status_code=201)
def post_vendor(
    payload: VendorCreateRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    try:
        vendor = create_vendor(conn, workspace_id=auth.workspace_id, data=payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail=f"A vendor named '{payload.name}' already exists in this workspace.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="vendor",
        action="vendor.created",
        entity_type="vendor",
        entity_id=vendor["id"],
        summary=f"Created vendor profile '{vendor['name']}'.",
    )
    return vendor


@router.patch("/{vendor_id}")
def patch_vendor(
    vendor_id: int,
    payload: VendorUpdateRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    updates = payload.model_dump(exclude_unset=True)
    try:
        vendor = update_vendor(conn, workspace_id=auth.workspace_id, vendor_id=vendor_id, data=updates)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Another vendor already uses that normalized name.")
    if vendor is None:
        raise HTTPException(status_code=404, detail=f"Vendor #{vendor_id} not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="vendor",
        action="vendor.updated",
        entity_type="vendor",
        entity_id=vendor_id,
        summary=f"Updated vendor profile '{vendor['name']}'.",
        details={"updated_fields": sorted(updates.keys())},
    )
    return vendor


@router.post("/{vendor_id}/ai-summary")
def post_vendor_ai_summary(
    vendor_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    result = generate_vendor_ai_summary(
        conn,
        workspace_id=auth.workspace_id,
        vendor_id=vendor_id,
        currency=auth.currency,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"Vendor #{vendor_id} not found.")
    return result
