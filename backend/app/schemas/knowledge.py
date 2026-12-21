"""Knowledge collections, document management, processing jobs, and RAG schemas."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    color: str = Field(default="#38BDF8", max_length=20)

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        c = v.strip()
        if not c:
            raise ValueError("Collection name cannot be empty.")
        return c


class CollectionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    color: Optional[str] = Field(default=None, max_length=20)


class CollectionRecord(BaseModel):
    id: int
    workspace_id: int
    name: str
    description: str
    color: str
    document_count: int = 0
    indexed_count: int = 0
    created_at: str
    updated_at: str


class DocumentRecord(BaseModel):
    id: str
    workspace_id: int
    collection_id: Optional[int] = None
    collection_name: Optional[str] = None
    filename: str
    original_filename: str
    file_type: str
    file_size: int
    file_hash: Optional[str] = None
    has_file: bool = False
    status: Literal["processing", "indexed", "failed"]
    error_message: Optional[str] = None
    chunks_count: int = 0
    page_count: Optional[int] = None
    version: int = 1
    uploaded_at: str
    updated_at: str
    indexed_at: Optional[str] = None


class DocumentUpdateRequest(BaseModel):
    filename: Optional[str] = Field(default=None, min_length=1, max_length=255)
    collection_id: Optional[int] = None


class DocumentChunkRecord(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    page_number: Optional[int] = None
    chunk_index: int
    token_count: int = 0
    text: str


class DocumentJobRecord(BaseModel):
    id: str
    document_id: str
    job_type: Literal["ingest", "reindex"]
    status: Literal["queued", "running", "completed", "failed"]
    stage: str
    progress: int
    attempts: int
    error_message: Optional[str] = None
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None


class KnowledgeUploadItem(BaseModel):
    success: bool
    document_id: Optional[str] = None
    job_id: Optional[str] = None
    filename: str
    file_size: int = 0
    chunks_created: int = 0
    status: Literal["processing", "indexed", "failed"] = "processing"
    duplicate: bool = False
    message: str


class KnowledgeUploadResponse(BaseModel):
    success: bool
    message: str
    results: List[KnowledgeUploadItem] = Field(default_factory=list)


class SourceCitation(BaseModel):
    document_id: str
    document_name: str
    collection_id: Optional[int] = None
    page: Optional[int] = None
    chunk_index: Optional[int] = None
    chunk_id: Optional[str] = None
    excerpt: str = ""
    similarity_score: Optional[float] = None


class AskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    collection_ids: Optional[List[int]] = None
    document_ids: Optional[List[str]] = None
    top_k: Optional[int] = Field(default=None, ge=1, le=20)
    conversation_id: Optional[str] = Field(default=None, max_length=128)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, v: str) -> str:
        c = v.strip()
        if not c:
            raise ValueError("Query cannot be empty.")
        return c


class TokenUsage(BaseModel):
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class AskResponse(BaseModel):
    success: bool = True
    answer: str
    sources: List[SourceCitation] = Field(default_factory=list)
    grounded: bool = True
    cached: bool = False
    conversation_id: Optional[str] = None
    token_usage: Optional[TokenUsage] = None
