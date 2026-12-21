"""Decimal-accurate financial analytics computed directly from SQLite."""

from decimal import Decimal, ROUND_HALF_UP
import re
import sqlite3
from typing import Dict, Optional

from app.schemas.analytics import (
    CategorySpendPoint,
    InvoiceAnalyticsResponse,
    MonthlyTrendPoint,
    StatusBreakdownPoint,
    VendorSpendPoint,
)
from app.services.invoice.normalizer import infer_category

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _d(val) -> Decimal:
    return Decimal(str(val)) if val is not None else Decimal("0.00")


def _r(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compute_invoice_analytics(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    currency: str = "INR",
    year: Optional[int] = None,
    status: Optional[str] = None,
) -> InvoiceAnalyticsResponse:
    clauses = ["workspace_id = ?"]
    params: list = [workspace_id]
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

    # Load item names per invoice once for fallback category inference
    item_rows = conn.execute(
        """
        SELECT it.invoice_id, it.item_name
        FROM invoice_items it
        JOIN invoices i ON i.id = it.invoice_id
        WHERE i.workspace_id = ?
        """,
        (workspace_id,),
    ).fetchall()
    items_by_inv: Dict[int, list[str]] = {}
    for ir in item_rows:
        items_by_inv.setdefault(int(ir["invoice_id"]), []).append(ir["item_name"] or "")

    total_spend = Decimal("0.00")
    total_subtotal = Decimal("0.00")
    total_gst = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    total_discount = Decimal("0.00")
    unparsed_dates = 0

    monthly: Dict[str, Dict] = {}
    annual: Dict[str, Dict] = {}
    vendors: Dict[str, Dict] = {}
    categories: Dict[str, Dict] = {}
    statuses: Dict[str, Dict] = {}

    for r in rows:
        keys = set(r.keys())
        tot = _d(r["total_amount"])
        sub = _d(r["subtotal"])
        gst = _d(r["gst_amount"])
        cgst = _d(r["cgst_amount"] if "cgst_amount" in keys else None)
        sgst = _d(r["sgst_amount"] if "sgst_amount" in keys else None)
        igst = _d(r["igst_amount"] if "igst_amount" in keys else None)
        disc = _d(r["discount_amount"] if "discount_amount" in keys else None)

        total_spend += tot
        total_subtotal += sub
        total_gst += gst
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        total_discount += disc

        inv_date = r["invoice_date"] or ""
        if ISO_DATE_RE.match(inv_date):
            m_key = inv_date[:7]
            y_key = inv_date[:4]
            me = monthly.setdefault(m_key, {"total": Decimal("0"), "gst": Decimal("0"), "sub": Decimal("0"), "count": 0})
            me["total"] += tot
            me["gst"] += gst
            me["sub"] += sub
            me["count"] += 1

            ye = annual.setdefault(y_key, {"year": y_key, "total": Decimal("0"), "gst": Decimal("0"), "count": 0})
            ye["total"] += tot
            ye["gst"] += gst
            ye["count"] += 1
        else:
            unparsed_dates += 1

        v_name = r["vendor_name"] or "Unknown Vendor"
        ve = vendors.setdefault(v_name, {"total": Decimal("0"), "gst": Decimal("0"), "count": 0})
        ve["total"] += tot
        ve["gst"] += gst
        ve["count"] += 1

        explicit_cat = r["category"] if "category" in keys else None
        if not explicit_cat:
            # Lightweight keyword fallback so category analytics stay informative on legacy rows
            haystack = (v_name + " " + " ".join(items_by_inv.get(int(r["id"]), []))).lower()
            from app.services.invoice.normalizer import CATEGORY_KEYWORDS

            for cat_label, words in CATEGORY_KEYWORDS.items():
                if any(w in haystack for w in words):
                    explicit_cat = cat_label
                    break
        cat_name = explicit_cat or "Uncategorized"
        ce = categories.setdefault(cat_name, {"total": Decimal("0"), "count": 0})
        ce["total"] += tot
        ce["count"] += 1

        st = r["status"] or "Needs Review"
        se = statuses.setdefault(st, {"count": 0, "total": Decimal("0")})
        se["count"] += 1
        se["total"] += tot

    monthly_points = [
        MonthlyTrendPoint(
            month=k,
            total_amount=_r(v["total"]),
            gst_amount=_r(v["gst"]),
            subtotal=_r(v["sub"]),
            invoice_count=v["count"],
        )
        for k, v in sorted(monthly.items())
    ]

    vendor_points = sorted(
        [
            VendorSpendPoint(
                vendor_name=k,
                total_amount=_r(v["total"]),
                gst_amount=_r(v["gst"]),
                invoice_count=v["count"],
            )
            for k, v in vendors.items()
        ],
        key=lambda x: x.total_amount,
        reverse=True,
    )

    category_points = sorted(
        [
            CategorySpendPoint(category=k, total_amount=_r(v["total"]), invoice_count=v["count"])
            for k, v in categories.items()
        ],
        key=lambda x: x.total_amount,
        reverse=True,
    )

    status_points = [
        StatusBreakdownPoint(status=k, count=v["count"], total_amount=_r(v["total"]))
        for k, v in sorted(statuses.items())
    ]

    annual_points = [
        {"year": k, "total_amount": _r(v["total"]), "gst_amount": _r(v["gst"]), "invoice_count": v["count"]}
        for k, v in sorted(annual.items())
    ]

    curr_spend = 0.0
    prev_spend = 0.0
    mom_pct: Optional[float] = None
    if len(monthly_points) >= 2:
        curr_spend = monthly_points[-1].total_amount
        prev_spend = monthly_points[-2].total_amount
        if prev_spend > 0:
            mom_pct = round(((curr_spend - prev_spend) / prev_spend) * 100.0, 2)
    elif len(monthly_points) == 1:
        curr_spend = monthly_points[0].total_amount

    count = len(rows)
    avg = _r(total_spend / Decimal(count)) if count > 0 else 0.0

    return InvoiceAnalyticsResponse(
        currency=currency,
        total_spend=_r(total_spend),
        total_subtotal=_r(total_subtotal),
        total_gst=_r(total_gst),
        total_cgst=_r(total_cgst),
        total_sgst=_r(total_sgst),
        total_igst=_r(total_igst),
        total_discount=_r(total_discount),
        invoice_count=count,
        average_invoice_value=avg,
        unparsed_date_count=unparsed_dates,
        mom_change_pct=mom_pct,
        current_month_spend=curr_spend,
        previous_month_spend=prev_spend,
        monthly_spending=monthly_points,
        annual_spending=annual_points,
        vendor_spending=vendor_points,
        category_spending=category_points,
        status_distribution=status_points,
        top_vendors=vendor_points[:6],
    )
