"""Authentication, workspace, and user schemas."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class AuthStatusResponse(BaseModel):
    needs_setup: bool
    allow_registration: bool
    authenticated: bool


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    workspace_name: Optional[str] = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        return v.strip().lower()


class WorkspaceSummary(BaseModel):
    id: int
    name: str
    slug: str
    currency: str
    role: Literal["Admin", "Manager", "Member"]


class UserProfile(BaseModel):
    id: int
    email: str
    full_name: str
    role: Literal["Admin", "Manager", "Member"]
    workspace_id: int
    workspace_name: str
    workspace_slug: str
    currency: str
    workspaces: List[WorkspaceSummary] = Field(default_factory=list)


class AuthResponse(BaseModel):
    success: bool = True
    token: str
    expires_at: str
    user: UserProfile


class SwitchWorkspaceRequest(BaseModel):
    workspace_id: int = Field(..., ge=1)


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    currency: str = Field(default="INR", min_length=3, max_length=5)
