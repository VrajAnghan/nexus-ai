"""Unified AI Assistant endpoints (chat, streaming, conversations, confirmations, feedback)."""

import json
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.api.deps import get_orchestrator
from app.core.security import AuthContext, get_current_auth
from app.database.connection import get_db
from app.database.repositories.confirmations import get_active_confirmation
from app.database.repositories.conversations import (
    delete_conversation,
    get_conversation_meta,
    get_messages,
    list_conversations,
    rename_conversation,
    set_message_feedback,
)
from app.schemas.ai import (
    AssistantChatRequest,
    AssistantChatResponse,
    ConfirmationResolveRequest,
    ConversationDetailResponse,
    ConversationSummary,
    ConversationUpdateRequest,
    MessageFeedbackRequest,
)
from app.services.ai.orchestrator import UnifiedAIOrchestrator
from app.services.invoice.gemini_extractor import GeminiServiceError

router = APIRouter(prefix="/assistant", tags=["Unified AI Assistant"])


@router.post("/chat", response_model=AssistantChatResponse)
def assistant_chat(
    payload: AssistantChatRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    orchestrator: UnifiedAIOrchestrator = Depends(get_orchestrator),
) -> AssistantChatResponse:
    try:
        return orchestrator.process_turn(
            conn=conn,
            auth=auth,
            message=payload.message,
            conversation_id=payload.conversation_id,
            scope=payload.scope,
            collection_ids=payload.collection_ids,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/chat/stream")
def assistant_chat_stream(
    payload: AssistantChatRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    orchestrator: UnifiedAIOrchestrator = Depends(get_orchestrator),
):
    events: List[dict] = []

    def _capture(ev: dict) -> None:
        events.append(ev)

    def _stream():
        import queue
        import threading

        q: queue.Queue = queue.Queue()
        done_sentinel = object()

        def _worker():
            from app.database.connection import get_connection
            wconn = get_connection()
            try:
                res = orchestrator.process_turn(
                    conn=wconn,
                    auth=auth,
                    message=payload.message,
                    conversation_id=payload.conversation_id,
                    scope=payload.scope,
                    collection_ids=payload.collection_ids,
                    event_cb=lambda ev: q.put(ev),
                )
                q.put({"type": "result", "payload": res.model_dump()})
            except PermissionError as exc:
                q.put({"type": "error", "message": str(exc)})
            except GeminiServiceError as exc:
                q.put({"type": "error", "message": exc.message})
            except Exception as exc:
                q.put({"type": "error", "message": f"Assistant error: {exc}"})
            finally:
                wconn.close()
                q.put(done_sentinel)

        threading.Thread(target=_worker, daemon=True).start()
        yield json.dumps({"type": "status", "text": "Routing request across NEXUS AI..."}) + "\n"
        while True:
            item = q.get()
            if item is done_sentinel:
                break
            yield json.dumps(item) + "\n"
        yield json.dumps({"type": "done"}) + "\n"

    return StreamingResponse(_stream(), media_type="application/x-ndjson")


@router.get("/conversations", response_model=List[ConversationSummary])
def get_conversations(
    scope: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> List[ConversationSummary]:
    return list_conversations(conn, workspace_id=auth.workspace_id, scope=scope, limit=60)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> ConversationDetailResponse:
    meta = get_conversation_meta(conn, conversation_id, workspace_id=auth.workspace_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    msgs = get_messages(conn, conversation_id, limit=200)
    pending, _, _ = get_active_confirmation(
        conn, workspace_id=auth.workspace_id, user_id=auth.user_id, conversation_id=conversation_id
    )
    try:
        cols = json.loads(meta["collection_ids_json"] or "[]")
    except json.JSONDecodeError:
        cols = []
    try:
        last_ctx = json.loads(meta["last_context_json"] or "{}")
    except json.JSONDecodeError:
        last_ctx = {}
    return ConversationDetailResponse(
        conversation_id=conversation_id,
        title=meta["title"] or "Conversation",
        scope=meta["scope"] or "unified",
        collection_ids=cols,
        messages=msgs,
        pending_confirmation=pending,
        last_context=last_ctx,
    )


@router.patch("/conversations/{conversation_id}")
def patch_conversation(
    conversation_id: str,
    payload: ConversationUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    ok = rename_conversation(conn, conversation_id, workspace_id=auth.workspace_id, title=payload.title)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True, "conversation_id": conversation_id, "title": payload.title.strip()}


@router.delete("/conversations/{conversation_id}")
def remove_conversation(
    conversation_id: str,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    ok = delete_conversation(conn, conversation_id, workspace_id=auth.workspace_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True, "conversation_id": conversation_id}


@router.post("/confirmations/{confirmation_id}/resolve")
def resolve_confirmation(
    confirmation_id: int,
    payload: ConfirmationResolveRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    orchestrator: UnifiedAIOrchestrator = Depends(get_orchestrator),
) -> dict:
    return orchestrator.resolve_confirmation(
        conn, auth=auth, confirmation_id=confirmation_id, decision=payload.decision
    )


@router.post("/messages/{message_id}/feedback")
def submit_feedback(
    message_id: int,
    payload: MessageFeedbackRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    ok = set_message_feedback(
        conn, message_id=message_id, workspace_id=auth.workspace_id, feedback=payload.feedback
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"success": True, "message_id": message_id, "feedback": payload.feedback}
