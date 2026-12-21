"""Deterministic Python validation engine for invoices (never delegated to LLM)."""

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Callable, List, Optional, Tuple

from app.schemas.invoice import NormalizedInvoice, ValidationResult

VALID_GST_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MONEY_TOLERANCE = Decimal("0.05")


def compute_gstin_checksum_char(gstin_first_14: str) -> str:
    total = 0
    for idx, ch in enumerate(gstin_first_14):
        code_point = GSTIN_CHARSET.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        q, r = divmod(code_point * factor, 36)
        total += q + r
    return GSTIN_CHARSET[(36 - (total % 36)) % 36]


def validate_gstin(gstin: Optional[str]) -> Tuple[Optional[bool], List[str]]:
    if gstin is None:
        return None, ["Missing GSTIN."]
    errors: List[str] = []
    if len(gstin) != 15:
        return False, [f"Invalid GSTIN '{gstin}': must be 15 characters (found {len(gstin)})."]
    state_code = gstin[:2]
    if state_code not in VALID_GST_STATE_CODES:
        errors.append(f"Invalid GSTIN '{gstin}': unrecognized state code '{state_code}'.")
    if not GSTIN_PATTERN.match(gstin):
        errors.append(f"Invalid GSTIN '{gstin}': does not match standard 15-character GSTIN format.")
        return False, errors
    expected = compute_gstin_checksum_char(gstin[:14])
    if gstin[14] != expected:
        errors.append(
            f"Invalid GSTIN '{gstin}': checksum mismatch (expected '{expected}', got '{gstin[14]}')."
        )
        return False, errors
    return len(errors) == 0, errors


def validate_invoice_date(invoice: NormalizedInvoice) -> Tuple[bool, List[str], List[str]]:
    warnings: List[str] = []
    if not invoice.raw_invoice_date:
        return False, ["Missing invoice date."], warnings
    if not invoice.invoice_date:
        return False, [f"Invalid or unrecognized invoice date '{invoice.raw_invoice_date}'."], warnings
    try:
        dt = datetime.strptime(invoice.invoice_date, "%Y-%m-%d")
    except ValueError:
        return False, [f"Invoice date '{invoice.invoice_date}' is not a valid calendar date."], warnings

    if invoice.due_date:
        try:
            due = datetime.strptime(invoice.due_date, "%Y-%m-%d")
            if due < dt:
                warnings.append(f"Due date ({invoice.due_date}) is earlier than invoice date ({invoice.invoice_date}).")
        except ValueError:
            warnings.append(f"Unparseable due date '{invoice.raw_due_date}'.")
    if dt > datetime.now() + timedelta(days=30):
        warnings.append(f"Invoice date ({invoice.invoice_date}) is more than 30 days in the future.")
    return True, [], warnings


def validate_totals(invoice: NormalizedInvoice) -> Tuple[bool, List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []

    if invoice.total_amount is None:
        return False, ["Missing total amount."], warnings
    if invoice.total_amount < Decimal("0.00"):
        errors.append(f"Total amount cannot be negative ({invoice.total_amount}).")
    elif invoice.total_amount == Decimal("0.00"):
        warnings.append("Total amount is 0.00 — verify whether this is a zero-value invoice or extraction error.")
    elif invoice.total_amount >= Decimal("10000000.00"):
        warnings.append(f"Unusually large invoice total ({invoice.total_amount}) — recommend secondary review.")

    items_sum = Decimal("0.00")
    has_item_amounts = False
    for idx, item in enumerate(invoice.items, start=1):
        if item.quantity is not None and item.quantity < Decimal("0"):
            errors.append(f"Line item '{item.item_name or idx}' has negative quantity ({item.quantity}).")
        if item.unit_price is not None and item.unit_price < Decimal("0"):
            errors.append(f"Line item '{item.item_name or idx}' has negative unit price ({item.unit_price}).")
        if item.quantity is not None and item.unit_price is not None and item.item_amount is not None:
            expected_item = (item.quantity * item.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if abs(expected_item - item.item_amount) > MONEY_TOLERANCE:
                errors.append(
                    f"Line item '{item.item_name or f'Item #{idx}'}' math mismatch: "
                    f"{item.quantity} × {item.unit_price} = {expected_item}, invoice shows {item.item_amount}."
                )
        if item.item_amount is not None:
            items_sum += item.item_amount
            has_item_amounts = True

    if invoice.subtotal is not None and has_item_amounts:
        if abs(items_sum - invoice.subtotal) > MONEY_TOLERANCE:
            errors.append(
                f"Line items sum ({items_sum}) does not match subtotal ({invoice.subtotal})."
            )

    if invoice.discount_amount is not None and invoice.subtotal is not None:
        if invoice.discount_amount > invoice.subtotal:
            errors.append(
                f"Discount ({invoice.discount_amount}) exceeds subtotal ({invoice.subtotal})."
            )

    has_tax_parts = any(x is not None for x in (invoice.cgst_amount, invoice.sgst_amount, invoice.igst_amount))
    if has_tax_parts and invoice.gst_amount is not None:
        parts_sum = (
            (invoice.cgst_amount or Decimal("0.00"))
            + (invoice.sgst_amount or Decimal("0.00"))
            + (invoice.igst_amount or Decimal("0.00"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if abs(parts_sum - invoice.gst_amount) > MONEY_TOLERANCE:
            errors.append(
                f"Tax breakdown sum ({parts_sum}) does not match GST amount ({invoice.gst_amount})."
            )

    if invoice.subtotal is None:
        errors.append("Missing subtotal; cannot verify grand total calculation.")
    else:
        gst = invoice.gst_amount or Decimal("0.00")
        discount = invoice.discount_amount or Decimal("0.00")
        charges = invoice.additional_charges or Decimal("0.00")
        round_off = invoice.round_off or Decimal("0.00")
        expected_total = (invoice.subtotal + gst - discount + charges + round_off).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abs(expected_total - invoice.total_amount) > MONEY_TOLERANCE:
            errors.append(
                f"Total mismatch: expected {expected_total}, but invoice shows {invoice.total_amount}."
            )

    return len(errors) == 0, errors, warnings


def validate_invoice(
    invoice: NormalizedInvoice,
    is_duplicate_fn: Optional[Callable[[Optional[str], Optional[str], Optional[str]], bool]] = None,
) -> ValidationResult:
    errors: List[str] = []
    warnings: List[str] = []

    if not invoice.vendor_name:
        errors.append("Missing vendor name.")
    if not invoice.invoice_number:
        errors.append("Missing invoice number.")
    if not invoice.items:
        errors.append("No line items extracted from invoice.")

    date_valid, date_errors, date_warnings = validate_invoice_date(invoice)
    errors.extend(date_errors)
    warnings.extend(date_warnings)

    gstin_valid, gstin_errors = validate_gstin(invoice.gstin)
    errors.extend(gstin_errors)

    total_valid, total_errors, total_warnings = validate_totals(invoice)
    errors.extend(total_errors)
    warnings.extend(total_warnings)

    is_duplicate = False
    if is_duplicate_fn is not None and invoice.invoice_number:
        is_duplicate = is_duplicate_fn(invoice.gstin, invoice.invoice_number, invoice.vendor_name)
        if is_duplicate:
            errors.append(
                f"Duplicate invoice detected for invoice number '{invoice.invoice_number}'"
                + (f" (GSTIN: {invoice.gstin})." if invoice.gstin else ".")
            )

    status = "Approved" if len(errors) == 0 else "Needs Review"
    return ValidationResult(
        status=status,
        validation_errors=errors,
        warnings=warnings,
        is_duplicate=is_duplicate,
        gstin_structurally_valid=gstin_valid,
        date_valid=date_valid,
        total_valid=total_valid,
    )
