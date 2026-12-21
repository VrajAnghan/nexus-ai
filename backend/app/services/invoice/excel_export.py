"""Multi-report Excel workbook generator using Pandas and OpenPyXL."""

from decimal import Decimal
from io import BytesIO
import re
from typing import Dict, List

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from app.schemas.invoice import InvoiceRecord

ISO_MONTH_RE = re.compile(r"^(\d{4}-\d{2})")


def _dec(v) -> Decimal:
    return Decimal(str(v)) if v is not None else Decimal("0.00")


def _format_item_summary(record: InvoiceRecord) -> str:
    if not record.items:
        return ""
    parts = []
    for item in record.items:
        name = item.item_name or "Item"
        qty = f"{item.quantity:g}" if item.quantity is not None else "?"
        price = f"{item.unit_price:.2f}" if item.unit_price is not None else "?"
        amt = f"{item.item_amount:.2f}" if item.item_amount is not None else "?"
        parts.append(f"{name} ({qty} x {price} = {amt})")
    return "; ".join(parts)


def _style_workbook(wb, money_cols: set[str]) -> None:
    header_fill = PatternFill(start_color="0B0D14", end_color="0B0D14", fill_type="solid")
    header_font = Font(bold=True, color="F8FAFC")
    approved_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    review_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    rejected_fill = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")

    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        if ws.max_row < 1:
            continue
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        headers = [cell.value for cell in ws[1]]
        status_idx = headers.index("Status") + 1 if "Status" in headers else (
            headers.index("Invoice Status") + 1 if "Invoice Status" in headers else None
        )
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
            for idx, cell in enumerate(row):
                col_name = headers[idx]
                if col_name in money_cols and isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0.00"
                cell.alignment = Alignment(
                    vertical="top",
                    wrap_text=col_name in ("Item Details", "Validation Errors"),
                )
            if status_idx is not None:
                sc = row[status_idx - 1]
                if sc.value == "Approved":
                    sc.fill = approved_fill
                elif sc.value == "Needs Review":
                    sc.fill = review_fill
                elif sc.value == "Rejected":
                    sc.fill = rejected_fill

        for col_idx, col_cells in enumerate(ws.columns, start=1):
            max_len = max((len(str(c.value)) if c.value is not None else 0) for c in col_cells)
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 46)


def generate_invoices_excel(
    invoices: List[InvoiceRecord],
    report_type: str = "all",
) -> tuple[BytesIO, str]:
    """Generate a styled Excel workbook for the requested report_type.

    Supported report types: all, filtered, approved, vendor, monthly, gst.
    """
    money_cols = {
        "Subtotal", "GST Amount", "CGST", "SGST", "IGST", "Discount",
        "Total Amount", "Total Spend", "Total Subtotal", "Total GST",
        "Taxable Value", "Unit Price", "Item Amount",
    }

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        if report_type == "vendor":
            agg: Dict[str, Dict] = {}
            for inv in invoices:
                key = inv.vendor_name or "Unknown Vendor"
                entry = agg.setdefault(
                    key,
                    {"Vendor Name": key, "GSTIN": inv.gstin or "", "Invoice Count": 0, "subtotal": Decimal("0"), "gst": Decimal("0"), "total": Decimal("0")},
                )
                entry["Invoice Count"] += 1
                entry["subtotal"] += _dec(inv.subtotal)
                entry["gst"] += _dec(inv.gst_amount)
                entry["total"] += _dec(inv.total_amount)
            rows = [
                {
                    "Vendor Name": v["Vendor Name"],
                    "GSTIN": v["GSTIN"],
                    "Invoice Count": v["Invoice Count"],
                    "Total Subtotal": float(v["subtotal"]),
                    "Total GST": float(v["gst"]),
                    "Total Spend": float(v["total"]),
                }
                for v in sorted(agg.values(), key=lambda x: x["total"], reverse=True)
            ]
            pd.DataFrame(rows, columns=["Vendor Name", "GSTIN", "Invoice Count", "Total Subtotal", "Total GST", "Total Spend"]).to_excel(
                writer, index=False, sheet_name="Vendor Summary"
            )
            filename = "nexus_vendor_report.xlsx"

        elif report_type == "monthly":
            agg = {}
            for inv in invoices:
                m = ISO_MONTH_RE.match(inv.invoice_date or "")
                key = m.group(1) if m else "Unparsed Date"
                entry = agg.setdefault(key, {"Month": key, "Invoice Count": 0, "subtotal": Decimal("0"), "gst": Decimal("0"), "total": Decimal("0")})
                entry["Invoice Count"] += 1
                entry["subtotal"] += _dec(inv.subtotal)
                entry["gst"] += _dec(inv.gst_amount)
                entry["total"] += _dec(inv.total_amount)
            rows = [
                {
                    "Month": v["Month"],
                    "Invoice Count": v["Invoice Count"],
                    "Total Subtotal": float(v["subtotal"]),
                    "Total GST": float(v["gst"]),
                    "Total Spend": float(v["total"]),
                }
                for k, v in sorted(agg.items())
            ]
            pd.DataFrame(rows, columns=["Month", "Invoice Count", "Total Subtotal", "Total GST", "Total Spend"]).to_excel(
                writer, index=False, sheet_name="Monthly Summary"
            )
            filename = "nexus_monthly_report.xlsx"

        elif report_type == "gst":
            rows = [
                {
                    "Invoice ID": inv.id,
                    "Invoice Number": inv.invoice_number or "",
                    "Invoice Date": inv.invoice_date or "",
                    "Vendor Name": inv.vendor_name or "",
                    "GSTIN": inv.gstin or "",
                    "GST Rate %": inv.gst_rate,
                    "Taxable Value": inv.subtotal,
                    "CGST": inv.cgst_amount,
                    "SGST": inv.sgst_amount,
                    "IGST": inv.igst_amount,
                    "GST Amount": inv.gst_amount,
                    "Total Amount": inv.total_amount,
                    "Status": inv.status,
                }
                for inv in invoices
            ]
            pd.DataFrame(
                rows,
                columns=["Invoice ID", "Invoice Number", "Invoice Date", "Vendor Name", "GSTIN", "GST Rate %", "Taxable Value", "CGST", "SGST", "IGST", "GST Amount", "Total Amount", "Status"],
            ).to_excel(writer, index=False, sheet_name="GST Report")
            filename = "nexus_gst_report.xlsx"

        else:
            inv_rows = []
            item_rows = []
            for inv in invoices:
                inv_rows.append(
                    {
                        "ID": inv.id,
                        "Vendor Name": inv.vendor_name or "",
                        "Invoice Number": inv.invoice_number or "",
                        "Invoice Date": inv.invoice_date or "",
                        "Due Date": inv.due_date or "",
                        "GSTIN": inv.gstin or "",
                        "Category": inv.category or "",
                        "Item Details": _format_item_summary(inv),
                        "Subtotal": inv.subtotal,
                        "GST Amount": inv.gst_amount,
                        "CGST": inv.cgst_amount,
                        "SGST": inv.sgst_amount,
                        "IGST": inv.igst_amount,
                        "Discount": inv.discount_amount,
                        "Total Amount": inv.total_amount,
                        "Invoice Status": inv.status,
                        "Validation Errors": " | ".join(inv.validation_errors) if inv.validation_errors else "",
                        "Created At": inv.created_at,
                    }
                )
                for item in inv.items:
                    item_rows.append(
                        {
                            "Invoice ID": inv.id,
                            "Invoice Number": inv.invoice_number or "",
                            "Vendor Name": inv.vendor_name or "",
                            "Item Name": item.item_name or "",
                            "Quantity": item.quantity,
                            "Unit Price": item.unit_price,
                            "Item Amount": item.item_amount,
                        }
                    )
            inv_cols = [
                "ID", "Vendor Name", "Invoice Number", "Invoice Date", "Due Date", "GSTIN",
                "Category", "Item Details", "Subtotal", "GST Amount", "CGST", "SGST", "IGST",
                "Discount", "Total Amount", "Invoice Status", "Validation Errors", "Created At",
            ]
            item_cols = ["Invoice ID", "Invoice Number", "Vendor Name", "Item Name", "Quantity", "Unit Price", "Item Amount"]
            pd.DataFrame(inv_rows, columns=inv_cols).to_excel(writer, index=False, sheet_name="Invoices")
            pd.DataFrame(item_rows, columns=item_cols).to_excel(writer, index=False, sheet_name="Line Items")
            filename = {
                "approved": "nexus_approved_invoices.xlsx",
                "filtered": "nexus_filtered_invoices.xlsx",
            }.get(report_type, "invoices_report.xlsx")

        _style_workbook(writer.book, money_cols)

    output.seek(0)
    return output, filename
