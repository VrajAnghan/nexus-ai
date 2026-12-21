"""Live integrations health & non-secret workspace configuration API routes."""

import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import get_vector_store
from app.core.config import Settings, get_settings
from app.core.security import AuthContext, get_current_auth, require_role, utc_now_iso
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.email_intelligence.service import get_smtp_status
from app.services.knowledge.vector_store import VectorStore, VectorStoreError

router = APIRouter(prefix="/integrations", tags=["Integrations"])

PROVIDER_ORDER = (
    "gemini",
    "chromadb",
    "sqlite",
    "email_smtp",
    "imap_sync",
    "audio_transcription",
)
ALLOWED_PROVIDERS = set(PROVIDER_ORDER)

_SECRET_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|private[_-]?key|credential|auth[_-]?header)",
    re.IGNORECASE,
)


class IntegrationUpdateRequest(BaseModel):
    is_enabled: bool
    config: Optional[Dict[str, Any]] = Field(default=None)


def _contains_secret_key(obj: Any) -> Optional[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _SECRET_KEY_RE.search(str(k)):
                return str(k)
            found = _contains_secret_key(v)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _contains_secret_key(item)
            if found:
                return found
    return None


def _sanitize_config(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            str(k): _sanitize_config(v)
            for k, v in obj.items()
            if not _SECRET_KEY_RE.search(str(k))
        }
    if isinstance(obj, list):
        return [_sanitize_config(x) for x in obj]
    return obj


def _safe_json_loads(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return _sanitize_config(data) if isinstance(data, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _probe_live_integrations(
    conn: sqlite3.Connection,
    settings: Settings,
    vector_store: VectorStore,
    workspace_id: int,
) -> Dict[str, Dict[str, Any]]:
    # 1. SQLite live check
    sqlite_status = "connected"
    sqlite_details: Dict[str, Any] = {"engine": "sqlite3", "database_file": settings.db_full_path.name}
    try:
        table_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM sqlite_master WHERE type='table'").fetchone()["c"]
        )
        journal = conn.execute("PRAGMA journal_mode;").fetchone()
        sqlite_details["table_count"] = table_count
        sqlite_details["journal_mode"] = str(journal[0]) if journal else "unknown"
    except sqlite3.Error as exc:
        sqlite_status = "error"
        sqlite_details["error"] = str(exc)

    # 2. ChromaDB live check
    chroma_status = "connected"
    chroma_details: Dict[str, Any] = {"collection_name": settings.CHROMA_COLLECTION_NAME}
    try:
        chroma_details["chunks_count"] = int(vector_store.count_chunks())
    except VectorStoreError as exc:
        chroma_status = "error"
        chroma_details["error"] = exc.message

    # 3. Gemini API config check (never exposes key value)
    gemini_ready = settings.is_api_key_configured()
    gemini_status = "connected" if gemini_ready else "not_configured"
    gemini_details: Dict[str, Any] = {
        "configured": gemini_ready,
        "model": settings.GEMINI_MODEL,
        "embedding_model": settings.GEMINI_EMBEDDING_MODEL,
        "env_var": "GEMINI_API_KEY",
    }

    # 4. SMTP env config check (boolean flags only, never exposes passwords)
    smtp = get_smtp_status()
    if smtp["configured"]:
        smtp_status = "connected"
    elif smtp["host_set"] or smtp["user_set"]:
        smtp_status = "partial"
    else:
        smtp_status = "not_configured"
    smtp_details: Dict[str, Any] = {
        "configured": smtp["configured"],
        "host_set": smtp["host_set"],
        "user_set": smtp["user_set"],
        "password_set": smtp["password_set"],
        "from_address_set": smtp["from_address_set"],
        "port": smtp["port"],
        "required_env_vars": ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"],
    }

    # 5. IMAP sync env + authorized accounts count
    imap_host_set = bool((os.getenv("IMAP_HOST") or "").strip())
    imap_user_set = bool((os.getenv("IMAP_USER") or "").strip())
    imap_pass_set = bool((os.getenv("IMAP_PASSWORD") or os.getenv("IMAP_PASS") or "").strip())
    acct_count = 0
    try:
        acct_count = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM email_accounts WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()["c"]
        )
    except sqlite3.Error:
        acct_count = 0
    if imap_host_set and imap_user_set and imap_pass_set:
        imap_status = "connected"
    elif acct_count > 0:
        imap_status = "authorized_manual"
    else:
        imap_status = "not_configured"
    imap_details: Dict[str, Any] = {
        "configured": bool(imap_host_set and imap_user_set and imap_pass_set),
        "host_set": imap_host_set,
        "user_set": imap_user_set,
        "password_set": imap_pass_set,
        "authorized_accounts": acct_count,
        "required_env_vars": ["IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"],
    }

    # 6. Audio transcription (Gemini multimodal)
    audio_status = "connected" if gemini_ready else "not_configured"
    audio_details: Dict[str, Any] = {
        "configured": gemini_ready,
        "engine": "gemini-multimodal",
        "model": settings.GEMINI_MODEL,
        "supported_formats": [".mp3", ".wav", ".m4a", ".ogg", ".webm"],
        "max_upload_mb": 25,
    }

    return {
        "gemini": {
            "provider": "gemini",
            "label": "Google Gemini AI",
            "category": "ai",
            "default_enabled": gemini_ready,
            "live_status": gemini_status,
            "details": gemini_details,
        },
        "chromadb": {
            "provider": "chromadb",
            "label": "ChromaDB Vector Store",
            "category": "knowledge",
            "default_enabled": True,
            "live_status": chroma_status,
            "details": chroma_details,
        },
        "sqlite": {
            "provider": "sqlite",
            "label": "SQLite Database",
            "category": "storage",
            "default_enabled": True,
            "live_status": sqlite_status,
            "details": sqlite_details,
        },
        "email_smtp": {
            "provider": "email_smtp",
            "label": "Outbound SMTP Email",
            "category": "email",
            "default_enabled": smtp["configured"],
            "live_status": smtp_status,
            "details": smtp_details,
        },
        "imap_sync": {
            "provider": "imap_sync",
            "label": "Inbound IMAP Email Sync",
            "category": "email",
            "default_enabled": imap_status != "not_configured",
            "live_status": imap_status,
            "details": imap_details,
        },
        "audio_transcription": {
            "provider": "audio_transcription",
            "label": "Meeting Audio Transcription",
            "category": "meetings",
            "default_enabled": gemini_ready,
            "live_status": audio_status,
            "details": audio_details,
        },
    }


def _merge_with_db_overrides(
    conn: sqlite3.Connection,
    workspace_id: int,
    probed: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT provider, is_enabled, config_json, status, updated_at FROM integrations_config WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    overrides = {str(r["provider"]): r for r in rows}

    results: List[Dict[str, Any]] = []
    for key in PROVIDER_ORDER:
        live = probed[key]
        ov = overrides.get(key)
        is_enabled = bool(ov["is_enabled"]) if ov is not None else bool(live["default_enabled"])
        config = _safe_json_loads(ov["config_json"]) if ov is not None else {}
        updated_at = ov["updated_at"] if ov is not None else None
        results.append(
            {
                "provider": live["provider"],
                "label": live["label"],
                "category": live["category"],
                "status": live["live_status"],
                "is_enabled": is_enabled,
                "configured": bool(live["details"].get("configured", live["live_status"] == "connected")),
                "config": config,
                "details": live["details"],
                "updated_at": updated_at,
            }
        )
    return results


@router.get("")
def list_integrations(
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
) -> List[Dict[str, Any]]:
    probed = _probe_live_integrations(conn, settings, vector_store, auth.workspace_id)
    return _merge_with_db_overrides(conn, auth.workspace_id, probed)


@router.patch("/{provider}")
def update_integration(
    provider: str,
    payload: IntegrationUpdateRequest,
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
    vector_store: VectorStore = Depends(get_vector_store),
) -> Dict[str, Any]:
    prov = (provider or "").strip().lower()
    if prov not in ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown integration provider '{provider}'. Allowed: {', '.join(PROVIDER_ORDER)}.",
        )

    cfg = payload.config if payload.config is not None else {}
    secret_key = _contains_secret_key(cfg)
    if secret_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Sensitive field '{secret_key}' cannot be stored in SQLite. "
                "Configure secrets via environment variables instead."
            ),
        )

    probed = _probe_live_integrations(conn, settings, vector_store, auth.workspace_id)
    live_status = probed[prov]["live_status"]
    now = utc_now_iso()

    conn.execute(
        """
        INSERT INTO integrations_config (workspace_id, provider, is_enabled, config_json, status, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(workspace_id, provider) DO UPDATE SET
            is_enabled = excluded.is_enabled,
            config_json = excluded.config_json,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (
            auth.workspace_id,
            prov,
            1 if payload.is_enabled else 0,
            json.dumps(_sanitize_config(cfg), ensure_ascii=False),
            live_status,
            now,
        ),
    )
    conn.commit()

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="integrations",
        action="integration.updated",
        entity_type="integration",
        entity_id=prov,
        summary=f"Updated integration '{prov}' (enabled={payload.is_enabled}).",
        details={"is_enabled": payload.is_enabled, "config_keys": sorted(cfg.keys())},
    )

    merged = _merge_with_db_overrides(conn, auth.workspace_id, probed)
    for item in merged:
        if item["provider"] == prov:
            return item
    raise HTTPException(status_code=500, detail="Failed to reload updated integration.")
