"""Meeting Intelligence service: transcript/audio ingestion, speaker-aware analysis, task conversion, and Knowledge publishing."""

from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid

from app.core.config import Settings
from app.core.events import emit_event
from app.core.gemini_helper import generate_json, transcribe_audio_bytes
from app.core.security import AuthContext, utc_now_iso
from app.database.connection import get_connection
from app.services.meeting_intelligence.client import (
    MeetingMicroserviceError,
    is_meeting_service_configured,
    submit_and_process_audio,
)
from app.database.repositories.audit import log_audit_event
from app.database.repositories.knowledge import (
    create_collection,
    create_document,
    get_document_by_id,
    update_document_status,
)
from app.database.repositories.users import get_workspace_settings
from app.services.knowledge.chunking import chunk_pages
from app.services.knowledge.document_processor import ExtractedPage
from app.services.knowledge.embedding_service import EmbeddingService, EmbeddingServiceError
from app.services.knowledge.rag_pipeline import RAGPipeline
from app.services.knowledge.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger("nexus.meeting_intelligence")

MAX_MEETING_UPLOAD_BYTES = 25 * 1024 * 1024
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".webm"}
TEXT_EXTENSIONS = {".txt", ".vtt", ".srt", ".md"}
ALLOWED_MEETING_EXTENSIONS = AUDIO_EXTENSIONS | TEXT_EXTENSIONS

AUDIO_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".webm": "audio/webm",
}

TEXT_MIME_MAP = {
    ".txt": "text/plain",
    ".vtt": "text/vtt",
    ".srt": "application/x-subrip",
    ".md": "text/markdown",
}

VALID_PRIORITIES = {"low", "medium", "high", "critical"}

_IGNORED_SPEAKER_LABELS = {
    "todo", "action", "action item", "ai", "decision", "note", "notes",
    "summary", "agenda", "date", "time", "title", "topic", "participants",
    "attendees", "http", "https", "deadline", "due", "next steps", "follow up",
}

_SPEAKER_LINE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 ._\-]{0,30}):\s+(.+)$")
_VTT_TS_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}")
_DATE_ISO_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DATE_DMY_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")


class MeetingServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _safe_json_loads(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _meetings_upload_dir(settings: Settings) -> Path:
    dest = settings.knowledge_upload_dir_path.parent / "meeting_uploads"
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _safe_filename(name: str, fallback: str = "recording") -> str:
    base = Path(name or fallback).name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip()
    return cleaned or fallback


def _normalize_participants(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    elif isinstance(raw, list):
        parts = [str(p).strip() for p in raw if str(p).strip()]
    else:
        return []
    seen: set[str] = set()
    out: List[str] = []
    for p in parts:
        key = p.lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _decode_text_bytes(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    raise MeetingServiceError("Unable to decode transcript file text encoding.", status_code=400)


def _parse_vtt_or_srt(raw_text: str) -> Tuple[str, List[Dict[str, Any]]]:
    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    transcript_lines: List[str] = []
    segments: List[Dict[str, Any]] = []
    current_ts: Optional[str] = None

    for line in lines:
        s = line.strip()
        if not s or s.upper() == "WEBVTT" or s.startswith("NOTE "):
            continue
        if re.fullmatch(r"\d+", s):
            continue
        if _VTT_TS_RE.match(s):
            current_ts = s.split("-->", 1)[0].strip().replace(",", ".")
            continue
        # Parse WebVTT voice tags like <v Alice>Hello</v>
        voice_match = re.match(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$", s, flags=re.IGNORECASE)
        if voice_match:
            speaker = voice_match.group(1).strip()
            text = re.sub(r"<[^>]+>", "", voice_match.group(2)).strip()
            if text:
                transcript_lines.append(f"{speaker}: {text}")
                segments.append({"speaker": speaker, "text": text, "timestamp": current_ts})
            continue
        cleaned = re.sub(r"<[^>]+>", "", s).strip()
        if not cleaned:
            continue
        sp_match = _SPEAKER_LINE_RE.match(cleaned)
        if sp_match and sp_match.group(1).strip().lower() not in _IGNORED_SPEAKER_LABELS:
            speaker = sp_match.group(1).strip()
            text = sp_match.group(2).strip()
            transcript_lines.append(f"{speaker}: {text}")
            segments.append({"speaker": speaker, "text": text, "timestamp": current_ts})
        else:
            transcript_lines.append(cleaned)
            segments.append({"speaker": "Speaker", "text": cleaned, "timestamp": current_ts})

    return "\n".join(transcript_lines).strip(), segments


def _extract_date_from_line(text: str) -> Optional[str]:
    m = _DATE_ISO_RE.search(text)
    if m:
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d")
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass
    m2 = _DATE_DMY_RE.search(text)
    if m2:
        d, mo, y = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if mo > 12 and d <= 12:
            d, mo = mo, d
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            pass
    # Natural-language deadlines (e.g. "by Wednesday 6:00 p.m.", "by Friday", "tomorrow", "by 22 December")
    nl_match = re.search(
        r"\b(?:by|before|on|until|due(?:\s+by|\s+on)?)\s+"
        r"((?:today|tomorrow|eod|end\s+of\s+day|next\s+\w+|"
        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
        r"\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)"
        r"(?:\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?|am|pm)?)?)",
        text,
        re.IGNORECASE,
    )
    if nl_match:
        return nl_match.group(1).strip().rstrip(".,;")
    standalone = re.search(r"\b(today|tomorrow|eod)\b", text, re.IGNORECASE)
    if standalone:
        return standalone.group(1)
    return None


def _extract_speaker_segments(transcript_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    segments: List[Dict[str, Any]] = []
    speakers: List[str] = []
    seen_speakers: set[str] = set()

    for raw_line in transcript_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _SPEAKER_LINE_RE.match(line)
        if m:
            label = m.group(1).strip()
            if label.lower() not in _IGNORED_SPEAKER_LABELS and not re.match(r"^\d", label):
                text = m.group(2).strip()
                segments.append({"speaker": label, "text": text, "timestamp": None})
                if label.lower() not in seen_speakers:
                    seen_speakers.add(label.lower())
                    speakers.append(label)
                continue
        if segments and segments[-1]["speaker"] != "Transcript":
            segments[-1]["text"] = f"{segments[-1]['text']} {line}".strip()
        else:
            segments.append({"speaker": "Transcript", "text": line, "timestamp": None})
    return segments, speakers


def _detect_priority(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("urgent", "asap", "critical", "blocker", "immediately")):
        return "critical"
    if any(k in low for k in ("high priority", "important", "deadline", "eod", "tomorrow", "overdue")):
        return "high"
    if any(k in low for k in ("optional", "low priority", "nice to have", "when possible", "someday")):
        return "low"
    return "medium"


def _heuristic_analyze(
    transcript_text: str, existing_participants: List[str]
) -> Dict[str, Any]:
    segments, detected_speakers = _extract_speaker_segments(transcript_text)
    participants = _normalize_participants(existing_participants + detected_speakers)

    decisions: List[str] = []
    action_items: List[Dict[str, Any]] = []
    seen_actions: set[str] = set()
    seen_decisions: set[str] = set()

    for raw_line in transcript_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        speaker: Optional[str] = None
        content = line
        sp_match = _SPEAKER_LINE_RE.match(line)
        if sp_match and sp_match.group(1).strip().lower() not in _IGNORED_SPEAKER_LABELS:
            speaker = sp_match.group(1).strip()
            content = sp_match.group(2).strip()

        # Decisions
        if re.search(
            r"\b(decided|decision:|agreed(?:\s+to)?|approved|concluded|finalized|signed off|we will go with|confirmed that)\b",
            content,
            re.IGNORECASE,
        ):
            clean_dec = re.sub(r"^decision\s*:\s*", "", content, flags=re.IGNORECASE).strip()
            norm_d = clean_dec.lower()
            if clean_dec and norm_d not in seen_decisions and len(decisions) < 12:
                seen_decisions.add(norm_d)
                decisions.append(clean_dec[:280])

        # Action items
        is_action = bool(
            re.search(
                r"(?:\btodo\b|\baction(?:\s+item)?\s*:|\bai\s*:|\bfollow\s+up\b|\bassigned\s+to\b|"
                r"\bdeadline\b|\bdue\s+(?:by|on)\b|\bneeds?\s+to\b|\bwill\s+(?:send|share|review|prepare|update|finalize|create|schedule|contact|submit|complete|fix|check|audit|approve|follow)\b)",
                line,
                re.IGNORECASE,
            )
        )
        if is_action:
            clean_title = re.sub(
                r"^(?:[-*•]\s*)?(?:todo|action(?:\s+item)?|ai)\s*:\s*",
                "",
                content,
                flags=re.IGNORECASE,
            ).strip()
            owner = speaker
            assigned_m = re.search(r"(?:assigned\s+to|owner\s*:|@)([A-Za-z][A-Za-z0-9 ._\-]{1,25})", content, re.IGNORECASE)
            if assigned_m:
                owner = assigned_m.group(1).strip().rstrip(".,;")
            elif not owner:
                will_m = re.match(r"^([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+will\b", clean_title)
                if will_m:
                    owner = will_m.group(1).strip()

            due_date = _extract_date_from_line(content)
            norm_a = re.sub(r"[^a-z0-9]+", " ", clean_title.lower()).strip()
            if norm_a and len(norm_a) >= 4 and norm_a not in seen_actions and len(action_items) < 20:
                seen_actions.add(norm_a)
                action_items.append(
                    {
                        "title": clean_title[:200],
                        "owner": owner,
                        "due_date": due_date,
                        "priority": _detect_priority(content),
                        "converted_task_id": None,
                    }
                )

    non_empty_lines = [ln.strip() for ln in transcript_text.splitlines() if ln.strip()]
    summary_parts = [
        f"Meeting transcript ({len(non_empty_lines)} line(s), {len(participants)} participant(s) identified)."
    ]
    if decisions:
        summary_parts.append(f"Captured {len(decisions)} decision(s), including: {decisions[0][:140]}")
    if action_items:
        summary_parts.append(f"Identified {len(action_items)} action item(s) ready for task conversion.")
    if not decisions and not action_items and non_empty_lines:
        summary_parts.append(f"Opening context: {non_empty_lines[0][:180]}")

    return {
        "summary": " ".join(summary_parts),
        "decisions": decisions,
        "action_items": action_items,
        "participants": participants,
        "segments": segments[:200],
        "analysis_source": "heuristic_fallback",
    }


def _row_to_meeting(row: sqlite3.Row) -> Dict[str, Any]:
    rec_path = row["recording_path"]
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "title": row["title"],
        "meeting_date": row["meeting_date"],
        "duration_seconds": row["duration_seconds"],
        "participants": _safe_json_loads(row["participants_json"], []),
        "has_recording": bool(rec_path and Path(rec_path).exists()),
        "recording_mime": row["recording_mime"],
        "transcript_text": row["transcript_text"] or "",
        "segments": _safe_json_loads(row["segments_json"], []),
        "summary": row["summary"],
        "decisions": _safe_json_loads(row["decisions_json"], []),
        "action_items": _safe_json_loads(row["action_items_json"], []),
        "status": row["status"],
        "error_message": row["error_message"],
        "published_doc_id": row["published_doc_id"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_meetings(conn: sqlite3.Connection, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM meetings WHERE workspace_id = ? ORDER BY created_at DESC, id DESC",
        (workspace_id,),
    ).fetchall()
    return [_row_to_meeting(r) for r in rows]


def get_meeting_by_id(
    conn: sqlite3.Connection, meeting_id: int, *, workspace_id: int
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM meetings WHERE id = ? AND workspace_id = ? LIMIT 1",
        (meeting_id, workspace_id),
    ).fetchone()
    return _row_to_meeting(row) if row else None


def create_meeting(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    title: str,
    transcript_text: str,
    meeting_date: Optional[str] = None,
    participants: Any = None,
) -> Dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise MeetingServiceError("Meeting title is required.", status_code=400)
    clean_transcript = (transcript_text or "").strip()
    if not clean_transcript:
        raise MeetingServiceError("transcript_text is required.", status_code=400)
    part_list = _normalize_participants(participants)
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO meetings (
            workspace_id, title, meeting_date, participants_json, transcript_text,
            status, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'uploaded', ?, ?, ?)
        """,
        (
            auth.workspace_id,
            clean_title,
            (meeting_date or "").strip() or None,
            json.dumps(part_list, ensure_ascii=False),
            clean_transcript,
            auth.user_id,
            now,
            now,
        ),
    )
    conn.commit()
    meeting_id = int(cur.lastrowid)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="meeting",
        action="meeting.created",
        entity_type="meeting",
        entity_id=meeting_id,
        summary=f"Saved meeting transcript '{clean_title}'.",
    )
    emit_event(
        conn,
        workspace_id=auth.workspace_id,
        event_type="meeting.created",
        entity_type="meeting",
        entity_id=str(meeting_id),
        payload={"title": clean_title},
    )
    rec = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    assert rec is not None
    return rec


def upload_meeting_file(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    filename: str,
    content: bytes,
    title: str,
    meeting_date: Optional[str] = None,
    participants: Any = None,
) -> Dict[str, Any]:
    clean_title = (title or "").strip() or Path(filename or "Meeting").stem
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_MEETING_EXTENSIONS:
        raise MeetingServiceError(
            f"Unsupported file format '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_MEETING_EXTENSIONS))}.",
            status_code=415,
        )
    if not content:
        raise MeetingServiceError("Uploaded file is empty (0 bytes).", status_code=400)
    if len(content) > MAX_MEETING_UPLOAD_BYTES:
        raise MeetingServiceError("File exceeds maximum allowed size of 25 MB.", status_code=413)

    upload_dir = _meetings_upload_dir(settings)
    safe_name = _safe_filename(filename, fallback=f"meeting{ext}")
    dest = upload_dir / f"{uuid.uuid4().hex}_{safe_name}"
    dest.write_bytes(content)

    part_list = _normalize_participants(participants)
    transcript_text = ""
    segments: List[Dict[str, Any]] = []
    error_message: Optional[str] = None
    transcription_note = ""
    mime_type = AUDIO_MIME_MAP.get(ext) or TEXT_MIME_MAP.get(ext) or "application/octet-stream"

    initial_status = "uploaded"
    if ext in TEXT_EXTENSIONS:
        raw_text = _decode_text_bytes(content).strip()
        if ext in (".vtt", ".srt"):
            transcript_text, segments = _parse_vtt_or_srt(raw_text)
        else:
            transcript_text = raw_text
            segments, detected = _extract_speaker_segments(transcript_text)
            part_list = _normalize_participants(part_list + detected)
        transcription_note = f"Extracted transcript directly from '{safe_name}'."
    elif is_meeting_service_configured(settings):
        initial_status = "transcribing"
        transcription_note = "Audio uploaded. Processing in background via Whisper microservice."
    else:
        if not settings.is_api_key_configured():
            error_message = (
                "Audio recording saved. Configure GEMINI_API_KEY in nexus-ai/backend/.env "
                "to enable automatic audio transcription, or paste a transcript manually."
            )
            transcription_note = error_message
        else:
            transcribed = transcribe_audio_bytes(content, mime_type, settings=settings)
            if transcribed:
                transcript_text = transcribed
                segments, detected = _extract_speaker_segments(transcribed)
                part_list = _normalize_participants(part_list + detected)
                transcription_note = "Audio recording saved and transcribed via Gemini."
            else:
                error_message = (
                    "Audio recording saved, but Gemini transcription was unavailable or failed. "
                    "You can paste a transcript manually or retry when online."
                )
                transcription_note = error_message

    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO meetings (
            workspace_id, title, meeting_date, participants_json, recording_path,
            recording_mime, transcript_text, segments_json, status, error_message,
            created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            auth.workspace_id,
            clean_title,
            (meeting_date or "").strip() or None,
            json.dumps(part_list, ensure_ascii=False),
            str(dest),
            mime_type,
            transcript_text,
            json.dumps(segments, ensure_ascii=False),
            initial_status,
            error_message,
            auth.user_id,
            now,
            now,
        ),
    )
    conn.commit()
    meeting_id = int(cur.lastrowid)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="meeting",
        action="meeting.uploaded",
        entity_type="meeting",
        entity_id=meeting_id,
        summary=f"Uploaded meeting file '{safe_name}' for '{clean_title}'.",
        details={"file_type": ext, "transcribed": bool(transcript_text)},
    )
    rec = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    assert rec is not None
    return {**rec, "transcription_note": transcription_note}


def analyze_meeting(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    meeting_id: int,
) -> Dict[str, Any]:
    meeting = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    if meeting is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)

    transcript = (meeting.get("transcript_text") or "").strip()
    if not transcript:
        raise MeetingServiceError(
            "No transcript text available to analyze. Upload a transcript or configure GEMINI_API_KEY for audio transcription.",
            status_code=400,
        )

    existing_items = meeting.get("action_items") or []
    existing_converted: Dict[str, int] = {}
    for item in existing_items:
        if isinstance(item, dict) and item.get("converted_task_id") and item.get("title"):
            key = re.sub(r"[^a-z0-9]+", " ", str(item["title"]).lower()).strip()
            existing_converted[key] = int(item["converted_task_id"])

    heuristic = _heuristic_analyze(transcript, meeting.get("participants") or [])

    prompt = (
        "Analyze this meeting transcript and return ONLY valid JSON with keys:\n"
        '{"summary": string, "participants": [string], "decisions": [string], '
        '"action_items": [{"title": string, "owner": string|null, "due_date": string|null, '
        '"priority": "low"|"medium"|"high"|"critical"}], '
        '"segments": [{"speaker": string, "text": string, "timestamp": string|null}]}.\n'
        "Ground every decision, owner, date, and action item strictly in the transcript. Do NOT invent items.\n\n"
        f"Title: {meeting['title']}\n"
        f"Date: {meeting.get('meeting_date') or 'unspecified'}\n"
        f"Transcript:\n{transcript[:16000]}"
    )

    ai_res = generate_json(
        prompt,
        system_instruction="You are a precise executive meeting analyst. Output valid JSON only.",
        settings=settings,
        fallback=None,
    )

    analysis_source = "heuristic_fallback"
    summary = heuristic["summary"]
    decisions = heuristic["decisions"]
    action_items = heuristic["action_items"]
    participants = heuristic["participants"]
    segments = heuristic["segments"]

    if isinstance(ai_res, dict):
        analysis_source = "gemini"
        if ai_res.get("summary"):
            summary = str(ai_res["summary"]).strip()
        if isinstance(ai_res.get("participants"), list) and ai_res["participants"]:
            participants = _normalize_participants((meeting.get("participants") or []) + ai_res["participants"])
        if isinstance(ai_res.get("decisions"), list):
            decisions = [str(d).strip() for d in ai_res["decisions"] if str(d).strip()]
        if isinstance(ai_res.get("action_items"), list):
            parsed_actions: List[Dict[str, Any]] = []
            for raw_item in ai_res["action_items"]:
                if not isinstance(raw_item, dict):
                    continue
                t = str(raw_item.get("title") or "").strip()
                if not t:
                    continue
                prio = str(raw_item.get("priority") or "medium").strip().lower()
                if prio not in VALID_PRIORITIES:
                    prio = "medium"
                due = str(raw_item.get("due_date") or "").strip() or _extract_date_from_line(title)
                if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
                    due = _extract_date_from_line(due)
                parsed_actions.append(
                    {
                        "title": t[:200],
                        "owner": str(raw_item.get("owner") or "").strip() or None,
                        "due_date": due,
                        "priority": prio,
                        "converted_task_id": None,
                    }
                )
            action_items = parsed_actions
        if isinstance(ai_res.get("segments"), list) and ai_res["segments"]:
            cleaned_segs: List[Dict[str, Any]] = []
            for seg in ai_res["segments"]:
                if not isinstance(seg, dict) or not seg.get("text"):
                    continue
                cleaned_segs.append(
                    {
                        "speaker": str(seg.get("speaker") or "Speaker").strip(),
                        "text": str(seg.get("text")).strip(),
                        "timestamp": str(seg.get("timestamp")).strip() if seg.get("timestamp") else None,
                    }
                )
            if cleaned_segs:
                segments = cleaned_segs[:200]

    # Preserve converted_task_id links across re-analysis so tasks are never duplicated
    for item in action_items:
        norm_title = re.sub(r"[^a-z0-9]+", " ", str(item["title"]).lower()).strip()
        if norm_title in existing_converted:
            item["converted_task_id"] = existing_converted[norm_title]

    now = utc_now_iso()
    conn.execute(
        """
        UPDATE meetings
        SET participants_json = ?, segments_json = ?, summary = ?,
            decisions_json = ?, action_items_json = ?, status = 'processed',
            error_message = NULL, updated_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            json.dumps(participants, ensure_ascii=False),
            json.dumps(segments, ensure_ascii=False),
            summary,
            json.dumps(decisions, ensure_ascii=False),
            json.dumps(action_items, ensure_ascii=False),
            now,
            meeting_id,
            auth.workspace_id,
        ),
    )
    conn.commit()
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="meeting",
        action="meeting.analyzed",
        entity_type="meeting",
        entity_id=meeting_id,
        summary=f"Analyzed meeting '{meeting['title']}' ({len(decisions)} decisions, {len(action_items)} action items; {analysis_source}).",
        details={"source": analysis_source, "action_items_count": len(action_items)},
    )
    emit_event(
        conn,
        workspace_id=auth.workspace_id,
        event_type="meeting.analyzed",
        entity_type="meeting",
        entity_id=str(meeting_id),
        payload={"title": meeting["title"], "decisions": len(decisions), "action_items": len(action_items)},
    )
    updated = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    assert updated is not None
    return {**updated, "analysis_source": analysis_source}


def _match_workspace_user(
    conn: sqlite3.Connection, workspace_id: int, owner_name: Optional[str]
) -> Optional[int]:
    if not owner_name or not owner_name.strip():
        return None
    target = owner_name.strip().lower()
    rows = conn.execute(
        """
        SELECT u.id, u.full_name, u.email
        FROM users u
        JOIN memberships m ON m.user_id = u.id
        WHERE m.workspace_id = ? AND u.is_active = 1
        """,
        (workspace_id,),
    ).fetchall()
    for r in rows:
        if (r["full_name"] or "").strip().lower() == target or (r["email"] or "").strip().lower() == target:
            return int(r["id"])
    partial = [int(r["id"]) for r in rows if target in (r["full_name"] or "").strip().lower()]
    return partial[0] if len(partial) == 1 else None


def create_tasks_from_meeting(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    meeting_id: int,
) -> Dict[str, Any]:
    meeting = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    if meeting is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)

    items = meeting.get("action_items") or []
    if not items:
        return {
            "created_tasks": [],
            "skipped_existing": 0,
            "message": "No action items found. Analyze the meeting first.",
        }

    created_tasks: List[Dict[str, Any]] = []
    skipped = 0
    now = utc_now_iso()
    changed = False

    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("converted_task_id"):
            skipped += 1
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        owner = str(item.get("owner") or "").strip() or None
        priority = str(item.get("priority") or "medium").strip().lower()
        if priority not in VALID_PRIORITIES:
            priority = "medium"
        due_date = str(item.get("due_date") or "").strip() or None
        assigned_to = _match_workspace_user(conn, auth.workspace_id, owner)
        description = f"Action item from meeting '{meeting['title']}'"
        if owner:
            description += f" (Owner: {owner})"

        cur = conn.execute(
            """
            INSERT INTO tasks (
                workspace_id, title, description, status, priority,
                assigned_to, created_by, due_date, entity_type, entity_id,
                tags_json, ai_suggested, created_at, updated_at
            ) VALUES (?, ?, ?, 'todo', ?, ?, ?, ?, 'meeting', ?, ?, 1, ?, ?)
            """,
            (
                auth.workspace_id,
                title[:200],
                description,
                priority,
                assigned_to,
                auth.user_id,
                due_date,
                str(meeting_id),
                json.dumps(["meeting"], ensure_ascii=False),
                now,
                now,
            ),
        )
        task_id = int(cur.lastrowid)
        item["converted_task_id"] = task_id
        changed = True
        created_tasks.append(
            {
                "id": task_id,
                "workspace_id": auth.workspace_id,
                "title": title[:200],
                "description": description,
                "status": "todo",
                "priority": priority,
                "assigned_to": assigned_to,
                "due_date": due_date,
                "entity_type": "meeting",
                "entity_id": str(meeting_id),
                "owner_label": owner,
                "created_at": now,
            }
        )

    if changed:
        conn.execute(
            "UPDATE meetings SET action_items_json = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (json.dumps(items, ensure_ascii=False), now, meeting_id, auth.workspace_id),
        )
        conn.commit()
        log_audit_event(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            user_name=auth.full_name,
            module="meeting",
            action="meeting.tasks_created",
            entity_type="meeting",
            entity_id=meeting_id,
            summary=f"Created {len(created_tasks)} task(s) from meeting '{meeting['title']}'.",
            details={"task_ids": [t["id"] for t in created_tasks]},
        )
        emit_event(
            conn,
            workspace_id=auth.workspace_id,
            event_type="meeting.tasks_created",
            entity_type="meeting",
            entity_id=str(meeting_id),
            payload={"count": len(created_tasks), "title": meeting["title"]},
        )

    message = (
        f"Created {len(created_tasks)} task(s)."
        if created_tasks
        else "All action items have already been converted to tasks."
    )
    return {"created_tasks": created_tasks, "skipped_existing": skipped, "message": message}


def _get_or_create_meeting_notes_collection(
    conn: sqlite3.Connection, workspace_id: int, user_id: int
) -> int:
    row = conn.execute(
        "SELECT id FROM collections WHERE workspace_id = ? AND LOWER(name) = LOWER('Meeting Notes') LIMIT 1",
        (workspace_id,),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    col = create_collection(
        conn,
        workspace_id=workspace_id,
        name="Meeting Notes",
        description="Published summaries, decisions, and action items from workspace meetings.",
        color="#A78BFA",
        created_by=user_id,
    )
    return int(col.id)


def _format_meeting_notes(meeting: Dict[str, Any]) -> str:
    lines = [
        f"MEETING NOTES: {meeting['title']}",
        f"Date: {meeting.get('meeting_date') or meeting['created_at'][:10]}",
    ]
    participants = meeting.get("participants") or []
    if participants:
        lines.append(f"Participants: {', '.join(participants)}")
    lines.append("")
    if meeting.get("summary"):
        lines.extend(["SUMMARY", "-------", meeting["summary"], ""])
    decisions = meeting.get("decisions") or []
    if decisions:
        lines.extend(["DECISIONS", "---------"])
        for d in decisions:
            lines.append(f"- {d}")
        lines.append("")
    actions = meeting.get("action_items") or []
    if actions:
        lines.extend(["ACTION ITEMS", "------------"])
        for a in actions:
            owner = a.get("owner") or "Unassigned"
            due = f" | Due: {a['due_date']}" if a.get("due_date") else ""
            prio = a.get("priority") or "medium"
            lines.append(f"- [{prio.upper()}] {a.get('title', '')} (Owner: {owner}{due})")
        lines.append("")
    if meeting.get("transcript_text"):
        lines.extend(["TRANSCRIPT", "----------", meeting["transcript_text"]])
    return "\n".join(lines).strip() + "\n"


def publish_meeting_to_knowledge(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    meeting_id: int,
    embedding_service: EmbeddingService,
    vector_store: VectorStore,
    rag_pipeline: RAGPipeline,
) -> Dict[str, Any]:
    meeting = get_meeting_by_id(conn, meeting_id, workspace_id=auth.workspace_id)
    if meeting is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)

    if not (meeting.get("summary") or "").strip() and not (meeting.get("transcript_text") or "").strip():
        raise MeetingServiceError("Meeting has no summary or transcript to publish.", status_code=400)

    formatted_text = _format_meeting_notes(meeting)
    raw_bytes = formatted_text.encode("utf-8")
    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    slug = re.sub(r"[^a-z0-9]+", "-", meeting["title"].lower()).strip("-")[:60] or f"meeting-{meeting_id}"
    date_part = (meeting.get("meeting_date") or meeting["created_at"][:10])[:10]
    filename = f"{slug}-{date_part}.txt"

    col_id = _get_or_create_meeting_notes_collection(conn, auth.workspace_id, auth.user_id)
    settings.knowledge_upload_dir_path.mkdir(parents=True, exist_ok=True)

    existing_doc_id = meeting.get("published_doc_id")
    existing_doc = (
        get_document_by_id(conn, existing_doc_id, workspace_id=auth.workspace_id)
        if existing_doc_id
        else None
    )
    is_republish = existing_doc is not None
    doc_id = existing_doc.id if is_republish else str(uuid.uuid4())
    dest = settings.knowledge_upload_dir_path / f"{doc_id}_{filename}"
    dest.write_bytes(raw_bytes)

    now = utc_now_iso()
    if not is_republish:
        create_document(
            conn,
            doc_id=doc_id,
            workspace_id=auth.workspace_id,
            collection_id=col_id,
            filename=filename,
            file_type="txt",
            file_size=len(raw_bytes),
            file_hash=file_hash,
            storage_path=str(dest),
            status="processing",
            page_count=1,
            created_by=auth.user_id,
        )
    else:
        conn.execute(
            """
            UPDATE documents
            SET collection_id = ?, filename = ?, file_size = ?, file_hash = ?,
                storage_path = ?, status = 'processing', error_message = NULL,
                version = version + 1, updated_at = ?
            WHERE id = ? AND workspace_id = ?
            """,
            (col_id, filename, len(raw_bytes), file_hash, str(dest), now, doc_id, auth.workspace_id),
        )
        conn.commit()

    # Populate v3 document metadata columns
    conn.execute(
        """
        UPDATE documents
        SET doc_type = 'meeting_notes',
            tags_json = ?,
            summary = ?,
            content_preview = ?,
            extracted_metadata_json = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            json.dumps(["meeting", "notes"]),
            meeting.get("summary") or f"Meeting notes for {meeting['title']}.",
            formatted_text[:600],
            json.dumps({"meeting_id": meeting_id, "meeting_date": date_part}),
            doc_id,
            auth.workspace_id,
        ),
    )
    conn.commit()

    ws_settings = get_workspace_settings(conn, auth.workspace_id)
    chunks = chunk_pages(
        pages=[ExtractedPage(page_number=1, text=formatted_text)],
        document_id=doc_id,
        document_name=filename,
        chunk_size=ws_settings["chunk_size"],
        chunk_overlap=ws_settings["chunk_overlap"],
    )

    indexed = False
    stored_count = 0
    doc_status = "processing"
    message = ""

    if not settings.is_api_key_configured():
        note = (
            "Saved meeting notes to 'Meeting Notes' collection. "
            "Configure GEMINI_API_KEY in nexus-ai/backend/.env and re-index to enable semantic RAG search."
        )
        update_document_status(
            conn, doc_id=doc_id, workspace_id=auth.workspace_id, status="processing", error_message=note
        )
        message = note
    elif not chunks:
        note = "Saved meeting notes, but no text chunks could be created."
        update_document_status(
            conn, doc_id=doc_id, workspace_id=auth.workspace_id, status="processing", error_message=note
        )
        message = note
    else:
        try:
            embeddings = embedding_service.embed_documents([c.text for c in chunks])
            if is_republish:
                vector_store.delete_document(doc_id, workspace_id=auth.workspace_id)
            stored_count = vector_store.add_chunks(
                chunks=chunks,
                embeddings=embeddings,
                workspace_id=auth.workspace_id,
                collection_id=col_id,
                file_size=len(raw_bytes),
                file_type="txt",
                file_hash=file_hash,
            )
            update_document_status(
                conn,
                doc_id=doc_id,
                workspace_id=auth.workspace_id,
                status="indexed",
                chunks_count=stored_count,
                page_count=1,
                error_message=None,
            )
            rag_pipeline.invalidate_cache(auth.workspace_id)
            indexed = True
            doc_status = "indexed"
            message = f"Published and indexed '{filename}' into 'Meeting Notes' ({stored_count} chunks)."
        except (EmbeddingServiceError, VectorStoreError, Exception) as exc:
            err_msg = getattr(exc, "message", str(exc))
            note = (
                f"Saved meeting notes to 'Meeting Notes' collection; vector indexing pending ({err_msg}). "
                "You can re-index once connectivity is restored."
            )
            logger.warning("Meeting publish embedding deferred for doc %s: %s", doc_id, err_msg)
            update_document_status(
                conn, doc_id=doc_id, workspace_id=auth.workspace_id, status="processing", error_message=note
            )
            message = note

    conn.execute(
        "UPDATE meetings SET published_doc_id = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
        (doc_id, utc_now_iso(), meeting_id, auth.workspace_id),
    )
    conn.commit()

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="meeting",
        action="meeting.published_knowledge",
        entity_type="document",
        entity_id=doc_id,
        summary=f"Published meeting '{meeting['title']}' to 'Meeting Notes' ({doc_status}).",
        details={"meeting_id": meeting_id, "chunks_count": stored_count, "indexed": indexed},
    )
    emit_event(
        conn,
        workspace_id=auth.workspace_id,
        event_type="meeting.published",
        entity_type="meeting",
        entity_id=str(meeting_id),
        payload={"document_id": doc_id, "indexed": indexed},
    )
    return {
        "meeting_id": meeting_id,
        "document_id": doc_id,
        "collection_id": col_id,
        "collection_name": "Meeting Notes",
        "filename": filename,
        "status": doc_status,
        "chunks_count": stored_count,
        "indexed": indexed,
        "message": message,
    }


def delete_meeting(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    meeting_id: int,
) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id, title, recording_path FROM meetings WHERE id = ? AND workspace_id = ? LIMIT 1",
        (meeting_id, auth.workspace_id),
    ).fetchone()
    if row is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)

    rec_path = row["recording_path"]
    conn.execute(
        "DELETE FROM meetings WHERE id = ? AND workspace_id = ?",
        (meeting_id, auth.workspace_id),
    )
    conn.commit()

    if rec_path:
        try:
            target = Path(rec_path).resolve()
            allowed_dir = _meetings_upload_dir(settings).resolve()
            if target.exists() and allowed_dir in target.parents:
                target.unlink(missing_ok=True)
        except OSError:
            pass

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="meeting",
        action="meeting.deleted",
        entity_type="meeting",
        entity_id=meeting_id,
        summary=f"Deleted meeting '{row['title']}'.",
    )
    return {"success": True, "meeting_id": meeting_id}


def process_audio_via_microservice(
    meeting_id: int,
    workspace_id: int,
    settings: Settings,
) -> None:
    """Background worker: send uploaded audio to the Whisper microservice and persist results."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, title, recording_path FROM meetings WHERE id = ? AND workspace_id = ? LIMIT 1",
            (meeting_id, workspace_id),
        ).fetchone()
        if row is None or not row["recording_path"]:
            return

        audio_path = Path(row["recording_path"])
        if not audio_path.exists():
            raise MeetingMicroserviceError("Uploaded audio file is missing on disk.")

        result = submit_and_process_audio(settings, audio_path=audio_path, title=row["title"])

        raw_segments = result.get("segments", [])
        formatted_lines: List[str] = []
        stored_segments: List[Dict[str, Any]] = []
        for seg in raw_segments:
            start_s = float(seg.get("start", 0.0))
            end_s = float(seg.get("end", start_s))
            text_s = str(seg.get("text", "")).strip()
            if not text_s:
                continue
            mins, secs = divmod(int(start_s), 60)
            formatted_lines.append(f"[{mins:02d}:{secs:02d}] {text_s}")
            stored_segments.append({"start": start_s, "end": end_s, "text": text_s, "timestamp": f"{mins:02d}:{secs:02d}"})

        summary_list = result.get("summary") or []
        summary_md = "\n".join(f"- {s}" for s in summary_list) if isinstance(summary_list, list) else str(summary_list)

        decisions = result.get("decisions") or []
        raw_actions = result.get("action_items") or []
        mapped_actions = [
            {
                "title": str(a.get("task") or "").strip(),
                "owner": a.get("person"),
                "due_date": a.get("deadline"),
                "priority": _detect_priority(str(a.get("task") or "")),
                "converted_task_id": None,
            }
            for a in raw_actions
            if str(a.get("task") or "").strip()
        ]

        now = utc_now_iso()
        conn.execute(
            """
            UPDATE meetings
            SET duration_seconds = COALESCE(?, duration_seconds),
                transcript_text = ?,
                segments_json = ?,
                summary = ?,
                decisions_json = ?,
                action_items_json = ?,
                status = 'processed',
                error_message = NULL,
                updated_at = ?
            WHERE id = ? AND workspace_id = ?
            """,
            (
                result.get("duration_seconds"),
                "\n".join(formatted_lines),
                json.dumps(stored_segments, ensure_ascii=False),
                summary_md,
                json.dumps(decisions, ensure_ascii=False),
                json.dumps(mapped_actions, ensure_ascii=False),
                now,
                meeting_id,
                workspace_id,
            ),
        )
        conn.commit()
    except Exception as exc:
        logger.exception("Microservice processing failed for meeting %d: %s", meeting_id, exc)
        conn.execute(
            "UPDATE meetings SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (str(exc)[:1000], utc_now_iso(), meeting_id, workspace_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_meeting_status_info(conn: sqlite3.Connection, workspace_id: int, meeting_id: int) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id, status, error_message, duration_seconds FROM meetings WHERE id = ? AND workspace_id = ? LIMIT 1",
        (meeting_id, workspace_id),
    ).fetchone()
    if row is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)
    return dict(row)


def prepare_audio_retry(conn: sqlite3.Connection, workspace_id: int, meeting_id: int) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id, status, recording_path FROM meetings WHERE id = ? AND workspace_id = ? LIMIT 1",
        (meeting_id, workspace_id),
    ).fetchone()
    if row is None:
        raise MeetingServiceError("Meeting not found.", status_code=404)
    if not row["recording_path"]:
        raise MeetingServiceError("No audio recording attached to retry.", status_code=400)
    if row["status"] == "transcribing":
        raise MeetingServiceError("Meeting is already transcribing.", status_code=409)

    conn.execute(
        "UPDATE meetings SET status = 'transcribing', error_message = NULL, updated_at = ? WHERE id = ? AND workspace_id = ?",
        (utc_now_iso(), meeting_id, workspace_id),
    )
    conn.commit()
    return {"id": meeting_id, "status": "transcribing", "error_message": None}
