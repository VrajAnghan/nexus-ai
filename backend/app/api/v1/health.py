"""Health check and readiness endpoints."""

import sqlite3

from fastapi import APIRouter, Depends

from app.api.deps import get_vector_store
from app.core.config import Settings, get_settings
from app.database.connection import get_db
from app.services.knowledge.vector_store import VectorStore, VectorStoreError

router = APIRouter(tags=["Health"])


@router.get("/health", summary="Service health check")
def health_check(
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
) -> dict:
    db_ok = True
    inv_count = 0
    doc_count = 0
    try:
        inv_count = int(conn.execute("SELECT COUNT(*) AS c FROM invoices").fetchone()["c"])
        doc_count = int(conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"])
    except sqlite3.Error:
        db_ok = False

    vector_ok = True
    chunks = 0
    try:
        chunks = vector_store.count_chunks()
    except VectorStoreError:
        vector_ok = False

    return {
        "status": "healthy" if (db_ok and vector_ok) else "degraded",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "database_ready": db_ok,
        "vector_store_ready": vector_ok,
        "gemini_configured": settings.is_api_key_configured(),
        "model": settings.GEMINI_MODEL,
        "embedding_model": settings.GEMINI_EMBEDDING_MODEL,
        "invoices_count": inv_count,
        "documents_count": doc_count,
        "indexed_chunks": chunks,
    }
