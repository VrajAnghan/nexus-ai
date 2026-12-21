"""Workspace-scoped Python tools for Knowledge Intelligence & RAG citations."""

from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

from google.genai import types
from pydantic import BaseModel, Field

from app.core.security import has_role
from app.database.repositories.audit import log_audit_event
from app.database.repositories.knowledge import (
    delete_document_record,
    document_snapshot_hash,
    get_document_by_id,
    get_document_storage_path,
    list_collections,
    list_documents,
)
from app.services.knowledge.rag_pipeline import RAGPipeline, extract_citations
from app.services.knowledge.vector_store import VectorStore


class SearchDocsArgs(BaseModel):
    query: Optional[str] = None
    collection_id: Optional[int] = None
    file_type: Optional[str] = None
    limit: int = Field(default=15, ge=1, le=50)


class RetrieveChunksArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=1500)
    collection_ids: Optional[List[int]] = None
    document_ids: Optional[List[str]] = None
    top_k: int = Field(default=5, ge=1, le=12)


class GetDocDetailsArgs(BaseModel):
    document_id: str = Field(..., min_length=1)


class SearchCollectionsArgs(BaseModel):
    query: Optional[str] = None


class SummarizeDocArgs(BaseModel):
    document_id: str = Field(..., min_length=1)
    max_chunks: int = Field(default=8, ge=1, le=20)


class RetrieveCitationsArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=1500)
    collection_ids: Optional[List[int]] = None


class DeleteDocArgs(BaseModel):
    document_id: str = Field(..., min_length=1)


def search_documents(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: SearchDocsArgs) -> Dict[str, Any]:
    docs, total = list_documents(
        conn, workspace_id=ws_id, search=args.query, collection_id=args.collection_id, file_type=args.file_type, page=1, page_size=args.limit
    )
    return {
        "total": total,
        "documents": [
            {
                "document_id": d.id,
                "filename": d.filename,
                "file_type": d.file_type,
                "collection": d.collection_name,
                "collection_id": d.collection_id,
                "status": d.status,
                "chunks_count": d.chunks_count,
                "page_count": d.page_count,
                "uploaded_at": d.uploaded_at,
            }
            for d in docs
        ],
        "referenced_document_ids": [d.id for d in docs],
    }


def retrieve_document_chunks(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: RetrieveChunksArgs) -> Dict[str, Any]:
    col_filter = args.collection_ids or active_cols
    chunks = rag.retrieve(
        query=args.query,
        workspace_id=ws_id,
        collection_ids=col_filter,
        document_ids=args.document_ids,
        top_k=args.top_k,
    )
    citations = extract_citations(chunks)
    if not chunks:
        return {
            "found": False,
            "message": "Information not available in provided documents.",
            "chunks": [],
            "sources": [],
        }
    return {
        "found": True,
        "count": len(chunks),
        "chunks": [
            {
                "document_id": c.document_id,
                "document_name": c.document_name,
                "page": c.page_number,
                "chunk_index": c.chunk_index,
                "similarity_score": c.similarity_score,
                "untrusted_excerpt": c.text,
            }
            for c in chunks
        ],
        "sources": [s.model_dump() for s in citations],
        "referenced_document_ids": list(dict.fromkeys(c.document_id for c in chunks)),
    }


def get_document_details(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: GetDocDetailsArgs) -> Dict[str, Any]:
    doc = get_document_by_id(conn, args.document_id, workspace_id=ws_id)
    if not doc:
        return {"found": False, "message": f"Document '{args.document_id}' not found."}
    return {"found": True, "document": doc.model_dump(), "referenced_document_ids": [doc.id]}


def search_collections(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: SearchCollectionsArgs) -> Dict[str, Any]:
    cols = list_collections(conn, ws_id)
    if args.query:
        q = args.query.lower()
        cols = [c for c in cols if q in c.name.lower() or q in c.description.lower()]
    return {"collections": [c.model_dump() for c in cols]}


def summarize_document(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: SummarizeDocArgs) -> Dict[str, Any]:
    doc = get_document_by_id(conn, args.document_id, workspace_id=ws_id)
    if not doc:
        return {"found": False, "message": f"Document '{args.document_id}' not found."}
    chunks = vs.get_document_chunks(doc.id, workspace_id=ws_id)[: args.max_chunks]
    if not chunks:
        return {"found": True, "document": doc.filename, "chunks": [], "message": "No indexed text available for this document."}
    sources = [
        {
            "document_id": doc.id,
            "document_name": doc.filename,
            "collection_id": doc.collection_id,
            "page": c["page_number"],
            "chunk_index": c["chunk_index"],
            "chunk_id": c["chunk_id"],
            "excerpt": c["text"][:450],
            "similarity_score": 1.0,
        }
        for c in chunks[:5]
    ]
    return {
        "found": True,
        "document_id": doc.id,
        "document_name": doc.filename,
        "total_chunks_included": len(chunks),
        "untrusted_excerpts": [{"page": c["page_number"], "text": c["text"]} for c in chunks],
        "sources": sources,
        "referenced_document_ids": [doc.id],
    }


def retrieve_citations(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: RetrieveCitationsArgs) -> Dict[str, Any]:
    return retrieve_document_chunks(
        conn, vs, rag, ws_id, role, active_cols,
        RetrieveChunksArgs(query=args.query, collection_ids=args.collection_ids, top_k=5),
    )


def stage_delete_document(conn: sqlite3.Connection, vs: VectorStore, rag: RAGPipeline, ws_id: int, role: str, active_cols: Optional[List[int]], args: DeleteDocArgs) -> Dict[str, Any]:
    if not has_role(role, "Manager"):
        return {"found": True, "can_confirm": False, "permission_denied": True, "message": "Manager or Admin role is required to delete documents."}
    doc = get_document_by_id(conn, args.document_id, workspace_id=ws_id)
    if not doc:
        return {"found": False, "can_confirm": False, "message": f"Document '{args.document_id}' not found."}
    return {
        "found": True, "can_confirm": True, "requires_confirmation": True,
        "action": "delete_document", "target_type": "document", "target_id": doc.id,
        "target_label": f"Document '{doc.filename}' ({doc.chunks_count} chunks)",
        "target_snapshot_hash": document_snapshot_hash(doc),
        "reason": None, "referenced_document_ids": [doc.id],
        "message": f"Please confirm deleting document '{doc.filename}' and its vector index.",
    }


def execute_confirmed_document_action(
    conn: sqlite3.Connection,
    *,
    vs: VectorStore,
    rag: RAGPipeline,
    workspace_id: int,
    user_id: int,
    user_name: str,
    user_role: str,
    document_id: str,
    expected_snapshot_hash: str,
) -> Dict[str, Any]:
    if not has_role(user_role, "Manager"):
        return {"success": False, "message": "Manager or Admin role is required to delete documents."}
    doc = get_document_by_id(conn, document_id, workspace_id=workspace_id)
    if not doc:
        return {"success": False, "message": f"Document '{document_id}' no longer exists."}
    if document_snapshot_hash(doc) != expected_snapshot_hash:
        return {
            "success": False,
            "message": f"Document '{doc.filename}' changed since confirmation was requested. No changes were made.",
        }
    storage_path = get_document_storage_path(conn, document_id, workspace_id=workspace_id)
    vs.delete_document(document_id, workspace_id=workspace_id)
    delete_document_record(conn, document_id, workspace_id=workspace_id)
    if storage_path:
        try:
            Path(storage_path).unlink(missing_ok=True)
        except OSError:
            pass
    rag.invalidate_cache(workspace_id)
    log_audit_event(conn, workspace_id=workspace_id, user_id=user_id, user_name=user_name, module="knowledge", action="document.deleted", entity_type="document", entity_id=document_id, summary=f"Deleted document '{doc.filename}' via AI Assistant.")
    return {"success": True, "message": f"Document '{doc.filename}' and its vectors have been deleted."}


KNOWLEDGE_TOOL_REGISTRY = {
    "search_documents": (SearchDocsArgs, search_documents),
    "retrieve_document_chunks": (RetrieveChunksArgs, retrieve_document_chunks),
    "get_document_details": (GetDocDetailsArgs, get_document_details),
    "search_collections": (SearchCollectionsArgs, search_collections),
    "summarize_document": (SummarizeDocArgs, summarize_document),
    "retrieve_citations": (RetrieveCitationsArgs, retrieve_citations),
    "delete_document": (DeleteDocArgs, stage_delete_document),
}

KNOWLEDGE_WRITE_TOOLS = {"delete_document"}


def knowledge_tool_declarations() -> List[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="search_documents",
            description="Search or list uploaded knowledge documents in the workspace.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "query": types.Schema(type=types.Type.STRING),
                    "collection_id": types.Schema(type=types.Type.INTEGER),
                    "file_type": types.Schema(type=types.Type.STRING),
                    "limit": types.Schema(type=types.Type.INTEGER),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="retrieve_document_chunks",
            description="Semantically search indexed document chunks using ChromaDB and return grounded excerpts with citations.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "query": types.Schema(type=types.Type.STRING),
                    "collection_ids": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.INTEGER)),
                    "document_ids": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                    "top_k": types.Schema(type=types.Type.INTEGER),
                },
                required=["query"],
            ),
        ),
        types.FunctionDeclaration(
            name="get_document_details",
            description="Get metadata for a specific document by document_id.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"document_id": types.Schema(type=types.Type.STRING)}, required=["document_id"]),
        ),
        types.FunctionDeclaration(
            name="search_collections",
            description="List or search knowledge collections inside the workspace.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"query": types.Schema(type=types.Type.STRING)}),
        ),
        types.FunctionDeclaration(
            name="summarize_document",
            description="Fetch sequential excerpts from a document to summarize it strictly from its contents.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "document_id": types.Schema(type=types.Type.STRING),
                    "max_chunks": types.Schema(type=types.Type.INTEGER),
                },
                required=["document_id"],
            ),
        ),
        types.FunctionDeclaration(
            name="retrieve_citations",
            description="Retrieve source citations and supporting passages matching a query.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "query": types.Schema(type=types.Type.STRING),
                    "collection_ids": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.INTEGER)),
                },
                required=["query"],
            ),
        ),
        types.FunctionDeclaration(
            name="delete_document",
            description="Stage deletion of a knowledge document (Manager/Admin only; always requires confirmation).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"document_id": types.Schema(type=types.Type.STRING)}, required=["document_id"]),
        ),
    ]
