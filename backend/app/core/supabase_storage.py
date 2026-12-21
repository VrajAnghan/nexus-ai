"""Supabase Storage persistence for NEXUS AI state (SQLite + ChromaDB) and uploaded files."""

from __future__ import annotations

import logging
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

from app.core.config import Settings, get_settings

logger = logging.getLogger("nexus.supabase")

_sync_lock = threading.Lock()
_sync_timer: Optional[threading.Timer] = None


def _storage_url(settings: Settings, bucket: str, object_key: str) -> str:
    base = settings.SUPABASE_URL.rstrip("/")
    encoded_key = urllib.parse.quote(object_key.lstrip("/"), safe="/")
    return f"{base}/storage/v1/object/{bucket}/{encoded_key}"


def _headers(settings: Settings, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    h = {
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    }
    if extra:
        h.update(extra)
    return h


def upload_object(
    bucket: str,
    object_key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    settings: Optional[Settings] = None,
) -> bool:
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return False
    url = _storage_url(s, bucket, object_key)
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers=_headers(s, {"Content-Type": content_type, "x-upsert": "true"}),
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        logger.warning("Supabase upload failed (%s/%s, %s): %s", bucket, object_key, exc.code, body[:200])
        return False
    except Exception as exc:
        logger.warning("Supabase upload error (%s/%s): %s", bucket, object_key, exc)
        return False


def download_object(
    bucket: str,
    object_key: str,
    settings: Optional[Settings] = None,
) -> Optional[bytes]:
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return None
    url = _storage_url(s, bucket, object_key)
    req = urllib.request.Request(url, method="GET", headers=_headers(s))
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if 200 <= resp.status < 300:
                return resp.read()
            return None
    except urllib.error.HTTPError as exc:
        if exc.code not in (400, 404):
            logger.warning("Supabase download failed (%s/%s, %s)", bucket, object_key, exc.code)
        return None
    except Exception as exc:
        logger.warning("Supabase download error (%s/%s): %s", bucket, object_key, exc)
        return None


def ensure_local_file(local_path: Path, object_key: str, settings: Optional[Settings] = None) -> bool:
    if local_path.exists() and local_path.is_file():
        return True
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return False
    data = download_object(s.SUPABASE_FILES_BUCKET, object_key, settings=s)
    if data is None:
        return False
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(data)
    return True


def restore_state_from_supabase(settings: Optional[Settings] = None) -> None:
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return

    if not s.db_full_path.exists():
        db_bytes = download_object(s.SUPABASE_STATE_BUCKET, "nexus.db", settings=s)
        if db_bytes:
            s.db_full_path.parent.mkdir(parents=True, exist_ok=True)
            s.db_full_path.write_bytes(db_bytes)
            logger.info("Restored SQLite database from Supabase (%d bytes).", len(db_bytes))

    chroma_dir = s.chroma_db_dir_path
    has_chroma = chroma_dir.exists() and any(chroma_dir.iterdir())
    if not has_chroma:
        tar_bytes = download_object(s.SUPABASE_STATE_BUCKET, "chroma_db.tar.gz", settings=s)
        if tar_bytes:
            chroma_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
                tmp.write(tar_bytes)
                tmp_path = Path(tmp.name)
            try:
                with tarfile.open(tmp_path, "r:gz") as tar:
                    tar.extractall(path=chroma_dir, filter="data")
                logger.info("Restored ChromaDB vectors from Supabase (%d bytes).", len(tar_bytes))
            except Exception as exc:
                logger.warning("Failed extracting ChromaDB snapshot from Supabase: %s", exc)
            finally:
                tmp_path.unlink(missing_ok=True)


def sync_state_to_supabase(settings: Optional[Settings] = None) -> None:
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return

    with _sync_lock:
        if s.db_full_path.exists():
            with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
                tmp_db = Path(tmp.name)
            try:
                src = sqlite3.connect(str(s.db_full_path), timeout=15.0)
                dst = sqlite3.connect(str(tmp_db))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                    src.close()
                upload_object(
                    s.SUPABASE_STATE_BUCKET,
                    "nexus.db",
                    tmp_db.read_bytes(),
                    content_type="application/x-sqlite3",
                    settings=s,
                )
            except Exception as exc:
                logger.warning("SQLite snapshot sync to Supabase failed: %s", exc)
            finally:
                tmp_db.unlink(missing_ok=True)

        chroma_dir = s.chroma_db_dir_path
        if chroma_dir.exists() and any(chroma_dir.iterdir()):
            with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
                tmp_tar = Path(tmp.name)
            try:
                with tarfile.open(tmp_tar, "w:gz") as tar:
                    for item in chroma_dir.iterdir():
                        tar.add(item, arcname=item.name)
                upload_object(
                    s.SUPABASE_STATE_BUCKET,
                    "chroma_db.tar.gz",
                    tmp_tar.read_bytes(),
                    content_type="application/gzip",
                    settings=s,
                )
            except Exception as exc:
                logger.warning("ChromaDB snapshot sync to Supabase failed: %s", exc)
            finally:
                tmp_tar.unlink(missing_ok=True)


def schedule_state_sync(settings: Optional[Settings] = None, delay_seconds: float = 1.5) -> None:
    global _sync_timer
    s = settings or get_settings()
    if not s.is_supabase_configured():
        return
    with _sync_lock:
        if _sync_timer is not None:
            _sync_timer.cancel()
        _sync_timer = threading.Timer(delay_seconds, sync_state_to_supabase, kwargs={"settings": s})
        _sync_timer.daemon = True
        _sync_timer.start()
