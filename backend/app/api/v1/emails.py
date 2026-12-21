"""Email Intelligence API routes (accounts, import, .eml parser, AI analysis, reply drafts, safety-gated outbound send)."""

from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.services.email_intelligence.service import (
    EmailServiceError,
    analyze_email,
    create_email_account,
    draft_email_reply,
    get_email_by_id,
    import_email,
    list_email_accounts,
    list_emails,
    parse_eml_bytes,
    request_send_confirmation,
    resolve_send_confirmation,
)

router = APIRouter(prefix="/emails", tags=["Email Intelligence"])

MAX_EML_BYTES = 10 * 1024 * 1024


class EmailAccountCreate(BaseModel):
    provider: Literal["imap", "gmail", "outlook"]
    email_address: str = Field(..., min_length=5, max_length=254)
    display_name: Optional[str] = Field(default=None, max_length=120)
    host: Optional[str] = Field(default=None, max_length=255)
    port: Optional[int] = Field(default=993, ge=1, le=65535)
    username: Optional[str] = Field(default=None, max_length=254)
    authorized: bool = False


class EmailImportRequest(BaseModel):
    sender_name: Optional[str] = Field(default=None, max_length=200)
    sender_email: Optional[str] = Field(default=None, max_length=254)
    recipients: Optional[Union[List[str], str]] = None
    subject: str = Field(..., min_length=1, max_length=500)
    body_text: str = Field(..., min_length=1, max_length=200000)
    received_at: Optional[str] = Field(default=None, max_length=64)
    account_id: Optional[int] = None


class DraftReplyRequest(BaseModel):
    instruction: Optional[str] = Field(default=None, max_length=2000)


class ConfirmationDecisionRequest(BaseModel):
    decision: Literal["confirm", "cancel"]


@router.get("/accounts")
def get_accounts(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[Dict[str, Any]]:
    return list_email_accounts(conn, auth.workspace_id)


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def add_account(
    payload: EmailAccountCreate,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    if not payload.authorized:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit authorization (authorized=true) is required to connect an email account.",
        )
    try:
        return create_email_account(
            conn,
            auth=auth,
            provider=payload.provider,
            email_address=payload.email_address,
            display_name=payload.display_name,
            host=payload.host,
            port=payload.port,
            username=payload.username,
            authorized=payload.authorized,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("")
def get_all_emails(
    search: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[Dict[str, Any]]:
    return list_emails(
        conn,
        workspace_id=auth.workspace_id,
        search=search,
        category=category,
        status=status_filter,
    )


@router.post("/import", status_code=status.HTTP_201_CREATED)
def import_email_record(
    payload: EmailImportRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return import_email(
            conn,
            auth=auth,
            sender_name=payload.sender_name,
            sender_email=payload.sender_email,
            recipients=payload.recipients,
            subject=payload.subject,
            body_text=payload.body_text,
            received_at=payload.received_at,
            account_id=payload.account_id,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/import-eml", status_code=status.HTTP_201_CREATED)
async def import_eml_file(
    file: UploadFile = File(...),
    account_id: Optional[int] = Form(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    filename = Path(file.filename or "message.eml").name
    ext = Path(filename).suffix.lower()
    ctype = (file.content_type or "").lower()
    if ext != ".eml" and ctype != "message/rfc822":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .eml (message/rfc822) files are supported.",
        )
    try:
        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded .eml file is empty.")
        if len(raw_bytes) > MAX_EML_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded .eml file exceeds the 10 MB limit.")
        parsed = parse_eml_bytes(raw_bytes)
        return import_email(
            conn,
            auth=auth,
            sender_name=parsed["sender_name"],
            sender_email=parsed["sender_email"],
            recipients=parsed["recipients"],
            subject=parsed["subject"],
            body_text=parsed["body_text"],
            received_at=parsed["received_at"],
            account_id=account_id,
            message_id_header=parsed["message_id_header"],
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    finally:
        await file.close()


@router.post("/confirmations/{confirmation_id}")
def decide_send_confirmation(
    confirmation_id: int,
    payload: ConfirmationDecisionRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return resolve_send_confirmation(
            conn,
            auth=auth,
            confirmation_id=confirmation_id,
            decision=payload.decision,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/{email_id}")
def get_single_email(
    email_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    rec = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Email not found.")
    return rec


@router.post("/{email_id}/analyze")
def run_email_analysis(
    email_id: int,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return analyze_email(conn, settings=settings, auth=auth, email_id=email_id)
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{email_id}/draft-reply")
def create_reply_draft(
    email_id: int,
    payload: Optional[DraftReplyRequest] = None,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    instruction = payload.instruction if payload else None
    try:
        return draft_email_reply(
            conn,
            settings=settings,
            auth=auth,
            email_id=email_id,
            instruction=instruction,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/{email_id}/request-send")
def stage_email_send(
    email_id: int,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    try:
        return request_send_confirmation(
            conn,
            auth=auth,
            email_id=email_id,
            ttl_seconds=settings.CONFIRMATION_TTL_SECONDS,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
