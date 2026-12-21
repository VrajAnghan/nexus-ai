"""Background ingestion & re-indexing worker queue using ThreadPoolExecutor."""

from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
from typing import Optional

from app.core.config import Settings
from app.core.events import emit_event
from app.database.connection import get_connection
from app.database.repositories.audit import log_audit_event
from app.database.repositories.knowledge import update_document_status, update_job
from app.services.knowledge.chunking import chunk_pages
from app.services.knowledge.document_processor import DocumentProcessingError, process_document
from app.services.knowledge.embedding_service import EmbeddingService, EmbeddingServiceError
from app.services.knowledge.rag_pipeline import RAGPipeline
from app.services.knowledge.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger("nexus.knowledge.worker")

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nexus-ingest")


def run_document_job(
    *,
    job_id: str,
    document_id: str,
    workspace_id: int,
    collection_id: Optional[int],
    filename: str,
    storage_path: Path,
    file_hash: str,
    user_id: Optional[int],
    user_name: Optional[str],
    settings: Settings,
    embedding_service: EmbeddingService,
    vector_store: VectorStore,
    rag_pipeline: RAGPipeline,
    chunk_size: int,
    chunk_overlap: int,
    is_reindex: bool = False,
) -> bool:
    """Execute document extraction, chunking, embedding, and ChromaDB indexing synchronously."""
    conn = get_connection(settings.db_full_path)
    try:
        update_job(conn, job_id, status="running", stage="extracting", progress=15, increment_attempt=True)
        update_document_status(conn, doc_id=document_id, workspace_id=workspace_id, status="processing")

        content = storage_path.read_bytes()
        processed = process_document(
            filename=filename,
            content=content,
            allowed_extensions=settings.DOC_ALLOWED_EXTENSIONS,
            max_file_size_bytes=settings.max_doc_size_bytes,
        )

        update_job(conn, job_id, status="running", stage="chunking", progress=40)
        chunks = chunk_pages(
            pages=processed.pages,
            document_id=document_id,
            document_name=filename,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        if not chunks:
            raise DocumentProcessingError(f"No text chunks could be created from '{filename}'.")

        update_job(conn, job_id, status="running", stage="embedding", progress=65)
        embeddings = embedding_service.embed_documents([c.text for c in chunks])

        update_job(conn, job_id, status="running", stage="indexing", progress=88)
        if is_reindex:
            vector_store.delete_document(document_id, workspace_id=workspace_id)

        stored_count = vector_store.add_chunks(
            chunks=chunks,
            embeddings=embeddings,
            workspace_id=workspace_id,
            collection_id=collection_id,
            file_size=processed.file_size,
            file_type=processed.file_type,
            file_hash=file_hash,
        )
        page_count = max((p.page_number or 1) for p in processed.pages) if processed.pages else None
        update_document_status(
            conn,
            doc_id=document_id,
            workspace_id=workspace_id,
            status="indexed",
            chunks_count=stored_count,
            page_count=page_count,
            error_message=None,
            increment_version=is_reindex,
        )
        update_job(conn, job_id, status="completed", stage="indexed", progress=100, error_message=None)
        rag_pipeline.invalidate_cache(workspace_id)
        log_audit_event(
            conn,
            workspace_id=workspace_id,
            user_id=user_id,
            user_name=user_name,
            module="knowledge",
            action="document.reindexed" if is_reindex else "document.indexed",
            entity_type="document",
            entity_id=document_id,
            summary=f"{'Re-indexed' if is_reindex else 'Indexed'} '{filename}' ({stored_count} chunks).",
            details={"chunks_count": stored_count, "page_count": page_count},
        )
        return True
    except (DocumentProcessingError, EmbeddingServiceError, VectorStoreError) as exc:
        logger.warning("Job %s failed for '%s': %s", job_id, filename, exc.message)
        update_document_status(
            conn, doc_id=document_id, workspace_id=workspace_id, status="failed", error_message=exc.message
        )
        update_job(conn, job_id, status="failed", stage="failed", progress=0, error_message=exc.message)
        emit_event(
            conn,
            workspace_id=workspace_id,
            event_type="document.failed",
            entity_type="document",
            entity_id=document_id,
            payload={"label": filename, "error": exc.message},
        )
        return False
    except Exception as exc:
        logger.exception("Unexpected error in document job %s", job_id)
        msg = f"Unexpected processing error: {exc}"
        update_document_status(
            conn, doc_id=document_id, workspace_id=workspace_id, status="failed", error_message=msg
        )
        update_job(conn, job_id, status="failed", stage="failed", progress=0, error_message=msg)
        return False
    finally:
        conn.close()


def enqueue_document_job(**kwargs) -> None:
    _executor.submit(run_document_job, **kwargs)
