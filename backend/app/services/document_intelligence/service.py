"""Document intelligence: AI/heuristic classification, metadata extraction, relationships, expiry, and diffing."""

from datetime import date, datetime
import difflib
import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings
from app.core.events import emit_event
from app.core.gemini_helper import generate_json
from app.core.security import utc_now_iso
from app.services.knowledge.document_processor import process_document
from app.services.knowledge.vector_store import VectorStore

logger = logging.getLogger("nexus.document_intel")

ALLOWED_DOC_TYPES = (
    "Contract",
    "Policy",
    "Invoice",
    "Report",
    "SLA",
    "HR",
    "Legal",
    "Technical",
    "Other",
)
ALLOWED_RELATION_TYPES = ("related", "supersedes", "references", "appendix")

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

_DOC_TYPE_KEYWORDS: Dict[str, List[str]] = {
    "SLA": [
        "sla", "service level", "uptime", "availability", "response time",
        "resolution time", "service credit", "severity level", "p1", "p2", "downtime",
    ],
    "Contract": [
        "contract", "agreement", "msa", "master service", "nda", "non-disclosure",
        "statement of work", "sow", "hereby agree", "termination", "counterparty",
        "effective date", "renewal term", "parties", "signed by",
    ],
    "Policy": [
        "policy", "policies", "guideline", "guidelines", "compliance", "handbook",
        "code of conduct", "procedure", "sop", "leave policy", "expense policy",
        "security policy", "revision history", "applicable to all",
    ],
    "Invoice": [
        "invoice", "tax invoice", "gstin", "bill to", "subtotal", "igst", "cgst",
        "sgst", "amount due", "total payable", "purchase order", "po number",
    ],
    "Report": [
        "report", "quarterly", "annual", "monthly review", "executive summary",
        "financial summary", "kpi", "metrics", "revenue", "findings", "forecast",
        "analysis", "q1", "q2", "q3", "q4", "fy20", "fy2", "performance",
    ],
    "HR": [
        "human resources", "employee", "onboarding", "offer letter", "payroll",
        "compensation", "benefits", "attendance", "pto", "performance review",
        "job description", "employment", "salary",
    ],
    "Legal": [
        "indemnification", "indemnify", "liability", "jurisdiction", "governing law",
        "arbitration", "dispute", "confidentiality", "warranty", "intellectual property",
        "force majeure", "notice period", "legal", "clause",
    ],
    "Technical": [
        "architecture", "api", "endpoint", "deployment", "schema", "database",
        "specification", "infrastructure", "docker", "kubernetes", "pipeline",
        "runbook", "authentication", "encryption", "sdk", "versioning",
    ],
}

_EXPIRY_HINTS = (
    "expir", "valid until", "valid till", "valid through", "end date",
    "termination date", "effective until", "maturity date", "renewal date",
    "expires on", "expiry date", "expiration",
)


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, type(default)) else default
    except (json.JSONDecodeError, TypeError, ValueError):
        return default


def parse_iso_date(raw: Optional[str]) -> Optional[date]:
    """Parse common ISO or human date strings into a date object."""
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()

    # Fast ISO prefix match (handles YYYY-MM-DD and full ISO timestamps)
    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass

    # DD/MM/YYYY or DD-MM-YYYY
    m_dmy = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", s)
    if m_dmy:
        a, b, yr = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if a > 12:
            try:
                return date(yr, b, a)
            except ValueError:
                return None
        if b > 12:
            try:
                return date(yr, a, b)
            except ValueError:
                return None
        try:
            return date(yr, b, a)
        except ValueError:
            return None

    # Month DD, YYYY
    m_mdy = re.match(r"^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$", s)
    if m_mdy:
        mo = _MONTH_MAP.get(m_mdy.group(1).lower())
        if mo:
            try:
                return date(int(m_mdy.group(3)), mo, int(m_mdy.group(2)))
            except ValueError:
                return None

    # DD Month YYYY
    m_dmony = re.match(r"^(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})$", s)
    if m_dmony:
        mo = _MONTH_MAP.get(m_dmony.group(2).lower())
        if mo:
            try:
                return date(int(m_dmony.group(3)), mo, int(m_dmony.group(1)))
            except ValueError:
                return None

    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _normalize_date_str(raw: Optional[str]) -> Optional[str]:
    d = parse_iso_date(raw)
    return d.isoformat() if d else None


def _load_document_row(
    conn: sqlite3.Connection, *, workspace_id: int, doc_id: str
) -> Optional[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            d.*,
            c.name AS collection_name
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id AND c.workspace_id = d.workspace_id
        WHERE d.id = ? AND d.workspace_id = ?
        LIMIT 1
        """,
        (doc_id, workspace_id),
    ).fetchone()


def _load_document_relationships(
    conn: sqlite3.Connection, *, workspace_id: int, doc_id: str
) -> List[Dict[str, Any]]:
    outgoing = conn.execute(
        """
        SELECT
            r.id, r.source_doc_id, r.target_doc_id, r.relation_type, r.note, r.created_at,
            d.filename AS target_filename, d.doc_type AS target_doc_type, d.status AS target_status
        FROM document_relationships r
        JOIN documents d ON d.id = r.target_doc_id AND d.workspace_id = r.workspace_id
        WHERE r.workspace_id = ? AND r.source_doc_id = ?
        ORDER BY r.id DESC
        """,
        (workspace_id, doc_id),
    ).fetchall()

    incoming = conn.execute(
        """
        SELECT
            r.id, r.source_doc_id, r.target_doc_id, r.relation_type, r.note, r.created_at,
            d.filename AS target_filename, d.doc_type AS target_doc_type, d.status AS target_status
        FROM document_relationships r
        JOIN documents d ON d.id = r.source_doc_id AND d.workspace_id = r.workspace_id
        WHERE r.workspace_id = ? AND r.target_doc_id = ?
        ORDER BY r.id DESC
        """,
        (workspace_id, doc_id),
    ).fetchall()

    items: List[Dict[str, Any]] = []
    for r in outgoing:
        items.append(
            {
                "id": int(r["id"]),
                "source_doc_id": r["source_doc_id"],
                "target_doc_id": r["target_doc_id"],
                "target_filename": r["target_filename"],
                "target_doc_type": r["target_doc_type"],
                "target_status": r["target_status"],
                "relation_type": r["relation_type"],
                "direction": "outgoing",
                "note": r["note"] or "",
                "created_at": r["created_at"],
            }
        )
    for r in incoming:
        items.append(
            {
                "id": int(r["id"]),
                "source_doc_id": r["source_doc_id"],
                "target_doc_id": r["target_doc_id"],
                "target_filename": r["target_filename"],
                "target_doc_type": r["target_doc_type"],
                "target_status": r["target_status"],
                "relation_type": r["relation_type"],
                "direction": "incoming",
                "note": r["note"] or "",
                "created_at": r["created_at"],
            }
        )
    return items


def _serialize_doc_detail(
    conn: sqlite3.Connection, row: sqlite3.Row, *, workspace_id: int
) -> Dict[str, Any]:
    exp_raw = row["expires_at"]
    exp_date = parse_iso_date(exp_raw)
    today = date.today()
    days_until_expiry: Optional[int] = (exp_date - today).days if exp_date else None
    is_expired = bool(days_until_expiry is not None and days_until_expiry < 0)

    parent_filename: Optional[str] = None
    if row["parent_document_id"]:
        prow = conn.execute(
            "SELECT filename FROM documents WHERE id = ? AND workspace_id = ?",
            (row["parent_document_id"], workspace_id),
        ).fetchone()
        if prow:
            parent_filename = prow["filename"]

    return {
        "id": row["id"],
        "workspace_id": int(row["workspace_id"]),
        "collection_id": row["collection_id"],
        "collection_name": row["collection_name"],
        "filename": row["filename"],
        "original_filename": row["original_filename"],
        "file_type": row["file_type"],
        "file_size": int(row["file_size"] or 0),
        "status": row["status"],
        "chunks_count": int(row["chunks_count"] or 0),
        "page_count": row["page_count"],
        "version": int(row["version"] or 1),
        "doc_type": row["doc_type"],
        "tags": _safe_json_loads(row["tags_json"], []),
        "summary": row["summary"],
        "important_dates": _safe_json_loads(row["important_dates_json"], []),
        "obligations": _safe_json_loads(row["obligations_json"], []),
        "missing_info": _safe_json_loads(row["missing_info_json"], []),
        "expires_at": row["expires_at"],
        "days_until_expiry": days_until_expiry,
        "is_expired": is_expired,
        "parent_document_id": row["parent_document_id"],
        "parent_filename": parent_filename,
        "extracted_metadata": _safe_json_loads(row["extracted_metadata_json"], {}),
        "content_preview": row["content_preview"],
        "uploaded_at": row["uploaded_at"],
        "updated_at": row["updated_at"],
        "indexed_at": row["indexed_at"],
        "relationships": _load_document_relationships(conn, workspace_id=workspace_id, doc_id=row["id"]),
    }


def _load_document_text(
    doc_row: sqlite3.Row, vector_store: VectorStore, workspace_id: int
) -> Tuple[str, List[Dict[str, Any]]]:
    doc_id = str(doc_row["id"])
    chunks: List[Dict[str, Any]] = []
    try:
        chunks = vector_store.get_document_chunks(doc_id, workspace_id=workspace_id)
    except Exception as exc:
        logger.warning("Failed reading Chroma chunks for %s: %s", doc_id, exc)

    if chunks:
        full_text = "\n\n".join(c["text"].strip() for c in chunks if c.get("text", "").strip())
        if full_text:
            return full_text, chunks

    # Fallback: read directly from disk if preserved
    storage_path = doc_row["storage_path"]
    if storage_path:
        path = Path(storage_path)
        if path.exists() and path.is_file():
            try:
                content = path.read_bytes()
                processed = process_document(
                    doc_row["original_filename"] or path.name,
                    content,
                )
                text = "\n\n".join(p.text for p in processed.pages if p.text.strip())
                return text, []
            except Exception as exc:
                logger.warning("Disk text fallback failed for %s: %s", doc_id, exc)

    # Final fallback: existing preview if stored
    preview = str(doc_row["content_preview"] or "").strip()
    return preview, []


def _extract_dates_from_text(text: str) -> Tuple[List[Dict[str, str]], Optional[str]]:
    patterns = [
        re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
        re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b"),
        re.compile(
            r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*,?\s+\d{4})\b",
            re.IGNORECASE,
        ),
    ]
    seen_iso: set[str] = set()
    extracted: List[Dict[str, str]] = []
    expiry_candidate: Optional[str] = None

    for pat in patterns:
        for match in pat.finditer(text):
            raw_val = match.group(1).strip()
            iso = _normalize_date_str(raw_val)
            if not iso:
                continue
            start = max(0, match.start() - 55)
            end = min(len(text), match.end() + 20)
            context = re.sub(r"\s+", " ", text[start:end]).strip()
            ctx_lower = context.lower()

            label = "Referenced Date"
            if any(h in ctx_lower for h in _EXPIRY_HINTS):
                label = "Expiration / End Date"
                if expiry_candidate is None:
                    expiry_candidate = iso
            elif any(k in ctx_lower for k in ("effective", "commenc", "start date")):
                label = "Effective Date"
            elif any(k in ctx_lower for k in ("due date", "payment due", "payable by")):
                label = "Due Date"
            elif any(k in ctx_lower for k in ("review", "next review", "audit")):
                label = "Review Date"
            elif any(k in ctx_lower for k in ("signed", "executed", "dated", "issued")):
                label = "Issue / Signature Date"

            if iso in seen_iso:
                if label == "Expiration / End Date" and expiry_candidate is None:
                    expiry_candidate = iso
                continue
            seen_iso.add(iso)
            extracted.append({"label": label, "date": iso, "raw": raw_val, "context": context[:120]})
            if len(extracted) >= 12:
                break
        if len(extracted) >= 12:
            break

    return extracted, expiry_candidate


def _heuristic_analyze(filename: str, text: str, file_type: str) -> Dict[str, Any]:
    haystack = f"{filename}\n{text[:15000]}".lower()
    scores: Dict[str, int] = {}
    for dtype, kws in _DOC_TYPE_KEYWORDS.items():
        score = 0
        for kw in kws:
            if kw in filename.lower():
                score += 4
            hits = len(re.findall(r"\b" + re.escape(kw) + r"\b", haystack))
            if hits:
                score += min(hits, 4)
        scores[dtype] = score

    best_type = "Other"
    best_score = 0
    for dtype, sc in scores.items():
        if sc > best_score:
            best_score = sc
            best_type = dtype

    # Tags
    tags: List[str] = []
    if best_type != "Other":
        tags.append(best_type.lower())
    if file_type:
        tags.append(file_type.lower())
    for dtype, kws in _DOC_TYPE_KEYWORDS.items():
        for kw in kws:
            if len(tags) >= 8:
                break
            if " " not in kw and len(kw) >= 4 and re.search(r"\b" + re.escape(kw) + r"\b", haystack):
                if kw not in tags:
                    tags.append(kw)
    year_match = re.search(r"\b(20\d{2})\b", filename + " " + text[:2000])
    if year_match and year_match.group(1) not in tags and len(tags) < 8:
        tags.append(year_match.group(1))

    important_dates, expires_at = _extract_dates_from_text(text)

    # Obligations
    obligations: List[str] = []
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text[:20000])
    ob_pat = re.compile(
        r"\b(shall|must|required to|obligated|responsible for|agrees to|will ensure|within\s+\d+\s+(?:business\s+)?days)\b",
        re.IGNORECASE,
    )
    for s in sentences:
        clean = re.sub(r"\s+", " ", s).strip()
        if 25 <= len(clean) <= 220 and ob_pat.search(clean):
            if clean not in obligations:
                obligations.append(clean)
        if len(obligations) >= 8:
            break

    # Missing info checks tailored by doc_type
    missing: List[str] = []
    if not text.strip():
        missing.append("No extractable document text available for analysis.")
    else:
        if best_type == "Contract":
            if not expires_at:
                missing.append("Expiration or renewal end date not clearly identified.")
            if not any(w in haystack for w in ("governing law", "jurisdiction", "arbitration")):
                missing.append("Governing law / jurisdiction clause not detected.")
            if not any(w in haystack for w in ("termination", "cancel")):
                missing.append("Termination notice terms not detected.")
        elif best_type == "SLA":
            if not re.search(r"\b9[5-9](?:\.\d+)?%\b", text):
                missing.append("Explicit uptime percentage target (e.g., 99.9%) not detected.")
            if "response time" not in haystack:
                missing.append("Incident response time targets not detected.")
            if not expires_at:
                missing.append("SLA term / review expiration date not detected.")
        elif best_type == "Policy":
            if not re.search(r"\bversion\s*\d|\bv\d+\.\d+\b", haystack):
                missing.append("Policy version number not detected.")
            if not important_dates:
                missing.append("Effective or next review date not detected.")
            if not any(w in haystack for w in ("owner", "approved by", "maintainer", "department")):
                missing.append("Policy owner or approving authority not detected.")
        elif best_type == "Invoice":
            if "gstin" not in haystack:
                missing.append("GSTIN tax identifier not detected.")
            if "due date" not in haystack:
                missing.append("Payment due date not detected.")
        elif best_type == "Report":
            if not important_dates:
                missing.append("Reporting period / publication date not detected.")

    # Deterministic summary
    preview_sentences: List[str] = []
    for s in sentences:
        clean = re.sub(r"\s+", " ", s).strip()
        if len(clean) >= 30:
            preview_sentences.append(clean)
        if len(preview_sentences) >= 2:
            break
    if preview_sentences:
        summary = " ".join(preview_sentences)[:480]
    else:
        summary = f"Classified as {best_type} ({file_type.upper() or 'document'}) based on filename '{filename}'."

    return {
        "doc_type": best_type,
        "tags": tags[:8],
        "summary": summary,
        "important_dates": important_dates,
        "obligations": obligations,
        "missing_info": missing,
        "expires_at": expires_at,
    }


def _clean_str_list(val: Any, max_items: int = 10) -> List[str]:
    if not isinstance(val, list):
        return []
    out: List[str] = []
    for item in val:
        s = str(item).strip()
        if s and s not in out:
            out.append(s[:300])
        if len(out) >= max_items:
            break
    return out


def _clean_dates_list(val: Any) -> List[Dict[str, str]]:
    if not isinstance(val, list):
        return []
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in val:
        if not isinstance(item, dict):
            continue
        raw_date = str(item.get("date") or item.get("raw") or "").strip()
        iso = _normalize_date_str(raw_date)
        if not iso or iso in seen:
            continue
        seen.add(iso)
        out.append(
            {
                "label": str(item.get("label") or "Important Date").strip()[:80],
                "date": iso,
                "raw": raw_date[:60],
                "context": str(item.get("context") or "").strip()[:140],
            }
        )
        if len(out) >= 12:
            break
    return out


def get_document_intel_detail(
    conn: sqlite3.Connection, *, workspace_id: int, doc_id: str
) -> Optional[Dict[str, Any]]:
    row = _load_document_row(conn, workspace_id=workspace_id, doc_id=doc_id)
    if row is None:
        return None
    return _serialize_doc_detail(conn, row, workspace_id=workspace_id)


def analyze_document(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    doc_id: str,
    vector_store: VectorStore,
    settings: Optional[Settings] = None,
) -> Optional[Dict[str, Any]]:
    row = _load_document_row(conn, workspace_id=workspace_id, doc_id=doc_id)
    if row is None:
        return None

    full_text, chunks = _load_document_text(row, vector_store, workspace_id)
    heuristic = _heuristic_analyze(row["filename"], full_text, row["file_type"] or "")

    analysis_mode = "heuristic"
    result = dict(heuristic)

    if full_text.strip():
        prompt = (
            "Analyze this business document and return strict JSON with keys:\n"
            '- "doc_type": one of ["Contract","Policy","Invoice","Report","SLA","HR","Legal","Technical","Other"]\n'
            '- "tags": array of 3-8 short lowercase keyword strings\n'
            '- "summary": concise 2-3 sentence executive summary grounded strictly in the text\n'
            '- "important_dates": array of {"label": string, "date": "YYYY-MM-DD", "context": string}\n'
            '- "obligations": array of concise obligation/commitment statements\n'
            '- "missing_info": array of notable missing standard clauses/fields for this document type\n'
            '- "expires_at": "YYYY-MM-DD" string if an expiration/end/renewal date exists, else null\n\n'
            f"Filename: {row['filename']}\n"
            f"Document Text (excerpt):\n{full_text[:12000]}"
        )
        ai_res = generate_json(
            prompt,
            system_instruction="You are a careful enterprise document analyst. Never fabricate dates or clauses.",
            settings=settings,
            fallback=None,
        )
        if isinstance(ai_res, dict):
            analysis_mode = "ai"
            raw_type = str(ai_res.get("doc_type") or "").strip()
            if raw_type in ALLOWED_DOC_TYPES:
                result["doc_type"] = raw_type
            ai_tags = _clean_str_list(ai_res.get("tags"), max_items=8)
            if ai_tags:
                result["tags"] = [t.lower() for t in ai_tags]
            ai_summary = str(ai_res.get("summary") or "").strip()
            if ai_summary:
                result["summary"] = ai_summary[:1000]
            ai_dates = _clean_dates_list(ai_res.get("important_dates"))
            if ai_dates:
                result["important_dates"] = ai_dates
            ai_obs = _clean_str_list(ai_res.get("obligations"), max_items=10)
            if ai_obs:
                result["obligations"] = ai_obs
            ai_missing = _clean_str_list(ai_res.get("missing_info"), max_items=8)
            if ai_missing:
                result["missing_info"] = ai_missing
            ai_exp = _normalize_date_str(ai_res.get("expires_at"))
            if ai_exp:
                result["expires_at"] = ai_exp

    now = utc_now_iso()
    extracted_meta = _safe_json_loads(row["extracted_metadata_json"], {})
    extracted_meta.update(
        {
            "analyzed_at": now,
            "analysis_mode": analysis_mode,
            "char_count": len(full_text),
            "chunk_count": len(chunks) or int(row["chunks_count"] or 0),
        }
    )
    preview = full_text[:600].strip() if full_text.strip() else row["content_preview"]
    final_expires = result["expires_at"] or row["expires_at"]

    conn.execute(
        """
        UPDATE documents
        SET doc_type = ?,
            tags_json = ?,
            summary = ?,
            important_dates_json = ?,
            obligations_json = ?,
            missing_info_json = ?,
            expires_at = ?,
            extracted_metadata_json = ?,
            content_preview = ?,
            updated_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            result["doc_type"],
            json.dumps(result["tags"], ensure_ascii=False),
            result["summary"],
            json.dumps(result["important_dates"], ensure_ascii=False),
            json.dumps(result["obligations"], ensure_ascii=False),
            json.dumps(result["missing_info"], ensure_ascii=False),
            final_expires,
            json.dumps(extracted_meta, ensure_ascii=False),
            preview,
            now,
            doc_id,
            workspace_id,
        ),
    )
    conn.commit()

    exp_date = parse_iso_date(final_expires)
    if exp_date:
        days_rem = (exp_date - date.today()).days
        if days_rem <= 30:
            emit_event(
                conn,
                workspace_id=workspace_id,
                event_type="document.expiring",
                entity_type="document",
                entity_id=doc_id,
                payload={
                    "label": row["filename"],
                    "filename": row["filename"],
                    "expires_at": exp_date.isoformat(),
                    "days_remaining": days_rem,
                },
            )

    updated_row = _load_document_row(conn, workspace_id=workspace_id, doc_id=doc_id)
    assert updated_row is not None
    return _serialize_doc_detail(conn, updated_row, workspace_id=workspace_id)


def get_expiring_documents(
    conn: sqlite3.Connection, *, workspace_id: int, days: int = 60
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            d.id, d.filename, d.doc_type, d.collection_id, d.file_type,
            d.expires_at, d.summary, d.tags_json, d.status,
            c.name AS collection_name
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id AND c.workspace_id = d.workspace_id
        WHERE d.workspace_id = ?
          AND d.expires_at IS NOT NULL
          AND TRIM(d.expires_at) != ''
        """,
        (workspace_id,),
    ).fetchall()

    today = date.today()
    items: List[Dict[str, Any]] = []
    for r in rows:
        exp_date = parse_iso_date(r["expires_at"])
        if not exp_date:
            continue
        days_remaining = (exp_date - today).days
        if days_remaining <= days:
            items.append(
                {
                    "id": r["id"],
                    "filename": r["filename"],
                    "doc_type": r["doc_type"],
                    "collection_id": r["collection_id"],
                    "collection_name": r["collection_name"],
                    "file_type": r["file_type"],
                    "status": r["status"],
                    "expires_at": exp_date.isoformat(),
                    "days_remaining": days_remaining,
                    "is_overdue": days_remaining < 0,
                    "summary": r["summary"],
                    "tags": _safe_json_loads(r["tags_json"], []),
                }
            )
    items.sort(key=lambda x: (x["days_remaining"], x["filename"].lower()))
    return items


def compare_documents(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    source_doc_id: str,
    target_doc_id: str,
    vector_store: VectorStore,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    src_row = _load_document_row(conn, workspace_id=workspace_id, doc_id=source_doc_id)
    if src_row is None:
        raise LookupError("Source document not found in workspace.")
    tgt_row = _load_document_row(conn, workspace_id=workspace_id, doc_id=target_doc_id)
    if tgt_row is None:
        raise LookupError("Target document not found in workspace.")

    src_text, _ = _load_document_text(src_row, vector_store, workspace_id)
    tgt_text, _ = _load_document_text(tgt_row, vector_store, workspace_id)

    src_lines = [ln.strip() for ln in src_text.splitlines() if ln.strip()]
    tgt_lines = [ln.strip() for ln in tgt_text.splitlines() if ln.strip()]

    diff_lines = list(
        difflib.unified_diff(
            src_lines,
            tgt_lines,
            fromfile=str(src_row["filename"]),
            tofile=str(tgt_row["filename"]),
            lineterm="",
            n=3,
        )
    )
    added_lines = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed_lines = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    ratio = round(difflib.SequenceMatcher(None, src_text[:20000], tgt_text[:20000]).ratio(), 4)

    preview_diff = "\n".join(diff_lines[:260])[:12000]
    if added_lines == 0 and removed_lines == 0:
        diff_summary = "No textual differences detected between the two documents."
    else:
        diff_summary = (
            f"Detected {added_lines} added line(s) and {removed_lines} removed line(s) "
            f"({round(ratio * 100, 1)}% text similarity)."
        )

    fallback_analysis = (
        f"Comparison between '{src_row['filename']}' and '{tgt_row['filename']}': "
        f"{diff_summary}"
    )
    ai_analysis = fallback_analysis
    analysis_mode = "deterministic"

    if preview_diff:
        prompt = (
            "Summarize the meaningful differences between these two document versions "
            "using the unified diff below. Focus on added/removed terms, dates, numbers, "
            "obligations, or policy shifts. Return JSON with key \"ai_analysis\" (string).\n\n"
            f"Source: {src_row['filename']}\nTarget: {tgt_row['filename']}\n"
            f"Stats: +{added_lines} / -{removed_lines} lines, {round(ratio * 100, 1)}% similarity.\n\n"
            f"Unified Diff:\n{preview_diff[:8000]}"
        )
        ai_res = generate_json(
            prompt,
            system_instruction="You compare enterprise document revisions strictly from the provided diff.",
            settings=settings,
            fallback=None,
        )
        if isinstance(ai_res, dict) and str(ai_res.get("ai_analysis") or "").strip():
            ai_analysis = str(ai_res["ai_analysis"]).strip()[:1500]
            analysis_mode = "ai"

    return {
        "source_doc_id": source_doc_id,
        "target_doc_id": target_doc_id,
        "source_filename": src_row["filename"],
        "target_filename": tgt_row["filename"],
        "diff_summary": diff_summary,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "similarity_ratio": ratio,
        "ai_analysis": ai_analysis,
        "preview_diff": preview_diff,
        "analysis_mode": analysis_mode,
    }


def update_document_intel(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    doc_id: str,
    doc_type: Optional[str] = None,
    tags: Optional[List[str]] = None,
    expires_at: Optional[str] = None,
    parent_document_id: Optional[str] = None,
    fields_provided: Optional[set[str]] = None,
) -> Optional[Dict[str, Any]]:
    row = _load_document_row(conn, workspace_id=workspace_id, doc_id=doc_id)
    if row is None:
        return None

    provided = fields_provided if fields_provided is not None else {
        k for k, v in {
            "doc_type": doc_type,
            "tags": tags,
            "expires_at": expires_at,
            "parent_document_id": parent_document_id,
        }.items()
        if v is not None
    }

    updates: List[str] = []
    params: List[Any] = []

    if "doc_type" in provided:
        if doc_type is not None and doc_type.strip():
            cleaned_type = doc_type.strip()
            if cleaned_type not in ALLOWED_DOC_TYPES:
                raise ValueError(f"doc_type must be one of: {', '.join(ALLOWED_DOC_TYPES)}.")
            updates.append("doc_type = ?")
            params.append(cleaned_type)
        else:
            updates.append("doc_type = NULL")

    if "tags" in provided:
        clean_tags = _clean_str_list(tags or [], max_items=15)
        updates.append("tags_json = ?")
        params.append(json.dumps([t.lower() for t in clean_tags], ensure_ascii=False))

    if "expires_at" in provided:
        if expires_at is not None and str(expires_at).strip():
            norm = _normalize_date_str(expires_at)
            if not norm:
                raise ValueError("expires_at must be a valid date (YYYY-MM-DD).")
            updates.append("expires_at = ?")
            params.append(norm)
        else:
            updates.append("expires_at = NULL")

    if "parent_document_id" in provided:
        if parent_document_id is not None and parent_document_id.strip():
            pid = parent_document_id.strip()
            if pid == doc_id:
                raise ValueError("A document cannot be its own parent.")
            parent = _load_document_row(conn, workspace_id=workspace_id, doc_id=pid)
            if parent is None:
                raise ValueError("parent_document_id not found in workspace.")
            updates.append("parent_document_id = ?")
            params.append(pid)
        else:
            updates.append("parent_document_id = NULL")

    if updates:
        updates.append("updated_at = ?")
        params.append(utc_now_iso())
        params.extend([doc_id, workspace_id])
        conn.execute(
            f"UPDATE documents SET {', '.join(updates)} WHERE id = ? AND workspace_id = ?",
            params,
        )
        conn.commit()

    updated = _load_document_row(conn, workspace_id=workspace_id, doc_id=doc_id)
    assert updated is not None
    return _serialize_doc_detail(conn, updated, workspace_id=workspace_id)


def add_document_relationship(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    source_doc_id: str,
    target_doc_id: str,
    relation_type: str,
    note: str = "",
) -> Dict[str, Any]:
    if source_doc_id == target_doc_id:
        raise ValueError("Cannot link a document to itself.")
    rel_type = relation_type.strip().lower()
    if rel_type not in ALLOWED_RELATION_TYPES:
        raise ValueError(f"relation_type must be one of: {', '.join(ALLOWED_RELATION_TYPES)}.")

    src = _load_document_row(conn, workspace_id=workspace_id, doc_id=source_doc_id)
    if src is None:
        raise LookupError("Source document not found in workspace.")
    tgt = _load_document_row(conn, workspace_id=workspace_id, doc_id=target_doc_id)
    if tgt is None:
        raise LookupError("Target document not found in workspace.")

    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO document_relationships (
            workspace_id, source_doc_id, target_doc_id, relation_type, note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (workspace_id, source_doc_id, target_doc_id, rel_type, (note or "").strip()[:500], now),
    )
    conn.commit()
    return {
        "id": int(cur.lastrowid),
        "source_doc_id": source_doc_id,
        "target_doc_id": target_doc_id,
        "target_filename": tgt["filename"],
        "target_doc_type": tgt["doc_type"],
        "target_status": tgt["status"],
        "relation_type": rel_type,
        "direction": "outgoing",
        "note": (note or "").strip()[:500],
        "created_at": now,
    }
