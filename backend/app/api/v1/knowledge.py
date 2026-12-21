"""Knowledge Intelligence API endpoints (documents, jobs, chunks, preview, and RAG Q&A)."""

import json
import logging
from pathlib import Path
import sqlite3
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app.api.deps import get_embedding_service, get_rag_pipeline, get_vector_store
from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth, require_role
from app.core.supabase_storage import ensure_local_file, upload_object
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.database.repositories.conversations import (
    append_message,
    ensure_conversation,
    get_messages,
)
from app.database.repositories.knowledge import (
    create_document,
    create_job,
    delete_document_record,
    find_document_by_hash,
    get_collection_by_id,
    get_document_by_id,
    get_document_storage_path,
    get_or_create_default_collection,
    list_document_jobs,
    list_documents,
    update_document_metadata,
)
from app.database.repositories.users import get_workspace_settings
from app.schemas.common import PaginatedResponse
from app.schemas.knowledge import (
    AskRequest,
    AskResponse,
    DocumentChunkRecord,
    DocumentJobRecord,
    DocumentRecord,
    DocumentUpdateRequest,
    KnowledgeUploadItem,
    KnowledgeUploadResponse,
)
from app.services.knowledge.document_processor import (
    DocumentProcessingError,
    compute_file_hash,
    validate_file_basics,
)
from app.services.knowledge.embedding_service import EmbeddingService, EmbeddingServiceError
from app.services.knowledge.job_worker import enqueue_document_job, run_document_job
from app.services.knowledge.rag_pipeline import RAGPipeline, RAGPipelineError
from app.services.knowledge.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger("nexus.api.knowledge")

router = APIRouter(prefix="/knowledge", tags=["Knowledge Intelligence"])

DOC_MIME_MAP = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@router.get("/documents", response_model=PaginatedResponse[DocumentRecord])
def get_documents(
    search: Optional[str] = Query(default=None),
    collection_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    file_type: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> PaginatedResponse[DocumentRecord]:
    items, total = list_documents(
        conn,
        workspace_id=auth.workspace_id,
        search=search,
        collection_id=collection_id,
        status=status,
        file_type=file_type,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[DocumentRecord](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=max(1, (total + page_size - 1) // page_size),
    )


@router.get("/jobs", response_model=List[DocumentJobRecord])
def get_jobs(
    document_id: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[DocumentJobRecord]:
    return list_document_jobs(conn, auth.workspace_id, document_id=document_id, limit=40)


@router.post("/documents/upload", response_model=KnowledgeUploadResponse)
async def upload_knowledge_documents(
    files: List[UploadFile] = File(...),
    collection_id: Optional[int] = Form(default=None),
    async_mode: bool = Form(default=False),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> KnowledgeUploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    if collection_id is not None:
        col = get_collection_by_id(conn, collection_id, workspace_id=auth.workspace_id)
        if col is None:
            raise HTTPException(status_code=404, detail="Selected collection not found.")
        target_col_id = col.id
    else:
        target_col_id = get_or_create_default_collection(conn, auth.workspace_id)

    ws_settings = get_workspace_settings(conn, auth.workspace_id)
    results: List[KnowledgeUploadItem] = []

    for uf in files:
        filename = Path(uf.filename or "unnamed").name
        try:
            content = await uf.read()
            ext = validate_file_basics(
                filename, content, settings.DOC_ALLOWED_EXTENSIONS, settings.max_doc_size_bytes
            )
            file_hash = compute_file_hash(content)
            existing = find_document_by_hash(conn, auth.workspace_id, file_hash)
            if existing is not None:
                results.append(
                    KnowledgeUploadItem(
                        success=True,
                        document_id=existing.id,
                        filename=filename,
                        file_size=len(content),
                        chunks_created=existing.chunks_count,
                        status=existing.status,
                        duplicate=True,
                        message=f"'{filename}' is already indexed (duplicate detected).",
                    )
                )
                continue

            doc_id = str(uuid.uuid4())
            job_id = str(uuid.uuid4())
            settings.knowledge_upload_dir_path.mkdir(parents=True, exist_ok=True)
            dest = settings.knowledge_upload_dir_path / f"{doc_id}_{filename}"
            dest.write_bytes(content)
            upload_object(
                settings.SUPABASE_FILES_BUCKET,
                f"knowledge/{dest.name}",
                content,
                content_type=DOC_MIME_MAP.get(ext, "application/octet-stream"),
                settings=settings,
            )

            create_document(
                conn,
                doc_id=doc_id,
                workspace_id=auth.workspace_id,
                collection_id=target_col_id,
                filename=filename,
                file_type=ext.lstrip("."),
                file_size=len(content),
                file_hash=file_hash,
                storage_path=str(dest),
                status="processing",
                created_by=auth.user_id,
            )
            create_job(conn, job_id=job_id, workspace_id=auth.workspace_id, document_id=doc_id, job_type="ingest")

            job_kwargs = dict(
                job_id=job_id,
                document_id=doc_id,
                workspace_id=auth.workspace_id,
                collection_id=target_col_id,
                filename=filename,
                storage_path=dest,
                file_hash=file_hash,
                user_id=auth.user_id,
                user_name=auth.full_name,
                settings=settings,
                embedding_service=embedding_service,
                vector_store=vector_store,
                rag_pipeline=rag_pipeline,
                chunk_size=ws_settings["chunk_size"],
                chunk_overlap=ws_settings["chunk_overlap"],
                is_reindex=False,
            )

            # Use background worker automatically for large files (> 2MB) or when requested
            if async_mode or len(content) > 2 * 1024 * 1024:
                enqueue_document_job(**job_kwargs)
                results.append(
                    KnowledgeUploadItem(
                        success=True,
                        document_id=doc_id,
                        job_id=job_id,
                        filename=filename,
                        file_size=len(content),
                        status="processing",
                        message=f"Queued '{filename}' for background indexing.",
                    )
                )
            else:
                ok = run_document_job(**job_kwargs)
                updated = get_document_by_id(conn, doc_id, workspace_id=auth.workspace_id)
                if ok and updated:
                    results.append(
                        KnowledgeUploadItem(
                            success=True,
                            document_id=doc_id,
                            job_id=job_id,
                            filename=filename,
                            file_size=len(content),
                            chunks_created=updated.chunks_count,
                            status="indexed",
                            message=f"Indexed '{filename}' into {updated.chunks_count} chunk(s).",
                        )
                    )
                else:
                    results.append(
                        KnowledgeUploadItem(
                            success=False,
                            document_id=doc_id,
                            job_id=job_id,
                            filename=filename,
                            file_size=len(content),
                            status="failed",
                            message=(updated.error_message if updated and updated.error_message else f"Failed indexing '{filename}'."),
                        )
                    )
        except DocumentProcessingError as exc:
            results.append(KnowledgeUploadItem(success=False, filename=filename, status="failed", message=exc.message))
        except Exception as exc:
            logger.exception("Upload failed for '%s'", filename)
            results.append(KnowledgeUploadItem(success=False, filename=filename, status="failed", message=str(exc)))
        finally:
            await uf.close()

    ok_count = sum(1 for r in results if r.success)
    return KnowledgeUploadResponse(
        success=ok_count > 0,
        message=f"Processed {ok_count} of {len(results)} document(s).",
        results=results,
    )


@router.get("/documents/{document_id}", response_model=DocumentRecord)
def get_document(
    document_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> DocumentRecord:
    doc = get_document_by_id(conn, document_id, workspace_id=auth.workspace_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


@router.get("/documents/{document_id}/chunks", response_model=List[DocumentChunkRecord])
def get_document_chunks(
    document_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
) -> List[DocumentChunkRecord]:
    doc = get_document_by_id(conn, document_id, workspace_id=auth.workspace_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    chunks = vector_store.get_document_chunks(document_id, workspace_id=auth.workspace_id)
    return [DocumentChunkRecord(**c) for c in chunks]


@router.get("/documents/{document_id}/file")
def preview_document_file(
    document_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    storage = get_document_storage_path(conn, document_id, workspace_id=auth.workspace_id)
    if not storage:
        raise HTTPException(status_code=404, detail="Original file not stored for this document.")
    target = Path(storage).resolve()
    if not ensure_local_file(target, f"knowledge/{target.name}"):
        raise HTTPException(status_code=404, detail="Document file not found.")
    return FileResponse(str(target), media_type=DOC_MIME_MAP.get(target.suffix.lower(), "application/octet-stream"))


@router.patch("/documents/{document_id}", response_model=DocumentRecord)
def update_document(
    document_id: str,
    payload: DocumentUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> DocumentRecord:
    existing = get_document_by_id(conn, document_id, workspace_id=auth.workspace_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found.")
    update_col = "collection_id" in payload.model_fields_set
    if update_col and payload.collection_id is not None:
        if get_collection_by_id(conn, payload.collection_id, workspace_id=auth.workspace_id) is None:
            raise HTTPException(status_code=404, detail="Target collection not found.")

    updated = update_document_metadata(
        conn,
        doc_id=document_id,
        workspace_id=auth.workspace_id,
        filename=payload.filename,
        collection_id=payload.collection_id,
        update_collection=update_col,
    )
    assert updated is not None
    vector_store.update_document_metadata(
        document_id=document_id,
        workspace_id=auth.workspace_id,
        document_name=payload.filename,
        collection_id=payload.collection_id if update_col else None,
    )
    rag_pipeline.invalidate_cache(auth.workspace_id)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="knowledge",
        action="document.updated",
        entity_type="document",
        entity_id=document_id,
        summary=f"Updated document metadata for '{updated.filename}'.",
    )
    return updated


@router.post("/documents/{document_id}/reindex")
def reindex_document(
    document_id: str,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> dict:
    doc = get_document_by_id(conn, document_id, workspace_id=auth.workspace_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    storage = get_document_storage_path(conn, document_id, workspace_id=auth.workspace_id)
    if not storage or not Path(storage).exists():
        raise HTTPException(status_code=400, detail="Source file missing on disk; re-upload to index.")
    ws_settings = get_workspace_settings(conn, auth.workspace_id)
    job_id = str(uuid.uuid4())
    create_job(conn, job_id=job_id, workspace_id=auth.workspace_id, document_id=document_id, job_type="reindex")
    enqueue_document_job(
        job_id=job_id,
        document_id=document_id,
        workspace_id=auth.workspace_id,
        collection_id=doc.collection_id,
        filename=doc.filename,
        storage_path=Path(storage),
        file_hash=doc.file_hash or "",
        user_id=auth.user_id,
        user_name=auth.full_name,
        settings=settings,
        embedding_service=embedding_service,
        vector_store=vector_store,
        rag_pipeline=rag_pipeline,
        chunk_size=ws_settings["chunk_size"],
        chunk_overlap=ws_settings["chunk_overlap"],
        is_reindex=True,
    )
    return {"success": True, "job_id": job_id, "document_id": document_id, "status": "processing"}


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: str,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> dict:
    doc = get_document_by_id(conn, document_id, workspace_id=auth.workspace_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    storage = get_document_storage_path(conn, document_id, workspace_id=auth.workspace_id)
    vector_store.delete_document(document_id, workspace_id=auth.workspace_id)
    delete_document_record(conn, document_id, workspace_id=auth.workspace_id)
    if storage:
        try:
            Path(storage).unlink(missing_ok=True)
        except OSError:
            pass
    rag_pipeline.invalidate_cache(auth.workspace_id)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="knowledge",
        action="document.deleted",
        entity_type="document",
        entity_id=document_id,
        summary=f"Deleted document '{doc.filename}'.",
    )
    return {"success": True, "document_id": document_id}


@router.post("/ask", response_model=AskResponse)
def ask_knowledge(
    payload: AskRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> AskResponse:
    ws_settings = get_workspace_settings(conn, auth.workspace_id)
    conv_id = payload.conversation_id
    history = None
    if conv_id:
        try:
            ensure_conversation(
                conn,
                conversation_id=conv_id,
                workspace_id=auth.workspace_id,
                user_id=auth.user_id,
                title=payload.query[:52],
                scope="knowledge",
                collection_ids=payload.collection_ids,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        recent = get_messages(conn, conv_id, limit=12)
        history = [(m.role, m.content) for m in recent if m.role in ("user", "assistant")]
        append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="user", content=payload.query)

    try:
        res = rag_pipeline.ask(
            query=payload.query,
            workspace_id=auth.workspace_id,
            collection_ids=payload.collection_ids,
            document_ids=payload.document_ids,
            top_k=payload.top_k or ws_settings["top_k"],
            similarity_threshold=ws_settings["similarity_threshold"],
            history=history,
        )
    except (EmbeddingServiceError, VectorStoreError, RAGPipelineError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    if conv_id:
        append_message(
            conn,
            conversation_id=conv_id,
            workspace_id=auth.workspace_id,
            role="assistant",
            content=res.answer,
            sources=[s.model_dump() for s in res.sources],
            meta={"verification_mode": "documents", "grounded": res.grounded},
        )
        res.conversation_id = conv_id
    return res


@router.post("/ask/stream")
def ask_knowledge_stream(
    payload: AskRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
):
    ws_settings = get_workspace_settings(conn, auth.workspace_id)
    try:
        sources, token_iter = rag_pipeline.stream_ask(
            query=payload.query,
            workspace_id=auth.workspace_id,
            collection_ids=payload.collection_ids,
            document_ids=payload.document_ids,
            top_k=payload.top_k or ws_settings["top_k"],
            similarity_threshold=ws_settings["similarity_threshold"],
        )
    except (EmbeddingServiceError, VectorStoreError, RAGPipelineError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    def _stream():
        yield json.dumps({"type": "sources", "sources": [s.model_dump() for s in sources]}) + "\n"
        try:
            for chunk in token_iter:
                yield json.dumps({"type": "token", "text": chunk}) + "\n"
            yield json.dumps({"type": "done"}) + "\n"
        except RAGPipelineError as exc:
            yield json.dumps({"type": "error", "message": exc.message}) + "\n"

    return StreamingResponse(_stream(), media_type="application/x-ndjson")
