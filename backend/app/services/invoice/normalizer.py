"""Invoice JSON parsing and Decimal/date/GSTIN normalization."""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import re
from typing import Any, List, Optional

from app.schemas.invoice import NormalizedInvoice, NormalizedItem


class InvoiceExtractionError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b, %Y",
)

# Infer category from item names when explicit category wasn't supplied
CATEGORY_KEYWORDS = {
    "Stationery": ("stationery", "stationary", "paper", "a4", "pen", "pencil", "notebook", "register", "stapler", "folder", "envelope", "marker", "toner", "ink", "diary", "clip"),
    "IT": ("laptop", "monitor", "keyboard", "mouse", "software", "license", "server", "cloud", "router", "ssd", "ram", "hosting", "macbook", "saas"),
    "Travel": ("flight", "hotel", "cab", "uber", "ola", "rail", "train", "airfare", "lodging", "mileage", "fuel", "petrol", "diesel", "boarding", "ticket"),
    "Electrical": ("wire", "cable", "switch", "mcb", "socket", "junction", "bulb", "led", "electric", "fan", "breaker", "adapter"),
    "Hardware": ("hinge", "screw", "nail", "bolt", "nut", "paint", "brush", "putty", "hammer", "drill", "lock", "handle"),
    "Utilities": ("electricity", "water", "broadband", "internet", "telecom", "mobile", "phone", "utility", "gas"),
    "Logistics": ("courier", "freight", "shipping", "delivery", "transport", "cargo", "logistics"),
}


def infer_category(explicit: Optional[str], items: List[NormalizedItem], vendor_name: Optional[str] = None) -> Optional[str]:
    if explicit and explicit.strip():
        return explicit.strip().title() if explicit.strip().lower() != "it" else "IT"
    haystack = " ".join(
        [(vendor_name or ""), *(it.item_name or "" for it in items)]
    ).lower()
    if not haystack.strip():
        return None
    for cat, words in CATEGORY_KEYWORDS.items():
        if any(w in haystack for w in words):
            return cat
    return None


def strip_markdown_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def clean_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("null", "none", "n/a", "na", "-"):
        return None
    return text


def normalize_gstin(value: Any) -> Optional[str]:
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    return re.sub(r"[\s-]+", "", cleaned).upper()


def parse_decimal(value: Any, allow_negative: bool = False) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float)):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned.lower() in ("null", "none", "n/a", "-"):
            return None
        cleaned = re.sub(r"(?i)(rs\.?|inr|₹|\$|€|£|,|\s|%)", "", cleaned)
        try:
            dec = Decimal(cleaned)
        except InvalidOperation:
            return None
    else:
        return None
    if not allow_negative and dec < Decimal("0"):
        return dec
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_date(raw_date: Any) -> Optional[str]:
    cleaned = clean_optional_str(raw_date)
    if cleaned is None:
        return None
    normalized = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(normalized, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_and_normalize_invoice(raw_json_text: str) -> NormalizedInvoice:
    if not raw_json_text or not raw_json_text.strip():
        raise InvoiceExtractionError("Empty JSON response received from Gemini.")
    try:
        payload = json.loads(strip_markdown_fences(raw_json_text))
    except json.JSONDecodeError as exc:
        raise InvoiceExtractionError(f"Malformed JSON from Gemini: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise InvoiceExtractionError("Expected a JSON object at the root of the invoice response.")

    raw_date = clean_optional_str(payload.get("invoice_date"))
    raw_due = clean_optional_str(payload.get("due_date"))

    subtotal = parse_decimal(payload.get("subtotal"))
    gst_amount = parse_decimal(payload.get("gst_amount"))
    cgst = parse_decimal(payload.get("cgst_amount"))
    sgst = parse_decimal(payload.get("sgst_amount"))
    igst = parse_decimal(payload.get("igst_amount"))
    discount = parse_decimal(payload.get("discount_amount"))
    additional = parse_decimal(payload.get("additional_charges"))
    round_off = parse_decimal(payload.get("round_off"), allow_negative=True)
    total_amount = parse_decimal(payload.get("total_amount"))
    gst_rate = parse_decimal(payload.get("gst_rate"))

    if gst_amount is None and any(x is not None for x in (cgst, sgst, igst)):
        gst_amount = (
            (cgst or Decimal("0.00"))
            + (sgst or Decimal("0.00"))
            + (igst or Decimal("0.00"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    raw_items = payload.get("items")
    normalized_items: List[NormalizedItem] = []
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            item_name = clean_optional_str(entry.get("item_name"))
            qty = parse_decimal(entry.get("quantity"))
            unit_price = parse_decimal(entry.get("unit_price"))
            item_amount = parse_decimal(entry.get("item_amount"))
            item_gst_rate = parse_decimal(entry.get("gst_rate"))
            item_tax_amt = parse_decimal(entry.get("tax_amount"))
            if all(v is None for v in (item_name, qty, unit_price, item_amount)):
                continue
            normalized_items.append(
                NormalizedItem(
                    item_name=item_name,
                    quantity=qty,
                    unit_price=unit_price,
                    gst_rate=item_gst_rate,
                    tax_amount=item_tax_amt,
                    item_amount=item_amount,
                )
            )

    vendor_name = clean_optional_str(payload.get("vendor_name"))
    currency = (clean_optional_str(payload.get("currency")) or "INR").upper()[:5]
    category = infer_category(clean_optional_str(payload.get("category")), normalized_items, vendor_name)

    return NormalizedInvoice(
        vendor_name=vendor_name,
        invoice_number=clean_optional_str(payload.get("invoice_number")),
        invoice_date=normalize_date(raw_date),
        raw_invoice_date=raw_date,
        due_date=normalize_date(raw_due),
        raw_due_date=raw_due,
        gstin=normalize_gstin(payload.get("gstin")),
        billing_address=clean_optional_str(payload.get("billing_address")),
        shipping_address=clean_optional_str(payload.get("shipping_address")),
        category=category,
        currency=currency,
        gst_rate=gst_rate,
        subtotal=subtotal,
        gst_amount=gst_amount,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        discount_amount=discount,
        additional_charges=additional,
        round_off=round_off,
        total_amount=total_amount,
        items=normalized_items,
    )
