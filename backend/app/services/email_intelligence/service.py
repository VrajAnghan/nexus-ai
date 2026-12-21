"""Email Intelligence business logic: accounts, import, .eml parsing, linking, AI analysis, and confirmation-gated outbound log."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import email
from email import policy
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
import hashlib
import hmac
import html
import json
import logging
import os
import re
import smtplib
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings
from app.core.events import emit_event
from app.core.gemini_helper import generate_json, generate_text
from app.core.security import AuthContext, utc_now_iso
from app.database.repositories.audit import log_audit_event

logger = logging.getLogger("nexus.email_intelligence")

VALID_PROVIDERS = {"imap", "gmail", "outlook"}
VALID_CATEGORIES = {"invoice", "payment_reminder", "approval", "general"}
VALID_STATUSES = {"unread", "read", "needs_reply", "replied", "archived"}

GENERIC_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "aol.com",
}

_PROVIDER_SECRET_ENV_CANDIDATES = {
    "imap": ("IMAP_PASSWORD", "IMAP_PASS"),
    "gmail": ("GMAIL_APP_PASSWORD", "GMAIL_OAUTH_TOKEN"),
    "outlook": ("OUTLOOK_APP_PASSWORD", "OUTLOOK_OAUTH_TOKEN"),
}

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_INV_NUM_RE = re.compile(r"\b((?:INV|BILL|PO|TAX)[-_/ ]?[A-Z0-9]*\d[A-Z0-9\-_/]*)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(
    r"(?P<cur>INR|Rs\.?|₹|USD|\$|EUR|€|GBP|£)\s*(?P<amt>\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)


class EmailServiceError(Exception):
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


def _to_decimal_str(val: Any) -> Optional[str]:
    if val is None or val == "":
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned).quantize(Decimal("0.01"))
        return str(dec)
    except (InvalidOperation, ValueError):
        return None


def _normalize_recipients(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r"[;,]+", raw) if p.strip()]
        return parts
    if isinstance(raw, list):
        out: List[str] = []
        for item in raw:
            s = str(item).strip()
            if s:
                out.append(s)
        return out
    return []


def normalize_subject(subject: str) -> str:
    s = (subject or "").strip()
    while True:
        updated = re.sub(r"^(?:re|fwd|fw|aw)\s*:\s*", "", s, flags=re.IGNORECASE).strip()
        if updated == s:
            break
        s = updated
    return re.sub(r"\s+", " ", s).lower()


def _compute_thread_id(conn: sqlite3.Connection, workspace_id: int, subject: str) -> str:
    norm = normalize_subject(subject)
    if norm:
        existing_rows = conn.execute(
            "SELECT thread_id, subject FROM emails WHERE workspace_id = ? ORDER BY id DESC LIMIT 200",
            (workspace_id,),
        ).fetchall()
        for r in existing_rows:
            if normalize_subject(r["subject"] or "") == norm:
                return str(r["thread_id"])
    seed = f"{workspace_id}:{norm or utc_now_iso()}"
    return f"thr_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"


def _parse_iso_date(candidate: str) -> Optional[str]:
    if not candidate:
        return None
    s = candidate.strip().rstrip(".,;")
    # YYYY-MM-DD
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if 2000 <= dt.year <= 2100:
                return dt.strftime("%Y-%m-%d")
        except ValueError:
            return None
    # DD/MM/YYYY or DD-MM-YYYY
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12 and d <= 12:
            d, mo = mo, d
        try:
            dt = datetime(y, mo, d)
            if 2000 <= dt.year <= 2100:
                return dt.strftime("%Y-%m-%d")
        except ValueError:
            return None
    # DD Mon YYYY
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})", s)
    if m:
        mo = _MONTH_MAP.get(m.group(2).lower())
        if mo:
            try:
                dt = datetime(int(m.group(3)), mo, int(m.group(1)))
                if 2000 <= dt.year <= 2100:
                    return dt.strftime("%Y-%m-%d")
            except ValueError:
                return None
    # Mon DD, YYYY
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", s)
    if m:
        mo = _MONTH_MAP.get(m.group(1).lower())
        if mo:
            try:
                dt = datetime(int(m.group(3)), mo, int(m.group(2)))
                if 2000 <= dt.year <= 2100:
                    return dt.strftime("%Y-%m-%d")
            except ValueError:
                return None
    return None


def extract_due_date(subject: str, body_text: str) -> Optional[str]:
    text = f"{subject}\n{body_text}"
    date_pat = (
        r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}"
        r"|\d{1,2}[-/]\d{1,2}[-/]\d{4}"
        r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+\d{4}"
        r"|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
    )
    keyword_pat = re.compile(
        r"(?:due\s+(?:date|by|on)|deadline(?:\s+is)?|pay(?:able)?\s+by|no\s+later\s+than|"
        r"on\s+or\s+before|before|respond\s+by|reply\s+by|approve\s+by|expires?\s+on)\s*[:\-]?\s*"
        + date_pat,
        re.IGNORECASE,
    )
    m = keyword_pat.search(text)
    if m:
        parsed = _parse_iso_date(m.group(1))
        if parsed:
            return parsed
    return None


def classify_email(subject: str, body_text: str, linked_invoice_id: Optional[int] = None) -> str:
    combined = f"{subject} {body_text}".lower()
    if any(
        kw in combined
        for kw in (
            "overdue",
            "payment reminder",
            "past due",
            "pending payment",
            "outstanding balance",
            "follow up on payment",
            "settle invoice",
            "payment is due",
            "payment due",
            "gentle reminder",
            "second reminder",
            "final reminder",
        )
    ):
        return "payment_reminder"
    if any(
        kw in combined
        for kw in (
            "please approve",
            "for approval",
            "approval required",
            "needs approval",
            "sign off",
            "authorize",
            "authorise",
            "po approval",
            "approve the",
            "confirm approval",
            "pending your approval",
        )
    ):
        return "approval"
    if linked_invoice_id is not None or any(
        kw in combined
        for kw in (
            "tax invoice",
            "invoice",
            "bill attached",
            "attached bill",
            "gst",
            "remittance",
            "receipt",
            "subtotal",
            "amount due",
            "billing statement",
        )
    ):
        return "invoice"
    return "general"


def detect_needs_reply(subject: str, body_text: str, category: str) -> bool:
    if category in ("payment_reminder", "approval"):
        return True
    combined = f"{subject}\n{body_text}".lower()
    if "?" in subject or "?" in body_text:
        return True
    return any(
        phrase in combined
        for phrase in (
            "please confirm",
            "kindly confirm",
            "let us know",
            "let me know",
            "kindly reply",
            "please reply",
            "please respond",
            "waiting for",
            "action required",
            "urgent",
            "asap",
            "could you",
            "can you",
            "would you",
            "please share",
            "please send",
            "please review",
            "follow up",
            "need your",
            "awaiting your",
        )
    )


def _domain_of_email(addr: Optional[str]) -> str:
    if not addr or "@" not in addr:
        return ""
    return addr.split("@", 1)[1].strip().lower().rstrip(">")


def _domain_of_url(url: Optional[str]) -> str:
    if not url:
        return ""
    s = re.sub(r"^https?://", "", url.strip().lower())
    s = s.split("/", 1)[0].split(":", 1)[0]
    if s.startswith("www."):
        s = s[4:]
    return s


def _match_vendor(
    conn: sqlite3.Connection,
    workspace_id: int,
    *,
    sender_email: Optional[str],
    sender_name: Optional[str],
    subject: str,
    body_text: str,
) -> Optional[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, name, normalized_name, email, website FROM vendors WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    if not rows:
        return None

    sender_email_l = (sender_email or "").strip().lower()
    sender_domain = _domain_of_email(sender_email_l)

    if sender_email_l:
        for r in rows:
            v_email = (r["email"] or "").strip().lower()
            if v_email and v_email == sender_email_l:
                return dict(r)

    if sender_domain and sender_domain not in GENERIC_EMAIL_DOMAINS:
        for r in rows:
            v_email_dom = _domain_of_email(r["email"])
            v_web_dom = _domain_of_url(r["website"])
            if (v_email_dom and v_email_dom == sender_domain) or (v_web_dom and v_web_dom == sender_domain):
                return dict(r)

    haystack = re.sub(r"[^a-z0-9]+", " ", f"{sender_name or ''} {subject} {body_text}".lower()).strip()
    padded = f" {haystack} "
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for r in rows:
        candidates = {
            re.sub(r"[^a-z0-9]+", " ", (r["name"] or "").lower()).strip(),
            re.sub(r"[^a-z0-9]+", " ", (r["normalized_name"] or "").lower()).strip(),
        }
        for c in candidates:
            if len(c) < 3:
                continue
            if f" {c} " in padded:
                if best is None or len(c) > best[0]:
                    best = (len(c), dict(r))
    return best[1] if best else None


def _match_invoice(
    conn: sqlite3.Connection,
    workspace_id: int,
    *,
    subject: str,
    body_text: str,
) -> Optional[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, invoice_number, vendor_id, vendor_name, due_date, total_amount, currency, status, gstin
        FROM invoices
        WHERE workspace_id = ? AND invoice_number IS NOT NULL AND TRIM(invoice_number) != ''
        """,
        (workspace_id,),
    ).fetchall()
    if not rows:
        return None
    text = f"{subject}\n{body_text}"
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for r in rows:
        inv_no = str(r["invoice_number"]).strip()
        if len(inv_no) < 3:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(inv_no) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        if pat.search(text):
            if best is None or len(inv_no) > best[0]:
                best = (len(inv_no), dict(r))
    return best[1] if best else None


def _row_to_account(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "provider": row["provider"],
        "email_address": row["email_address"],
        "display_name": row["display_name"] or "",
        "host": row["host"],
        "port": int(row["port"] or 993),
        "username": row["username"],
        "secret_env_key": row["secret_env_key"],
        "status": row["status"],
        "last_synced_at": row["last_synced_at"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def _row_to_email(row: sqlite3.Row) -> Dict[str, Any]:
    keys = set(row.keys())
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "account_id": row["account_id"],
        "thread_id": row["thread_id"],
        "message_id_header": row["message_id_header"],
        "direction": row["direction"],
        "sender_name": row["sender_name"],
        "sender_email": row["sender_email"],
        "recipients": _safe_json_loads(row["recipients_json"], []),
        "subject": row["subject"],
        "body_text": row["body_text"],
        "received_at": row["received_at"],
        "category": row["category"],
        "status": row["status"],
        "due_date": row["due_date"],
        "extracted": _safe_json_loads(row["extracted_json"], {}),
        "ai_summary": row["ai_summary"],
        "draft_reply": row["draft_reply"],
        "linked_vendor_id": row["linked_vendor_id"],
        "linked_vendor_name": row["linked_vendor_name"] if "linked_vendor_name" in keys else None,
        "linked_invoice_id": row["linked_invoice_id"],
        "linked_invoice_number": row["linked_invoice_number"] if "linked_invoice_number" in keys else None,
        "is_sent": bool(row["is_sent"]),
        "created_at": row["created_at"],
    }


def list_email_accounts(conn: sqlite3.Connection, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM email_accounts WHERE workspace_id = ? ORDER BY id DESC",
        (workspace_id,),
    ).fetchall()
    return [_row_to_account(r) for r in rows]


def create_email_account(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    provider: str,
    email_address: str,
    display_name: Optional[str] = None,
    host: Optional[str] = None,
    port: Optional[int] = None,
    username: Optional[str] = None,
    authorized: bool = False,
) -> Dict[str, Any]:
    if not authorized:
        raise EmailServiceError(
            "Explicit authorization (authorized=true) is required to connect an email account.",
            status_code=400,
        )
    prov = (provider or "").strip().lower()
    if prov not in VALID_PROVIDERS:
        raise EmailServiceError(
            f"Unsupported provider '{provider}'. Allowed: {', '.join(sorted(VALID_PROVIDERS))}.",
            status_code=400,
        )
    addr = (email_address or "").strip().lower()
    if "@" not in addr or len(addr) < 5:
        raise EmailServiceError("A valid email_address is required.", status_code=400)

    # Never store plaintext secrets in SQLite; only record env var name if configured.
    secret_env_key: Optional[str] = None
    for candidate in _PROVIDER_SECRET_ENV_CANDIDATES.get(prov, ()):
        if (os.getenv(candidate) or "").strip():
            secret_env_key = candidate
            break

    clean_host = (host or "").strip() or None
    if prov == "imap" and clean_host and secret_env_key and (os.getenv("IMAP_USER") or username):
        account_status = "connected"
    else:
        account_status = "authorized_manual"

    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO email_accounts (
            workspace_id, provider, email_address, display_name, host, port,
            username, secret_env_key, status, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            auth.workspace_id,
            prov,
            addr,
            (display_name or "").strip(),
            clean_host,
            int(port) if port is not None else 993,
            (username or "").strip() or None,
            secret_env_key,
            account_status,
            auth.user_id,
            now,
        ),
    )
    conn.commit()
    account_id = int(cur.lastrowid)
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email_account.connected",
        entity_type="email_account",
        entity_id=account_id,
        summary=f"Authorized {prov} email account '{addr}' ({account_status}).",
        details={"provider": prov, "secret_env_key": secret_env_key},
    )
    row = conn.execute(
        "SELECT * FROM email_accounts WHERE id = ? AND workspace_id = ?",
        (account_id, auth.workspace_id),
    ).fetchone()
    assert row is not None
    return _row_to_account(row)


def list_emails(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    search: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses = ["e.workspace_id = ?"]
    params: List[Any] = [workspace_id]
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(e.subject LIKE ? OR e.body_text LIKE ? OR COALESCE(e.sender_name, '') LIKE ? "
            "OR COALESCE(e.sender_email, '') LIKE ?)"
        )
        params.extend([like, like, like, like])
    if category and category != "all":
        clauses.append("e.category = ?")
        params.append(category)
    if status and status != "all":
        clauses.append("e.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT e.*,
               v.name AS linked_vendor_name,
               i.invoice_number AS linked_invoice_number
        FROM emails e
        LEFT JOIN vendors v ON v.id = e.linked_vendor_id AND v.workspace_id = e.workspace_id
        LEFT JOIN invoices i ON i.id = e.linked_invoice_id AND i.workspace_id = e.workspace_id
        WHERE {where_sql}
        ORDER BY e.received_at DESC, e.id DESC
        """,
        params,
    ).fetchall()
    return [_row_to_email(r) for r in rows]


def get_email_by_id(
    conn: sqlite3.Connection, email_id: int, *, workspace_id: int
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT e.*,
               v.name AS linked_vendor_name,
               i.invoice_number AS linked_invoice_number
        FROM emails e
        LEFT JOIN vendors v ON v.id = e.linked_vendor_id AND v.workspace_id = e.workspace_id
        LEFT JOIN invoices i ON i.id = e.linked_invoice_id AND i.workspace_id = e.workspace_id
        WHERE e.id = ? AND e.workspace_id = ?
        LIMIT 1
        """,
        (email_id, workspace_id),
    ).fetchone()
    return _row_to_email(row) if row else None


def import_email(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    subject: str,
    body_text: str,
    sender_name: Optional[str] = None,
    sender_email: Optional[str] = None,
    recipients: Any = None,
    received_at: Optional[str] = None,
    account_id: Optional[int] = None,
    message_id_header: Optional[str] = None,
) -> Dict[str, Any]:
    clean_subject = (subject or "").strip() or "(No Subject)"
    clean_body = (body_text or "").strip()
    if not clean_body:
        raise EmailServiceError("Email body_text cannot be empty.", status_code=400)

    if account_id is not None:
        acct = conn.execute(
            "SELECT id FROM email_accounts WHERE id = ? AND workspace_id = ?",
            (account_id, auth.workspace_id),
        ).fetchone()
        if acct is None:
            raise EmailServiceError("Referenced email account not found in workspace.", status_code=404)

    recip_list = _normalize_recipients(recipients)
    vendor = _match_vendor(
        conn,
        auth.workspace_id,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=clean_subject,
        body_text=clean_body,
    )
    invoice = _match_invoice(conn, auth.workspace_id, subject=clean_subject, body_text=clean_body)

    linked_vendor_id = int(vendor["id"]) if vendor else None
    linked_invoice_id = int(invoice["id"]) if invoice else None
    if linked_vendor_id is None and invoice and invoice.get("vendor_id"):
        linked_vendor_id = int(invoice["vendor_id"])

    category = classify_email(clean_subject, clean_body, linked_invoice_id=linked_invoice_id)
    due_date = extract_due_date(clean_subject, clean_body)
    if due_date is None and invoice and invoice.get("due_date") and category in ("payment_reminder", "invoice"):
        due_date = str(invoice["due_date"])[:10]

    needs_reply = detect_needs_reply(clean_subject, clean_body, category)
    status = "needs_reply" if needs_reply else "unread"
    thread_id = _compute_thread_id(conn, auth.workspace_id, clean_subject)

    extracted: Dict[str, Any] = {
        "auto_classified": True,
        "needs_reply": needs_reply,
        "matched_vendor_name": vendor["name"] if vendor else (invoice["vendor_name"] if invoice else None),
        "matched_invoice_number": invoice["invoice_number"] if invoice else None,
        "invoice_amount": _to_decimal_str(invoice["total_amount"]) if invoice else None,
        "invoice_status": invoice["status"] if invoice else None,
    }
    inv_nums = list(dict.fromkeys(m.group(1) for m in _INV_NUM_RE.finditer(f"{clean_subject}\n{clean_body}")))
    if inv_nums:
        extracted["mentioned_references"] = inv_nums[:10]

    now = utc_now_iso()
    recv_ts = (received_at or "").strip() or now
    cur = conn.execute(
        """
        INSERT INTO emails (
            workspace_id, account_id, thread_id, message_id_header, direction,
            sender_name, sender_email, recipients_json, subject, body_text,
            received_at, category, status, due_date, extracted_json,
            linked_vendor_id, linked_invoice_id, is_sent, created_at
        ) VALUES (?, ?, ?, ?, 'inbound', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            auth.workspace_id,
            account_id,
            thread_id,
            (message_id_header or "").strip() or None,
            (sender_name or "").strip() or None,
            (sender_email or "").strip().lower() or None,
            json.dumps(recip_list, ensure_ascii=False),
            clean_subject,
            clean_body,
            recv_ts,
            category,
            status,
            due_date,
            json.dumps(extracted, ensure_ascii=False),
            linked_vendor_id,
            linked_invoice_id,
            now,
        ),
    )
    conn.commit()
    email_id = int(cur.lastrowid)

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email.imported",
        entity_type="email",
        entity_id=email_id,
        summary=f"Imported email '{clean_subject}' ({category}, {status}).",
        details={
            "category": category,
            "status": status,
            "linked_vendor_id": linked_vendor_id,
            "linked_invoice_id": linked_invoice_id,
        },
    )
    emit_event(
        conn,
        workspace_id=auth.workspace_id,
        event_type="email.imported",
        entity_type="email",
        entity_id=str(email_id),
        payload={
            "subject": clean_subject,
            "category": category,
            "status": status,
            "due_date": due_date,
            "linked_vendor_id": linked_vendor_id,
            "linked_invoice_id": linked_invoice_id,
        },
    )
    record = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    assert record is not None
    return record


def _strip_html(raw_html: str) -> str:
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"</p\s*>", "\n\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_eml_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    if not raw_bytes:
        raise EmailServiceError("Uploaded .eml file is empty.", status_code=400)
    try:
        msg = email.parser.BytesParser(policy=policy.default).parsebytes(raw_bytes)
    except Exception as exc:
        raise EmailServiceError(f"Failed to parse .eml file: {exc}", status_code=400)

    sender_name, sender_email = parseaddr(str(msg.get("From", "")))
    recip_headers = msg.get_all("To", []) + msg.get_all("Cc", [])
    recipients = [addr for _, addr in getaddresses([str(h) for h in recip_headers]) if addr]
    subject = str(msg.get("Subject", "")).strip() or "(No Subject)"
    message_id = str(msg.get("Message-ID", "")).strip() or None

    received_at: Optional[str] = None
    date_hdr = msg.get("Date")
    if date_hdr:
        try:
            dt = parsedate_to_datetime(str(date_hdr))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            received_at = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            received_at = None

    plain_parts: List[str] = []
    html_parts: List[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "").lower()
            if disp == "attachment":
                continue
            ctype = part.get_content_type()
            try:
                content = part.get_content()
            except Exception:
                payload = part.get_payload(decode=True) or b""
                content = payload.decode("utf-8", errors="replace")
            if not isinstance(content, str):
                continue
            if ctype == "text/plain":
                plain_parts.append(content.strip())
            elif ctype == "text/html":
                html_parts.append(content)
    else:
        ctype = msg.get_content_type()
        try:
            content = msg.get_content()
        except Exception:
            payload = msg.get_payload(decode=True) or b""
            content = payload.decode("utf-8", errors="replace")
        if isinstance(content, str):
            if ctype == "text/html":
                html_parts.append(content)
            else:
                plain_parts.append(content.strip())

    body_text = "\n\n".join(p for p in plain_parts if p).strip()
    if not body_text and html_parts:
        body_text = _strip_html("\n\n".join(html_parts))
    if not body_text:
        raise EmailServiceError("No readable text body found in uploaded .eml file.", status_code=400)

    return {
        "sender_name": sender_name.strip() or None,
        "sender_email": sender_email.strip().lower() or None,
        "recipients": recipients,
        "subject": subject,
        "body_text": body_text,
        "received_at": received_at,
        "message_id_header": message_id,
    }


def _extract_email_heuristics(
    subject: str,
    body_text: str,
    sender_name: Optional[str],
    linked_vendor: Optional[Dict[str, Any]],
    linked_invoice: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    text = f"{subject}\n{body_text}"
    inv_match = _INV_NUM_RE.search(text)
    gstin_match = _GSTIN_RE.search(text)
    amt_match = _AMOUNT_RE.search(text)

    currency = None
    amount = None
    if amt_match:
        cur_raw = amt_match.group("cur").upper().replace(".", "")
        currency = {
            "₹": "INR", "RS": "INR", "INR": "INR",
            "$": "USD", "USD": "USD",
            "€": "EUR", "EUR": "EUR",
            "£": "GBP", "GBP": "GBP",
        }.get(cur_raw, cur_raw)
        amount = _to_decimal_str(amt_match.group("amt"))

    due_date = extract_due_date(subject, body_text)
    if due_date is None and linked_invoice and linked_invoice.get("due_date"):
        due_date = str(linked_invoice["due_date"])[:10]

    category = classify_email(
        subject, body_text, linked_invoice_id=int(linked_invoice["id"]) if linked_invoice else None
    )
    needs_reply = detect_needs_reply(subject, body_text, category)
    lower = text.lower()
    if any(k in lower for k in ("urgent", "asap", "immediately", "final notice", "overdue")):
        urgency = "high"
    elif category in ("payment_reminder", "approval") or due_date:
        urgency = "medium"
    else:
        urgency = "low"

    action_items: List[str] = []
    for line in body_text.splitlines():
        clean = line.strip()
        if not clean or len(clean) > 200:
            continue
        if re.search(r"\b(please|kindly|need you|action required|due|overdue|approve|confirm|share|send)\b", clean, re.I):
            action_items.append(clean)
        if len(action_items) >= 4:
            break

    first_sentence = re.split(r"(?<=[.!?])\s+", body_text.strip())[0][:220] if body_text.strip() else ""
    sender_label = sender_name or "Sender"
    summary_parts = [f"{category.replace('_', ' ').title()} email from {sender_label}: \"{subject}\"."]
    if linked_invoice:
        summary_parts.append(
            f"Matches invoice {linked_invoice['invoice_number']} (status: {linked_invoice['status']})."
        )
    if due_date:
        summary_parts.append(f"Deadline/due date: {due_date}.")
    if first_sentence and len(" ".join(summary_parts)) < 320:
        summary_parts.append(first_sentence)

    return {
        "summary": " ".join(summary_parts),
        "category": category,
        "due_date": due_date,
        "needs_reply": needs_reply,
        "urgency": urgency,
        "invoice_metadata": {
            "invoice_number": (linked_invoice["invoice_number"] if linked_invoice else (inv_match.group(1) if inv_match else None)),
            "vendor_name": (linked_vendor["name"] if linked_vendor else (linked_invoice["vendor_name"] if linked_invoice else None)),
            "amount": amount or (_to_decimal_str(linked_invoice["total_amount"]) if linked_invoice else None),
            "currency": currency or (linked_invoice.get("currency") if linked_invoice else None),
            "gstin": gstin_match.group(1) if gstin_match else (linked_invoice.get("gstin") if linked_invoice else None),
            "due_date": due_date,
        },
        "action_items": action_items,
        "analysis_source": "heuristic_fallback",
    }


def analyze_email(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    email_id: int,
) -> Dict[str, Any]:
    record = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    if record is None:
        raise EmailServiceError("Email not found.", status_code=404)

    vendor = _match_vendor(
        conn,
        auth.workspace_id,
        sender_email=record["sender_email"],
        sender_name=record["sender_name"],
        subject=record["subject"],
        body_text=record["body_text"],
    )
    invoice = _match_invoice(conn, auth.workspace_id, subject=record["subject"], body_text=record["body_text"])

    heuristics = _extract_email_heuristics(
        record["subject"],
        record["body_text"],
        record["sender_name"],
        vendor,
        invoice,
    )

    known_vendors = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM vendors WHERE workspace_id = ? ORDER BY id DESC LIMIT 40",
            (auth.workspace_id,),
        ).fetchall()
    ]
    known_invoices = [
        r["invoice_number"]
        for r in conn.execute(
            "SELECT invoice_number FROM invoices WHERE workspace_id = ? AND invoice_number IS NOT NULL ORDER BY id DESC LIMIT 40",
            (auth.workspace_id,),
        ).fetchall()
    ]

    prompt = (
        "Analyze this business email and return ONLY valid JSON with keys:\n"
        '{"summary": string, "category": "invoice"|"payment_reminder"|"approval"|"general", '
        '"due_date": "YYYY-MM-DD"|null, "needs_reply": boolean, "urgency": "low"|"medium"|"high", '
        '"invoice_metadata": {"invoice_number": string|null, "vendor_name": string|null, '
        '"amount": string|null, "currency": string|null, "gstin": string|null, "due_date": "YYYY-MM-DD"|null}, '
        '"action_items": [string], "matched_vendor_name": string|null, "matched_invoice_number": string|null}.\n'
        "Do NOT invent facts not present in the email.\n\n"
        f"Known workspace vendors: {json.dumps(known_vendors)}\n"
        f"Known workspace invoice numbers: {json.dumps(known_invoices)}\n\n"
        f"From: {record['sender_name'] or ''} <{record['sender_email'] or ''}>\n"
        f"Subject: {record['subject']}\n"
        f"Body:\n{record['body_text'][:6000]}"
    )

    ai_result = generate_json(
        prompt,
        system_instruction="You are a careful business operations & AP email analyst. Return strict JSON.",
        settings=settings,
        fallback=None,
    )

    analysis_source = "heuristic_fallback"
    merged = dict(heuristics)
    if isinstance(ai_result, dict):
        analysis_source = "gemini"
        if ai_result.get("summary"):
            merged["summary"] = str(ai_result["summary"]).strip()
        cat = str(ai_result.get("category") or "").strip().lower()
        if cat in VALID_CATEGORIES:
            merged["category"] = cat
        ai_due = _parse_iso_date(str(ai_result.get("due_date") or "")) if ai_result.get("due_date") else None
        if ai_due:
            merged["due_date"] = ai_due
        if isinstance(ai_result.get("needs_reply"), bool):
            merged["needs_reply"] = ai_result["needs_reply"]
        urg = str(ai_result.get("urgency") or "").strip().lower()
        if urg in ("low", "medium", "high"):
            merged["urgency"] = urg
        if isinstance(ai_result.get("invoice_metadata"), dict):
            im = ai_result["invoice_metadata"]
            merged["invoice_metadata"] = {
                "invoice_number": im.get("invoice_number") or heuristics["invoice_metadata"]["invoice_number"],
                "vendor_name": im.get("vendor_name") or heuristics["invoice_metadata"]["vendor_name"],
                "amount": _to_decimal_str(im.get("amount")) or heuristics["invoice_metadata"]["amount"],
                "currency": im.get("currency") or heuristics["invoice_metadata"]["currency"],
                "gstin": im.get("gstin") or heuristics["invoice_metadata"]["gstin"],
                "due_date": (
                    _parse_iso_date(str(im.get("due_date")))
                    if im.get("due_date")
                    else merged["due_date"]
                ),
            }
        if isinstance(ai_result.get("action_items"), list):
            merged["action_items"] = [str(a).strip() for a in ai_result["action_items"] if str(a).strip()][:8]

        # Attempt AI-suggested match strictly verified against workspace SQLite rows
        if invoice is None and ai_result.get("matched_invoice_number"):
            cand_no = str(ai_result["matched_invoice_number"]).strip()
            row_inv = conn.execute(
                "SELECT id, invoice_number, vendor_id, vendor_name, due_date, total_amount, currency, status, gstin "
                "FROM invoices WHERE workspace_id = ? AND LOWER(invoice_number) = LOWER(?) LIMIT 1",
                (auth.workspace_id, cand_no),
            ).fetchone()
            if row_inv:
                invoice = dict(row_inv)
        if vendor is None and ai_result.get("matched_vendor_name"):
            cand_v = str(ai_result["matched_vendor_name"]).strip()
            row_v = conn.execute(
                "SELECT id, name, normalized_name, email, website FROM vendors "
                "WHERE workspace_id = ? AND LOWER(name) = LOWER(?) LIMIT 1",
                (auth.workspace_id, cand_v),
            ).fetchone()
            if row_v:
                vendor = dict(row_v)

    merged["analysis_source"] = analysis_source
    linked_vendor_id = int(vendor["id"]) if vendor else (int(invoice["vendor_id"]) if invoice and invoice.get("vendor_id") else record["linked_vendor_id"])
    linked_invoice_id = int(invoice["id"]) if invoice else record["linked_invoice_id"]

    new_status = record["status"]
    if new_status == "unread" and merged["needs_reply"]:
        new_status = "needs_reply"

    extracted_payload = {
        **record["extracted"],
        **merged,
        "analyzed_at": utc_now_iso(),
        "matched_vendor_name": vendor["name"] if vendor else record.get("linked_vendor_name"),
        "matched_invoice_number": invoice["invoice_number"] if invoice else record.get("linked_invoice_number"),
    }

    conn.execute(
        """
        UPDATE emails
        SET ai_summary = ?, category = ?, status = ?, due_date = ?,
            extracted_json = ?, linked_vendor_id = ?, linked_invoice_id = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            merged["summary"],
            merged["category"],
            new_status,
            merged["due_date"],
            json.dumps(extracted_payload, ensure_ascii=False),
            linked_vendor_id,
            linked_invoice_id,
            email_id,
            auth.workspace_id,
        ),
    )
    conn.commit()

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email.analyzed",
        entity_type="email",
        entity_id=email_id,
        summary=f"Analyzed email '{record['subject']}' ({analysis_source}).",
        details={"category": merged["category"], "source": analysis_source},
    )
    updated = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    assert updated is not None
    return updated


def draft_email_reply(
    conn: sqlite3.Connection,
    *,
    settings: Settings,
    auth: AuthContext,
    email_id: int,
    instruction: Optional[str] = None,
) -> Dict[str, Any]:
    record = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    if record is None:
        raise EmailServiceError("Email not found.", status_code=404)

    inv_context = ""
    if record["linked_invoice_id"]:
        inv = conn.execute(
            "SELECT invoice_number, vendor_name, total_amount, currency, status, due_date "
            "FROM invoices WHERE id = ? AND workspace_id = ?",
            (record["linked_invoice_id"], auth.workspace_id),
        ).fetchone()
        if inv:
            amt = _to_decimal_str(inv["total_amount"]) or "N/A"
            inv_context = (
                f"Linked invoice record: {inv['invoice_number']} | Vendor: {inv['vendor_name']} | "
                f"Amount: {inv['currency'] or 'INR'} {amt} | Status: {inv['status']} | "
                f"Due date: {inv['due_date'] or 'N/A'}"
            )

    clean_instruction = (instruction or "").strip()
    recipient_label = record["sender_name"] or record["sender_email"] or "there"
    fallback_lines = [
        f"Hello {recipient_label},",
        "",
        f"Thank you for your email regarding \"{record['subject']}\".",
    ]
    if inv_context and record["linked_invoice_number"]:
        inv_row = conn.execute(
            "SELECT status, due_date FROM invoices WHERE id = ? AND workspace_id = ?",
            (record["linked_invoice_id"], auth.workspace_id),
        ).fetchone()
        status_txt = inv_row["status"] if inv_row else "under review"
        fallback_lines.append(
            f"We have located invoice {record['linked_invoice_number']} in our records (current status: {status_txt})."
        )
    if clean_instruction:
        fallback_lines.append(f"Regarding your note: {clean_instruction}")
    else:
        fallback_lines.append("Our team is reviewing this and will follow up with the next update shortly.")
    fallback_lines.extend(["", "Best regards,", auth.full_name, auth.workspace_name])
    fallback_draft = "\n".join(fallback_lines)

    prompt = (
        "Draft a concise, polite, professional business email reply.\n"
        "Only cite facts explicitly provided below. Never fabricate payment confirmation dates or wire references.\n"
        "Output ONLY the reply body (no subject line wrapper, no markdown fences).\n\n"
        f"Sender of original email: {record['sender_name'] or ''} <{record['sender_email'] or ''}>\n"
        f"Original subject: {record['subject']}\n"
        f"Original email:\n{record['body_text'][:4000]}\n\n"
        f"{inv_context}\n"
        f"User instruction: {clean_instruction or 'Acknowledge receipt professionally and confirm next steps.'}\n"
        f"Sign off as: {auth.full_name}, {auth.workspace_name}"
    )

    generated = generate_text(
        prompt,
        system_instruction="You draft clear, accurate corporate emails for human review before sending.",
        settings=settings,
        temperature=0.2,
        fallback="",
    )
    if generated:
        draft_text = generated
        generation_source = "gemini"
    else:
        draft_text = fallback_draft
        generation_source = "template_fallback"

    # Never mark is_sent=1 here; strictly draft storage only.
    conn.execute(
        "UPDATE emails SET draft_reply = ? WHERE id = ? AND workspace_id = ?",
        (draft_text, email_id, auth.workspace_id),
    )
    conn.commit()

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email.draft_created",
        entity_type="email",
        entity_id=email_id,
        summary=f"Drafted reply for '{record['subject']}' ({generation_source}).",
        details={"source": generation_source, "has_instruction": bool(clean_instruction)},
    )
    updated = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    assert updated is not None
    return {**updated, "generation_source": generation_source}


def get_smtp_status() -> Dict[str, Any]:
    host = (os.getenv("SMTP_HOST") or "").strip()
    user = (os.getenv("SMTP_USER") or "").strip()
    password = (os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS") or "").strip()
    port_raw = (os.getenv("SMTP_PORT") or "587").strip()
    sender = (os.getenv("SMTP_FROM") or user).strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 587
    configured = bool(host and user and password)
    return {
        "configured": configured,
        "host_set": bool(host),
        "user_set": bool(user),
        "password_set": bool(password),
        "from_address_set": bool(sender),
        "port": port,
    }


def _send_via_smtp(*, to_address: str, subject: str, body_text: str) -> None:
    host = (os.getenv("SMTP_HOST") or "").strip()
    user = (os.getenv("SMTP_USER") or "").strip()
    password = (os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS") or "").strip()
    sender = (os.getenv("SMTP_FROM") or user).strip()
    port_raw = (os.getenv("SMTP_PORT") or "587").strip()
    use_tls = (os.getenv("SMTP_USE_TLS") or "true").strip().lower() not in ("0", "false", "no")
    try:
        port = int(port_raw)
    except ValueError:
        port = 587

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body_text)

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=10) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=10) as server:
            if use_tls:
                server.starttls()
            server.login(user, password)
            server.send_message(msg)


def _resolve_reply_recipient(record: Dict[str, Any]) -> str:
    if record["direction"] == "inbound" and record.get("sender_email"):
        return str(record["sender_email"]).strip().lower()
    recips = record.get("recipients") or []
    if recips:
        return str(recips[0]).strip().lower()
    if record.get("sender_email"):
        return str(record["sender_email"]).strip().lower()
    return ""


def compute_send_payload_hash(
    *,
    email_id: int,
    workspace_id: int,
    user_id: int,
    recipient: str,
    subject: str,
    draft_reply: str,
) -> str:
    canonical = json.dumps(
        {
            "email_id": int(email_id),
            "workspace_id": int(workspace_id),
            "user_id": int(user_id),
            "recipient": recipient.strip().lower(),
            "subject": subject.strip(),
            "draft_reply": draft_reply.strip(),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def request_send_confirmation(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    email_id: int,
    ttl_seconds: int = 300,
) -> Dict[str, Any]:
    record = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    if record is None:
        raise EmailServiceError("Email not found.", status_code=404)

    draft = (record.get("draft_reply") or "").strip()
    if not draft:
        raise EmailServiceError(
            "No draft reply exists for this email. Generate or save a draft before requesting send confirmation.",
            status_code=400,
        )
    recipient = _resolve_reply_recipient(record)
    if not recipient or "@" not in recipient:
        raise EmailServiceError(
            "No valid recipient email address found on this message.",
            status_code=400,
        )

    payload_hash = compute_send_payload_hash(
        email_id=email_id,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        recipient=recipient,
        subject=record["subject"],
        draft_reply=draft,
    )
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    label = f"Send reply to {recipient} — {record['subject'][:80]}"

    # Supersede any prior pending confirmation for the same user & email
    conn.execute(
        """
        UPDATE external_confirmations
        SET status = 'cancelled', resolved_at = ?
        WHERE workspace_id = ? AND user_id = ? AND target_type = 'email'
          AND target_id = ? AND status = 'pending'
        """,
        (now.isoformat(), auth.workspace_id, auth.user_id, str(email_id)),
    )
    cur = conn.execute(
        """
        INSERT INTO external_confirmations (
            workspace_id, user_id, action, target_type, target_id,
            target_label, payload_hash, status, expires_at, created_at
        ) VALUES (?, ?, 'send_email', 'email', ?, ?, ?, 'pending', ?, ?)
        """,
        (
            auth.workspace_id,
            auth.user_id,
            str(email_id),
            label,
            payload_hash,
            expires_at,
            now.isoformat(),
        ),
    )
    conn.commit()
    confirmation_id = int(cur.lastrowid)
    smtp = get_smtp_status()

    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email.send_requested",
        entity_type="email",
        entity_id=email_id,
        summary=f"Staged send confirmation #{confirmation_id} for reply to {recipient}.",
        details={"confirmation_id": confirmation_id, "smtp_configured": smtp["configured"]},
    )
    msg = (
        f"Confirm sending this drafted reply to {recipient}. "
        + (
            "SMTP is configured; confirming will dispatch via SMTP."
            if smtp["configured"]
            else "SMTP is not configured; confirming will record an authorized outbound log without network dispatch."
        )
    )
    return {
        "confirmation_id": confirmation_id,
        "requires_confirmation": True,
        "expires_at": expires_at,
        "recipient": recipient,
        "target_label": label,
        "payload_hash": payload_hash,
        "smtp_configured": smtp["configured"],
        "message": msg,
    }


def resolve_send_confirmation(
    conn: sqlite3.Connection,
    *,
    auth: AuthContext,
    confirmation_id: int,
    decision: str,
) -> Dict[str, Any]:
    dec = (decision or "").strip().lower()
    if dec not in ("confirm", "cancel"):
        raise EmailServiceError("Decision must be 'confirm' or 'cancel'.", status_code=400)

    row = conn.execute(
        """
        SELECT * FROM external_confirmations
        WHERE id = ? AND workspace_id = ? AND user_id = ? AND target_type = 'email'
        LIMIT 1
        """,
        (confirmation_id, auth.workspace_id, auth.user_id),
    ).fetchone()
    if row is None:
        raise EmailServiceError("Confirmation request not found.", status_code=404)
    if row["status"] != "pending":
        raise EmailServiceError(
            f"Confirmation request is already '{row['status']}'.",
            status_code=409,
        )

    now = datetime.now(timezone.utc)
    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now >= expires_at:
        conn.execute(
            "UPDATE external_confirmations SET status = 'expired', resolved_at = ? WHERE id = ?",
            (now.isoformat(), confirmation_id),
        )
        conn.commit()
        raise EmailServiceError(
            "Confirmation expired. Please request approval again.",
            status_code=410,
        )

    email_id = int(row["target_id"])
    if dec == "cancel":
        conn.execute(
            "UPDATE external_confirmations SET status = 'cancelled', resolved_at = ? WHERE id = ?",
            (now.isoformat(), confirmation_id),
        )
        conn.commit()
        log_audit_event(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            user_name=auth.full_name,
            module="email",
            action="email.send_cancelled",
            entity_type="email",
            entity_id=email_id,
            summary=f"Cancelled send confirmation #{confirmation_id}.",
        )
        return {
            "confirmation_id": confirmation_id,
            "email_id": email_id,
            "status": "cancelled",
            "sent": False,
            "message": "Outbound reply cancelled. No email was sent or logged.",
        }

    # Verify TOCTOU-safe payload hash against current DB state
    record = get_email_by_id(conn, email_id, workspace_id=auth.workspace_id)
    if record is None:
        conn.execute(
            "UPDATE external_confirmations SET status = 'cancelled', resolved_at = ? WHERE id = ?",
            (now.isoformat(), confirmation_id),
        )
        conn.commit()
        raise EmailServiceError("Target email no longer exists.", status_code=404)

    draft = (record.get("draft_reply") or "").strip()
    recipient = _resolve_reply_recipient(record)
    computed_hash = compute_send_payload_hash(
        email_id=email_id,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        recipient=recipient,
        subject=record["subject"],
        draft_reply=draft,
    )
    if not draft or not hmac.compare_digest(computed_hash, str(row["payload_hash"])):
        conn.execute(
            "UPDATE external_confirmations SET status = 'cancelled', resolved_at = ? WHERE id = ?",
            (now.isoformat(), confirmation_id),
        )
        conn.commit()
        raise EmailServiceError(
            "Draft reply or recipient changed after confirmation was requested. Please re-request approval.",
            status_code=409,
        )

    reply_subject = record["subject"] if record["subject"].lower().startswith("re:") else f"Re: {record['subject']}"
    smtp = get_smtp_status()

    if smtp["configured"]:
        try:
            _send_via_smtp(to_address=recipient, subject=reply_subject, body_text=draft)
        except Exception as exc:
            logger.warning("SMTP dispatch failed for confirmation #%s: %s", confirmation_id, exc)
            raise EmailServiceError(
                f"SMTP dispatch failed (email NOT marked sent): {exc}",
                status_code=502,
            )

        conn.execute(
            "UPDATE external_confirmations SET status = 'confirmed', resolved_at = ? WHERE id = ?",
            (now.isoformat(), confirmation_id),
        )
        conn.execute(
            "UPDATE emails SET is_sent = 1, status = 'replied' WHERE id = ? AND workspace_id = ?",
            (email_id, auth.workspace_id),
        )
        conn.execute(
            """
            INSERT INTO emails (
                workspace_id, account_id, thread_id, direction, sender_name, sender_email,
                recipients_json, subject, body_text, received_at, category, status,
                extracted_json, linked_vendor_id, linked_invoice_id, is_sent, created_at
            ) VALUES (?, ?, ?, 'outbound', ?, ?, ?, ?, ?, ?, ?, 'replied', ?, ?, ?, 1, ?)
            """,
            (
                auth.workspace_id,
                record["account_id"],
                record["thread_id"],
                auth.full_name,
                (os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or auth.email).strip(),
                json.dumps([recipient], ensure_ascii=False),
                reply_subject,
                draft,
                now.isoformat(),
                record["category"],
                json.dumps({"confirmation_id": confirmation_id, "dispatched_via": "smtp", "in_reply_to": email_id}),
                record["linked_vendor_id"],
                record["linked_invoice_id"],
                now.isoformat(),
            ),
        )
        conn.commit()
        log_audit_event(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            user_name=auth.full_name,
            module="email",
            action="email.sent",
            entity_type="email",
            entity_id=email_id,
            summary=f"Dispatched reply via SMTP to {recipient}.",
            details={"confirmation_id": confirmation_id},
        )
        emit_event(
            conn,
            workspace_id=auth.workspace_id,
            event_type="email.sent",
            entity_type="email",
            entity_id=str(email_id),
            payload={"recipient": recipient, "subject": reply_subject},
        )
        return {
            "confirmation_id": confirmation_id,
            "email_id": email_id,
            "status": "confirmed",
            "sent": True,
            "message": f"Reply confirmed and dispatched via SMTP to {recipient}.",
        }

    # SMTP not configured: record authorized outbound log honestly without claiming network dispatch.
    conn.execute(
        "UPDATE external_confirmations SET status = 'confirmed', resolved_at = ? WHERE id = ?",
        (now.isoformat(), confirmation_id),
    )
    updated_extracted = {
        **record["extracted"],
        "outbound_authorized_at": now.isoformat(),
        "outbound_confirmation_id": confirmation_id,
        "outbound_dispatch_mode": "log_only",
    }
    conn.execute(
        "UPDATE emails SET extracted_json = ? WHERE id = ? AND workspace_id = ?",
        (json.dumps(updated_extracted, ensure_ascii=False), email_id, auth.workspace_id),
    )
    conn.execute(
        """
        INSERT INTO emails (
            workspace_id, account_id, thread_id, direction, sender_name, sender_email,
            recipients_json, subject, body_text, received_at, category, status,
            extracted_json, linked_vendor_id, linked_invoice_id, is_sent, created_at
        ) VALUES (?, ?, ?, 'outbound', ?, ?, ?, ?, ?, ?, ?, 'read', ?, ?, ?, 0, ?)
        """,
        (
            auth.workspace_id,
            record["account_id"],
            record["thread_id"],
            auth.full_name,
            auth.email,
            json.dumps([recipient], ensure_ascii=False),
            reply_subject,
            draft,
            now.isoformat(),
            record["category"],
            json.dumps({"confirmation_id": confirmation_id, "dispatched_via": "outbound_log_only", "in_reply_to": email_id}),
            record["linked_vendor_id"],
            record["linked_invoice_id"],
            now.isoformat(),
        ),
    )
    conn.commit()
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="email",
        action="email.outbound_logged",
        entity_type="email",
        entity_id=email_id,
        summary=f"Authorized outbound reply to {recipient} logged (SMTP not configured).",
        details={"confirmation_id": confirmation_id, "is_sent": False},
    )
    return {
        "confirmation_id": confirmation_id,
        "email_id": email_id,
        "status": "confirmed",
        "sent": False,
        "message": (
            "Authorized draft confirmed and recorded as outbound log "
            "(configure SMTP_HOST/SMTP_USER env vars for live SMTP dispatch)"
        ),
    }
