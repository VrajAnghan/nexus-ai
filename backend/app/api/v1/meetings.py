"""Meeting Intelligence API routes (transcripts, audio upload, AI analysis, task conversion, Knowledge publishing)."""

from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.deps import get_embedding_service, get_rag_pipeline, get_vector_store
from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.services.knowledge.embedding_service import EmbeddingService
from app.services.knowledge.rag_pipeline import RAGPipeline
from app.services.knowledge.vector_store import VectorStore
from app.services.meeting_intelligence.client import (
    MeetingMicroserviceError,
    ask_meeting_service,
    is_meeting_service_configured,
)
from app.services.meeting_intelligence.service import (
    MeetingServiceError,
    analyze_meeting,
    create_meeting,
    create_tasks_from_meeting,
    delete_meeting,
    get_meeting_by_id,
    get_meeting_status_info,
    list_meetings,
    prepare_audio_retry,
    process_audio_via_microservice,
    publish_meeting_to_knowledge,
    upload_meeting_file,
)

router = APIRouter(prefix="/meetings", tags=["Meeting Intelligence"])


class MeetingCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=240)
    meeting_date: Optional[str] = Field(default=None, max_length=64)
    participants: Optional[Union[List[str], str]] = None
    transcript_text: str = Field(..., min_length=1, max_length=300000)


class MeetingAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=15)


@router.get("")
def get_all_meetings(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[Dict[str, Any]]:
    return list_meetings(conn, auth.workspace_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def add_meeting(
    payload: MeetingCreateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return create_meeting(
            conn,
            auth=auth,
            title=payload.title,
            meeting_date=payload.meeting_date,
            participants=payload.participants,
            transcript_text=payload.transcript_text,
        )
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_meeting(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(...),
    meeting_date: Optional[str] = Form(default=None),
    participants: Optional[str] = Form(default=None),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    filename = Path(file.filename or "recording").name
    try:
        content = await file.read()
        rec = upload_meeting_file(
            conn,
            settings=settings,
            auth=auth,
            filename=filename,
            content=content,
            title=title,
            meeting_date=meeting_date,
            participants=participants,
        )
        if rec.get("status") == "transcribing":
            background_tasks.add_task(
                process_audio_via_microservice,
                rec["id"],
                auth.workspace_id,
                settings,
            )
        return rec
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    finally:
        await file.close()


@router.post("/ask")
def ask_across_meetings(
    payload: MeetingAskRequest,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
) -> Dict[str, Any]:
    if not is_meeting_service_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="Meeting microservice is not configured (MEETING_SERVICE_URL).",
        )
    try:
        return ask_meeting_service(settings, question=payload.question, top_k=payload.top_k)
    except MeetingMicroserviceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/{meeting_id}/status")
def get_meeting_status(
    meeting_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return get_meeting_status_info(conn, auth.workspace_id, meeting_id)
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{meeting_id}/retry")
def retry_meeting(
    meeting_id: int,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    if not is_meeting_service_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="Meeting microservice is not configured (MEETING_SERVICE_URL).",
        )
    try:
        res = prepare_audio_retry(conn, auth.workspace_id, meeting_id)
        background_tasks.add_task(
            process_audio_via_microservice,
            meeting_id,
            auth.workspace_id,
            settings,
        )
        return res
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/{meeting_id}")
def get_single_meeting(
    meeting_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    rec = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    return rec


@router.post("/{meeting_id}/analyze")
def run_meeting_analysis(
    meeting_id: int,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return analyze_meeting(conn, settings=settings, auth=auth, meeting_id=meeting_id)
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{meeting_id}/create-tasks")
def convert_action_items_to_tasks(
    meeting_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return create_tasks_from_meeting(conn, auth=auth, meeting_id=meeting_id)
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{meeting_id}/publish-knowledge")
def publish_meeting_notes(
    meeting_id: int,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    rag_pipeline: RAGPipeline = Depends(get_rag_pipeline),
) -> Dict[str, Any]:
    try:
        return publish_meeting_to_knowledge(
            conn,
            settings=settings,
            auth=auth,
            meeting_id=meeting_id,
            embedding_service=embedding_service,
            vector_store=vector_store,
            rag_pipeline=rag_pipeline,
        )
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/{meeting_id}")
def remove_meeting(
    meeting_id: int,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return delete_meeting(conn, settings=settings, auth=auth, meeting_id=meeting_id)
    except MeetingServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
