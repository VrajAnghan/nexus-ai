"""Document Intelligence API routes."""

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import get_vector_store
from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.document_intelligence.service import (
    add_document_relationship,
    analyze_document,
    compare_documents,
    get_document_intel_detail,
    get_expiring_documents,
    update_document_intel,
)
from app.services.knowledge.vector_store import VectorStore

router = APIRouter(prefix="/documents-intel", tags=["Document Intelligence"])


class DocumentCompareRequest(BaseModel):
    source_doc_id: str = Field(min_length=1)
    target_doc_id: str = Field(min_length=1)


class DocumentIntelPatchRequest(BaseModel):
    doc_type: Optional[str] = None
    tags: Optional[List[str]] = None
    expires_at: Optional[str] = None
    parent_document_id: Optional[str] = None


class DocumentRelationshipCreateRequest(BaseModel):
    target_doc_id: str = Field(min_length=1)
    relation_type: str = Field(default="related")
    note: Optional[str] = Field(default="", max_length=500)


class DocumentRelationshipOut(BaseModel):
    id: int
    source_doc_id: str
    target_doc_id: str
    target_filename: str
    target_doc_type: Optional[str] = None
    target_status: Optional[str] = None
    relation_type: str
    direction: str = "outgoing"
    note: str = ""
    created_at: str


class DocumentIntelligenceDetail(BaseModel):
    id: str
    workspace_id: int
    collection_id: Optional[int] = None
    collection_name: Optional[str] = None
    filename: str
    original_filename: str
    file_type: str
    file_size: int
    status: str
    chunks_count: int
    page_count: Optional[int] = None
    version: int
    doc_type: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    summary: Optional[str] = None
    important_dates: List[Dict[str, Any]] = Field(default_factory=list)
    obligations: List[str] = Field(default_factory=list)
    missing_info: List[str] = Field(default_factory=list)
    expires_at: Optional[str] = None
    days_until_expiry: Optional[int] = None
    is_expired: bool = False
    parent_document_id: Optional[str] = None
    parent_filename: Optional[str] = None
    extracted_metadata: Dict[str, Any] = Field(default_factory=dict)
    content_preview: Optional[str] = None
    uploaded_at: str
    updated_at: str
    indexed_at: Optional[str] = None
    relationships: List[DocumentRelationshipOut] = Field(default_factory=list)


@router.get("/expiring")
def list_expiring_documents(
    days: int = Query(default=60, ge=0, le=3650),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    items = get_expiring_documents(conn, workspace_id=auth.workspace_id, days=days)
    return {"items": items, "days": days, "count": len(items)}


@router.post("/compare")
def compare_two_documents(
    payload: DocumentCompareRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    try:
        return compare_documents(
            conn,
            workspace_id=auth.workspace_id,
            source_doc_id=payload.source_doc_id,
            target_doc_id=payload.target_doc_id,
            vector_store=vector_store,
            settings=settings,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{doc_id}", response_model=DocumentIntelligenceDetail)
def get_doc_intelligence(
    doc_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> DocumentIntelligenceDetail:
    detail = get_document_intel_detail(conn, workspace_id=auth.workspace_id, doc_id=doc_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentIntelligenceDetail(**detail)


@router.post("/{doc_id}/analyze", response_model=DocumentIntelligenceDetail)
def trigger_doc_analysis(
    doc_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
    settings: Settings = Depends(get_settings),
) -> DocumentIntelligenceDetail:
    detail = analyze_document(
        conn,
        workspace_id=auth.workspace_id,
        doc_id=doc_id,
        vector_store=vector_store,
        settings=settings,
    )
    if detail is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="documents_intel",
        action="document.analyzed",
        entity_type="document",
        entity_id=doc_id,
        summary=f"Analyzed document '{detail['filename']}' as {detail.get('doc_type') or 'Other'}.",
        details={
            "doc_type": detail.get("doc_type"),
            "expires_at": detail.get("expires_at"),
            "analysis_mode": (detail.get("extracted_metadata") or {}).get("analysis_mode"),
        },
    )
    return DocumentIntelligenceDetail(**detail)


@router.patch("/{doc_id}", response_model=DocumentIntelligenceDetail)
def patch_doc_intelligence(
    doc_id: str,
    payload: DocumentIntelPatchRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> DocumentIntelligenceDetail:
    try:
        detail = update_document_intel(
            conn,
            workspace_id=auth.workspace_id,
            doc_id=doc_id,
            doc_type=payload.doc_type,
            tags=payload.tags,
            expires_at=payload.expires_at,
            parent_document_id=payload.parent_document_id,
            fields_provided=set(payload.model_fields_set),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if detail is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="documents_intel",
        action="document.metadata_updated",
        entity_type="document",
        entity_id=doc_id,
        summary=f"Updated intelligence metadata for '{detail['filename']}'.",
        details={"fields": sorted(payload.model_fields_set)},
    )
    return DocumentIntelligenceDetail(**detail)


@router.post("/{doc_id}/relationships", response_model=DocumentRelationshipOut, status_code=status.HTTP_201_CREATED)
def create_doc_relationship(
    doc_id: str,
    payload: DocumentRelationshipCreateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> DocumentRelationshipOut:
    try:
        rel = add_document_relationship(
            conn,
            workspace_id=auth.workspace_id,
            source_doc_id=doc_id,
            target_doc_id=payload.target_doc_id,
            relation_type=payload.relation_type,
            note=payload.note or "",
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="This document relationship already exists.")

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="documents_intel",
        action="document.relationship_created",
        entity_type="document",
        entity_id=doc_id,
        summary=f"Linked document '{doc_id}' ({rel['relation_type']}) -> '{rel['target_filename']}'.",
    )
    return DocumentRelationshipOut(**rel)
