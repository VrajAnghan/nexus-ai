"""Deterministic Risk & Anomaly Detection Scanner using Decimal math.

Never auto-rejects any invoice — strictly surfaces reviewable risk alerts.
"""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import logging
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.events import emit_event
from app.core.security import utc_now_iso

logger = logging.getLogger("nexus.risks")

ALLOWED_RISK_STATUSES = ("open", "reviewed", "dismissed", "resolved")
ALLOWED_RISK_SEVERITIES = ("low", "medium", "high", "critical")
_STANDARD_GST_SLABS = (
    Decimal("0"),
    Decimal("3"),
    Decimal("5"),
    Decimal("12"),
    Decimal("18"),
    Decimal("28"),
)
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
_TWO_DP = Decimal("0.01")


def _to_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        d = Decimal(str(val))
        if not d.is_finite():
            return None
        return d
    except (InvalidOperation, ValueError, TypeError):
        return None


def _q2(val: Decimal) -> Decimal:
    return val.quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def _norm_text(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", str(raw).lower()).strip()


def _parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        except ValueError:
            return None


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, type(default)) else default
    except (json.JSONDecodeError, TypeError, ValueError):
        return default


def _decimal_mean_stdev(values: List[Decimal]) -> Tuple[Decimal, Decimal]:
    n = len(values)
    if n == 0:
        return Decimal("0"), Decimal("0")
    total = sum(values, Decimal("0"))
    mean = total / Decimal(n)
    if n < 2:
        return mean, Decimal("0")
    var_sum = sum(((v - mean) * (v - mean) for v in values), Decimal("0"))
    variance = var_sum / Decimal(n - 1)
    return mean, variance.sqrt()


def _serialize_alert(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "category": row["category"],
        "severity": row["severity"],
        "status": row["status"],
        "title": row["title"],
        "reason": row["reason"],
        "recommendation": row["recommendation"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "fingerprint": row["fingerprint"],
        "evidence": _safe_json_loads(row["evidence_json"], {}),
        "detected_at": row["detected_at"],
        "resolved_by": row["resolved_by"],
        "resolved_at": row["resolved_at"],
    }


def _compute_counts(conn: sqlite3.Connection, workspace_id: int) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT status, severity, COUNT(*) AS cnt FROM risk_alerts WHERE workspace_id = ? GROUP BY status, severity",
        (workspace_id,),
    ).fetchall()

    status_counts = {"open": 0, "reviewed": 0, "dismissed": 0, "resolved": 0}
    by_severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    open_by_severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    total = 0

    for r in rows:
        st = r["status"]
        sev = r["severity"]
        cnt = int(r["cnt"])
        total += cnt
        if st in status_counts:
            status_counts[st] += cnt
        if sev in by_severity:
            by_severity[sev] += cnt
            if st == "open":
                open_by_severity[sev] += cnt

    return {
        "total": total,
        **status_counts,
        "by_severity": by_severity,
        "open_by_severity": open_by_severity,
    }


def list_risk_alerts(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    status: Optional[str] = None,
    severity: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    clauses = ["workspace_id = ?"]
    params: List[Any] = [workspace_id]

    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if severity and severity != "all":
        clauses.append("severity = ?")
        params.append(severity)
    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)

    rows = conn.execute(
        f"""
        SELECT * FROM risk_alerts
        WHERE {' AND '.join(clauses)}
        ORDER BY
            CASE status WHEN 'open' THEN 0 WHEN 'reviewed' THEN 1 WHEN 'resolved' THEN 2 ELSE 3 END,
            CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
            id DESC
        """,
        params,
    ).fetchall()

    return {
        "items": [_serialize_alert(r) for r in rows],
        "counts": _compute_counts(conn, workspace_id),
    }


def _insert_alert(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    category: str,
    severity: str,
    title: str,
    reason: str,
    recommendation: str,
    entity_type: Optional[str],
    entity_id: Optional[str],
    fingerprint: str,
    evidence: Dict[str, Any],
    detected_at: str,
) -> Optional[Dict[str, Any]]:
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO risk_alerts (
            workspace_id, category, severity, status, title, reason, recommendation,
            entity_type, entity_id, fingerprint, evidence_json, detected_at
        ) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            category,
            severity,
            title[:200],
            reason[:1000],
            recommendation[:600],
            entity_type,
            str(entity_id) if entity_id is not None else None,
            fingerprint[:200],
            json.dumps(evidence, ensure_ascii=False),
            detected_at,
        ),
    )
    if cur.rowcount == 1:
        return {
            "id": int(cur.lastrowid),
            "category": category,
            "severity": severity,
            "title": title[:200],
            "reason": reason[:1000],
            "entity_type": entity_type,
            "entity_id": str(entity_id) if entity_id is not None else None,
        }
    return None


def run_risk_scan(conn: sqlite3.Connection, *, workspace_id: int) -> Dict[str, Any]:
    """Run all deterministic SQLite anomaly checks idempotently using INSERT OR IGNORE."""
    now = utc_now_iso()
    today = date.today()
    newly_created: List[Dict[str, Any]] = []

    invoices = conn.execute(
        """
        SELECT
            id, vendor_name, invoice_number, invoice_date, due_date, gstin,
            subtotal, gst_amount, total_amount, cgst_amount, sgst_amount,
            igst_amount, gst_rate, discount_amount, additional_charges,
            round_off, status, currency
        FROM invoices
        WHERE workspace_id = ?
        ORDER BY id ASC
        """,
        (workspace_id,),
    ).fetchall()

    def record(
        category: str,
        severity: str,
        title: str,
        reason: str,
        recommendation: str,
        entity_type: Optional[str],
        entity_id: Optional[str],
        fingerprint: str,
        evidence: Dict[str, Any],
    ) -> None:
        created = _insert_alert(
            conn,
            workspace_id=workspace_id,
            category=category,
            severity=severity,
            title=title,
            reason=reason,
            recommendation=recommendation,
            entity_type=entity_type,
            entity_id=entity_id,
            fingerprint=fingerprint,
            evidence=evidence,
            detected_at=now,
        )
        if created:
            newly_created.append(created)

    # Track groups for cross-invoice checks
    by_inv_num: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    by_vendor_amt: Dict[Tuple[str, str], List[sqlite3.Row]] = defaultdict(list)
    by_vendor_gstins: Dict[str, Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
    by_gstin_vendors: Dict[str, Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
    global_totals: List[Tuple[sqlite3.Row, Decimal]] = []
    vendor_totals: Dict[str, List[Tuple[sqlite3.Row, Decimal]]] = defaultdict(list)

    for inv in invoices:
        inv_id = int(inv["id"])
        inv_num_raw = (inv["invoice_number"] or "").strip()
        inv_num_norm = inv_num_raw.upper()
        vendor_raw = (inv["vendor_name"] or "").strip()
        vendor_norm = _norm_text(vendor_raw)
        gstin_raw = (inv["gstin"] or "").strip().upper()
        subtotal = _to_decimal(inv["subtotal"])
        gst_amt = _to_decimal(inv["gst_amount"])
        total_amt = _to_decimal(inv["total_amount"])
        cgst = _to_decimal(inv["cgst_amount"])
        sgst = _to_decimal(inv["sgst_amount"])
        igst = _to_decimal(inv["igst_amount"])
        declared_rate = _to_decimal(inv["gst_rate"])
        discount = _to_decimal(inv["discount_amount"]) or Decimal("0")
        additional = _to_decimal(inv["additional_charges"]) or Decimal("0")
        round_off = _to_decimal(inv["round_off"]) or Decimal("0")

        if inv_num_norm:
            by_inv_num[inv_num_norm].append(inv)
        if vendor_norm and total_amt is not None and total_amt > 0:
            by_vendor_amt[(vendor_norm, str(_q2(total_amt)))].append(inv)
        if vendor_norm and gstin_raw:
            by_vendor_gstins[vendor_norm][gstin_raw].append(inv_id)
            by_gstin_vendors[gstin_raw][vendor_norm].append(inv_id)
        if total_amt is not None and total_amt > 0:
            global_totals.append((inv, total_amt))
            if vendor_norm:
                vendor_totals[vendor_norm].append((inv, total_amt))

        # 5c. Invalid GSTIN format check
        if gstin_raw and not _GSTIN_RE.match(gstin_raw):
            record(
                category="vendor_gstin_mismatch",
                severity="medium",
                title=f"Malformed GSTIN on {inv_num_raw or f'Invoice #{inv_id}'}",
                reason=f"GSTIN '{gstin_raw}' for vendor '{vendor_raw or 'Unknown'}' does not match standard 15-character format.",
                recommendation="Verify the vendor's registered GSTIN certificate before filing tax credits.",
                entity_type="invoice",
                entity_id=str(inv_id),
                fingerprint=f"gstin_fmt:{inv_id}:{gstin_raw}",
                evidence={"invoice_id": inv_id, "vendor": vendor_raw, "gstin": gstin_raw},
            )

        # 4. Unexpected GST / tax calculations
        if subtotal is not None and subtotal > 0 and gst_amt is not None and total_amt is not None:
            expected_total = _q2(subtotal + gst_amt - discount + additional + round_off)
            diff = abs(expected_total - _q2(total_amt))
            if diff > Decimal("2.00"):
                record(
                    category="tax_anomaly",
                    severity="high",
                    title=f"Invoice total arithmetic mismatch ({inv_num_raw or f'#{inv_id}'})",
                    reason=(
                        f"Expected total {expected_total} (subtotal {subtotal} + GST {gst_amt} - discount {discount} "
                        f"+ charges {additional} + round-off {round_off}) differs from recorded total {_q2(total_amt)} by {diff}."
                    ),
                    recommendation="Reconcile line items, discounts, and charges against the source PDF.",
                    entity_type="invoice",
                    entity_id=str(inv_id),
                    fingerprint=f"tax_arith:{inv_id}:{_q2(total_amt)}",
                    evidence={
                        "invoice_id": inv_id,
                        "expected_total": str(expected_total),
                        "recorded_total": str(_q2(total_amt)),
                        "variance": str(diff),
                    },
                )

        if gst_amt is not None and (cgst is not None or sgst is not None or igst is not None):
            comp_sum = _q2((cgst or Decimal("0")) + (sgst or Decimal("0")) + (igst or Decimal("0")))
            if comp_sum > 0 and abs(comp_sum - _q2(gst_amt)) > Decimal("1.00"):
                record(
                    category="tax_anomaly",
                    severity="high",
                    title=f"GST component split mismatch ({inv_num_raw or f'#{inv_id}'})",
                    reason=f"Sum of CGST+SGST+IGST ({comp_sum}) does not equal gst_amount ({_q2(gst_amt)}).",
                    recommendation="Review tax breakdown lines before GST return reconciliation.",
                    entity_type="invoice",
                    entity_id=str(inv_id),
                    fingerprint=f"tax_comp:{inv_id}:{comp_sum}:{_q2(gst_amt)}",
                    evidence={
                        "invoice_id": inv_id,
                        "cgst": str(cgst or 0),
                        "sgst": str(sgst or 0),
                        "igst": str(igst or 0),
                        "gst_amount": str(_q2(gst_amt)),
                    },
                )

        if subtotal is not None and subtotal > 0 and gst_amt is not None and gst_amt >= 0:
            eff_rate = _q2((gst_amt / subtotal) * Decimal("100"))
            nearest = min(_STANDARD_GST_SLABS, key=lambda s: abs(eff_rate - s))
            if gst_amt > 0 and abs(eff_rate - nearest) > Decimal("1.00"):
                record(
                    category="tax_anomaly",
                    severity="medium",
                    title=f"Unexpected effective GST rate ({eff_rate}%) on {inv_num_raw or f'#{inv_id}'}",
                    reason=(
                        f"Calculated GST rate {eff_rate}% (GST {_q2(gst_amt)} / subtotal {_q2(subtotal)}) "
                        f"deviates from nearest standard slab ({nearest}%)."
                    ),
                    recommendation="Confirm whether mixed-rate items, cess, or an OCR extraction error caused the variance.",
                    entity_type="invoice",
                    entity_id=str(inv_id),
                    fingerprint=f"tax_rate:{inv_id}:{eff_rate}",
                    evidence={
                        "invoice_id": inv_id,
                        "vendor": vendor_raw,
                        "effective_rate_pct": str(eff_rate),
                        "nearest_standard_slab_pct": str(nearest),
                        "subtotal": str(_q2(subtotal)),
                        "gst_amount": str(_q2(gst_amt)),
                    },
                )
            elif declared_rate is not None and abs(eff_rate - declared_rate) > Decimal("1.00"):
                record(
                    category="tax_anomaly",
                    severity="high",
                    title=f"Declared vs calculated GST mismatch ({inv_num_raw or f'#{inv_id}'})",
                    reason=f"Declared gst_rate ({declared_rate}%) differs from calculated rate ({eff_rate}%).",
                    recommendation="Check whether exempt items or tax-inclusive pricing were misclassified.",
                    entity_type="invoice",
                    entity_id=str(inv_id),
                    fingerprint=f"tax_decl:{inv_id}:{declared_rate}:{eff_rate}",
                    evidence={
                        "invoice_id": inv_id,
                        "declared_rate_pct": str(declared_rate),
                        "effective_rate_pct": str(eff_rate),
                    },
                )

        # 6. Missing critical invoice fields
        missing_fields: List[str] = []
        if not vendor_raw:
            missing_fields.append("vendor_name")
        if not inv_num_raw:
            missing_fields.append("invoice_number")
        if not (inv["invoice_date"] or "").strip():
            missing_fields.append("invoice_date")
        if total_amt is None or total_amt <= 0:
            missing_fields.append("total_amount")
        if gst_amt is not None and gst_amt > 0 and not gstin_raw:
            missing_fields.append("gstin")

        if missing_fields:
            sev = (
                "high"
                if (len(missing_fields) >= 2 or "total_amount" in missing_fields or "invoice_number" in missing_fields)
                else "medium"
            )
            record(
                category="missing_fields",
                severity=sev,
                title=f"Missing critical fields on Invoice #{inv_id}",
                reason=f"Invoice {inv_num_raw or f'#{inv_id}'} ({vendor_raw or 'Unknown vendor'}) is missing: {', '.join(missing_fields)}.",
                recommendation="Complete missing invoice metadata from the original document before approval.",
                entity_type="invoice",
                entity_id=str(inv_id),
                fingerprint=f"missing_fields:{inv_id}:{','.join(sorted(missing_fields))}",
                evidence={"invoice_id": inv_id, "missing_fields": sorted(missing_fields)},
            )

    # 1. Duplicate invoice numbers
    for norm_num, group in by_inv_num.items():
        if len(group) < 2:
            continue
        ids = sorted(int(r["id"]) for r in group)
        vendors = sorted({(r["vendor_name"] or "Unknown").strip() for r in group})
        sev = "critical" if len({_norm_text(v) for v in vendors}) == 1 else "high"
        record(
            category="duplicate_invoice_number",
            severity=sev,
            title=f"Duplicate invoice number detected: {norm_num}",
            reason=f"Invoice number '{norm_num}' appears {len(group)} times across IDs {ids} ({', '.join(vendors)}).",
            recommendation="Verify whether this is a duplicate submission to prevent double payment.",
            entity_type="invoice",
            entity_id=str(ids[-1]),
            fingerprint=f"dup_num:{norm_num}:{'-'.join(map(str, ids))}",
            evidence={"invoice_number": norm_num, "invoice_ids": ids, "vendors": vendors},
        )

    # 2. Duplicate invoice amounts (same vendor + exact amount)
    for (vnorm, amt_str), group in by_vendor_amt.items():
        if len(group) < 2:
            continue
        unique_nums = {(r["invoice_number"] or "").strip().upper() for r in group}
        if len(unique_nums) == 1 and next(iter(unique_nums)):
            # Already captured as duplicate invoice number
            continue
        ids = sorted(int(r["id"]) for r in group)
        dates = [d for d in (_parse_date(r["invoice_date"]) for r in group) if d]
        close_dates = False
        if len(dates) >= 2:
            dates.sort()
            close_dates = any((dates[i + 1] - dates[i]).days <= 7 for i in range(len(dates) - 1))
        vendor_display = group[0]["vendor_name"] or vnorm
        record(
            category="duplicate_amount",
            severity="high" if close_dates else "medium",
            title=f"Repeated amount {amt_str} for {vendor_display}",
            reason=(
                f"{len(group)} invoices from '{vendor_display}' share the exact total amount {amt_str} "
                f"(IDs: {ids}){' within 7 days' if close_dates else ''}."
            ),
            recommendation="Confirm each invoice represents a distinct deliverable or billing period.",
            entity_type="invoice",
            entity_id=str(ids[-1]),
            fingerprint=f"dup_amt:{vnorm}:{amt_str}:{'-'.join(map(str, ids))}",
            evidence={
                "vendor": vendor_display,
                "amount": amt_str,
                "invoice_ids": ids,
                "within_7_days": close_dates,
            },
        )

    # 3. Statistical outlier amounts (mean + 2 * stdev) using Decimal
    global_mean = Decimal("0")
    global_stdev = Decimal("0")
    if len(global_totals) >= 4:
        global_mean, global_stdev = _decimal_mean_stdev([amt for _, amt in global_totals])
        if global_stdev > 0:
            threshold_2 = global_mean + (Decimal("2") * global_stdev)
            threshold_3 = global_mean + (Decimal("3") * global_stdev)
            for inv, amt in global_totals:
                if amt > threshold_2:
                    inv_id = int(inv["id"])
                    sev = "critical" if amt > threshold_3 else "high"
                    z = _q2((amt - global_mean) / global_stdev)
                    record(
                        category="amount_outlier",
                        severity=sev,
                        title=f"High-amount outlier: {inv['invoice_number'] or f'Invoice #{inv_id}'} ({_q2(amt)})",
                        reason=(
                            f"Total {_q2(amt)} from '{inv['vendor_name'] or 'Unknown'}' exceeds workspace mean+2σ threshold "
                            f"({_q2(threshold_2)}; mean {_q2(global_mean)}, σ {_q2(global_stdev)}, z={z})."
                        ),
                        recommendation="Require manager confirmation and supporting PO/contract before approving payment.",
                        entity_type="invoice",
                        entity_id=str(inv_id),
                        fingerprint=f"outlier:global:{inv_id}:{_q2(amt)}",
                        evidence={
                            "scope": "workspace",
                            "invoice_id": inv_id,
                            "amount": str(_q2(amt)),
                            "mean": str(_q2(global_mean)),
                            "stdev": str(_q2(global_stdev)),
                            "z_score": str(z),
                        },
                    )

    for vnorm, pairs in vendor_totals.items():
        if len(pairs) < 3:
            continue
        v_mean, v_stdev = _decimal_mean_stdev([amt for _, amt in pairs])
        if v_stdev <= 0:
            continue
        v_thr = v_mean + (Decimal("2") * v_stdev)
        for inv, amt in pairs:
            if amt > v_thr:
                inv_id = int(inv["id"])
                z = _q2((amt - v_mean) / v_stdev)
                record(
                    category="amount_outlier",
                    severity="high",
                    title=f"Vendor spend spike: {inv['vendor_name'] or vnorm} ({_q2(amt)})",
                    reason=(
                        f"Invoice {inv['invoice_number'] or f'#{inv_id}'} total {_q2(amt)} exceeds vendor average+2σ "
                        f"({_q2(v_thr)}; vendor mean {_q2(v_mean)}, σ {_q2(v_stdev)}, z={z})."
                    ),
                    recommendation="Compare line items against historical invoices from this vendor.",
                    entity_type="invoice",
                    entity_id=str(inv_id),
                    fingerprint=f"outlier:vendor:{inv_id}:{_q2(amt)}",
                    evidence={
                        "scope": "vendor",
                        "vendor": inv["vendor_name"] or vnorm,
                        "invoice_id": inv_id,
                        "amount": str(_q2(amt)),
                        "mean": str(_q2(v_mean)),
                        "stdev": str(_q2(v_stdev)),
                        "z_score": str(z),
                    },
                )

    # 5a & 5b. Vendor GSTIN inconsistencies across invoices
    for vnorm, gstin_map in by_vendor_gstins.items():
        if len(gstin_map) > 1:
            gstins = sorted(gstin_map.keys())
            inv_ids = sorted(i for ids in gstin_map.values() for i in ids)
            record(
                category="vendor_gstin_mismatch",
                severity="high",
                title=f"Multiple GSTINs recorded for vendor '{vnorm}'",
                reason=f"Vendor '{vnorm}' appears with {len(gstins)} different GSTINs ({', '.join(gstins)}) across invoices {inv_ids}.",
                recommendation="Confirm whether these represent distinct state branches or a master-data/OCR error.",
                entity_type="vendor",
                entity_id=None,
                fingerprint=f"gstin_vendor:{vnorm}:{'-'.join(gstins)}",
                evidence={"vendor_normalized": vnorm, "gstins": gstins, "invoice_ids": inv_ids},
            )

    for gstin_val, vmap in by_gstin_vendors.items():
        if len(vmap) > 1:
            vnames = sorted(vmap.keys())
            inv_ids = sorted(i for ids in vmap.values() for i in ids)
            record(
                category="vendor_gstin_mismatch",
                severity="high",
                title=f"GSTIN {gstin_val} shared across multiple vendor names",
                reason=f"GSTIN '{gstin_val}' is linked to distinct vendor names ({', '.join(vnames)}) on invoices {inv_ids}.",
                recommendation="Merge duplicate vendor records or verify the GSTIN printed on each invoice.",
                entity_type="invoice",
                entity_id=str(inv_ids[-1]),
                fingerprint=f"gstin_shared:{gstin_val}:{'-'.join(vnames)}",
                evidence={"gstin": gstin_val, "vendors": vnames, "invoice_ids": inv_ids},
            )

    # 7. Expiring / expired documents within next 30 days
    docs = conn.execute(
        """
        SELECT id, filename, doc_type, expires_at
        FROM documents
        WHERE workspace_id = ? AND expires_at IS NOT NULL AND TRIM(expires_at) != ''
        """,
        (workspace_id,),
    ).fetchall()
    for d in docs:
        exp_d = _parse_date(d["expires_at"])
        if not exp_d:
            continue
        days_rem = (exp_d - today).days
        if days_rem <= 30:
            if days_rem < 0:
                sev = "critical"
                title = f"Expired document: {d['filename']}"
                reason = f"Document '{d['filename']}' expired on {exp_d.isoformat()} ({abs(days_rem)} day(s) overdue)."
            elif days_rem <= 7:
                sev = "high"
                title = f"Document expires in {days_rem} day(s): {d['filename']}"
                reason = f"Document '{d['filename']}' expires on {exp_d.isoformat()}."
            else:
                sev = "medium"
                title = f"Document expiring soon ({days_rem}d): {d['filename']}"
                reason = f"Document '{d['filename']}' expires on {exp_d.isoformat()}."
            record(
                category="document_expiring",
                severity=sev,
                title=title,
                reason=reason,
                recommendation="Initiate renewal review or upload the superseding revision.",
                entity_type="document",
                entity_id=str(d["id"]),
                fingerprint=f"doc_exp:{d['id']}:{exp_d.isoformat()}",
                evidence={
                    "document_id": d["id"],
                    "filename": d["filename"],
                    "doc_type": d["doc_type"],
                    "expires_at": exp_d.isoformat(),
                    "days_remaining": days_rem,
                },
            )

    # 8. High-value modifications logged in audit_logs
    inv_amount_by_id: Dict[str, Decimal] = {}
    for inv in invoices:
        tot = _to_decimal(inv["total_amount"])
        if tot is not None:
            inv_amount_by_id[str(inv["id"])] = _q2(tot)

    high_value_threshold = Decimal("50000.00")
    if global_mean > 0:
        dyn = _q2(global_mean * Decimal("1.5"))
        if dyn >= Decimal("10000.00") and dyn < high_value_threshold:
            high_value_threshold = dyn

    audit_rows = conn.execute(
        """
        SELECT id, user_name, module, action, entity_type, entity_id, summary, details_json, created_at
        FROM audit_logs
        WHERE workspace_id = ?
          AND module = 'invoices'
          AND (
              action LIKE '%delete%'
              OR action LIKE '%update%'
              OR action LIKE '%edit%'
              OR action LIKE '%override%'
              OR action LIKE '%reject%'
              OR action LIKE '%amount%'
          )
        ORDER BY id DESC
        LIMIT 200
        """,
        (workspace_id,),
    ).fetchall()
    for a in audit_rows:
        aid = int(a["id"])
        ent_id = str(a["entity_id"]) if a["entity_id"] is not None else None
        details = _safe_json_loads(a["details_json"], {})
        amt = inv_amount_by_id.get(ent_id or "")
        if amt is None:
            for k in ("total_amount", "amount", "new_total", "previous_total"):
                cand = _to_decimal(details.get(k))
                if cand is not None:
                    amt = _q2(cand)
                    break

        is_delete = "delete" in str(a["action"]).lower()
        is_high_val = amt is not None and amt >= high_value_threshold
        amount_modified = isinstance(details, dict) and any(
            k in details for k in ("total_amount", "subtotal", "gst_amount", "previous_total", "new_total")
        )
        if not (is_delete or is_high_val or amount_modified):
            continue

        sev = "high" if (is_delete or is_high_val) else "medium"
        record(
            category="audit_modification",
            severity=sev,
            title=f"High-value invoice audit event: {a['action']}",
            reason=(
                f"{a['user_name'] or 'User'} performed '{a['action']}' on invoice "
                f"{ent_id or 'unknown'}"
                + (f" (amount: {amt})" if amt is not None else "")
                + f". Summary: {a['summary']}"
            ),
            recommendation="Verify authorization and supporting documentation in the audit trail.",
            entity_type=a["entity_type"] or "invoice",
            entity_id=ent_id,
            fingerprint=f"audit_mod:{aid}",
            evidence={
                "audit_id": aid,
                "action": a["action"],
                "user_name": a["user_name"],
                "amount": str(amt) if amt is not None else None,
                "threshold": str(high_value_threshold),
                "created_at": a["created_at"],
            },
        )

    conn.commit()

    # Emit events only for newly created critical/high alerts
    for alert in newly_created:
        if alert["severity"] in ("critical", "high"):
            emit_event(
                conn,
                workspace_id=workspace_id,
                event_type="risk.detected",
                entity_type=alert["entity_type"],
                entity_id=alert["entity_id"],
                payload={
                    "label": alert["title"],
                    "title": alert["title"],
                    "reason": alert["reason"],
                    "severity": alert["severity"],
                    "category": alert["category"],
                },
            )

    listing = list_risk_alerts(conn, workspace_id=workspace_id)
    return {
        "scanned_at": now,
        "newly_detected": len(newly_created),
        "total_evaluated_rules": 8,
        "counts": listing["counts"],
        "items": listing["items"],
    }


def update_risk_status(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    alert_id: int,
    status: str,
    user_id: int,
) -> Optional[Dict[str, Any]]:
    st = status.strip().lower()
    if st not in ALLOWED_RISK_STATUSES:
        raise ValueError(f"Invalid status. Allowed: {', '.join(ALLOWED_RISK_STATUSES)}.")

    existing = conn.execute(
        "SELECT * FROM risk_alerts WHERE id = ? AND workspace_id = ?",
        (alert_id, workspace_id),
    ).fetchone()
    if existing is None:
        return None

    if st == "open":
        conn.execute(
            "UPDATE risk_alerts SET status = 'open', resolved_by = NULL, resolved_at = NULL WHERE id = ? AND workspace_id = ?",
            (alert_id, workspace_id),
        )
    else:
        conn.execute(
            "UPDATE risk_alerts SET status = ?, resolved_by = ?, resolved_at = ? WHERE id = ? AND workspace_id = ?",
            (st, user_id, utc_now_iso(), alert_id, workspace_id),
        )
    conn.commit()

    updated = conn.execute("SELECT * FROM risk_alerts WHERE id = ?", (alert_id,)).fetchone()
    assert updated is not None
    return _serialize_alert(updated)
