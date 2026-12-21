"""Email Intelligence service package."""

from app.services.email_intelligence.service import (
    analyze_email,
    classify_email,
    compute_send_payload_hash,
    create_email_account,
    draft_email_reply,
    get_email_by_id,
    get_smtp_status,
    import_email,
    list_email_accounts,
    list_emails,
    parse_eml_bytes,
    request_send_confirmation,
    resolve_send_confirmation,
)

__all__ = [
    "analyze_email",
    "classify_email",
    "compute_send_payload_hash",
    "create_email_account",
    "draft_email_reply",
    "get_email_by_id",
    "get_smtp_status",
    "import_email",
    "list_email_accounts",
    "list_emails",
    "parse_eml_bytes",
    "request_send_confirmation",
    "resolve_send_confirmation",
]
