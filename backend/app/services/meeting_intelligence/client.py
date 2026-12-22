"""HTTP client for communicating with the external Meeting Notes microservice (Whisper + RAG)."""

import logging
from pathlib import Path
import time
from typing import Any, Dict, List

import httpx

from app.core.config import Settings

logger = logging.getLogger("nexus.meeting_intelligence.client")


class MeetingMicroserviceError(Exception):
    """Raised when the external meeting notes microservice returns an error or is unreachable."""


def is_meeting_service_configured(settings: Settings) -> bool:
    """Return True when MEETING_SERVICE_URL is set."""
    return bool((settings.MEETING_SERVICE_URL or "").strip())


def _headers(settings: Settings) -> Dict[str, str]:
    key = (settings.MEETING_SERVICE_KEY or "").strip()
    return {"X-Service-Key": key} if key else {}


def _base_url(settings: Settings) -> str:
    return settings.MEETING_SERVICE_URL.strip().rstrip("/")


def submit_and_process_audio(
    settings: Settings,
    audio_path: Path,
    title: str,
    poll_interval_seconds: float = 2.0,
    timeout_seconds: float = 600.0,
) -> Dict[str, Any]:
    """
    Upload an audio file to the meeting-notes-assistant microservice,
    poll until background processing completes, and return:
    {duration, segments, summary, decisions, action_items}.
    """
    base = _base_url(settings)
    hdrs = _headers(settings)

    try:
        with httpx.Client(timeout=60.0) as client:
            with audio_path.open("rb") as f:
                upload_resp = client.post(
                    f"{base}/api/meetings/upload",
                    headers=hdrs,
                    data={"title": title},
                    files={"file": (audio_path.name, f, "application/octet-stream")},
                )
            if upload_resp.status_code >= 400:
                raise MeetingMicroserviceError(
                    f"Microservice upload rejected ({upload_resp.status_code}): {upload_resp.text[:300]}"
                )
            upload_data = upload_resp.json()
            remote_id = upload_data["meeting_id"]
            duration = upload_data.get("duration")

            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                status_resp = client.get(f"{base}/api/meetings/{remote_id}/status", headers=hdrs)
                if status_resp.status_code >= 400:
                    raise MeetingMicroserviceError(
                        f"Status check failed ({status_resp.status_code}): {status_resp.text[:200]}"
                    )
                st = status_resp.json()
                if st.get("status") == "completed":
                    break
                if st.get("status") == "failed":
                    raise MeetingMicroserviceError(st.get("error_message") or "Microservice processing failed.")
                time.sleep(poll_interval_seconds)
            else:
                raise MeetingMicroserviceError("Timed out waiting for meeting transcription microservice.")

            tx_resp = client.get(f"{base}/api/meetings/{remote_id}/transcript", headers=hdrs)
            notes_resp = client.get(f"{base}/api/meetings/{remote_id}/notes", headers=hdrs)
            if tx_resp.status_code >= 400 or notes_resp.status_code >= 400:
                raise MeetingMicroserviceError("Failed fetching completed transcript or notes from microservice.")

            segments: List[Dict[str, Any]] = tx_resp.json().get("segments", [])
            notes = notes_resp.json()
            return {
                "duration_seconds": duration,
                "segments": segments,
                "summary": notes.get("summary", []),
                "decisions": notes.get("decisions", []),
                "action_items": notes.get("action_items", []),
            }
    except MeetingMicroserviceError:
        raise
    except httpx.RequestError as exc:
        raise MeetingMicroserviceError(f"Could not reach meeting microservice: {exc}") from exc


def ask_meeting_service(settings: Settings, question: str, top_k: int = 5) -> Dict[str, Any]:
    """Query the meeting-notes-assistant RAG /api/ask endpoint."""
    base = _base_url(settings)
    try:
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                f"{base}/api/ask",
                headers=_headers(settings),
                json={"question": question, "top_k": top_k},
            )
            if resp.status_code >= 400:
                raise MeetingMicroserviceError(f"Microservice ask failed ({resp.status_code}): {resp.text[:200]}")
            return resp.json()
    except MeetingMicroserviceError:
        raise
    except httpx.RequestError as exc:
        raise MeetingMicroserviceError(f"Could not reach meeting microservice: {exc}") from exc
