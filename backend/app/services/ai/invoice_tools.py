"""Workspace-scoped, Decimal-exact Python tools for Invoice Intelligence."""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Literal, Optional, Tuple

from google.genai import types
from pydantic import BaseModel, Field, model_validator

from app.core.security import has_role
from app.database.repositories.audit import log_audit_event
from app.database.repositories.invoices import (
    delete_invoice as repo_delete_invoice,
    get_all_invoices,
    get_invoice_by_id,
    invoice_snapshot_hash,
    update_invoice_status,
)
from app.schemas.invoice import InvoiceRecord

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SORT_COLUMN_MAP = {
    "id": "i.id",
    "invoice_date": "i.invoice_date",
    "total_amount": "i.total_amount",
    "created_at": "i.created_at",
}

METRIC_COLUMN_MAP = {
    "total_amount": "i.total_amount",
    "gst_amount": "i.gst_amount",
    "subtotal": "i.subtotal",
}

CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "stationery": ("stationery", "stationary", "paper", "a4", "pen", "pencil", "notebook", "register", "stapler", "folder", "envelope", "marker", "toner", "ink", "diary", "clip"),
    "electrical": ("wire", "cable", "switch", "mcb", "socket", "junction", "bulb", "led", "tape", "electric", "fan", "breaker"),
    "hardware": ("hinge", "screw", "nail", "bolt", "nut", "paint", "brush", "putty", "hammer", "drill", "lock", "handle"),
    "it": ("laptop", "monitor", "keyboard", "mouse", "software", "license", "server", "cloud", "router", "ssd", "ram", "hosting"),
    "travel": ("flight", "hotel", "cab", "uber", "ola", "rail", "train", "airfare", "lodging", "fuel", "petrol", "diesel", "travel", "boarding", "ticket"),
}


def _q(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(val: Any) -> Decimal:
    return Decimal(str(val)) if val is not None else Decimal("0.00")


def _fmt_currency(val: Decimal, currency: str = "INR") -> str:
    symbol = "₹" if currency.upper() == "INR" else f"{currency.upper()} "
    return f"{symbol}{_q(val):,.2f}"


def _val_date(v: Optional[str], field: str) -> Optional[str]:
    if not v or not v.strip():
        return None
    c = v.strip()
    if not ISO_DATE_RE.match(c):
        raise ValueError(f"{field} must be YYYY-MM-DD (got '{v}').")
    datetime.strptime(c, "%Y-%m-%d")
    return c


def _resolve_keywords(term: str) -> Tuple[List[str], str]:
    n = term.strip().lower()
    if n in CATEGORY_KEYWORDS:
        return list(CATEGORY_KEYWORDS[n]), "category_keyword_taxonomy"
    return [n], "item_or_category_substring"


def _summarize(rec: InvoiceRecord) -> Dict[str, Any]:
    return {
        "id": rec.id,
        "vendor_name": rec.vendor_name,
        "invoice_number": rec.invoice_number,
        "invoice_date": rec.invoice_date,
        "gstin": rec.gstin,
        "category": rec.category,
        "subtotal": rec.subtotal,
        "gst_amount": rec.gst_amount,
        "total_amount": rec.total_amount,
        "status": rec.status,
        "rejection_reason": rec.rejection_reason,
        "validation_errors": rec.validation_errors,
        "items_count": len(rec.items),
    }


def _build_where(
    *,
    workspace_id: int,
    vendor_name: Optional[str] = None,
    invoice_number: Optional[str] = None,
    invoice_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    status: Optional[str] = None,
    gstin: Optional[str] = None,
    item_name: Optional[str] = None,
    minimum_amount: Optional[float] = None,
    maximum_amount: Optional[float] = None,
    date_field: str = "invoice_date",
) -> Tuple[str, List[Any], bool]:
    clauses = ["i.workspace_id = ?"]
    params: List[Any] = [workspace_id]
    date_applied = False

    if vendor_name and vendor_name.strip():
        clauses.append("LOWER(COALESCE(i.vendor_name, '')) LIKE LOWER(?)")
        params.append(f"%{vendor_name.strip()}%")
    if invoice_number and invoice_number.strip():
        clauses.append("LOWER(COALESCE(i.invoice_number, '')) LIKE LOWER(?)")
        params.append(f"%{invoice_number.strip()}%")
    if status:
        clauses.append("i.status = ?")
        params.append(status)
    if gstin and gstin.strip():
        clauses.append("UPPER(COALESCE(i.gstin, '')) = UPPER(?)")
        params.append(gstin.strip())
    if minimum_amount is not None:
        clauses.append("i.total_amount >= ?")
        params.append(minimum_amount)
    if maximum_amount is not None:
        clauses.append("i.total_amount <= ?")
        params.append(maximum_amount)
    if item_name and item_name.strip():
        kws, _ = _resolve_keywords(item_name)
        item_likes = ["LOWER(COALESCE(it.item_name, '')) LIKE LOWER(?)" for _ in kws]
        cat_like = "LOWER(COALESCE(i.category, '')) LIKE LOWER(?)"
        clauses.append(
            f"({cat_like} OR EXISTS (SELECT 1 FROM invoice_items it WHERE it.invoice_id = i.id AND ({' OR '.join(item_likes)})))"
        )
        params.append(f"%{item_name.strip()}%")
        params.extend(f"%{kw}%" for kw in kws)

    col = "i.invoice_date" if date_field == "invoice_date" else "substr(i.created_at, 1, 10)"
    if any(v is not None for v in (invoice_date, start_date, end_date, month, year)):
        date_applied = True
        if date_field == "invoice_date":
            clauses.append("i.invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'")
    if invoice_date:
        clauses.append(f"{col} = ?")
        params.append(invoice_date)
    if start_date:
        clauses.append(f"{col} >= ?")
        params.append(start_date)
    if end_date:
        clauses.append(f"{col} <= ?")
        params.append(end_date)
    if year is not None:
        clauses.append(f"substr({col}, 1, 4) = ?")
        params.append(f"{year:04d}")
    if month is not None:
        clauses.append(f"substr({col}, 6, 2) = ?")
        params.append(f"{month:02d}")

    return f"WHERE {' AND '.join(clauses)}", params, date_applied


def _unparsed_count(conn: sqlite3.Connection, workspace_id: int) -> int:
    r = conn.execute(
        """
        SELECT COUNT(*) AS cnt FROM invoices
        WHERE workspace_id = ?
          AND (invoice_date IS NULL OR invoice_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
        """,
        (workspace_id,),
    ).fetchone()
    return int(r["cnt"]) if r else 0


# ---- Pydantic Argument Models ----
class SearchInvoicesArgs(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    gstin: Optional[str] = None
    item_name: Optional[str] = None
    minimum_amount: Optional[float] = Field(default=None, ge=0)
    maximum_amount: Optional[float] = Field(default=None, ge=0)
    sort_by: Literal["id", "invoice_date", "total_amount", "created_at"] = "id"
    sort_order: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def _d(self):
        self.invoice_date = _val_date(self.invoice_date, "invoice_date")
        self.start_date = _val_date(self.start_date, "start_date")
        self.end_date = _val_date(self.end_date, "end_date")
        return self


class GetInvoiceDetailsArgs(BaseModel):
    invoice_id: Optional[int] = Field(default=None, ge=1)
    invoice_number: Optional[str] = None

    @model_validator(mode="after")
    def _req(self):
        if self.invoice_id is None and not (self.invoice_number and self.invoice_number.strip()):
            raise ValueError("Provide invoice_id or invoice_number.")
        return self


class CalculateTotalArgs(BaseModel):
    metric: Literal["total_amount", "gst_amount", "subtotal", "item_amount"] = "total_amount"
    vendor_name: Optional[str] = None
    item_name: Optional[str] = None
    category_keyword: Optional[str] = None
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    date_field: Literal["invoice_date", "created_at"] = "invoice_date"

    @model_validator(mode="after")
    def _d(self):
        self.start_date = _val_date(self.start_date, "start_date")
        self.end_date = _val_date(self.end_date, "end_date")
        return self


class VendorSpendArgs(BaseModel):
    vendor_name: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    limit: int = Field(default=10, ge=1, le=50)


class CategorySpendArgs(BaseModel):
    category: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None


class MonthlySpendArgs(BaseModel):
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    vendor_name: Optional[str] = None
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None


class PendingArgs(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)


class ApproveArgs(BaseModel):
    invoice_id: int = Field(..., ge=1)


class RejectArgs(BaseModel):
    invoice_id: int = Field(..., ge=1)
    reason: Optional[str] = Field(default=None, max_length=500)


class DeleteInvoiceArgs(BaseModel):
    invoice_id: int = Field(..., ge=1)


# ---- Tool Handlers ----
def search_invoices(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: SearchInvoicesArgs) -> Dict[str, Any]:
    where_sql, params, date_applied = _build_where(
        workspace_id=workspace_id,
        vendor_name=args.vendor_name,
        invoice_number=args.invoice_number,
        invoice_date=args.invoice_date,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        gstin=args.gstin,
        item_name=args.item_name,
        minimum_amount=args.minimum_amount,
        maximum_amount=args.maximum_amount,
    )
    if args.sort_by == "invoice_date":
        where_sql += " AND i.invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
        date_applied = True
    rows = conn.execute(
        f"SELECT i.id FROM invoices i {where_sql} ORDER BY {SORT_COLUMN_MAP[args.sort_by]} {args.sort_order.upper()}, i.id DESC LIMIT ?",
        (*params, args.limit),
    ).fetchall()
    invoices = []
    for r in rows:
        rec = get_invoice_by_id(conn, int(r["id"]), workspace_id=workspace_id)
        if rec:
            s = _summarize(rec)
            s["items"] = [it.model_dump() for it in rec.items]
            invoices.append(s)
    res: Dict[str, Any] = {
        "count": len(invoices),
        "invoices": invoices,
        "referenced_invoice_ids": [i["id"] for i in invoices],
        "invoice_refs": [{"id": i["id"], "invoice_number": i["invoice_number"], "vendor_name": i["vendor_name"], "invoice_date": i["invoice_date"], "total_amount": i["total_amount"], "status": i["status"]} for i in invoices[:12]],
        "active_filters": args.model_dump(exclude_none=True),
    }
    if date_applied:
        uc = _unparsed_count(conn, workspace_id)
        if uc:
            res["excluded_unparsed_date_count"] = uc
    return res


def get_invoice_details(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: GetInvoiceDetailsArgs) -> Dict[str, Any]:
    if args.invoice_id is not None:
        rec = get_invoice_by_id(conn, args.invoice_id, workspace_id=workspace_id)
        if not rec:
            return {"found": False, "message": f"Invoice #{args.invoice_id} was not found."}
        return {
            "found": True,
            "invoice": rec.model_dump(),
            "referenced_invoice_ids": [rec.id],
            "invoice_refs": [{"id": rec.id, "invoice_number": rec.invoice_number, "vendor_name": rec.vendor_name, "invoice_date": rec.invoice_date, "total_amount": rec.total_amount, "status": rec.status}],
        }
    rows = conn.execute(
        "SELECT id FROM invoices WHERE workspace_id = ? AND LOWER(TRIM(COALESCE(invoice_number, ''))) = LOWER(?) ORDER BY id DESC",
        (workspace_id, args.invoice_number.strip()),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            "SELECT id FROM invoices WHERE workspace_id = ? AND LOWER(COALESCE(invoice_number, '')) LIKE LOWER(?) ORDER BY id DESC",
            (workspace_id, f"%{args.invoice_number.strip()}%"),
        ).fetchall()
    if not rows:
        return {"found": False, "message": f"No invoice matching '{args.invoice_number}' found."}
    if len(rows) > 1:
        matches = [_summarize(get_invoice_by_id(conn, int(r["id"]), workspace_id=workspace_id)) for r in rows]
        return {"found": True, "ambiguous": True, "matches": matches, "referenced_invoice_ids": [m["id"] for m in matches]}
    rec = get_invoice_by_id(conn, int(rows[0]["id"]), workspace_id=workspace_id)
    assert rec is not None
    return {
        "found": True,
        "invoice": rec.model_dump(),
        "referenced_invoice_ids": [rec.id],
        "invoice_refs": [{"id": rec.id, "invoice_number": rec.invoice_number, "vendor_name": rec.vendor_name, "invoice_date": rec.invoice_date, "total_amount": rec.total_amount, "status": rec.status}],
    }


def calculate_total(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: CalculateTotalArgs) -> Dict[str, Any]:
    term = args.category_keyword or args.item_name
    if term or args.metric == "item_amount":
        inv_where, inv_params, date_applied = _build_where(
            workspace_id=workspace_id,
            vendor_name=args.vendor_name,
            start_date=args.start_date,
            end_date=args.end_date,
            month=args.month,
            year=args.year,
            status=args.status,
            date_field=args.date_field,
        )
        clauses = [inv_where.replace("WHERE ", "", 1)]
        params = list(inv_params)
        method = "all_items"
        if term:
            kws, method = _resolve_keywords(term)
            likes = ["LOWER(COALESCE(it.item_name, '')) LIKE LOWER(?)" for _ in kws]
            clauses.append(f"(LOWER(COALESCE(i.category, '')) LIKE LOWER(?) OR {' OR '.join(likes)})")
            params.append(f"%{term.strip()}%")
            params.extend(f"%{k}%" for k in kws)
        rows = conn.execute(
            f"""
            SELECT i.id AS invoice_id, i.invoice_number, i.vendor_name, i.invoice_date,
                   i.status, i.total_amount, i.gst_amount, i.subtotal, it.item_name, it.item_amount
            FROM invoice_items it
            JOIN invoices i ON i.id = it.invoice_id
            WHERE {' AND '.join(clauses)}
            ORDER BY i.id DESC, it.id ASC
            """,
            params,
        ).fetchall()
        matched_sum = Decimal("0.00")
        inv_map: Dict[int, Dict[str, Any]] = {}
        item_names: List[str] = []
        for r in rows:
            iid = int(r["invoice_id"])
            matched_sum += _dec(r["item_amount"])
            if r["item_name"] and r["item_name"] not in item_names:
                item_names.append(r["item_name"])
            if iid not in inv_map:
                inv_map[iid] = {
                    "id": iid,
                    "invoice_number": r["invoice_number"],
                    "vendor_name": r["vendor_name"],
                    "invoice_date": r["invoice_date"],
                    "total_amount": r["total_amount"],
                    "status": r["status"],
                    "_metric": _dec(r["total_amount"] if args.metric == "item_amount" else r[args.metric]),
                }
        inv_metric_sum = sum((v["_metric"] for v in inv_map.values()), Decimal("0.00"))
        refs = [{k: v for k, v in val.items() if k != "_metric"} for val in inv_map.values()]
        res: Dict[str, Any] = {
            "metric": "item_amount" if term else args.metric,
            "total_amount": float(_q(matched_sum)),
            "total_amount_formatted": _fmt_currency(matched_sum, currency),
            "matching_invoices_total": float(_q(inv_metric_sum)),
            "matching_invoices_total_formatted": _fmt_currency(inv_metric_sum, currency),
            "invoice_count": len(inv_map),
            "matched_line_items_count": len(rows),
            "matched_item_names": item_names[:20],
            "invoice_ids": list(inv_map.keys()),
            "referenced_invoice_ids": list(inv_map.keys()),
            "invoice_refs": refs[:12],
            "currency": currency,
            "classification_method": method,
            "limitation_note": (
                f"Matched via {method} across category and line items. total_amount is the pre-tax sum of matched line items; "
                "matching_invoices_total sums full invoice totals (including other items and GST)."
            ),
            "filters_applied": args.model_dump(exclude_none=True),
        }
        if date_applied:
            uc = _unparsed_count(conn, workspace_id)
            if uc:
                res["excluded_unparsed_date_count"] = uc
        return res

    where_sql, params, date_applied = _build_where(
        workspace_id=workspace_id,
        vendor_name=args.vendor_name,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        date_field=args.date_field,
    )
    col_expr = METRIC_COLUMN_MAP[args.metric]
    rows = conn.execute(
        f"SELECT i.id, i.invoice_number, i.vendor_name, i.invoice_date, i.total_amount, i.status, {col_expr} AS mval FROM invoices i {where_sql} ORDER BY i.id DESC",
        params,
    ).fetchall()
    total_dec = sum((_dec(r["mval"]) for r in rows if r["mval"] is not None), Decimal("0.00"))
    ids = [int(r["id"]) for r in rows]
    res = {
        "metric": args.metric,
        "total_amount": float(_q(total_dec)),
        "total_amount_formatted": _fmt_currency(total_dec, currency),
        "invoice_count": len(ids),
        "invoice_ids": ids,
        "referenced_invoice_ids": ids,
        "invoice_refs": [{"id": int(r["id"]), "invoice_number": r["invoice_number"], "vendor_name": r["vendor_name"], "invoice_date": r["invoice_date"], "total_amount": r["total_amount"], "status": r["status"]} for r in rows[:12]],
        "currency": currency,
        "filters_applied": args.model_dump(exclude_none=True),
    }
    if date_applied:
        uc = _unparsed_count(conn, workspace_id)
        if uc:
            res["excluded_unparsed_date_count"] = uc
    return res


def get_spending_by_vendor(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: VendorSpendArgs) -> Dict[str, Any]:
    where_sql, params, date_applied = _build_where(
        workspace_id=workspace_id, vendor_name=args.vendor_name, month=args.month, year=args.year, status=args.status
    )
    rows = conn.execute(
        f"SELECT id, vendor_name, total_amount, gst_amount FROM invoices i {where_sql}", params
    ).fetchall()
    agg: Dict[str, Dict] = {}
    ids = []
    for r in rows:
        ids.append(int(r["id"]))
        v = r["vendor_name"] or "Unknown Vendor"
        e = agg.setdefault(v, {"vendor_name": v, "count": 0, "total": Decimal("0"), "gst": Decimal("0")})
        e["count"] += 1
        e["total"] += _dec(r["total_amount"])
        e["gst"] += _dec(r["gst_amount"])
    ranked = sorted(
        [{"vendor_name": e["vendor_name"], "invoice_count": e["count"], "total_amount": float(_q(e["total"])), "total_formatted": _fmt_currency(e["total"], currency), "gst_amount": float(_q(e["gst"]))} for e in agg.values()],
        key=lambda x: x["total_amount"],
        reverse=True,
    )[: args.limit]
    res: Dict[str, Any] = {"vendors": ranked, "invoice_count": len(ids), "referenced_invoice_ids": ids[:20], "currency": currency}
    if date_applied:
        uc = _unparsed_count(conn, workspace_id)
        if uc:
            res["excluded_unparsed_date_count"] = uc
    return res


def get_spending_by_category(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: CategorySpendArgs) -> Dict[str, Any]:
    from app.services.analytics.invoice_analytics import compute_invoice_analytics

    analytics = compute_invoice_analytics(conn, workspace_id=workspace_id, currency=currency, year=args.year, status=args.status)
    cats = [c.model_dump() for c in analytics.category_spending]
    if args.category:
        cats = [c for c in cats if args.category.lower() in c["category"].lower()]
    return {
        "categories": cats,
        "currency": currency,
        "limitation_note": "Invoices without an explicit category are grouped via keyword matching on vendor and line-item names.",
    }


def get_monthly_spending(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: MonthlySpendArgs) -> Dict[str, Any]:
    where_sql, params, _ = _build_where(
        workspace_id=workspace_id, vendor_name=args.vendor_name, year=args.year, status=args.status
    )
    rows = conn.execute(
        f"SELECT invoice_date, subtotal, gst_amount, total_amount FROM invoices i {where_sql}", params
    ).fetchall()
    agg: Dict[str, Dict] = {}
    excluded = 0
    for r in rows:
        d = r["invoice_date"] or ""
        if not ISO_DATE_RE.match(d):
            excluded += 1
            continue
        m = d[:7]
        e = agg.setdefault(m, {"count": 0, "sub": Decimal("0"), "gst": Decimal("0"), "tot": Decimal("0")})
        e["count"] += 1
        e["sub"] += _dec(r["subtotal"])
        e["gst"] += _dec(r["gst_amount"])
        e["tot"] += _dec(r["total_amount"])
    series = [
        {"month": k, "invoice_count": v["count"], "subtotal": float(_q(v["sub"])), "gst_amount": float(_q(v["gst"])), "total_amount": float(_q(v["tot"]))}
        for k, v in sorted(agg.items())
    ]
    res: Dict[str, Any] = {"monthly": series, "currency": currency}
    if excluded:
        res["excluded_unparsed_date_count"] = excluded
    return res


def get_pending_invoices(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: PendingArgs) -> Dict[str, Any]:
    recs = get_all_invoices(conn, workspace_id=workspace_id, status_filter="Needs Review")[: args.limit]
    summaries = [_summarize(r) for r in recs]
    return {
        "count": len(summaries),
        "invoices": summaries,
        "referenced_invoice_ids": [s["id"] for s in summaries],
        "invoice_refs": [{"id": s["id"], "invoice_number": s["invoice_number"], "vendor_name": s["vendor_name"], "invoice_date": s["invoice_date"], "total_amount": s["total_amount"], "status": s["status"]} for s in summaries[:12]],
    }


def stage_approve_invoice(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: ApproveArgs) -> Dict[str, Any]:
    if not has_role(role, "Manager"):
        return {"found": True, "can_confirm": False, "permission_denied": True, "message": "Manager or Admin role is required to approve invoices."}
    rec = get_invoice_by_id(conn, args.invoice_id, workspace_id=workspace_id)
    if not rec:
        return {"found": False, "can_confirm": False, "message": f"Invoice #{args.invoice_id} does not exist."}
    if rec.status == "Approved":
        return {"found": True, "can_confirm": False, "already_in_target_state": True, "message": f"Invoice #{rec.id} is already Approved."}
    if rec.validation_errors:
        return {
            "found": True, "can_confirm": False, "blocked_by_validation": True,
            "validation_errors": rec.validation_errors, "referenced_invoice_ids": [rec.id],
            "message": f"Cannot approve Invoice #{rec.id}: {len(rec.validation_errors)} unresolved validation error(s): " + "; ".join(rec.validation_errors),
        }
    return {
        "found": True, "can_confirm": True, "requires_confirmation": True,
        "action": "approve_invoice", "target_type": "invoice", "target_id": str(rec.id),
        "target_label": f"Invoice #{rec.id} ({rec.invoice_number or 'N/A'} · {rec.vendor_name or 'N/A'} · {currency} {rec.total_amount})",
        "target_snapshot_hash": invoice_snapshot_hash(rec),
        "reason": None, "referenced_invoice_ids": [rec.id],
        "message": f"Please confirm approving Invoice #{rec.id} ({rec.invoice_number or 'N/A'}).",
    }


def stage_reject_invoice(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: RejectArgs) -> Dict[str, Any]:
    if not has_role(role, "Manager"):
        return {"found": True, "can_confirm": False, "permission_denied": True, "message": "Manager or Admin role is required to reject invoices."}
    rec = get_invoice_by_id(conn, args.invoice_id, workspace_id=workspace_id)
    if not rec:
        return {"found": False, "can_confirm": False, "message": f"Invoice #{args.invoice_id} does not exist."}
    if rec.status == "Rejected":
        return {"found": True, "can_confirm": False, "already_in_target_state": True, "message": f"Invoice #{rec.id} is already Rejected."}
    reason = args.reason.strip() if args.reason and args.reason.strip() else None
    return {
        "found": True, "can_confirm": True, "requires_confirmation": True,
        "action": "reject_invoice", "target_type": "invoice", "target_id": str(rec.id),
        "target_label": f"Invoice #{rec.id} ({rec.invoice_number or 'N/A'} · {rec.vendor_name or 'N/A'} · {currency} {rec.total_amount})",
        "target_snapshot_hash": invoice_snapshot_hash(rec),
        "reason": reason, "referenced_invoice_ids": [rec.id],
        "message": f"Please confirm rejecting Invoice #{rec.id} ({rec.invoice_number or 'N/A'}).",
    }


def stage_delete_invoice(conn: sqlite3.Connection, workspace_id: int, currency: str, role: str, args: DeleteInvoiceArgs) -> Dict[str, Any]:
    if not has_role(role, "Admin"):
        return {"found": True, "can_confirm": False, "permission_denied": True, "message": "Admin role is required to delete invoices."}
    rec = get_invoice_by_id(conn, args.invoice_id, workspace_id=workspace_id)
    if not rec:
        return {"found": False, "can_confirm": False, "message": f"Invoice #{args.invoice_id} does not exist."}
    return {
        "found": True, "can_confirm": True, "requires_confirmation": True,
        "action": "delete_invoice", "target_type": "invoice", "target_id": str(rec.id),
        "target_label": f"Invoice #{rec.id} ({rec.invoice_number or 'N/A'} · {rec.vendor_name or 'N/A'})",
        "target_snapshot_hash": invoice_snapshot_hash(rec),
        "reason": None, "referenced_invoice_ids": [rec.id],
        "message": f"Please confirm permanently deleting Invoice #{rec.id}.",
    }


def execute_confirmed_invoice_action(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    user_id: int,
    user_name: str,
    user_role: str,
    action: str,
    invoice_id: int,
    expected_snapshot_hash: str,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    rec = get_invoice_by_id(conn, invoice_id, workspace_id=workspace_id)
    if not rec:
        return {"success": False, "message": f"Invoice #{invoice_id} no longer exists."}
    if invoice_snapshot_hash(rec) != expected_snapshot_hash:
        return {
            "success": False,
            "message": f"Invoice #{invoice_id} was modified after your confirmation request was created. No changes were made — please review the latest state and try again.",
        }

    if action == "approve_invoice":
        if not has_role(user_role, "Manager"):
            return {"success": False, "message": "Manager or Admin role is required."}
        if rec.validation_errors:
            return {"success": False, "message": f"Approval blocked: unresolved validation errors remain on Invoice #{invoice_id}."}
        updated = update_invoice_status(conn, workspace_id=workspace_id, invoice_id=invoice_id, status="Approved", rejection_reason=None, reviewed_by=user_id)
        log_audit_event(conn, workspace_id=workspace_id, user_id=user_id, user_name=user_name, module="invoice", action="invoice.approved", entity_type="invoice", entity_id=invoice_id, summary=f"Approved Invoice #{invoice_id} ({rec.invoice_number or 'N/A'}) via AI Assistant.")
        return {"success": True, "message": f"Invoice #{updated.id} ({updated.invoice_number or 'N/A'}) approved successfully."}

    if action == "reject_invoice":
        if not has_role(user_role, "Manager"):
            return {"success": False, "message": "Manager or Admin role is required."}
        updated = update_invoice_status(conn, workspace_id=workspace_id, invoice_id=invoice_id, status="Rejected", rejection_reason=reason, reviewed_by=user_id)
        log_audit_event(conn, workspace_id=workspace_id, user_id=user_id, user_name=user_name, module="invoice", action="invoice.rejected", entity_type="invoice", entity_id=invoice_id, summary=f"Rejected Invoice #{invoice_id} ({rec.invoice_number or 'N/A'}) via AI Assistant.", details={"reason": reason})
        return {"success": True, "message": f"Invoice #{updated.id} ({updated.invoice_number or 'N/A'}) rejected" + (f" (Reason: {reason})." if reason else ".")}

    if action == "delete_invoice":
        if not has_role(user_role, "Admin"):
            return {"success": False, "message": "Admin role is required to delete invoices."}
        repo_delete_invoice(conn, invoice_id, workspace_id=workspace_id)
        if rec.file_path:
            try:
                Path(rec.file_path).unlink(missing_ok=True)
            except OSError:
                pass
        log_audit_event(conn, workspace_id=workspace_id, user_id=user_id, user_name=user_name, module="invoice", action="invoice.deleted", entity_type="invoice", entity_id=invoice_id, summary=f"Deleted Invoice #{invoice_id} ({rec.invoice_number or 'N/A'}) via AI Assistant.")
        return {"success": True, "message": f"Invoice #{invoice_id} ({rec.invoice_number or 'N/A'}) has been permanently deleted."}

    return {"success": False, "message": f"Unsupported invoice action '{action}'."}


INVOICE_TOOL_REGISTRY = {
    "search_invoices": (SearchInvoicesArgs, search_invoices),
    "get_invoice_details": (GetInvoiceDetailsArgs, get_invoice_details),
    "calculate_total": (CalculateTotalArgs, calculate_total),
    "get_spending_by_vendor": (VendorSpendArgs, get_spending_by_vendor),
    "get_spending_by_category": (CategorySpendArgs, get_spending_by_category),
    "get_monthly_spending": (MonthlySpendArgs, get_monthly_spending),
    "get_pending_invoices": (PendingArgs, get_pending_invoices),
    "approve_invoice": (ApproveArgs, stage_approve_invoice),
    "reject_invoice": (RejectArgs, stage_reject_invoice),
    "delete_invoice": (DeleteInvoiceArgs, stage_delete_invoice),
}

INVOICE_WRITE_TOOLS = {"approve_invoice", "reject_invoice", "delete_invoice"}


def invoice_tool_declarations() -> List[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="search_invoices",
            description="Search invoices with optional vendor, invoice_number, date/month/year, status, gstin, item/category, and amount filters.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "vendor_name": types.Schema(type=types.Type.STRING),
                    "invoice_number": types.Schema(type=types.Type.STRING),
                    "invoice_date": types.Schema(type=types.Type.STRING),
                    "start_date": types.Schema(type=types.Type.STRING),
                    "end_date": types.Schema(type=types.Type.STRING),
                    "month": types.Schema(type=types.Type.INTEGER),
                    "year": types.Schema(type=types.Type.INTEGER),
                    "status": types.Schema(type=types.Type.STRING, enum=["Approved", "Needs Review", "Rejected"]),
                    "gstin": types.Schema(type=types.Type.STRING),
                    "item_name": types.Schema(type=types.Type.STRING),
                    "minimum_amount": types.Schema(type=types.Type.NUMBER),
                    "maximum_amount": types.Schema(type=types.Type.NUMBER),
                    "sort_by": types.Schema(type=types.Type.STRING, enum=["id", "invoice_date", "total_amount", "created_at"]),
                    "sort_order": types.Schema(type=types.Type.STRING, enum=["asc", "desc"]),
                    "limit": types.Schema(type=types.Type.INTEGER),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_invoice_details",
            description="Retrieve complete details and line items for a single invoice by invoice_id or invoice_number.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "invoice_id": types.Schema(type=types.Type.INTEGER),
                    "invoice_number": types.Schema(type=types.Type.STRING),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="calculate_total",
            description="Calculate exact Decimal financial sums (total_amount, gst_amount, subtotal, or item_amount) from SQLite. Always use this for totals or GST sums.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "metric": types.Schema(type=types.Type.STRING, enum=["total_amount", "gst_amount", "subtotal", "item_amount"]),
                    "vendor_name": types.Schema(type=types.Type.STRING),
                    "item_name": types.Schema(type=types.Type.STRING),
                    "category_keyword": types.Schema(type=types.Type.STRING),
                    "status": types.Schema(type=types.Type.STRING, enum=["Approved", "Needs Review", "Rejected"]),
                    "start_date": types.Schema(type=types.Type.STRING),
                    "end_date": types.Schema(type=types.Type.STRING),
                    "month": types.Schema(type=types.Type.INTEGER),
                    "year": types.Schema(type=types.Type.INTEGER),
                    "date_field": types.Schema(type=types.Type.STRING, enum=["invoice_date", "created_at"]),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_spending_by_vendor",
            description="Rank vendor-wise spending and GST totals from SQLite.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "vendor_name": types.Schema(type=types.Type.STRING),
                    "month": types.Schema(type=types.Type.INTEGER),
                    "year": types.Schema(type=types.Type.INTEGER),
                    "status": types.Schema(type=types.Type.STRING, enum=["Approved", "Needs Review", "Rejected"]),
                    "limit": types.Schema(type=types.Type.INTEGER),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_spending_by_category",
            description="Get spending breakdown grouped by expense category.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "category": types.Schema(type=types.Type.STRING),
                    "month": types.Schema(type=types.Type.INTEGER),
                    "year": types.Schema(type=types.Type.INTEGER),
                    "status": types.Schema(type=types.Type.STRING, enum=["Approved", "Needs Review", "Rejected"]),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_monthly_spending",
            description="Retrieve monthly spending, subtotal, GST, and invoice counts for trend/month comparisons.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "year": types.Schema(type=types.Type.INTEGER),
                    "vendor_name": types.Schema(type=types.Type.STRING),
                    "status": types.Schema(type=types.Type.STRING, enum=["Approved", "Needs Review", "Rejected"]),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_pending_invoices",
            description="List invoices currently in 'Needs Review' status with validation errors.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"limit": types.Schema(type=types.Type.INTEGER)}),
        ),
        types.FunctionDeclaration(
            name="approve_invoice",
            description="Stage approval for an invoice by ID (never mutates DB directly; always asks for confirmation).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"invoice_id": types.Schema(type=types.Type.INTEGER)}, required=["invoice_id"]),
        ),
        types.FunctionDeclaration(
            name="reject_invoice",
            description="Stage rejection for an invoice by ID with optional reason (never mutates DB directly; always asks for confirmation).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"invoice_id": types.Schema(type=types.Type.INTEGER), "reason": types.Schema(type=types.Type.STRING)},
                required=["invoice_id"],
            ),
        ),
        types.FunctionDeclaration(
            name="delete_invoice",
            description="Stage permanent deletion of an invoice (Admin only; always asks for confirmation).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"invoice_id": types.Schema(type=types.Type.INTEGER)}, required=["invoice_id"]),
        ),
    ]
