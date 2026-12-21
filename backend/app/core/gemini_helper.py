"""Shared lightweight Gemini helper for ecosystem intelligence modules."""

import json
import logging
import re
from typing import Any, Optional

from google import genai
from google.genai import types

from app.core.config import Settings, get_settings

logger = logging.getLogger("nexus.ai.helper")


def _strip_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def generate_text(
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    settings: Optional[Settings] = None,
    temperature: float = 0.2,
    fallback: str = "",
) -> str:
    """Call Gemini safely with graceful fallback when offline or unconfigured."""
    cfg = settings or get_settings()
    if not cfg.is_api_key_configured():
        return fallback
    try:
        client = genai.Client(api_key=cfg.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model=cfg.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
            ),
        )
        text = (getattr(resp, "text", None) or "").strip()
        return text or fallback
    except Exception as exc:
        logger.warning("Gemini helper fallback triggered: %s", exc)
        return fallback


def generate_json(
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    settings: Optional[Settings] = None,
    fallback: Any = None,
) -> Any:
    """Request JSON output from Gemini with safe parsing and fallback."""
    cfg = settings or get_settings()
    if not cfg.is_api_key_configured():
        return fallback
    try:
        client = genai.Client(api_key=cfg.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model=cfg.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
        raw = _strip_fences(getattr(resp, "text", None) or "")
        return json.loads(raw) if raw else fallback
    except Exception as exc:
        logger.warning("Gemini JSON helper fallback triggered: %s", exc)
        return fallback


def transcribe_audio_bytes(
    data: bytes,
    mime_type: str,
    *,
    settings: Optional[Settings] = None,
) -> Optional[str]:
    """Transcribe meeting audio using Gemini multimodal input."""
    cfg = settings or get_settings()
    if not cfg.is_api_key_configured():
        return None
    try:
        client = genai.Client(api_key=cfg.GEMINI_API_KEY)
        part = types.Part.from_bytes(data=data, mime_type=mime_type)
        prompt = (
            "Transcribe this meeting recording verbatim. Label distinct speakers when audible "
            "(e.g., 'Speaker 1:', 'Speaker 2:' or real names mentioned). Do not invent content."
        )
        resp = client.models.generate_content(
            model=cfg.GEMINI_MODEL,
            contents=[prompt, part],
            config=types.GenerateContentConfig(temperature=0.0),
        )
        text = (getattr(resp, "text", None) or "").strip()
        return text or None
    except Exception as exc:
        logger.warning("Gemini audio transcription failed: %s", exc)
        return None
