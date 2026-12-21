"""Administration, team member, audit log, and workspace settings schemas."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class MemberRecord(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: Literal["Admin", "Manager", "Member"]
    is_active: bool
    joined_at: str


class AddMemberRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    full_name: str = Field(..., min_length=2, max_length=120)
    password: Optional[str] = Field(
        default=None,
        min_length=8,
        max_length=128,
        description="Required when creating a brand-new user account.",
    )
    role: Literal["Admin", "Manager", "Member"] = "Member"

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        return v.strip().lower()


class UpdateMemberRoleRequest(BaseModel):
    role: Literal["Admin", "Manager", "Member"]


class WorkspaceSettingsRecord(BaseModel):
    workspace_id: int
    company_name: str
    default_currency: str
    gst_enabled: bool
    chunk_size: int
    chunk_overlap: int
    top_k: int
    similarity_threshold: float
    confirmation_ttl_seconds: int
    updated_at: str


class WorkspaceSettingsUpdateRequest(BaseModel):
    company_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    default_currency: Optional[str] = Field(default=None, min_length=3, max_length=5)
    gst_enabled: Optional[bool] = None
    chunk_size: Optional[int] = Field(default=None, ge=100, le=4000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=1000)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confirmation_ttl_seconds: Optional[int] = Field(default=None, ge=30, le=3600)


class AuditLogListResponse(BaseModel):
    items: List[dict]
    total: int
    page: int
    page_size: int
