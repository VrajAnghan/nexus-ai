"""Central in-process business event dispatcher connecting NEXUS AI services."""

import logging
import sqlite3
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("nexus.events")

EventHandler = Callable[[sqlite3.Connection, int, str, Optional[str], Optional[str], Dict[str, Any]], None]

_handlers: List[EventHandler] = []


def register_event_handler(handler: EventHandler) -> None:
    if handler not in _handlers:
        _handlers.append(handler)


def emit_event(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    event_type: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> None:
    """Safely broadcast a business event to registered workflow/notification/risk handlers."""
    data = payload or {}
    for handler in list(_handlers):
        try:
            handler(conn, workspace_id, event_type, entity_type, entity_id, data)
        except Exception as exc:
            logger.warning("Event handler error for %s: %s", event_type, exc)
