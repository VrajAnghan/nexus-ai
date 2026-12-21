"""Report generation, grounded Q&A, styled PyMuPDF PDF export, and Excel export."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

import fitz  # PyMuPDF
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from app.core.gemini_helper import generate_text
from app.core.security import utc_now_iso
from app.services.financial_intelligence.service import compute_finance_summary
from app.services.vendor_intelligence.service import find_duplicate_vendors, list_vendors

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")

SUPPORTED_REPORT_TYPES = {
    "financial",
    "invoice",
    "vendor",
    "document_activity",
    "team_productivity",
    "comparison",
}


def _d(val: Any) -> Decimal:
    return Decimal(str(val)) if val is not None and val != "" else _ZERO


def _r(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _pdf_safe(text: Any) -> str:
    """Sanitize text for PyMuPDF base14 Helvetica (WinAnsi) to avoid missing glyph tofu."""
    s = str(text if text is not None else "")
    replacements = {
        "\u20b9": "INR ",
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u2026": "...",
        "\u2192": "->",
        "\u00a0": " ",
    }
    for src, dst in replacements.items():
        s = s.replace(src, dst)
    return s.encode("latin-1", "replace").decode("latin-1")


def _safe_filename(name: str, ext: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_").lower()
    return f"{slug[:60] or 'nexus_report'}.{ext}"


def _serialize_report(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        config = json.loads(row["config_json"] or "{}")
    except (json.JSONDecodeError, TypeError):
        config = {}
    try:
        metrics = json.loads(row["metrics_json"] or "{}")
    except (json.JSONDecodeError, TypeError):
        metrics = {}
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "report_type": str(row["report_type"]),
        "config": config if isinstance(config, dict) else {},
        "ai_summary": row["ai_summary"],
        "metrics": metrics if isinstance(metrics, dict) else {},
        "created_at": str(row["created_at"]),
    }


def list_reports(conn: sqlite3.Connection, *, workspace_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM saved_reports WHERE workspace_id = ? ORDER BY id DESC",
        (workspace_id,),
    ).fetchall()
    return [_serialize_report(r) for r in rows]


def get_report(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    report_id: int,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM saved_reports WHERE id = ? AND workspace_id = ?",
        (report_id, workspace_id),
    ).fetchone()
    return _serialize_report(row) if row else None


def delete_report(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    report_id: int,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT id, name, report_type FROM saved_reports WHERE id = ? AND workspace_id = ?",
        (report_id, workspace_id),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "DELETE FROM saved_reports WHERE id = ? AND workspace_id = ?",
        (report_id, workspace_id),
    )
    conn.commit()
    return dict(row)


def _metrics_financial(
    conn: sqlite3.Connection, workspace_id: int, currency: str, year: Optional[int]
) -> Dict[str, Any]:
    fin = compute_finance_summary(conn, workspace_id=workspace_id, currency=currency, year=year)
    return {
        "currency": currency,
        "kpis": [
            {"label": "Total Spend", "value": f"{currency} {fin['total_spend']:,.2f}"},
            {"label": "Approved Spend", "value": f"{currency} {fin['approved_spend']:,.2f}"},
            {"label": "Pending Spend", "value": f"{currency} {fin['pending_spend']:,.2f}"},
            {"label": "Total GST", "value": f"{currency} {fin['total_gst']:,.2f}"},
        ],
        "summary": {
            "total_spend": fin["total_spend"],
            "total_subtotal": fin["total_subtotal"],
            "total_gst": fin["total_gst"],
            "approved_spend": fin["approved_spend"],
            "pending_spend": fin["pending_spend"],
            "rejected_spend": fin["rejected_spend"],
            "effective_gst_rate": fin["tax_summary"]["effective_gst_rate"],
            "mom_change_pct": fin["mom_change_pct"],
            "yoy_change_pct": fin["yoy_change_pct"],
            "unparsed_date_count": fin["unparsed_date_count"],
        },
        "tables": {
            "Monthly Trend": fin["monthly_trend"],
            "Category Breakdown": fin["category_breakdown"],
            "Forecast (Next 3 Months)": fin["forecast"],
            "Statistical Anomalies": [
                {
                    "invoice_id": a["invoice_id"],
                    "vendor": a["vendor_name"] or "Unknown",
                    "amount": a["amount"],
                    "z_score": a["z_score"],
                    "reason": a["reason"],
                }
                for a in fin["anomalies"][:15]
            ],
            "Budgets": [
                {
                    "name": b["name"],
                    "category": b["category"] or "All",
                    "period": b["period"],
                    "limit": b["limit_amount"],
                    "actual": b["actual_spend"],
                    "utilization_pct": b["utilization_pct"],
                    "status": b["status"],
                }
                for b in fin["budgets"]
            ],
        },
    }


def _metrics_invoice(
    conn: sqlite3.Connection,
    workspace_id: int,
    currency: str,
    year: Optional[int],
    status: Optional[str],
) -> Dict[str, Any]:
    clauses = ["workspace_id = ?"]
    params: List[Any] = [workspace_id]
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if year is not None:
        clauses.append("invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND substr(invoice_date, 1, 4) = ?")
        params.append(f"{year:04d}")

    rows = conn.execute(
        f"SELECT * FROM invoices WHERE {' AND '.join(clauses)} ORDER BY id DESC",
        params,
    ).fetchall()

    total = _ZERO
    gst_total = _ZERO
    with_errors = 0
    status_agg: Dict[str, Dict[str, Any]] = {}
    vendor_agg: Dict[str, Dict[str, Any]] = {}
    recent_rows: List[Dict[str, Any]] = []

    for r in rows:
        tot = _d(r["total_amount"])
        gst = _d(r["gst_amount"])
        total += tot
        gst_total += gst
        st = str(r["status"] or "Needs Review")
        se = status_agg.setdefault(st, {"status": st, "count": 0, "total": _ZERO})
        se["count"] += 1
        se["total"] += tot

        vn = str(r["vendor_name"] or "Unknown Vendor")
        ve = vendor_agg.setdefault(vn, {"vendor": vn, "count": 0, "total": _ZERO, "gst": _ZERO})
        ve["count"] += 1
        ve["total"] += tot
        ve["gst"] += gst

        try:
            errs = json.loads(r["validation_errors"] or "[]")
            if isinstance(errs, list) and errs:
                with_errors += 1
        except (json.JSONDecodeError, TypeError):
            pass

        if len(recent_rows) < 50:
            recent_rows.append(
                {
                    "id": int(r["id"]),
                    "invoice_number": r["invoice_number"] or "",
                    "vendor": vn,
                    "date": r["invoice_date"] or "",
                    "status": st,
                    "gst": _r(gst),
                    "total": _r(tot),
                }
            )

    count = len(rows)
    avg = _r(total / Decimal(count)) if count > 0 else 0.0
    return {
        "currency": currency,
        "kpis": [
            {"label": "Invoices", "value": str(count)},
            {"label": "Total Amount", "value": f"{currency} {_r(total):,.2f}"},
            {"label": "Avg Invoice", "value": f"{currency} {avg:,.2f}"},
            {"label": "With Validation Errors", "value": str(with_errors)},
        ],
        "summary": {
            "invoice_count": count,
            "total_amount": _r(total),
            "total_gst": _r(gst_total),
            "average_invoice_value": avg,
            "invoices_with_errors": with_errors,
            "status_filter": status or "all",
        },
        "tables": {
            "Status Breakdown": [
                {"status": v["status"], "count": v["count"], "total_amount": _r(v["total"])}
                for v in sorted(status_agg.values(), key=lambda x: x["count"], reverse=True)
            ],
            "Top Vendors": [
                {"vendor": v["vendor"], "count": v["count"], "gst": _r(v["gst"]), "total_amount": _r(v["total"])}
                for v in sorted(vendor_agg.values(), key=lambda x: x["total"], reverse=True)[:20]
            ],
            "Invoices": recent_rows,
        },
    }


def _metrics_vendor(conn: sqlite3.Connection, workspace_id: int, currency: str) -> Dict[str, Any]:
    vendors = list_vendors(conn, workspace_id=workspace_id)
    duplicates = find_duplicate_vendors(conn, workspace_id=workspace_id)
    total_spend = sum((_d(v["total_spend"]) for v in vendors), _ZERO)
    total_gst = sum((_d(v["total_gst"]) for v in vendors), _ZERO)
    active_count = sum(1 for v in vendors if v["status"] == "active")
    avg_pass = (
        _r(sum((_d(v["validation_pass_rate"]) for v in vendors if v["invoice_count"] > 0), _ZERO) / Decimal(max(1, sum(1 for v in vendors if v["invoice_count"] > 0))))
        if any(v["invoice_count"] > 0 for v in vendors)
        else 0.0
    )

    return {
        "currency": currency,
        "kpis": [
            {"label": "Total Vendors", "value": str(len(vendors))},
            {"label": "Active Vendors", "value": str(active_count)},
            {"label": "Total Vendor Spend", "value": f"{currency} {_r(total_spend):,.2f}"},
            {"label": "Duplicate Groups", "value": str(len(duplicates))},
        ],
        "summary": {
            "vendor_count": len(vendors),
            "active_vendors": active_count,
            "total_spend": _r(total_spend),
            "total_gst": _r(total_gst),
            "average_validation_pass_rate": avg_pass,
            "duplicate_group_count": len(duplicates),
        },
        "tables": {
            "Vendor Rankings": [
                {
                    "name": v["name"],
                    "category": v["category"] or "Uncategorized",
                    "status": v["status"],
                    "invoices": v["invoice_count"],
                    "pass_rate_pct": v["validation_pass_rate"],
                    "total_gst": v["total_gst"],
                    "total_spend": v["total_spend"],
                }
                for v in vendors[:40]
            ],
            "Duplicate Candidates": [
                {
                    "reason": g["reason"],
                    "vendors": ", ".join(x["name"] for x in g["vendors"]),
                    "count": len(g["vendors"]),
                }
                for g in duplicates
            ],
        },
    }


def _metrics_document_activity(conn: sqlite3.Connection, workspace_id: int) -> Dict[str, Any]:
    docs = conn.execute(
        """
        SELECT d.id, d.original_filename, d.status, d.doc_type, d.chunks_count, d.expires_at,
               c.name AS collection_name, d.uploaded_at
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id
        WHERE d.workspace_id = ?
        ORDER BY d.uploaded_at DESC
        """,
        (workspace_id,),
    ).fetchall()
    failed_jobs = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM document_jobs WHERE workspace_id = ? AND status = 'failed'",
            (workspace_id,),
        ).fetchone()["c"]
    )

    by_status: Dict[str, int] = {}
    by_type: Dict[str, int] = {}
    by_col: Dict[str, int] = {}
    total_chunks = 0
    expiring_soon: List[Dict[str, Any]] = []
    today = date.today()
    horizon = today + timedelta(days=30)

    for d in docs:
        st = str(d["status"] or "unknown")
        by_status[st] = by_status.get(st, 0) + 1
        dt = str(d["doc_type"] or "Unclassified")
        by_type[dt] = by_type.get(dt, 0) + 1
        cn = str(d["collection_name"] or "Unassigned")
        by_col[cn] = by_col.get(cn, 0) + 1
        total_chunks += int(d["chunks_count"] or 0)

        exp = str(d["expires_at"] or "")[:10]
        if ISO_DATE_RE.match(exp):
            try:
                exp_dt = date.fromisoformat(exp)
                if today <= exp_dt <= horizon:
                    expiring_soon.append(
                        {"document": d["original_filename"], "doc_type": dt, "expires_at": exp}
                    )
            except ValueError:
                pass

    return {
        "kpis": [
            {"label": "Total Documents", "value": str(len(docs))},
            {"label": "Indexed Chunks", "value": str(total_chunks)},
            {"label": "Expiring (30d)", "value": str(len(expiring_soon))},
            {"label": "Failed Jobs", "value": str(failed_jobs)},
        ],
        "summary": {
            "total_documents": len(docs),
            "total_chunks": total_chunks,
            "expiring_within_30_days": len(expiring_soon),
            "failed_ingestion_jobs": failed_jobs,
            "indexed_count": by_status.get("indexed", 0),
        },
        "tables": {
            "By Status": [{"status": k, "count": v} for k, v in sorted(by_status.items())],
            "By Document Type": [{"doc_type": k, "count": v} for k, v in sorted(by_type.items(), key=lambda x: x[1], reverse=True)],
            "By Collection": [{"collection": k, "count": v} for k, v in sorted(by_col.items(), key=lambda x: x[1], reverse=True)],
            "Expiring Soon": expiring_soon,
        },
    }


def _metrics_team_productivity(conn: sqlite3.Connection, workspace_id: int) -> Dict[str, Any]:
    tasks = conn.execute(
        "SELECT status, priority, due_date FROM tasks WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    wf_runs = conn.execute(
        "SELECT status FROM workflow_runs WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    meeting_count = int(
        conn.execute("SELECT COUNT(*) AS c FROM meetings WHERE workspace_id = ?", (workspace_id,)).fetchone()["c"]
    )
    email_rows = conn.execute(
        "SELECT status FROM emails WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    risk_open = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM risk_alerts WHERE workspace_id = ? AND status = 'open'",
            (workspace_id,),
        ).fetchone()["c"]
    )

    today_str = date.today().isoformat()
    by_status: Dict[str, int] = {}
    by_priority: Dict[str, int] = {}
    overdue = 0
    for t in tasks:
        st = str(t["status"])
        pr = str(t["priority"])
        by_status[st] = by_status.get(st, 0) + 1
        by_priority[pr] = by_priority.get(pr, 0) + 1
        dd = str(t["due_date"] or "")[:10]
        if ISO_DATE_RE.match(dd) and dd < today_str and st not in ("done", "cancelled"):
            overdue += 1

    done = by_status.get("done", 0)
    completion_rate = _r((Decimal(done) / Decimal(len(tasks))) * _HUNDRED) if tasks else 0.0
    needs_reply = sum(1 for e in email_rows if str(e["status"]) == "needs_reply")
    wf_failed = sum(1 for w in wf_runs if str(w["status"]) == "failed")

    return {
        "kpis": [
            {"label": "Total Tasks", "value": str(len(tasks))},
            {"label": "Completion Rate", "value": f"{completion_rate:.1f}%"},
            {"label": "Overdue Tasks", "value": str(overdue)},
            {"label": "Workflow Runs", "value": str(len(wf_runs))},
        ],
        "summary": {
            "total_tasks": len(tasks),
            "completed_tasks": done,
            "completion_rate_pct": completion_rate,
            "overdue_tasks": overdue,
            "workflow_runs": len(wf_runs),
            "workflow_failures": wf_failed,
            "meetings_logged": meeting_count,
            "emails_total": len(email_rows),
            "emails_needs_reply": needs_reply,
            "open_risk_alerts": risk_open,
        },
        "tables": {
            "Tasks By Status": [{"status": k, "count": v} for k, v in sorted(by_status.items())],
            "Tasks By Priority": [{"priority": k, "count": v} for k, v in sorted(by_priority.items())],
            "Operations Summary": [
                {"metric": "Workflow Runs", "value": len(wf_runs)},
                {"metric": "Workflow Failures", "value": wf_failed},
                {"metric": "Meetings Logged", "value": meeting_count},
                {"metric": "Emails Total", "value": len(email_rows)},
                {"metric": "Emails Needs Reply", "value": needs_reply},
                {"metric": "Open Risk Alerts", "value": risk_open},
            ],
        },
    }


def _metrics_comparison(
    conn: sqlite3.Connection, workspace_id: int, currency: str, year: Optional[int]
) -> Dict[str, Any]:
    rows = conn.execute(
        "SELECT invoice_date, total_amount, gst_amount, status, category FROM invoices WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()

    annual: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        inv_date = str(r["invoice_date"] or "")
        if not ISO_DATE_RE.match(inv_date):
            continue
        yr = int(inv_date[:4])
        ae = annual.setdefault(
            yr, {"year": yr, "invoices": 0, "total": _ZERO, "gst": _ZERO, "approved": _ZERO}
        )
        tot = _d(r["total_amount"])
        ae["invoices"] += 1
        ae["total"] += tot
        ae["gst"] += _d(r["gst_amount"])
        if str(r["status"]) == "Approved":
            ae["approved"] += tot

    sorted_years = sorted(annual.keys())
    if year is not None:
        curr_yr = year
        prev_yr = year - 1
    elif len(sorted_years) >= 2:
        curr_yr = sorted_years[-1]
        prev_yr = sorted_years[-2]
    elif len(sorted_years) == 1:
        curr_yr = sorted_years[0]
        prev_yr = curr_yr - 1
    else:
        curr_yr = date.today().year
        prev_yr = curr_yr - 1

    curr_data = annual.get(curr_yr, {"invoices": 0, "total": _ZERO, "gst": _ZERO, "approved": _ZERO})
    prev_data = annual.get(prev_yr, {"invoices": 0, "total": _ZERO, "gst": _ZERO, "approved": _ZERO})
    delta = curr_data["total"] - prev_data["total"]
    yoy_pct = _r((delta / prev_data["total"]) * _HUNDRED) if prev_data["total"] > _ZERO else None

    year_rows = [
        {
            "year": y,
            "invoices": annual[y]["invoices"],
            "approved_spend": _r(annual[y]["approved"]),
            "total_gst": _r(annual[y]["gst"]),
            "total_spend": _r(annual[y]["total"]),
        }
        for y in sorted_years
    ]

    return {
        "currency": currency,
        "kpis": [
            {"label": f"{curr_yr} Spend", "value": f"{currency} {_r(curr_data['total']):,.2f}"},
            {"label": f"{prev_yr} Spend", "value": f"{currency} {_r(prev_data['total']):,.2f}"},
            {"label": "Spend Delta", "value": f"{currency} {_r(delta):+,.2f}"},
            {"label": "YoY Change", "value": f"{yoy_pct:+.2f}%" if yoy_pct is not None else "N/A"},
        ],
        "summary": {
            "current_year": curr_yr,
            "previous_year": prev_yr,
            "current_year_spend": _r(curr_data["total"]),
            "previous_year_spend": _r(prev_data["total"]),
            "spend_delta": _r(delta),
            "yoy_change_pct": yoy_pct,
        },
        "tables": {
            "Year Comparison": year_rows,
            "Period Delta": [
                {
                    "metric": "Total Spend",
                    "previous": _r(prev_data["total"]),
                    "current": _r(curr_data["total"]),
                    "delta": _r(delta),
                },
                {
                    "metric": "Approved Spend",
                    "previous": _r(prev_data["approved"]),
                    "current": _r(curr_data["approved"]),
                    "delta": _r(curr_data["approved"] - prev_data["approved"]),
                },
                {
                    "metric": "Total GST",
                    "previous": _r(prev_data["gst"]),
                    "current": _r(curr_data["gst"]),
                    "delta": _r(curr_data["gst"] - prev_data["gst"]),
                },
                {
                    "metric": "Invoice Count",
                    "previous": prev_data["invoices"],
                    "current": curr_data["invoices"],
                    "delta": curr_data["invoices"] - prev_data["invoices"],
                },
            ],
        },
    }


def _fallback_report_narrative(name: str, report_type: str, metrics: Dict[str, Any]) -> str:
    kpis = metrics.get("kpis") or []
    kpi_text = "; ".join(f"{k['label']}: {k['value']}" for k in kpis)
    lines = [
        f"Executive summary for '{name}' ({report_type.replace('_', ' ')} report).",
    ]
    if kpi_text:
        lines.append(f"Key verified metrics: {kpi_text}.")
    tables = metrics.get("tables") or {}
    if tables:
        table_counts = ", ".join(f"{t} ({len(rows)} row(s))" for t, rows in tables.items() if isinstance(rows, list))
        if table_counts:
            lines.append(f"Included breakdowns: {table_counts}.")
    return " ".join(lines)


def generate_report(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    currency: str,
    name: str,
    report_type: str,
    year: Optional[int] = None,
    status: Optional[str] = None,
    include_ai_summary: bool = True,
) -> Dict[str, Any]:
    if report_type not in SUPPORTED_REPORT_TYPES:
        raise ValueError(f"Unsupported report_type '{report_type}'. Must be one of {sorted(SUPPORTED_REPORT_TYPES)}.")

    if report_type == "financial":
        metrics = _metrics_financial(conn, workspace_id, currency, year)
    elif report_type == "invoice":
        metrics = _metrics_invoice(conn, workspace_id, currency, year, status)
    elif report_type == "vendor":
        metrics = _metrics_vendor(conn, workspace_id, currency)
    elif report_type == "document_activity":
        metrics = _metrics_document_activity(conn, workspace_id)
    elif report_type == "team_productivity":
        metrics = _metrics_team_productivity(conn, workspace_id)
    else:
        metrics = _metrics_comparison(conn, workspace_id, currency, year)

    config = {
        "year": year,
        "status": status,
        "currency": currency,
        "include_ai_summary": include_ai_summary,
    }

    ai_summary: Optional[str] = None
    if include_ai_summary:
        fallback = _fallback_report_narrative(name, report_type, metrics)
        prompt = (
            f"Write a concise executive narrative summary (3-4 sentences) for the '{name}' "
            f"({report_type}) business intelligence report using ONLY the exact metrics JSON below.\n\n"
            f"{json.dumps(metrics, ensure_ascii=False)[:14000]}"
        )
        ai_summary = generate_text(
            prompt,
            system_instruction=(
                "You are NEXUS AI Executive Reporting Analyst. Summarize exact verified figures cleanly. "
                "Never invent numbers, projections, or reasons not present in the JSON."
            ),
            temperature=0.15,
            fallback=fallback,
        )

    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO saved_reports (
            workspace_id, name, report_type, config_json, ai_summary, metrics_json, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            name.strip(),
            report_type,
            json.dumps(config, ensure_ascii=False),
            ai_summary,
            json.dumps(metrics, ensure_ascii=False),
            user_id,
            now,
        ),
    )
    conn.commit()
    new_id = int(cur.lastrowid)
    report = get_report(conn, workspace_id=workspace_id, report_id=new_id)
    assert report is not None
    return report


def ask_report_question(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    report_id: int,
    question: str,
) -> Optional[Dict[str, str]]:
    report = get_report(conn, workspace_id=workspace_id, report_id=report_id)
    if report is None:
        return None

    metrics = report["metrics"]
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", question.lower()) if len(t) > 2]
    matched_lines: List[str] = []
    for kpi in metrics.get("kpis") or []:
        text = f"{kpi.get('label')}: {kpi.get('value')}"
        if any(tok in text.lower() for tok in q_tokens):
            matched_lines.append(text)
    for k, v in (metrics.get("summary") or {}).items():
        if any(tok in k.lower() for tok in q_tokens):
            matched_lines.append(f"{k.replace('_', ' ')}: {v}")

    if matched_lines:
        fallback = "From the saved report metrics: " + "; ".join(matched_lines[:8]) + "."
    else:
        fallback = (
            (report["ai_summary"] or _fallback_report_narrative(report["name"], report["report_type"], metrics))
            + " (Gemini unavailable; showing saved report highlights.)"
        )

    prompt = (
        f"Report: {report['name']} ({report['report_type']}, created {report['created_at']})\n"
        f"Question: {question.strip()}\n\n"
        "Answer strictly from the saved report data below. If a figure is not present in this report, say so clearly.\n\n"
        f"{json.dumps({'summary_text': report['ai_summary'], 'metrics': metrics}, ensure_ascii=False)[:14000]}"
    )
    answer = generate_text(
        prompt,
        system_instruction="You are NEXUS AI Report Q&A Assistant. Ground every claim strictly in the saved report JSON.",
        temperature=0.1,
        fallback=fallback,
    )
    return {"answer": answer}


def _wrap_text(text: str, max_chars: int) -> List[str]:
    lines: List[str] = []
    for para in (text or "").splitlines():
        p = para.strip()
        if not p:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        words = p.split()
        cur = ""
        for w in words:
            if not cur:
                cur = w
            elif len(cur) + 1 + len(w) <= max_chars:
                cur += " " + w
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines or [""]


def export_report_pdf(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    report_id: int,
    workspace_name: str = "Workspace",
) -> Optional[Tuple[bytes, str]]:
    """Generate a real styled multi-page executive PDF using PyMuPDF (fitz)."""
    report = get_report(conn, workspace_id=workspace_id, report_id=report_id)
    if report is None:
        return None

    doc = fitz.open()
    page_w, page_h = 595.0, 842.0  # A4
    margin_x = 36.0
    content_w = page_w - 2 * margin_x
    bottom_limit = page_h - 48.0

    # Palette (obsidian architectural + signal sky)
    obsidian = (0.043, 0.051, 0.078)     # #0B0D14
    signal = (0.220, 0.741, 0.973)       # #38BDF8
    ink = (0.086, 0.098, 0.125)          # #161920
    muted = (0.400, 0.443, 0.522)        # #667185
    hairline = (0.863, 0.882, 0.910)     # #DCE1E8
    tint = (0.965, 0.973, 0.984)         # #F6F8FB
    zebra = (0.978, 0.982, 0.990)        # #F9FAFC
    white = (1.0, 1.0, 1.0)

    def new_page(is_first: bool = False) -> Tuple[fitz.Page, float]:
        pg = doc.new_page(width=page_w, height=page_h)
        if is_first:
            # Obsidian hero header band
            pg.draw_rect(fitz.Rect(0, 0, page_w, 96), color=None, fill=obsidian)
            pg.draw_rect(fitz.Rect(0, 96, page_w, 99), color=None, fill=signal)
            pg.insert_text(
                fitz.Point(margin_x, 30),
                "NEXUS AI  |  EXECUTIVE INTELLIGENCE REPORT",
                fontsize=7.5,
                fontname="hebo",
                color=signal,
            )
            title = _pdf_safe(report["name"])[:68]
            pg.insert_text(
                fitz.Point(margin_x, 58),
                title,
                fontsize=18,
                fontname="hebo",
                color=white,
            )
            meta_line = _pdf_safe(
                f"{workspace_name}   |   Type: {report['report_type'].replace('_', ' ').title()}   |   "
                f"Generated: {report['created_at'][:19].replace('T', ' ')} UTC"
            )
            pg.insert_text(
                fitz.Point(margin_x, 79),
                meta_line,
                fontsize=8.2,
                fontname="helv",
                color=(0.76, 0.80, 0.86),
            )
            return pg, 120.0

        # Slim running header on continuation pages
        pg.draw_rect(fitz.Rect(0, 0, page_w, 34), color=None, fill=obsidian)
        pg.draw_rect(fitz.Rect(0, 34, page_w, 36), color=None, fill=signal)
        pg.insert_text(
            fitz.Point(margin_x, 22),
            _pdf_safe(f"NEXUS AI  |  {report['name']}"),
            fontsize=8.5,
            fontname="hebo",
            color=white,
        )
        return pg, 54.0

    page, y = new_page(is_first=True)
    metrics = report["metrics"] or {}

    # 1. Key KPI Strip (up to 4 cards across)
    kpis = metrics.get("kpis") or []
    if kpis:
        page.insert_text(fitz.Point(margin_x, y), "KEY PERFORMANCE INDICATORS", fontsize=7.5, fontname="hebo", color=muted)
        y += 8
        cols = min(4, len(kpis))
        gap = 8.0
        box_w = (content_w - gap * (cols - 1)) / cols
        box_h = 48.0
        for idx, kpi in enumerate(kpis[:4]):
            bx = margin_x + idx * (box_w + gap)
            rect = fitz.Rect(bx, y, bx + box_w, y + box_h)
            page.draw_rect(rect, color=hairline, fill=tint, width=0.6)
            page.draw_rect(fitz.Rect(bx, y, bx + box_w, y + 2.2), color=None, fill=signal)
            page.insert_text(
                fitz.Point(bx + 9, y + 18),
                _pdf_safe(kpi.get("label", "")).upper()[:24],
                fontsize=6.8,
                fontname="hebo",
                color=muted,
            )
            val_str = _pdf_safe(kpi.get("value", ""))[:22]
            val_fs = 12.0 if len(val_str) <= 14 else 9.8
            page.insert_text(
                fitz.Point(bx + 9, y + 36),
                val_str,
                fontsize=val_fs,
                fontname="hebo",
                color=obsidian,
            )
        y += box_h + 20

    # 2. AI Executive Summary
    summary_text = report.get("ai_summary")
    if summary_text:
        wrapped = _wrap_text(_pdf_safe(summary_text), 96)
        page.insert_text(fitz.Point(margin_x, y), "AI EXECUTIVE SUMMARY", fontsize=7.5, fontname="hebo", color=muted)
        y += 10
        line_h = 12.5
        block_lines_idx = 0
        while block_lines_idx < len(wrapped):
            avail_h = bottom_limit - y - 12
            if avail_h < 32:
                page, y = new_page(False)
                avail_h = bottom_limit - y - 12
            fit_count = max(1, int(avail_h // line_h))
            chunk = wrapped[block_lines_idx : block_lines_idx + fit_count]
            box_h = len(chunk) * line_h + 16
            page.draw_rect(fitz.Rect(margin_x, y, margin_x + content_w, y + box_h), color=hairline, fill=tint, width=0.5)
            page.draw_rect(fitz.Rect(margin_x, y, margin_x + 3.0, y + box_h), color=None, fill=signal)
            ty = y + 16
            for ln in chunk:
                if ln:
                    page.insert_text(fitz.Point(margin_x + 12, ty), ln, fontsize=8.8, fontname="helv", color=ink)
                ty += line_h
            y += box_h + 16
            block_lines_idx += fit_count

    # 3. Breakdown Tables
    tables = metrics.get("tables") or {}
    for table_title, rows in tables.items():
        if not isinstance(rows, list) or not rows:
            continue
        first = rows[0]
        if not isinstance(first, dict):
            continue
        headers = list(first.keys())[:7]
        if not headers:
            continue

        if y + 60 > bottom_limit:
            page, y = new_page(False)

        page.insert_text(
            fitz.Point(margin_x, y),
            _pdf_safe(table_title).upper()[:70],
            fontsize=8.0,
            fontname="hebo",
            color=obsidian,
        )
        y += 8

        col_w = content_w / len(headers)
        row_h = 17.0

        def draw_table_header(pg: fitz.Page, top_y: float) -> float:
            pg.draw_rect(fitz.Rect(margin_x, top_y, margin_x + content_w, top_y + 19.0), color=None, fill=obsidian)
            for ci, h in enumerate(headers):
                label = _pdf_safe(str(h).replace("_", " ").upper())
                max_ch = max(6, int(col_w / 4.4))
                pg.insert_text(
                    fitz.Point(margin_x + ci * col_w + 5, top_y + 12.5),
                    label[:max_ch],
                    fontsize=6.5,
                    fontname="hebo",
                    color=white,
                )
            return top_y + 19.0

        y = draw_table_header(page, y)

        for r_idx, row in enumerate(rows[:60]):
            if y + row_h > bottom_limit:
                page, y = new_page(False)
                y = draw_table_header(page, y)
            if r_idx % 2 == 1:
                page.draw_rect(fitz.Rect(margin_x, y, margin_x + content_w, y + row_h), color=None, fill=zebra)
            page.draw_line(
                fitz.Point(margin_x, y + row_h),
                fitz.Point(margin_x + content_w, y + row_h),
                color=hairline,
                width=0.4,
            )
            for ci, h in enumerate(headers):
                val = row.get(h)
                if isinstance(val, float):
                    cell_txt = f"{val:,.2f}"
                elif val is None:
                    cell_txt = "-"
                else:
                    cell_txt = _pdf_safe(val)
                max_ch = max(8, int(col_w / 4.2))
                if len(cell_txt) > max_ch:
                    cell_txt = cell_txt[: max_ch - 2] + ".."
                page.insert_text(
                    fitz.Point(margin_x + ci * col_w + 5, y + 11.5),
                    cell_txt,
                    fontsize=7.2,
                    fontname="helv",
                    color=ink,
                )
            y += row_h
        y += 18

    # 4. Page Footers across all pages
    total_pages = len(doc)
    for idx, pg in enumerate(doc, start=1):
        pg.draw_line(
            fitz.Point(margin_x, page_h - 32),
            fitz.Point(page_w - margin_x, page_h - 32),
            color=hairline,
            width=0.6,
        )
        pg.insert_text(
            fitz.Point(margin_x, page_h - 19),
            _pdf_safe(f"NEXUS AI Intelligence Platform  |  {workspace_name}  |  Verified SQLite Data"),
            fontsize=7.0,
            fontname="helv",
            color=muted,
        )
        pg.insert_text(
            fitz.Point(page_w - margin_x - 52, page_h - 19),
            f"Page {idx} of {total_pages}",
            fontsize=7.0,
            fontname="hebo",
            color=muted,
        )

    pdf_bytes = doc.tobytes(deflate=True)
    doc.close()
    filename = _safe_filename(report["name"], "pdf")
    return pdf_bytes, filename


def export_report_excel(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    report_id: int,
) -> Optional[Tuple[BytesIO, str]]:
    """Generate a styled multi-sheet Excel workbook via pandas + openpyxl."""
    report = get_report(conn, workspace_id=workspace_id, report_id=report_id)
    if report is None:
        return None

    output = BytesIO()
    metrics = report["metrics"] or {}

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        overview_rows = [
            {"Field": "Report Name", "Value": report["name"]},
            {"Field": "Report Type", "Value": report["report_type"]},
            {"Field": "Created At", "Value": report["created_at"]},
            {"Field": "Config", "Value": json.dumps(report["config"])},
        ]
        for kpi in metrics.get("kpis") or []:
            overview_rows.append({"Field": f"KPI: {kpi.get('label')}", "Value": kpi.get("value")})
        for k, v in (metrics.get("summary") or {}).items():
            overview_rows.append({"Field": k.replace("_", " ").title(), "Value": v})
        if report.get("ai_summary"):
            overview_rows.append({"Field": "AI Executive Summary", "Value": report["ai_summary"]})

        pd.DataFrame(overview_rows, columns=["Field", "Value"]).to_excel(
            writer, index=False, sheet_name="Overview"
        )

        tables = metrics.get("tables") or {}
        used_sheet_names = {"Overview"}
        for title, rows in tables.items():
            if not isinstance(rows, list) or not rows:
                continue
            sheet_name = re.sub(r"[\[\]:*?/\\]", "", title)[:31].strip() or "Data"
            base = sheet_name
            suffix = 2
            while sheet_name in used_sheet_names:
                tail = f" {suffix}"
                sheet_name = f"{base[: 31 - len(tail)]}{tail}"
                suffix += 1
            used_sheet_names.add(sheet_name)
            pd.DataFrame(rows).to_excel(writer, index=False, sheet_name=sheet_name)

        # Style workbook
        header_fill = PatternFill(start_color="0B0D14", end_color="0B0D14", fill_type="solid")
        header_font = Font(bold=True, color="F8FAFC")
        for ws in writer.book.worksheets:
            ws.freeze_panes = "A2"
            if ws.max_row < 1:
                continue
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
                for cell in row:
                    if isinstance(cell.value, float):
                        cell.number_format = "#,##0.00"
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            for col_idx, col_cells in enumerate(ws.columns, start=1):
                max_len = max((len(str(c.value)) if c.value is not None else 0) for c in col_cells)
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 14), 56)

    output.seek(0)
    return output, _safe_filename(report["name"], "xlsx")
