"""Unified Gemini Function Calling orchestrator across Invoices + Knowledge."""

from datetime import datetime
import logging
import sqlite3
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple
import uuid

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.security import AuthContext
from app.database.repositories.confirmations import (
    classify_confirmation_reply,
    create_confirmation,
    get_active_confirmation,
    get_confirmation_by_id,
    resolve_confirmation_status,
)
from app.database.repositories.conversations import (
    append_message,
    ensure_conversation,
    get_conversation_meta,
    get_messages,
    update_conversation_context,
)
from app.schemas.ai import AssistantChatResponse, ConfirmationCard, InvoiceRefSummary
from app.schemas.knowledge import SourceCitation
from app.services.ai.ecosystem_tools import (
    ECOSYSTEM_TOOL_REGISTRY,
    ecosystem_tool_declarations,
)
from app.services.ai.invoice_tools import (
    INVOICE_TOOL_REGISTRY,
    INVOICE_WRITE_TOOLS,
    execute_confirmed_invoice_action,
    invoice_tool_declarations,
)
from app.services.ai.knowledge_tools import (
    KNOWLEDGE_TOOL_REGISTRY,
    KNOWLEDGE_WRITE_TOOLS,
    execute_confirmed_document_action,
    knowledge_tool_declarations,
)
from app.services.ai.prompts import build_unified_system_instruction
from app.services.invoice.gemini_extractor import GeminiServiceError
from app.services.knowledge.rag_pipeline import (
    PROMPT_INJECTION_REFUSAL,
    RAGPipeline,
    is_prompt_injection,
)
from app.services.knowledge.vector_store import VectorStore

logger = logging.getLogger("nexus.ai.orchestrator")
MAX_TOOL_ITERATIONS = 6


class UnifiedAIOrchestrator:
    def __init__(
        self,
        *,
        vector_store: VectorStore,
        rag_pipeline: RAGPipeline,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        self.vector_store = vector_store
        self.rag_pipeline = rag_pipeline
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if not self.settings.is_api_key_configured():
            raise GeminiServiceError("GEMINI_API_KEY is not configured in nexus-ai/backend/.env.", status_code=503)
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
        return self._client

    def _build_tools(self, scope: str) -> List[types.Tool]:
        decls: List[types.FunctionDeclaration] = []
        if scope in ("unified", "invoice"):
            decls.extend(invoice_tool_declarations())
        if scope in ("unified", "knowledge"):
            decls.extend(knowledge_tool_declarations())
        if scope == "unified":
            decls.extend(ecosystem_tool_declarations())
        return [types.Tool(function_declarations=decls)]

    def _dispatch_tool(
        self,
        *,
        conn: sqlite3.Connection,
        auth: AuthContext,
        scope: str,
        collection_ids: Optional[List[int]],
        tool_name: str,
        raw_args: Dict[str, Any],
    ) -> Dict[str, Any]:
        if scope in ("unified", "invoice") and tool_name in INVOICE_TOOL_REGISTRY:
            model_cls, handler = INVOICE_TOOL_REGISTRY[tool_name]
            try:
                args = model_cls.model_validate(raw_args or {})
            except ValidationError as exc:
                return {"error": True, "validation_error": True, "message": f"Invalid args: {exc.errors()}"}
            return handler(conn, auth.workspace_id, auth.currency, auth.role, args)

        if scope in ("unified", "knowledge") and tool_name in KNOWLEDGE_TOOL_REGISTRY:
            model_cls, handler = KNOWLEDGE_TOOL_REGISTRY[tool_name]
            try:
                args = model_cls.model_validate(raw_args or {})
            except ValidationError as exc:
                return {"error": True, "validation_error": True, "message": f"Invalid args: {exc.errors()}"}
            return handler(conn, self.vector_store, self.rag_pipeline, auth.workspace_id, auth.role, collection_ids, args)

        if scope == "unified" and tool_name in ECOSYSTEM_TOOL_REGISTRY:
            model_cls, handler = ECOSYSTEM_TOOL_REGISTRY[tool_name]
            try:
                args = model_cls.model_validate(raw_args or {})
            except ValidationError as exc:
                return {"error": True, "validation_error": True, "message": f"Invalid args: {exc.errors()}"}
            return handler(conn, auth.workspace_id, auth.currency, self.rag_pipeline, args)

        return {"error": True, "message": f"Unknown or out-of-scope tool '{tool_name}'."}

    def _generate(self, contents: List[types.Content], system_instruction: str, tools: List[types.Tool]) -> Any:
        client = self._get_client()
        for attempt in range(1, 4):
            try:
                return client.models.generate_content(
                    model=self.settings.GEMINI_MODEL,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        tools=tools,
                        temperature=0.0,
                    ),
                )
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                msg = str(exc).lower()
                if code in (401, 403) or "api key" in msg:
                    raise GeminiServiceError("Invalid or unauthorized Gemini API key.", status_code=401) from exc
                if (code in (429, 500, 502, 503, 504) or "quota" in msg or "rate" in msg) and attempt < 3:
                    time.sleep(1.5 * attempt)
                    continue
                if code == 429 or "quota" in msg or "rate" in msg:
                    raise GeminiServiceError("Gemini API quota exceeded.", status_code=429) from exc
                raise GeminiServiceError("Gemini API returned an error.", status_code=502) from exc
            except Exception as exc:
                if attempt < 3:
                    time.sleep(1.5 * attempt)
                    continue
                raise GeminiServiceError(f"Failed communicating with Gemini: {exc}", status_code=502) from exc

    def resolve_confirmation(
        self,
        conn: sqlite3.Connection,
        *,
        auth: AuthContext,
        confirmation_id: int,
        decision: str,
    ) -> Dict[str, Any]:
        row = get_confirmation_by_id(conn, confirmation_id, workspace_id=auth.workspace_id, user_id=auth.user_id)
        if row is None:
            return {"success": False, "message": "Confirmation request not found."}
        if row["status"] != "pending":
            return {"success": False, "message": f"Confirmation is already {row['status']}."}

        from datetime import timezone
        expires = datetime.fromisoformat(row["expires_at"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) >= expires:
            resolve_confirmation_status(conn, confirmation_id, "expired")
            return {"success": False, "message": "Confirmation request has expired. Please request the action again."}

        if decision == "cancel":
            resolve_confirmation_status(conn, confirmation_id, "cancelled")
            msg = f"Cancelled pending action ({row['action']}) for {row['target_label']}."
            append_message(conn, conversation_id=row["conversation_id"], workspace_id=auth.workspace_id, role="assistant", content=msg)
            return {"success": True, "status": "cancelled", "message": msg}

        if row["target_type"] == "invoice":
            outcome = execute_confirmed_invoice_action(
                conn,
                workspace_id=auth.workspace_id,
                user_id=auth.user_id,
                user_name=auth.full_name,
                user_role=auth.role,
                action=row["action"],
                invoice_id=int(row["target_id"]),
                expected_snapshot_hash=row["target_snapshot_hash"],
                reason=row["reason"],
            )
        else:
            outcome = execute_confirmed_document_action(
                conn,
                vs=self.vector_store,
                rag=self.rag_pipeline,
                workspace_id=auth.workspace_id,
                user_id=auth.user_id,
                user_name=auth.full_name,
                user_role=auth.role,
                document_id=str(row["target_id"]),
                expected_snapshot_hash=row["target_snapshot_hash"],
            )
        new_status = "confirmed" if outcome.get("success") else "cancelled"
        resolve_confirmation_status(conn, confirmation_id, new_status)
        append_message(
            conn,
            conversation_id=row["conversation_id"],
            workspace_id=auth.workspace_id,
            role="assistant",
            content=outcome["message"],
            tool_calls=[{"name": row["action"], "confirmed": True}],
        )
        return {**outcome, "status": new_status, "conversation_id": row["conversation_id"]}

    def _suggest_followups(self, used_tools: List[str], scope: str) -> List[str]:
        used_inv = any(t in INVOICE_TOOL_REGISTRY for t in used_tools)
        used_kb = any(t in KNOWLEDGE_TOOL_REGISTRY for t in used_tools)
        if used_inv and used_kb:
            return ["Summarize key policy compliance gaps", "Show pending invoices needing review"]
        if used_inv:
            return ["Compare spending between last two months", "Show GST breakdown by vendor", "Which invoices are pending approval?"]
        if used_kb or scope == "knowledge":
            return ["List all indexed documents", "Compare this policy with our travel invoices"]
        return ["What is our total GST spend?", "Show invoices pending approval", "Summarize our uploaded policy documents"]

    def _verification_mode(self, used_tools: List[str], had_confirmation: bool) -> str:
        if had_confirmation:
            return "action"
        used_inv = any(t in INVOICE_TOOL_REGISTRY for t in used_tools)
        used_kb = any(t in KNOWLEDGE_TOOL_REGISTRY for t in used_tools)
        if used_inv and used_kb:
            return "hybrid"
        if used_inv:
            return "database"
        if used_kb:
            return "documents"
        return "clarification"

    def _auto_title(self, message: str) -> str:
        clean = " ".join(message.strip().split())
        return clean[:52] + ("…" if len(clean) > 52 else "")

    def process_turn(
        self,
        *,
        conn: sqlite3.Connection,
        auth: AuthContext,
        message: str,
        conversation_id: Optional[str] = None,
        scope: str = "unified",
        collection_ids: Optional[List[int]] = None,
        event_cb=None,
    ) -> AssistantChatResponse:
        conv_id = (conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:16]}"
        meta_before = get_conversation_meta(conn, conv_id, workspace_id=auth.workspace_id)
        is_new = meta_before is None
        title = (meta_before["title"] if meta_before and meta_before["title"] else self._auto_title(message))

        context = ensure_conversation(
            conn,
            conversation_id=conv_id,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            title=title,
            scope=scope,
            collection_ids=collection_ids,
        )

        # Prompt-injection refusal before persisting or invoking tools
        if is_prompt_injection(message):
            append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="user", content=message)
            append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="assistant", content=PROMPT_INJECTION_REFUSAL)
            return AssistantChatResponse(
                conversation_id=conv_id, title=title, response=PROMPT_INJECTION_REFUSAL,
                verification_mode="clarification", suggested_followups=self._suggest_followups([], scope),
            )

        pending_card, pending_hash, just_expired = get_active_confirmation(
            conn, workspace_id=auth.workspace_id, user_id=auth.user_id, conversation_id=conv_id
        )
        append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="user", content=message)

        if pending_card is not None:
            decision = classify_confirmation_reply(message)
            if decision == "yes":
                res = self.resolve_confirmation(conn, auth=auth, confirmation_id=pending_card.confirmation_id, decision="confirm")
                return AssistantChatResponse(
                    conversation_id=conv_id, title=title, response=res["message"],
                    requires_confirmation=False, tools_used=[pending_card.action], verification_mode="action",
                    suggested_followups=self._suggest_followups([pending_card.action], scope),
                )
            if decision == "no":
                res = self.resolve_confirmation(conn, auth=auth, confirmation_id=pending_card.confirmation_id, decision="cancel")
                return AssistantChatResponse(
                    conversation_id=conv_id, title=title, response=res["message"],
                    requires_confirmation=False, verification_mode="action",
                )
            reprompt = (
                f"Your response was ambiguous, so no changes were made. Please reply **Yes** to confirm "
                f"`{pending_card.action}` on **{pending_card.target_label}**, or **No** to cancel."
            )
            append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="assistant", content=reprompt)
            return AssistantChatResponse(
                conversation_id=conv_id, title=title, response=reprompt,
                requires_confirmation=True, pending_confirmation=pending_card, verification_mode="action",
            )

        reply_cls = classify_confirmation_reply(message)
        if just_expired and reply_cls in ("yes", "no"):
            msg = "Your previous confirmation request expired. No changes were made — please request the action again."
            append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="assistant", content=msg)
            return AssistantChatResponse(conversation_id=conv_id, title=title, response=msg, verification_mode="clarification")
        if reply_cls == "yes":
            msg = "There is no active action awaiting confirmation in this conversation."
            append_message(conn, conversation_id=conv_id, workspace_id=auth.workspace_id, role="assistant", content=msg)
            return AssistantChatResponse(conversation_id=conv_id, title=title, response=msg, verification_mode="clarification")

        recent = get_messages(conn, conv_id, limit=self.settings.CHAT_HISTORY_LIMIT)
        contents: List[types.Content] = [
            types.Content(role="user" if m.role == "user" else "model", parts=[types.Part.from_text(text=m.content)])
            for m in recent
        ]
        system_instruction = build_unified_system_instruction(
            context=context,
            scope=scope,
            currency=auth.currency,
            current_date_iso=datetime.now().strftime("%Y-%m-%d"),
            user_role=auth.role,
            collection_ids=collection_ids,
        )
        tools = self._build_tools(scope)

        tools_used: List[str] = []
        tool_calls_log: List[Dict[str, Any]] = []
        tool_results_log: List[Dict[str, Any]] = []
        sources_acc: List[SourceCitation] = []
        seen_src_keys: set[Tuple[str, Optional[int], Optional[int]]] = set()
        invoice_refs_acc: List[InvoiceRefSummary] = []
        seen_inv_ids: set[int] = set()
        referenced_inv_ids: List[int] = []
        referenced_doc_ids: List[str] = []
        staged_card: Optional[ConfirmationCard] = None
        final_text = ""

        for _ in range(MAX_TOOL_ITERATIONS):
            resp = self._generate(contents, system_instruction, tools)
            fcs = list(getattr(resp, "function_calls", None) or [])
            if not fcs:
                final_text = (getattr(resp, "text", None) or "").strip()
                break

            cands = getattr(resp, "candidates", None) or []
            if cands and getattr(cands[0], "content", None) is not None:
                contents.append(cands[0].content)
            else:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part.from_function_call(name=fc.name, args=dict(fc.args or {})) for fc in fcs],
                    )
                )

            resp_parts: List[types.Part] = []
            for fc in fcs:
                tname = fc.name
                targs = dict(fc.args or {})
                if event_cb:
                    event_cb({"type": "tool_start", "tool": tname, "args": targs})

                result = self._dispatch_tool(
                    conn=conn, auth=auth, scope=scope, collection_ids=collection_ids, tool_name=tname, raw_args=targs
                )
                tools_used.append(tname)
                tool_calls_log.append({"name": tname, "args": targs})
                tool_results_log.append({"name": tname, "result": {k: v for k, v in result.items() if k != "target_snapshot_hash"}})

                if event_cb:
                    event_cb({"type": "tool_done", "tool": tname})

                for s in result.get("sources") or []:
                    try:
                        cit = SourceCitation(**s)
                        sk = (cit.document_id, cit.page, cit.chunk_index)
                        if sk not in seen_src_keys:
                            seen_src_keys.add(sk)
                            sources_acc.append(cit)
                    except Exception:
                        continue

                for ir in result.get("invoice_refs") or []:
                    try:
                        ref = InvoiceRefSummary(**ir)
                        if ref.id not in seen_inv_ids:
                            seen_inv_ids.add(ref.id)
                            invoice_refs_acc.append(ref)
                    except Exception:
                        continue

                if result.get("referenced_invoice_ids"):
                    referenced_inv_ids = [int(x) for x in result["referenced_invoice_ids"]]
                    context["last_invoice_ids"] = referenced_inv_ids
                if result.get("referenced_document_ids"):
                    referenced_doc_ids = [str(x) for x in result["referenced_document_ids"]]
                    context["last_document_ids"] = referenced_doc_ids
                if tname in ("search_invoices", "calculate_total", "get_spending_by_vendor", "get_monthly_spending"):
                    saved_filters = {k: v for k, v in targs.items() if v is not None}
                    if saved_filters:
                        context["last_query_filters"] = saved_filters

                if (tname in INVOICE_WRITE_TOOLS or tname in KNOWLEDGE_WRITE_TOOLS) and result.get("can_confirm") is True:
                    staged_card = create_confirmation(
                        conn,
                        workspace_id=auth.workspace_id,
                        user_id=auth.user_id,
                        conversation_id=conv_id,
                        action=result["action"],
                        target_type=result["target_type"],
                        target_id=str(result["target_id"]),
                        target_label=result["target_label"],
                        target_snapshot_hash=result["target_snapshot_hash"],
                        reason=result.get("reason"),
                        ttl_seconds=self.settings.CONFIRMATION_TTL_SECONDS,
                    )

                safe_result = {k: v for k, v in result.items() if k != "target_snapshot_hash"}
                resp_parts.append(types.Part.from_function_response(name=tname, response={"result": safe_result}))

            contents.append(types.Content(role="user", parts=resp_parts))

        if not final_text:
            if staged_card is not None:
                final_text = f"Please confirm: execute **{staged_card.action}** on **{staged_card.target_label}**? (Yes/No)"
            elif tool_results_log:
                final_text = "I retrieved the workspace records but could not complete the summary. Please try rephrasing."
            else:
                final_text = "I could not generate a response right now. Please try again."

        if referenced_doc_ids:
            context["last_document_ids"] = referenced_doc_ids
        update_conversation_context(
            conn,
            conversation_id=conv_id,
            workspace_id=auth.workspace_id,
            context=context,
            title=self._auto_title(message) if is_new else None,
        )
        ver_mode = self._verification_mode(tools_used, staged_card is not None)
        append_message(
            conn,
            conversation_id=conv_id,
            workspace_id=auth.workspace_id,
            role="assistant",
            content=final_text,
            tool_calls=tool_calls_log or None,
            tool_results=tool_results_log or None,
            sources=[s.model_dump() for s in sources_acc] if sources_acc else None,
            invoice_refs=[r.model_dump() for r in invoice_refs_acc] if invoice_refs_acc else None,
            meta={"verification_mode": ver_mode},
        )
        return AssistantChatResponse(
            conversation_id=conv_id,
            title=self._auto_title(message) if is_new else title,
            response=final_text,
            requires_confirmation=staged_card is not None,
            pending_confirmation=staged_card,
            sources=sources_acc,
            invoice_refs=invoice_refs_acc,
            referenced_invoice_ids=referenced_inv_ids,
            tools_used=tools_used,
            suggested_followups=self._suggest_followups(tools_used, scope),
            verification_mode=ver_mode,
        )
