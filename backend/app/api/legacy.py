"""Authenticated backward-compatible endpoint aliases for legacy clients.

Preserves original paths from AI-Invoice-Reader and knowledge-assistant while
enforcing workspace authentication and delegating directly to NEXUS AI services.
"""

import sqlite3
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.api.deps import get_embedding_service, get_orchestrator, get_rag_pipeline, get_vector_store
from app.api.v1.invoices import process_single_invoice_upload, upload_batch
from app.api.v1.knowledge import ask_knowledge, ask_knowledge_stream, delete_document, upload_knowledge_documents
from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.database.repositories.invoices import get_all_invoices, get_invoice_by_id
from app.database.repositories.knowledge import list_documents
from app.schemas.ai import AssistantChatRequest
from app.schemas.invoice import InvoiceRecord
from app.schemas.knowledge import AskRequest
from app.services.ai.orchestrator import UnifiedAIOrchestrator
from app.services.invoice.excel_export import generate_invoices_excel
from app.services.invoice.gemini_extractor import FileValidationError, GeminiServiceError, InvoiceGeminiExtractor
from app.services.invoice.normalizer import InvoiceExtractionError
from app.services.knowledge.embedding_service import EmbeddingService
from app.services.knowledge.rag_pipeline import RAGPipeline
from app.services.knowledge.vector_store import VectorStore

router = APIRouter(tags=["Legacy Aliases (Deprecated -> /api/v1)"])


@router.get("/invoices", response_model=List[InvoiceRecord], deprecated=True)
def legacy_list_invoices(auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    return get_all_invoices(conn, workspace_id=auth.workspace_id)


@router.get("/invoices/approved", response_model=List[InvoiceRecord], deprecated=True)
def legacy_approved(auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    return get_all_invoices(conn, workspace_id=auth.workspace_id, status_filter="Approved")


@router.get("/invoices/review", response_model=List[InvoiceRecord], deprecated=True)
def legacy_review(auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    return get_all_invoices(conn, workspace_id=auth.workspace_id, status_filter="Needs Review")


@router.get("/invoices/{invoice_id}", response_model=InvoiceRecord, deprecated=True)
def legacy_get_invoice(invoice_id: int, auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    rec = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return rec


@router.post("/upload", deprecated=True)
async def legacy_upload(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    extractor = InvoiceGeminiExtractor(settings=settings)
    try:
        return await process_single_invoice_upload(file, settings=settings, conn=conn, extractor=extractor, auth=auth)
    except (FileValidationError, GeminiServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except InvoiceExtractionError as exc:
        raise HTTPException(status_code=502, detail=exc.message)


@router.post("/upload/batch", deprecated=True)
async def legacy_upload_batch(
    files: List[UploadFile] = File(...),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    return await upload_batch(files=files, settings=settings, auth=auth, conn=conn)


@router.get("/export/excel", deprecated=True)
def legacy_export_excel(auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    records = get_all_invoices(conn, workspace_id=auth.workspace_id)
    stream, filename = generate_invoices_excel(records, report_type="all")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/chat", deprecated=True)
def legacy_chat(
    payload: AssistantChatRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    orchestrator: UnifiedAIOrchestrator = Depends(get_orchestrator),
):
    res = orchestrator.process_turn(
        conn=conn,
        auth=auth,
        message=payload.message,
        conversation_id=payload.conversation_id,
        scope="invoice",
    )
    return res


@router.post("/upload-doc", deprecated=True)
async def legacy_upload_doc(
    files: List[UploadFile] = File(...),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    emb: EmbeddingService = Depends(get_embedding_service),
    vs: VectorStore = Depends(get_vector_store),
    rag: RAGPipeline = Depends(get_rag_pipeline),
):
    return await upload_knowledge_documents(
        files=files, collection_id=None, async_mode=False, settings=settings,
        auth=auth, conn=conn, embedding_service=emb, vector_store=vs, rag_pipeline=rag,
    )


@router.get("/documents", deprecated=True)
def legacy_list_docs(auth: AuthContext = Depends(get_current_auth), conn: sqlite3.Connection = Depends(get_db)):
    docs, total = list_documents(conn, workspace_id=auth.workspace_id, page=1, page_size=200)
    return {"success": True, "documents": [d.model_dump() for d in docs], "total": total}


@router.delete("/documents/{document_id}", deprecated=True)
def legacy_delete_doc(
    document_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vs: VectorStore = Depends(get_vector_store),
    rag: RAGPipeline = Depends(get_rag_pipeline),
):
    return delete_document(document_id=document_id, auth=auth, conn=conn, vector_store=vs, rag_pipeline=rag)


@router.post("/ask", deprecated=True)
def legacy_ask(
    payload: AskRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    rag: RAGPipeline = Depends(get_rag_pipeline),
):
    return ask_knowledge(payload=payload, auth=auth, conn=conn, rag_pipeline=rag)


@router.post("/ask/stream", deprecated=True)
def legacy_ask_stream(
    payload: AskRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    rag: RAGPipeline = Depends(get_rag_pipeline),
):
    return ask_knowledge_stream(payload=payload, auth=auth, conn=conn, rag_pipeline=rag)
