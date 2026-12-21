"""NEXUS AI FastAPI Application Factory."""

from contextlib import asynccontextmanager
import logging

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import legacy
from app.api.deps import get_vector_store
from app.api.v1 import (
    admin,
    analytics,
    assistant,
    auth,
    collections,
    documents_intel,
    emails,
    exports,
    finance,
    health,
    integrations,
    invoices,
    knowledge,
    meetings,
    notifications,
    overview,
    reports,
    risks,
    search,
    vendors,
    workflows,
)
from app.core.config import get_settings
from app.core.events import register_event_handler
from app.core.logging import configure_logging
from app.core.supabase_storage import (
    restore_state_from_supabase,
    schedule_state_sync,
    sync_state_to_supabase,
)
from app.services.notification.service import handle_notification_event
from app.services.workflow_automation.service import handle_workflow_event
from app.core.rate_limit import client_ip, rate_limiter
from app.database.connection import get_connection
from app.database.migrations import run_migrations
from app.database.repositories.knowledge import get_or_create_default_collection
from app.database.repositories.users import get_default_workspace

logger = logging.getLogger("nexus.main")


def _bootstrap_database_and_vectors() -> None:
    register_event_handler(handle_workflow_event)
    register_event_handler(handle_notification_event)
    settings = get_settings()
    settings.ensure_directories()
    restore_state_from_supabase(settings)
    applied = run_migrations(
        db_path=settings.db_full_path,
        backup_dir=settings.backup_dir_path,
        auto_backup=settings.AUTO_BACKUP_BEFORE_MIGRATION,
    )
    if applied:
        logger.info("Applied migrations: %s", applied)

    # Sync pre-existing ChromaDB documents into SQLite metadata (zero re-embedding)
    conn = get_connection(settings.db_full_path)
    try:
        ws = get_default_workspace(conn)
        default_col_id = get_or_create_default_collection(conn, int(ws["id"]))
        vs = get_vector_store()
        vs.sync_legacy_documents_to_db(
            conn,
            default_workspace_id=int(ws["id"]),
            default_collection_id=default_col_id,
        )
    except Exception as exc:
        logger.warning("Startup vector sync warning: %s", exc)
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    _bootstrap_database_and_vectors()
    yield
    sync_state_to_supabase(get_settings())


def create_app(skip_bootstrap: bool = False) -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.APP_NAME} — Unified AI Business Workspace",
        version=settings.APP_VERSION,
        description=(
            "Unified AI Invoice Intelligence + Knowledge RAG platform powered by "
            "FastAPI, Google Gemini, SQLite, and ChromaDB."
        ),
        lifespan=None if skip_bootstrap else lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_rate_limit(request: Request, call_next):
        path = request.url.path
        # Global generous rate limit (skip health checks & OPTIONS)
        if request.method != "OPTIONS" and path not in ("/health", "/api/v1/health"):
            ip = client_ip(request)
            try:
                if "/assistant/chat" in path or path.endswith("/ask") or "/ask/stream" in path:
                    rate_limiter.check(f"ai:{ip}", settings.RATE_LIMIT_AI_PER_MIN)
                else:
                    rate_limiter.check(f"api:{ip}", settings.RATE_LIMIT_API_PER_MIN)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"success": False, "error": exc.detail, "detail": exc.detail})

        response = await call_next(request)
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and response.status_code < 400:
            schedule_state_sync(settings)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Allow same-origin framing for PDF previews served via object/iframe
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        msg = "Invalid request payload."
        if errs:
            raw = str(errs[0].get("msg", msg))
            msg = raw[len("Value error, "):] if raw.startswith("Value error, ") else raw
        return JSONResponse(status_code=422, content={"success": False, "error": msg, "detail": msg})

    @app.exception_handler(HTTPException)
    async def http_handler(request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(status_code=exc.status_code, content={"success": False, "error": detail, "detail": detail})

    # Root & Health
    @app.get("/", include_in_schema=False)
    def root():
        return {"service": settings.APP_NAME, "version": settings.APP_VERSION, "docs": "/docs", "api": "/api/v1"}

    app.include_router(health.router)

    # Primary Versioned API
    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(health.router)
    api_v1.include_router(auth.router)
    api_v1.include_router(overview.router)
    api_v1.include_router(invoices.router)
    api_v1.include_router(analytics.router)
    api_v1.include_router(exports.router)
    api_v1.include_router(knowledge.router)
    api_v1.include_router(collections.router)
    api_v1.include_router(assistant.router)
    api_v1.include_router(admin.router)
    api_v1.include_router(finance.router)
    api_v1.include_router(vendors.router)
    api_v1.include_router(reports.router)
    api_v1.include_router(search.router)
    api_v1.include_router(documents_intel.router)
    api_v1.include_router(workflows.router)
    api_v1.include_router(notifications.router)
    api_v1.include_router(risks.router)
    api_v1.include_router(emails.router)
    api_v1.include_router(meetings.router)
    api_v1.include_router(integrations.router)
    app.include_router(api_v1)

    # Backward-compatible authenticated legacy aliases
    app.include_router(legacy.router)

    return app


app = create_app()
