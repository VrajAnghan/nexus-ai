"""Centralized configuration for the unified NEXUS AI backend."""

from functools import lru_cache
from pathlib import Path
from typing import List

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
ENV_FILE = BACKEND_DIR / ".env"

load_dotenv(dotenv_path=ENV_FILE, override=False)


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "NEXUS AI"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = Field(default="development")

    # Google Gemini API
    GEMINI_API_KEY: str = Field(default="")
    GEMINI_MODEL: str = Field(default="gemini-3.5-flash-lite")
    GEMINI_INVOICE_MODEL: str = Field(default="gemini-3.5-flash-lite")
    GEMINI_EMBEDDING_MODEL: str = Field(default="gemini-embedding-001")
    GEMINI_TIMEOUT_SECONDS: int = Field(default=60, ge=5, le=300)

    # Security & Sessions
    SESSION_SECRET: str = Field(default="nexus-dev-ephemeral-change-in-production")
    SESSION_TTL_HOURS: int = Field(default=24, ge=1, le=720)
    COOKIE_SECURE: bool = Field(default=False)
    ALLOW_PUBLIC_REGISTRATION: bool = Field(default=True)
    SESSION_COOKIE_NAME: str = "nexus_session"

    # Persistence paths (relative paths resolve against BACKEND_DIR)
    DATABASE_PATH: str = Field(default="../../AI-Invoice-Reader/invoices.db")
    BACKUP_DIR: str = Field(default="../backups")
    INVOICE_UPLOAD_DIR: str = Field(default="../../AI-Invoice-Reader/uploads")
    KNOWLEDGE_UPLOAD_DIR: str = Field(
        default="../../knowledge-assistant/backend/data/uploads"
    )
    CHROMA_DB_DIR: str = Field(
        default="../../knowledge-assistant/backend/data/chroma_db"
    )
    CHROMA_COLLECTION_NAME: str = Field(default="knowledge_assistant_docs")
    AUTO_BACKUP_BEFORE_MIGRATION: bool = Field(default=True)

    # Upload limits
    MAX_INVOICE_FILE_SIZE_MB: int = Field(default=15, ge=1, le=50)
    MAX_DOC_FILE_SIZE_MB: int = Field(default=25, ge=1, le=100)
    INVOICE_ALLOWED_EXTENSIONS: tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png")
    DOC_ALLOWED_EXTENSIONS: tuple[str, ...] = (
        ".pdf",
        ".docx",
        ".txt",
        ".csv",
        ".xlsx",
    )

    # RAG settings
    CHUNK_SIZE: int = Field(default=800, ge=100, le=4000)
    CHUNK_OVERLAP: int = Field(default=150, ge=0, le=1000)
    TOP_K: int = Field(default=5, ge=1, le=20)
    SIMILARITY_THRESHOLD: float = Field(default=0.35, ge=0.0, le=1.0)

    # Assistant settings
    CONFIRMATION_TTL_SECONDS: int = Field(default=300, ge=30, le=3600)
    CHAT_HISTORY_LIMIT: int = Field(default=24, ge=4, le=100)

    # Rate limits (requests per window)
    RATE_LIMIT_AUTH_PER_MIN: int = Field(default=20, ge=5, le=300)
    RATE_LIMIT_API_PER_MIN: int = Field(default=240, ge=30, le=5000)
    RATE_LIMIT_AI_PER_MIN: int = Field(default=40, ge=5, le=500)

    # CORS
    CORS_ORIGINS: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
    )

    # Supabase Storage & State Persistence (optional)
    SUPABASE_URL: str = Field(default="")
    SUPABASE_SERVICE_ROLE_KEY: str = Field(default="")
    SUPABASE_FILES_BUCKET: str = Field(default="nexus-files")
    SUPABASE_STATE_BUCKET: str = Field(default="nexus-state")

    # Meeting Notes Microservice (faster-whisper + RAG)
    MEETING_SERVICE_URL: str = Field(default="")
    MEETING_SERVICE_KEY: str = Field(default="")

    def _resolve(self, raw: str | Path) -> Path:
        p = Path(raw)
        return p.resolve() if p.is_absolute() else (BACKEND_DIR / p).resolve()

    @property
    def db_full_path(self) -> Path:
        return self._resolve(self.DATABASE_PATH)

    @property
    def backup_dir_path(self) -> Path:
        return self._resolve(self.BACKUP_DIR)

    @property
    def invoice_upload_dir_path(self) -> Path:
        return self._resolve(self.INVOICE_UPLOAD_DIR)

    @property
    def knowledge_upload_dir_path(self) -> Path:
        return self._resolve(self.KNOWLEDGE_UPLOAD_DIR)

    @property
    def chroma_db_dir_path(self) -> Path:
        return self._resolve(self.CHROMA_DB_DIR)

    @property
    def max_invoice_size_bytes(self) -> int:
        return self.MAX_INVOICE_FILE_SIZE_MB * 1024 * 1024

    @property
    def max_doc_size_bytes(self) -> int:
        return self.MAX_DOC_FILE_SIZE_MB * 1024 * 1024

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def ensure_directories(self) -> None:
        self.db_full_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir_path.mkdir(parents=True, exist_ok=True)
        self.invoice_upload_dir_path.mkdir(parents=True, exist_ok=True)
        self.knowledge_upload_dir_path.mkdir(parents=True, exist_ok=True)
        self.chroma_db_dir_path.mkdir(parents=True, exist_ok=True)

    def is_api_key_configured(self) -> bool:
        key = (self.GEMINI_API_KEY or "").strip()
        return bool(key) and key not in ("your_api_key_here", "your_gemini_api_key_here")

    def is_supabase_configured(self) -> bool:
        return bool((self.SUPABASE_URL or "").strip() and (self.SUPABASE_SERVICE_ROLE_KEY or "").strip())


@lru_cache()
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
