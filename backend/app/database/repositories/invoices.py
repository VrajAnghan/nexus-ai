"""Workspace-scoped invoice repository preserving legacy schema compatibility."""

from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.security import utc_now_iso
from app.schemas.invoice import (
    InvoiceItemRecord,
    InvoiceRecord,
    NormalizedInvoice,
    ValidationResult,
)

SORT_MAP = {
    "id": "id",
    "invoice_date": "invoice_date",
    "vendor_name": "LOWER(COALESCE(vendor_name, ''))",
    "total_amount": "total_amount",
    "gst_amount": "gst_amount",
    "status": "status",
    "created_at": "created_at",
}


def _to_float(val: Optional[Decimal]) -> Optional[float]:
    return float(val) if val is not None else None


def check_duplicate_invoice(
    conn: sqlite3.Connection,
    workspace_id: int,
    gstin: Optional[str],
    invoice_number: Optional[str],
    vendor_name: Optional[str] = None,
    exclude_invoice_id: Optional[int] = None,
) -> bool:
    if not invoice_number:
        return False
    inv_no = invoice_number.strip()
    exclude_clause = "AND id != ?" if exclude_invoice_id is not None else ""
    extra = (exclude_invoice_id,) if exclude_invoice_id is not None else ()

    if gstin:
        row = conn.execute(
            f"""
            SELECT id FROM invoices
            WHERE workspace_id = ?
              AND UPPER(TRIM(COALESCE(gstin, ''))) = UPPER(?)
              AND UPPER(TRIM(COALESCE(invoice_number, ''))) = UPPER(?)
              {exclude_clause}
            LIMIT 1
            """,
            (workspace_id, gstin.strip(), inv_no, *extra),
        ).fetchone()
        return row is not None

    if vendor_name:
        row = conn.execute(
            f"""
            SELECT id FROM invoices
            WHERE workspace_id = ?
              AND (gstin IS NULL OR TRIM(gstin) = '')
              AND UPPER(TRIM(COALESCE(vendor_name, ''))) = UPPER(?)
              AND UPPER(TRIM(COALESCE(invoice_number, ''))) = UPPER(?)
              {exclude_clause}
            LIMIT 1
            """,
            (workspace_id, vendor_name.strip(), inv_no, *extra),
        ).fetchone()
        return row is not None
    return False


def _replace_items(
    conn: sqlite3.Connection, invoice_id: int, invoice: NormalizedInvoice
) -> None:
    conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
    for item in invoice.items:
        conn.execute(
            """
            INSERT INTO invoice_items (
                invoice_id, item_name, quantity, unit_price, gst_rate, tax_amount, item_amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                invoice_id,
                item.item_name,
                _to_float(item.quantity),
                _to_float(item.unit_price),
                _to_float(item.gst_rate),
                _to_float(item.tax_amount),
                _to_float(item.item_amount),
            ),
        )


def _row_to_record(conn: sqlite3.Connection, row: sqlite3.Row) -> InvoiceRecord:
    keys = set(row.keys())
    item_rows = conn.execute(
        """
        SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC
        """,
        (row["id"],),
    ).fetchall()
    items = []
    for ir in item_rows:
        ik = set(ir.keys())
        items.append(
            InvoiceItemRecord(
                id=int(ir["id"]),
                invoice_id=int(ir["invoice_id"]),
                item_name=ir["item_name"],
                quantity=ir["quantity"],
                unit_price=ir["unit_price"],
                gst_rate=ir["gst_rate"] if "gst_rate" in ik else None,
                tax_amount=ir["tax_amount"] if "tax_amount" in ik else None,
                item_amount=ir["item_amount"],
            )
        )

    try:
        errors = json.loads(row["validation_errors"] or "[]")
    except json.JSONDecodeError:
        errors = []

    raw_file_path = row["file_path"] if "file_path" in keys else None
    has_file = bool(raw_file_path and Path(raw_file_path).exists())

    def _opt(col: str, default: Any = None) -> Any:
        return row[col] if col in keys else default

    return InvoiceRecord(
        id=int(row["id"]),
        workspace_id=int(_opt("workspace_id") or 1),
        vendor_name=row["vendor_name"],
        invoice_number=row["invoice_number"],
        invoice_date=row["invoice_date"],
        due_date=_opt("due_date"),
        gstin=row["gstin"],
        billing_address=_opt("billing_address"),
        shipping_address=_opt("shipping_address"),
        category=_opt("category"),
        currency=_opt("currency") or "INR",
        gst_rate=_opt("gst_rate"),
        subtotal=row["subtotal"],
        gst_amount=row["gst_amount"],
        cgst_amount=_opt("cgst_amount"),
        sgst_amount=_opt("sgst_amount"),
        igst_amount=_opt("igst_amount"),
        discount_amount=_opt("discount_amount"),
        additional_charges=_opt("additional_charges"),
        round_off=_opt("round_off"),
        total_amount=row["total_amount"],
        status=row["status"],
        rejection_reason=_opt("rejection_reason"),
        validation_errors=errors,
        file_path=raw_file_path,
        has_file=has_file,
        created_at=row["created_at"],
        updated_at=_opt("updated_at"),
        reviewed_by=_opt("reviewed_by"),
        reviewed_at=_opt("reviewed_at"),
        items=items,
    )


def save_invoice(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    invoice: NormalizedInvoice,
    validation: ValidationResult,
    file_path: Optional[str] = None,
    file_hash: Optional[str] = None,
    created_by: Optional[int] = None,
) -> InvoiceRecord:
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO invoices (
            workspace_id, vendor_name, invoice_number, invoice_date, due_date,
            gstin, billing_address, shipping_address, category, currency,
            gst_rate, subtotal, gst_amount, cgst_amount, sgst_amount, igst_amount,
            discount_amount, additional_charges, round_off, total_amount,
            status, validation_errors, file_path, file_hash,
            created_at, updated_at, created_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            invoice.vendor_name,
            invoice.invoice_number,
            invoice.invoice_date or invoice.raw_invoice_date,
            invoice.due_date or invoice.raw_due_date,
            invoice.gstin,
            invoice.billing_address,
            invoice.shipping_address,
            invoice.category,
            invoice.currency or "INR",
            _to_float(invoice.gst_rate),
            _to_float(invoice.subtotal),
            _to_float(invoice.gst_amount),
            _to_float(invoice.cgst_amount),
            _to_float(invoice.sgst_amount),
            _to_float(invoice.igst_amount),
            _to_float(invoice.discount_amount),
            _to_float(invoice.additional_charges),
            _to_float(invoice.round_off),
            _to_float(invoice.total_amount),
            validation.status,
            json.dumps(validation.validation_errors),
            file_path,
            file_hash,
            now,
            now,
            created_by,
        ),
    )
    invoice_id = int(cur.lastrowid)
    _replace_items(conn, invoice_id, invoice)
    conn.commit()
    rec = get_invoice_by_id(conn, invoice_id, workspace_id=workspace_id)
    assert rec is not None
    return rec


def update_invoice(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    invoice_id: int,
    invoice: NormalizedInvoice,
    validation: ValidationResult,
    reviewed_by: Optional[int] = None,
) -> Optional[InvoiceRecord]:
    now = utc_now_iso()
    cur = conn.execute(
        """
        UPDATE invoices
        SET vendor_name = ?, invoice_number = ?, invoice_date = ?, due_date = ?,
            gstin = ?, billing_address = ?, shipping_address = ?, category = ?, currency = ?,
            gst_rate = ?, subtotal = ?, gst_amount = ?, cgst_amount = ?, sgst_amount = ?, igst_amount = ?,
            discount_amount = ?, additional_charges = ?, round_off = ?, total_amount = ?,
            status = ?, rejection_reason = NULL, validation_errors = ?,
            updated_at = ?, reviewed_by = ?, reviewed_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            invoice.vendor_name,
            invoice.invoice_number,
            invoice.invoice_date or invoice.raw_invoice_date,
            invoice.due_date or invoice.raw_due_date,
            invoice.gstin,
            invoice.billing_address,
            invoice.shipping_address,
            invoice.category,
            invoice.currency or "INR",
            _to_float(invoice.gst_rate),
            _to_float(invoice.subtotal),
            _to_float(invoice.gst_amount),
            _to_float(invoice.cgst_amount),
            _to_float(invoice.sgst_amount),
            _to_float(invoice.igst_amount),
            _to_float(invoice.discount_amount),
            _to_float(invoice.additional_charges),
            _to_float(invoice.round_off),
            _to_float(invoice.total_amount),
            validation.status,
            json.dumps(validation.validation_errors),
            now,
            reviewed_by,
            now if reviewed_by is not None else None,
            invoice_id,
            workspace_id,
        ),
    )
    if cur.rowcount == 0:
        return None
    _replace_items(conn, invoice_id, invoice)
    conn.commit()
    return get_invoice_by_id(conn, invoice_id, workspace_id=workspace_id)


def update_invoice_status(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    invoice_id: int,
    status: str,
    rejection_reason: Optional[str] = None,
    reviewed_by: Optional[int] = None,
) -> Optional[InvoiceRecord]:
    now = utc_now_iso()
    cur = conn.execute(
        """
        UPDATE invoices
        SET status = ?, rejection_reason = ?, reviewed_by = ?, reviewed_at = ?, updated_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (status, rejection_reason, reviewed_by, now, now, invoice_id, workspace_id),
    )
    if cur.rowcount == 0:
        return None
    conn.commit()
    return get_invoice_by_id(conn, invoice_id, workspace_id=workspace_id)


def get_invoice_by_id(
    conn: sqlite3.Connection, invoice_id: int, *, workspace_id: int
) -> Optional[InvoiceRecord]:
    row = conn.execute(
        "SELECT * FROM invoices WHERE id = ? AND workspace_id = ?",
        (invoice_id, workspace_id),
    ).fetchone()
    if row is None:
        return None
    return _row_to_record(conn, row)


def query_invoices(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    search: Optional[str] = None,
    vendor: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    sort_by: str = "id",
    sort_order: str = "desc",
    page: int = 1,
    page_size: int = 25,
) -> Tuple[List[InvoiceRecord], int]:
    clauses = ["workspace_id = ?"]
    params: List[Any] = [workspace_id]

    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(COALESCE(vendor_name, '') LIKE ? OR COALESCE(invoice_number, '') LIKE ? OR COALESCE(gstin, '') LIKE ? OR COALESCE(category, '') LIKE ?)"
        )
        params.extend([like, like, like, like])
    if vendor and vendor.strip():
        clauses.append("LOWER(COALESCE(vendor_name, '')) LIKE LOWER(?)")
        params.append(f"%{vendor.strip()}%")
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if category and category != "all":
        clauses.append("LOWER(COALESCE(category, '')) = LOWER(?)")
        params.append(category.strip())
    if start_date:
        clauses.append("invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND invoice_date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND invoice_date <= ?")
        params.append(end_date)
    if min_amount is not None:
        clauses.append("total_amount >= ?")
        params.append(min_amount)
    if max_amount is not None:
        clauses.append("total_amount <= ?")
        params.append(max_amount)

    where_sql = f"WHERE {' AND '.join(clauses)}"
    total = int(
        conn.execute(f"SELECT COUNT(*) AS cnt FROM invoices {where_sql}", params).fetchone()["cnt"]
    )
    sort_expr = SORT_MAP.get(sort_by, "id")
    direction = "ASC" if sort_order.lower() == "asc" else "DESC"
    offset = max(0, (page - 1) * page_size)

    rows = conn.execute(
        f"""
        SELECT * FROM invoices
        {where_sql}
        ORDER BY {sort_expr} {direction}, id DESC
        LIMIT ? OFFSET ?
        """,
        (*params, page_size, offset),
    ).fetchall()
    return [_row_to_record(conn, r) for r in rows], total


def get_all_invoices(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    status_filter: Optional[str] = None,
) -> List[InvoiceRecord]:
    if status_filter:
        rows = conn.execute(
            "SELECT * FROM invoices WHERE workspace_id = ? AND status = ? ORDER BY id DESC",
            (workspace_id, status_filter),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM invoices WHERE workspace_id = ? ORDER BY id DESC",
            (workspace_id,),
        ).fetchall()
    return [_row_to_record(conn, r) for r in rows]


def delete_invoice(conn: sqlite3.Connection, invoice_id: int, *, workspace_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM invoices WHERE id = ? AND workspace_id = ?",
        (invoice_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def invoice_snapshot_hash(record: InvoiceRecord) -> str:
    """Compute a deterministic hash representing mutable invoice state for TOCTOU checks."""
    import hashlib

    payload = json.dumps(
        {
            "id": record.id,
            "status": record.status,
            "total_amount": record.total_amount,
            "invoice_number": record.invoice_number,
            "validation_errors": record.validation_errors,
            "updated_at": record.updated_at,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
