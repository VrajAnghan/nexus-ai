"""Invoice validation, editing, decisions, analytics, and multi-report Excel export tests."""

from decimal import Decimal
from io import BytesIO
import openpyxl

from app.services.invoice.normalizer import parse_and_normalize_invoice
from app.services.invoice.validator import validate_invoice
from conftest import auth_headers, register_user, seed_invoice


def test_gstin_math_and_suspicious_value_validation():
    raw_bad = '{"vendor_name":"V","invoice_number":"1","invoice_date":"2026-05-01","gstin":"27AAPFU0939F1Z0","subtotal":100,"gst_amount":18,"total_amount":119,"items":[{"item_name":"Pen","quantity":2,"unit_price":50,"item_amount":100}]}'
    inv = parse_and_normalize_invoice(raw_bad)
    res = validate_invoice(inv)
    assert res.status == "Needs Review"
    assert any("checksum" in e.lower() for e in res.validation_errors)
    assert any("total mismatch" in e.lower() for e in res.validation_errors)

    raw_ok = '{"vendor_name":"V","invoice_number":"2","invoice_date":"2026-05-01","gstin":"27AAPFU0939F1ZV","subtotal":100,"cgst_amount":9,"sgst_amount":9,"total_amount":118,"items":[{"item_name":"A4 Paper","quantity":2,"unit_price":50,"item_amount":100}]}'
    inv_ok = parse_and_normalize_invoice(raw_ok)
    assert inv_ok.gst_amount == Decimal("18.00")
    assert inv_ok.category == "Stationery"
    res_ok = validate_invoice(inv_ok)
    assert res_ok.status == "Approved"


def test_invoice_crud_decision_analytics_and_exports(nexus_env):
    client, db_file, *_ = nexus_env
    tok, _ = register_user(client, "ops@nexus.local", "Ops Admin")
    h = auth_headers(tok)

    clean = seed_invoice(db_file, vendor="ABC Traders", inv_no="ABC-1", date_str="2026-10-10", subtotal="10000", gst="1800", total="11800", status="Needs Review")
    bad = seed_invoice(db_file, vendor="XYZ Co", inv_no="XYZ-1", date_str="2026-11-15", subtotal="20000", gst="3600", total="23600", status="Needs Review", errors=["Invalid GSTIN checksum."], item_name="Office Laptop", category="IT")

    # Cannot approve invoice with unresolved errors
    assert client.post(f"/api/v1/invoices/{bad.id}/decision", headers=h, json={"action": "approve"}).status_code == 422

    # Can approve clean invoice
    r_app = client.post(f"/api/v1/invoices/{clean.id}/decision", headers=h, json={"action": "approve"})
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "Approved"

    # Reject bad invoice with reason
    r_rej = client.post(f"/api/v1/invoices/{bad.id}/decision", headers=h, json={"action": "reject", "reason": "Bad GSTIN"})
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == "Rejected"
    assert r_rej.json()["rejection_reason"] == "Bad GSTIN"

    # Analytics uses real Decimal DB figures
    an = client.get("/api/v1/analytics/invoices", headers=h).json()
    assert an["invoice_count"] == 2
    assert an["total_spend"] == 35400.0
    assert an["total_gst"] == 5400.0
    assert an["mom_change_pct"] == 100.0

    # All 5 Excel report types produce valid workbooks
    for rtype in ("all", "approved", "vendor", "monthly", "gst"):
        rx = client.get(f"/api/v1/exports/excel?report_type={rtype}", headers=h)
        assert rx.status_code == 200
        wb = openpyxl.load_workbook(BytesIO(rx.content))
        assert len(wb.sheetnames) >= 1
        wb.close()
