"""TOCTOU-safe, workspace- and user-scoped confirmation workflow repository."""

from datetime import datetime, timedelta, timezone
import re
import sqlite3
from typing import Literal, Optional, Tuple

from app.core.security import utc_now_iso
from app.schemas.ai import ConfirmationCard

AFFIRMATIVE_REPLIES = {
    "yes", "y", "yeah", "yep", "yes please", "confirm", "confirmed",
    "ok", "okay", "proceed", "go ahead", "do it", "sure",
}
NEGATIVE_REPLIES = {
    "no", "n", "nope", "nah", "no thanks", "cancel", "cancel it",
    "stop", "abort", "never mind", "nevermind", "dont", "don't", "do not",
}


def classify_confirmation_reply(message: str) -> Literal["yes", "no", "ambiguous"]:
    cleaned = re.sub(r"[.!?,]+$", "", message.strip().lower())
    norm = re.sub(r"\s+", " ", cleaned)
    if norm in AFFIRMATIVE_REPLIES:
        return "yes"
    if norm in NEGATIVE_REPLIES:
        return "no"
    return "ambiguous"


def _row_to_card(row: sqlite3.Row) -> ConfirmationCard:
    return ConfirmationCard(
        confirmation_id=int(row["id"]),
        action=row["action"],
        target_type=row["target_type"],
        target_id=str(row["target_id"]),
        target_label=row["target_label"],
        reason=row["reason"],
        expires_at=row["expires_at"],
        status=row["status"],
    )


def create_confirmation(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    conversation_id: str,
    action: Literal["approve_invoice", "reject_invoice", "delete_invoice", "delete_document"],
    target_type: Literal["invoice", "document"],
    target_id: str,
    target_label: str,
    target_snapshot_hash: str,
    reason: Optional[str] = None,
    ttl_seconds: int = 300,
) -> ConfirmationCard:
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()

    conn.execute(
        """
        UPDATE action_confirmations
        SET status = 'cancelled', resolved_at = ?
        WHERE conversation_id = ? AND workspace_id = ? AND status = 'pending'
        """,
        (now.isoformat(), conversation_id, workspace_id),
    )

    cur = conn.execute(
        """
        INSERT INTO action_confirmations (
            workspace_id, user_id, conversation_id, action, target_type,
            target_id, target_label, target_snapshot_hash, reason,
            status, expires_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            workspace_id,
            user_id,
            conversation_id,
            action,
            target_type,
            str(target_id),
            target_label,
            target_snapshot_hash,
            reason,
            expires_at,
            now.isoformat(),
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM action_confirmations WHERE id = ?", (int(cur.lastrowid),)
    ).fetchone()
    assert row is not None
    return _row_to_card(row)


def get_active_confirmation(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    conversation_id: str,
) -> Tuple[Optional[ConfirmationCard], Optional[str], bool]:
    """Return (card, snapshot_hash, just_expired)."""
    row = conn.execute(
        """
        SELECT * FROM action_confirmations
        WHERE workspace_id = ? AND user_id = ? AND conversation_id = ? AND status = 'pending'
        ORDER BY id DESC LIMIT 1
        """,
        (workspace_id, user_id, conversation_id),
    ).fetchone()
    if row is None:
        return None, None, False

    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) >= expires_at:
        conn.execute(
            "UPDATE action_confirmations SET status = 'expired', resolved_at = ? WHERE id = ?",
            (utc_now_iso(), row["id"]),
        )
        conn.commit()
        return None, None, True

    return _row_to_card(row), row["target_snapshot_hash"], False


def get_confirmation_by_id(
    conn: sqlite3.Connection,
    confirmation_id: int,
    *,
    workspace_id: int,
    user_id: int,
) -> Optional[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM action_confirmations
        WHERE id = ? AND workspace_id = ? AND user_id = ?
        LIMIT 1
        """,
        (confirmation_id, workspace_id, user_id),
    ).fetchone()


def resolve_confirmation_status(
    conn: sqlite3.Connection, confirmation_id: int, status: str
) -> None:
    conn.execute(
        "UPDATE action_confirmations SET status = ?, resolved_at = ? WHERE id = ?",
        (status, utc_now_iso(), confirmation_id),
    )
    conn.commit()
