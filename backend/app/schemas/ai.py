"""Unified AI Assistant conversation, tool, and confirmation schemas."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from app.schemas.knowledge import SourceCitation


class AssistantChatRequest(BaseModel):
    conversation_id: Optional[str] = Field(default=None, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)
    scope: Literal["unified", "invoice", "knowledge"] = "unified"
    collection_ids: Optional[List[int]] = None

    @field_validator("message")
    @classmethod
    def _clean_msg(cls, v: str) -> str:
        c = v.strip()
        if not c:
            raise ValueError("Message cannot be empty.")
        return c


class ConfirmationCard(BaseModel):
    confirmation_id: int
    action: Literal["approve_invoice", "reject_invoice", "delete_invoice", "delete_document"]
    target_type: Literal["invoice", "document"]
    target_id: str
    target_label: str
    reason: Optional[str] = None
    expires_at: str
    status: str = "pending"


class InvoiceRefSummary(BaseModel):
    id: int
    invoice_number: Optional[str] = None
    vendor_name: Optional[str] = None
    invoice_date: Optional[str] = None
    total_amount: Optional[float] = None
    status: str


class AssistantChatResponse(BaseModel):
    conversation_id: str
    title: str
    response: str
    requires_confirmation: bool = False
    pending_confirmation: Optional[ConfirmationCard] = None
    sources: List[SourceCitation] = Field(default_factory=list)
    invoice_refs: List[InvoiceRefSummary] = Field(default_factory=list)
    referenced_invoice_ids: List[int] = Field(default_factory=list)
    tools_used: List[str] = Field(default_factory=list)
    suggested_followups: List[str] = Field(default_factory=list)
    verification_mode: Literal["database", "documents", "hybrid", "clarification", "action"] = "hybrid"


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    scope: str
    message_count: int = 0
    last_message_preview: Optional[str] = None
    created_at: str
    updated_at: str


class ConversationMessageRecord(BaseModel):
    id: int
    conversation_id: str
    role: Literal["user", "assistant", "tool"]
    content: str
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_results: Optional[List[Dict[str, Any]]] = None
    sources: List[SourceCitation] = Field(default_factory=list)
    invoice_refs: List[InvoiceRefSummary] = Field(default_factory=list)
    feedback: Optional[Literal["up", "down"]] = None
    created_at: str


class ConversationDetailResponse(BaseModel):
    conversation_id: str
    title: str
    scope: str
    collection_ids: List[int] = Field(default_factory=list)
    messages: List[ConversationMessageRecord] = Field(default_factory=list)
    pending_confirmation: Optional[ConfirmationCard] = None
    last_context: Dict[str, Any] = Field(default_factory=dict)


class ConversationUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)


class ConfirmationResolveRequest(BaseModel):
    decision: Literal["confirm", "cancel"]


class MessageFeedbackRequest(BaseModel):
    feedback: Literal["up", "down"]
