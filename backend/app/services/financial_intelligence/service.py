"""Decimal-accurate Financial Intelligence analytics, budgets, anomalies, and forecasting."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, getcontext
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.gemini_helper import generate_text
from app.core.security import utc_now_iso
from app.schemas.invoice import NormalizedItem
from app.services.invoice.normalizer import infer_category

getcontext().prec = 28

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")


def _d(val: Any) -> Decimal:
    if val is None or val == "":
        return _ZERO
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return _ZERO


def _q(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r(val: Decimal) -> float:
    return float(_q(val))


def _safe_row_get(row: sqlite3.Row, keys: set[str], col: str, default: Any = None) -> Any:
    return row[col] if col in keys else default


def _load_items_map(conn: sqlite3.Connection, workspace_id: int) -> Dict[int, List[str]]:
    rows = conn.execute(
        """
        SELECT it.invoice_id, it.item_name
        FROM invoice_items it
        JOIN invoices i ON i.id = it.invoice_id
        WHERE i.workspace_id = ?
        """,
        (workspace_id,),
    ).fetchall()
    mapping: Dict[int, List[str]] = {}
    for r in rows:
        if r["item_name"]:
            mapping.setdefault(int(r["invoice_id"]), []).append(str(r["item_name"]))
    return mapping


def _resolve_category(
    row: sqlite3.Row,
    keys: set[str],
    items_map: Dict[int, List[str]],
) -> str:
    explicit = _safe_row_get(row, keys, "category")
    if explicit and str(explicit).strip():
        s = str(explicit).strip()
        return "IT" if s.lower() == "it" else s.title()
    item_names = items_map.get(int(row["id"]), [])
    norm_items = [NormalizedItem(item_name=n) for n in item_names]
    inferred = infer_category(None, norm_items, _safe_row_get(row, keys, "vendor_name"))
    return inferred or "Uncategorized"


def _budget_matches_invoice(
    budget: sqlite3.Row,
    inv_date: str,
    inv_category: str,
) -> bool:
    if not ISO_DATE_RE.match(inv_date):
        return False
    b_year = int(budget["year"])
    inv_year = int(inv_date[:4])
    if inv_year != b_year:
        return False

    inv_month = int(inv_date[5:7])
    period = str(budget["period"])
    b_month = budget["month"]

    if period == "monthly":
        if b_month is None or inv_month != int(b_month):
            return False
    elif period == "quarterly":
        if b_month is not None:
            bm = int(b_month)
            target_q = bm if 1 <= bm <= 4 else ((bm - 1) // 3) + 1
            inv_q = ((inv_month - 1) // 3) + 1
            if inv_q != target_q:
                return False
    # yearly matches any month in b_year

    b_cat = budget["category"]
    if b_cat and str(b_cat).strip() and str(b_cat).strip().lower() != "all":
        if inv_category.strip().lower() != str(b_cat).strip().lower():
            return False
    return True


def _serialize_budget(
    budget: sqlite3.Row,
    eligible_invoices: List[Tuple[str, str, Decimal]],
) -> Dict[str, Any]:
    actual = _ZERO
    for inv_date, inv_cat, amt in eligible_invoices:
        if _budget_matches_invoice(budget, inv_date, inv_cat):
            actual += amt

    limit_dec = _q(_d(budget["limit_amount"]))
    threshold_dec = _d(budget["alert_threshold_pct"])
    if threshold_dec <= 0:
        threshold_dec = Decimal("80.0")

    if limit_dec > _ZERO:
        util_dec = (actual / limit_dec) * _HUNDRED
    elif actual > _ZERO:
        util_dec = _HUNDRED
    else:
        util_dec = _ZERO

    if actual > limit_dec:
        status = "exceeded"
    elif util_dec >= threshold_dec:
        status = "warning"
    else:
        status = "ok"

    return {
        "id": int(budget["id"]),
        "workspace_id": int(budget["workspace_id"]),
        "name": str(budget["name"]),
        "category": budget["category"],
        "period": str(budget["period"]),
        "year": int(budget["year"]),
        "month": int(budget["month"]) if budget["month"] is not None else None,
        "limit_amount": _r(limit_dec),
        "alert_threshold_pct": _r(threshold_dec),
        "notes": str(budget["notes"] or ""),
        "actual_spend": _r(actual),
        "utilization_pct": _r(util_dec),
        "status": status,
        "created_at": str(budget["created_at"]),
    }


def list_budgets_with_spend(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    if year is not None:
        budget_rows = conn.execute(
            "SELECT * FROM budgets WHERE workspace_id = ? AND year = ? ORDER BY year DESC, COALESCE(month, 0) DESC, id DESC",
            (workspace_id, year),
        ).fetchall()
    else:
        budget_rows = conn.execute(
            "SELECT * FROM budgets WHERE workspace_id = ? ORDER BY year DESC, COALESCE(month, 0) DESC, id DESC",
            (workspace_id,),
        ).fetchall()

    if not budget_rows:
        return []

    inv_rows = conn.execute(
        """
        SELECT id, invoice_date, vendor_name, category, total_amount, status
        FROM invoices
        WHERE workspace_id = ? AND status NOT IN ('Rejected', 'Failed')
        """,
        (workspace_id,),
    ).fetchall()
    items_map = _load_items_map(conn, workspace_id)

    eligible: List[Tuple[str, str, Decimal]] = []
    for r in inv_rows:
        keys = set(r.keys())
        inv_date = str(r["invoice_date"] or "")
        cat = _resolve_category(r, keys, items_map)
        eligible.append((inv_date, cat, _d(r["total_amount"])))

    return [_serialize_budget(b, eligible) for b in budget_rows]


def create_budget(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    name: str,
    category: Optional[str],
    period: str,
    year: int,
    month: Optional[int],
    limit_amount: float,
    alert_threshold_pct: float = 80.0,
    notes: str = "",
) -> Dict[str, Any]:
    now = utc_now_iso()
    clean_cat = category.strip() if category and category.strip() and category.strip().lower() != "all" else None
    if clean_cat:
        clean_cat = "IT" if clean_cat.lower() == "it" else clean_cat.title()
    clean_month = month if period in ("monthly", "quarterly") else None
    limit_dec = _q(_d(limit_amount))
    thresh_dec = _q(_d(alert_threshold_pct))

    cur = conn.execute(
        """
        INSERT INTO budgets (
            workspace_id, name, category, period, year, month,
            limit_amount, alert_threshold_pct, notes, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            name.strip(),
            clean_cat,
            period,
            int(year),
            clean_month,
            float(limit_dec),
            float(thresh_dec),
            (notes or "").strip(),
            user_id,
            now,
            now,
        ),
    )
    conn.commit()
    new_id = int(cur.lastrowid)
    row = conn.execute(
        "SELECT * FROM budgets WHERE id = ? AND workspace_id = ?",
        (new_id, workspace_id),
    ).fetchone()

    inv_rows = conn.execute(
        """
        SELECT id, invoice_date, vendor_name, category, total_amount, status
        FROM invoices
        WHERE workspace_id = ? AND status NOT IN ('Rejected', 'Failed')
        """,
        (workspace_id,),
    ).fetchall()
    items_map = _load_items_map(conn, workspace_id)
    eligible = [
        (str(r["invoice_date"] or ""), _resolve_category(r, set(r.keys()), items_map), _d(r["total_amount"]))
        for r in inv_rows
    ]
    return _serialize_budget(row, eligible)


def delete_budget(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    budget_id: int,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM budgets WHERE id = ? AND workspace_id = ?",
        (budget_id, workspace_id),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "DELETE FROM budgets WHERE id = ? AND workspace_id = ?",
        (budget_id, workspace_id),
    )
    conn.commit()
    return dict(row)


def _quantile_decimal(sorted_vals: List[Decimal], q: Decimal) -> Decimal:
    n = len(sorted_vals)
    if n == 0:
        return _ZERO
    if n == 1:
        return sorted_vals[0]
    pos = q * Decimal(n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - Decimal(lo)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _detect_anomalies(
    records: List[Tuple[int, Optional[str], Optional[str], Decimal]],
    currency: str,
) -> List[Dict[str, Any]]:
    positive = [(iid, inv_no, vname, amt) for iid, inv_no, vname, amt in records if amt > _ZERO]
    n = len(positive)
    if n < 3:
        return []

    amounts = [x[3] for x in positive]
    mean = sum(amounts, _ZERO) / Decimal(n)
    variance = sum(((a - mean) ** 2 for a in amounts), _ZERO) / Decimal(n - 1)
    std = variance.sqrt() if variance > _ZERO else _ZERO

    sorted_amts = sorted(amounts)
    q1 = _quantile_decimal(sorted_amts, Decimal("0.25"))
    q3 = _quantile_decimal(sorted_amts, Decimal("0.75"))
    iqr = q3 - q1

    if iqr > _ZERO:
        lower_fence = max(_ZERO, q1 - Decimal("1.5") * iqr)
        upper_fence = q3 + Decimal("1.5") * iqr
    elif std > _ZERO:
        lower_fence = max(_ZERO, mean - Decimal("2") * std)
        upper_fence = mean + Decimal("2") * std
    else:
        return []

    anomalies: List[Dict[str, Any]] = []
    for iid, inv_no, vname, amt in positive:
        z_dec = (amt - mean) / std if std > _ZERO else _ZERO
        is_z_outlier = std > _ZERO and abs(z_dec) >= Decimal("2.0")
        is_iqr_outlier = iqr > _ZERO and n >= 4 and (amt > upper_fence or amt < lower_fence)

        if not (is_z_outlier or is_iqr_outlier):
            continue

        reasons: List[str] = []
        if is_z_outlier:
            direction = "above" if z_dec > _ZERO else "below"
            reasons.append(f"{_r(abs(z_dec)):.2f} std deviations {direction} mean ({currency} {_r(mean):,.2f})")
        if is_iqr_outlier:
            if amt > upper_fence:
                reasons.append(f"exceeds IQR upper fence ({currency} {_r(upper_fence):,.2f})")
            else:
                reasons.append(f"below IQR lower fence ({currency} {_r(lower_fence):,.2f})")

        anomalies.append(
            {
                "invoice_id": iid,
                "invoice_number": inv_no,
                "vendor_name": vname,
                "amount": _r(amt),
                "expected_range": f"{currency} {_r(lower_fence):,.2f} - {currency} {_r(upper_fence):,.2f}",
                "z_score": _r(z_dec),
                "reason": "Amount " + " and ".join(reasons) + ".",
            }
        )

    anomalies.sort(key=lambda x: (abs(x["z_score"]), x["amount"]), reverse=True)
    return anomalies[:25]


def _next_months(last_ym: str, count: int = 3) -> List[str]:
    year = int(last_ym[:4])
    month = int(last_ym[5:7])
    out: List[str] = []
    for _ in range(count):
        month += 1
        if month > 12:
            month = 1
            year += 1
        out.append(f"{year:04d}-{month:02d}")
    return out


def _compute_forecast(monthly_points: List[Tuple[str, Decimal]]) -> List[Dict[str, Any]]:
    """Compute next 3 months spend forecast using exact Decimal math."""
    n = len(monthly_points)
    if n == 0:
        return []

    last_month = monthly_points[-1][0]
    future_months = _next_months(last_month, 3)

    if n == 1:
        val = max(_ZERO, monthly_points[0][1])
        return [
            {"month": fm, "projected_spend": _r(val), "method": "baseline_1m"}
            for fm in future_months
        ]

    if n == 2:
        avg = (monthly_points[0][1] + monthly_points[1][1]) / Decimal(2)
        avg = max(_ZERO, avg)
        return [
            {"month": fm, "projected_spend": _r(avg), "method": "moving_average_2m"}
            for fm in future_months
        ]

    # n >= 3: Ordinary least-squares linear regression with non-negative floor
    ys = [pt[1] for pt in monthly_points]
    xs = [Decimal(i) for i in range(n)]
    x_mean = sum(xs, _ZERO) / Decimal(n)
    y_mean = sum(ys, _ZERO) / Decimal(n)

    num = sum(((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)), _ZERO)
    den = sum(((x - x_mean) ** 2 for x in xs), _ZERO)
    slope = (num / den) if den > _ZERO else _ZERO
    intercept = y_mean - slope * x_mean

    # Fall back to 3-month moving average if extreme negative slope would drive projections to zero
    projected_lin = [intercept + slope * Decimal(n + k) for k in range(3)]
    if any(p < _ZERO for p in projected_lin):
        window = ys[-3:]
        ma = max(_ZERO, sum(window, _ZERO) / Decimal(len(window)))
        return [
            {"month": fm, "projected_spend": _r(ma), "method": "moving_average_3m"}
            for fm in future_months
        ]

    return [
        {"month": fm, "projected_spend": _r(max(_ZERO, p)), "method": "linear_regression"}
        for fm, p in zip(future_months, projected_lin)
    ]


def compute_finance_summary(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    currency: str = "INR",
    year: Optional[int] = None,
) -> Dict[str, Any]:
    all_rows = conn.execute(
        "SELECT * FROM invoices WHERE workspace_id = ? ORDER BY id DESC",
        (workspace_id,),
    ).fetchall()
    items_map = _load_items_map(conn, workspace_id)

    # Pre-aggregate annual totals across all workspace invoices for accurate YoY comparison
    annual_totals: Dict[int, Decimal] = {}
    for r in all_rows:
        inv_date = str(r["invoice_date"] or "")
        if ISO_DATE_RE.match(inv_date):
            yr = int(inv_date[:4])
            annual_totals[yr] = annual_totals.get(yr, _ZERO) + _d(r["total_amount"])

    if year is not None:
        rows = [
            r
            for r in all_rows
            if ISO_DATE_RE.match(str(r["invoice_date"] or ""))
            and int(str(r["invoice_date"])[:4]) == year
        ]
    else:
        rows = all_rows

    total_spend = _ZERO
    total_subtotal = _ZERO
    total_gst = _ZERO
    total_cgst = _ZERO
    total_sgst = _ZERO
    total_igst = _ZERO
    approved_spend = _ZERO
    pending_spend = _ZERO
    rejected_spend = _ZERO
    unparsed_date_count = 0

    monthly: Dict[str, Dict[str, Any]] = {}
    categories: Dict[str, Dict[str, Any]] = {}
    anomaly_inputs: List[Tuple[int, Optional[str], Optional[str], Decimal]] = []

    for r in rows:
        keys = set(r.keys())
        tot = _d(r["total_amount"])
        sub = _d(r["subtotal"])
        gst = _d(r["gst_amount"])
        cgst = _d(_safe_row_get(r, keys, "cgst_amount"))
        sgst = _d(_safe_row_get(r, keys, "sgst_amount"))
        igst = _d(_safe_row_get(r, keys, "igst_amount"))
        st = str(r["status"] or "Needs Review")

        total_spend += tot
        total_subtotal += sub
        total_gst += gst
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst

        if st == "Approved":
            approved_spend += tot
        elif st == "Rejected":
            rejected_spend += tot
        elif st in ("Needs Review", "Processing"):
            pending_spend += tot

        inv_date = str(r["invoice_date"] or "")
        if ISO_DATE_RE.match(inv_date):
            m_key = inv_date[:7]
            me = monthly.setdefault(
                m_key,
                {
                    "total": _ZERO,
                    "subtotal": _ZERO,
                    "gst": _ZERO,
                    "approved": _ZERO,
                    "pending": _ZERO,
                    "count": 0,
                },
            )
            me["total"] += tot
            me["subtotal"] += sub
            me["gst"] += gst
            me["count"] += 1
            if st == "Approved":
                me["approved"] += tot
            elif st in ("Needs Review", "Processing"):
                me["pending"] += tot
        else:
            unparsed_date_count += 1

        cat = _resolve_category(r, keys, items_map)
        ce = categories.setdefault(cat, {"total": _ZERO, "count": 0})
        ce["total"] += tot
        ce["count"] += 1

        anomaly_inputs.append(
            (int(r["id"]), r["invoice_number"], r["vendor_name"], tot)
        )

    sorted_months = sorted(monthly.items())
    monthly_trend = [
        {
            "month": m_key,
            "total_amount": _r(vals["total"]),
            "subtotal": _r(vals["subtotal"]),
            "gst_amount": _r(vals["gst"]),
            "invoice_count": int(vals["count"]),
        }
        for m_key, vals in sorted_months
    ]
    cash_flow = [
        {
            "month": m_key,
            "outflow_approved": _r(vals["approved"]),
            "outflow_pending": _r(vals["pending"]),
            "tax_outflow": _r(vals["gst"]),
        }
        for m_key, vals in sorted_months
    ]

    category_breakdown = sorted(
        [
            {
                "category": cat,
                "total_amount": _r(vals["total"]),
                "invoice_count": int(vals["count"]),
                "share_pct": _r((vals["total"] / total_spend) * _HUNDRED) if total_spend > _ZERO else 0.0,
            }
            for cat, vals in categories.items()
        ],
        key=lambda x: x["total_amount"],
        reverse=True,
    )

    mom_change_pct: Optional[float] = None
    if len(sorted_months) >= 2:
        curr_m = sorted_months[-1][1]["total"]
        prev_m = sorted_months[-2][1]["total"]
        if prev_m > _ZERO:
            mom_change_pct = _r(((curr_m - prev_m) / prev_m) * _HUNDRED)

    yoy_change_pct: Optional[float] = None
    if year is not None:
        curr_y = annual_totals.get(year, _ZERO)
        prev_y = annual_totals.get(year - 1, _ZERO)
        if prev_y > _ZERO:
            yoy_change_pct = _r(((curr_y - prev_y) / prev_y) * _HUNDRED)
    elif len(annual_totals) >= 2:
        latest_yr = max(annual_totals.keys())
        curr_y = annual_totals[latest_yr]
        prev_y = annual_totals.get(latest_yr - 1, _ZERO)
        if prev_y > _ZERO:
            yoy_change_pct = _r(((curr_y - prev_y) / prev_y) * _HUNDRED)

    effective_gst_rate = (
        _r((total_gst / total_subtotal) * _HUNDRED) if total_subtotal > _ZERO else 0.0
    )

    anomalies = _detect_anomalies(anomaly_inputs, currency)
    forecast = _compute_forecast([(m_key, vals["total"]) for m_key, vals in sorted_months])
    budgets = list_budgets_with_spend(conn, workspace_id=workspace_id, year=year)

    return {
        "currency": currency,
        "total_spend": _r(total_spend),
        "total_subtotal": _r(total_subtotal),
        "total_gst": _r(total_gst),
        "approved_spend": _r(approved_spend),
        "pending_spend": _r(pending_spend),
        "rejected_spend": _r(rejected_spend),
        "unparsed_date_count": unparsed_date_count,
        "mom_change_pct": mom_change_pct,
        "yoy_change_pct": yoy_change_pct,
        "monthly_trend": monthly_trend,
        "category_breakdown": category_breakdown,
        "cash_flow": cash_flow,
        "tax_summary": {
            "total_gst": _r(total_gst),
            "cgst": _r(total_cgst),
            "sgst": _r(total_sgst),
            "igst": _r(total_igst),
            "taxable_subtotal": _r(total_subtotal),
            "effective_gst_rate": effective_gst_rate,
        },
        "anomalies": anomalies,
        "forecast": forecast,
        "budgets": budgets,
    }


def generate_finance_insights(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    currency: str = "INR",
    year: Optional[int] = None,
    question: Optional[str] = None,
) -> Dict[str, str]:
    summary = compute_finance_summary(conn, workspace_id=workspace_id, currency=currency, year=year)
    inv_count = sum(c["invoice_count"] for c in summary["category_breakdown"])
    scope_label = f"year {year}" if year else "all recorded years"

    top_cats = ", ".join(
        f"{c['category']} ({currency} {c['total_amount']:,.2f}, {c['share_pct']:.1f}%)"
        for c in summary["category_breakdown"][:3]
    ) or "no categorized spend"

    exceeded_budgets = [b["name"] for b in summary["budgets"] if b["status"] == "exceeded"]
    warning_budgets = [b["name"] for b in summary["budgets"] if b["status"] == "warning"]

    fallback_lines = [
        f"Across {inv_count} invoice(s) ({scope_label}), total spend is {currency} {summary['total_spend']:,.2f} "
        f"with {currency} {summary['total_gst']:,.2f} GST (effective rate {summary['tax_summary']['effective_gst_rate']:.2f}%).",
        f"Approval split: {currency} {summary['approved_spend']:,.2f} approved, {currency} {summary['pending_spend']:,.2f} pending review, "
        f"and {currency} {summary['rejected_spend']:,.2f} rejected.",
        f"Leading categories: {top_cats}.",
    ]
    if summary["mom_change_pct"] is not None:
        fallback_lines.append(f"Month-over-month spend change is {summary['mom_change_pct']:+.2f}%.")
    if summary["yoy_change_pct"] is not None:
        fallback_lines.append(f"Year-over-year spend change is {summary['yoy_change_pct']:+.2f}%.")
    if summary["anomalies"]:
        top_a = summary["anomalies"][0]
        fallback_lines.append(
            f"Detected {len(summary['anomalies'])} statistical amount outlier(s); highest signal is "
            f"Invoice #{top_a['invoice_id']} ({top_a['vendor_name'] or 'Unknown'}, {currency} {top_a['amount']:,.2f}, z={top_a['z_score']:.2f})."
        )
    if summary["forecast"]:
        next_f = summary["forecast"][0]
        fallback_lines.append(
            f"Next-month projection ({next_f['month']}): {currency} {next_f['projected_spend']:,.2f} via {next_f['method']}."
        )
    if exceeded_budgets:
        fallback_lines.append(f"Budgets exceeded: {', '.join(exceeded_budgets)}.")
    elif warning_budgets:
        fallback_lines.append(f"Budgets approaching threshold: {', '.join(warning_budgets)}.")
    if question and question.strip():
        fallback_lines.append(
            f"Note: Live Gemini synthesis is unavailable; figures above reflect the exact SQLite snapshot relevant to '{question.strip()}'."
        )
    fallback_text = "\n\n".join(fallback_lines)

    prompt_payload = {
        "scope": scope_label,
        "invoice_count": inv_count,
        "summary": summary,
    }
    prompt = (
        f"User question: {(question or 'Provide a concise executive financial briefing with actionable takeaways.').strip()}\n\n"
        "STRICTLY use only the verified JSON database metrics below. Do NOT invent any number, vendor, or trend.\n\n"
        f"{json.dumps(prompt_payload, ensure_ascii=False)}"
    )
    system_instruction = (
        "You are NEXUS AI Chief Financial Analyst. Deliver sharp, grounded executive financial commentary "
        "in 3-5 concise bullets or short paragraphs. Quote exact amounts with currency code. "
        "Never extrapolate facts not present in the JSON payload."
    )

    ai_text = generate_text(
        prompt,
        system_instruction=system_instruction,
        temperature=0.15,
        fallback=fallback_text,
    )

    unparsed_note = (
        f" {summary['unparsed_date_count']} invoice(s) had unparsed dates and were excluded from monthly trends/forecasts."
        if summary["unparsed_date_count"] > 0
        else ""
    )
    mode_note = "AI synthesis grounded in SQLite." if ai_text != fallback_text else "Deterministic SQLite summary (Gemini unavailable or unconfigured)."
    verification_note = (
        f"Verified against {inv_count} workspace invoice(s) ({scope_label}, {currency}) using Decimal arithmetic.{unparsed_note} {mode_note}"
    )

    return {"summary": ai_text, "verification_note": verification_note}


def auto_categorize_invoices(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
) -> int:
    rows = conn.execute(
        """
        SELECT id, vendor_name, vendor_id, category
        FROM invoices
        WHERE workspace_id = ? AND (category IS NULL OR TRIM(category) = '')
        """,
        (workspace_id,),
    ).fetchall()
    if not rows:
        return 0

    items_map = _load_items_map(conn, workspace_id)
    now = utc_now_iso()
    updated = 0
    for r in rows:
        inv_id = int(r["id"])
        norm_items = [NormalizedItem(item_name=n) for n in items_map.get(inv_id, [])]
        cat = infer_category(None, norm_items, r["vendor_name"])
        if not cat:
            continue
        conn.execute(
            "UPDATE invoices SET category = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (cat, now, inv_id, workspace_id),
        )
        if r["vendor_id"] is not None:
            conn.execute(
                """
                UPDATE vendors
                SET category = ?, updated_at = ?
                WHERE id = ? AND workspace_id = ? AND (category IS NULL OR TRIM(category) = '')
                """,
                (cat, now, int(r["vendor_id"]), workspace_id),
            )
        updated += 1

    if updated > 0:
        conn.commit()
    return updated
