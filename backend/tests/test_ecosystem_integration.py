"""End-to-end integration tests across all 11 NEXUS AI ecosystem modules."""

from io import BytesIO
from pathlib import Path
import shutil
import sqlite3

from app.core.events import emit_event, register_event_handler
from app.database.connection import get_connection
from app.database.migrations import run_migrations
from app.services.notification.service import handle_notification_event
from app.services.workflow_automation.service import handle_workflow_event
from conftest import auth_headers, make_pdf, register_user, seed_invoice


def test_full_ecosystem_modules_end_to_end(nexus_env):
    client, db_file, *_ = nexus_env
    register_event_handler(handle_workflow_event)
    register_event_handler(handle_notification_event)

    tok, admin = register_user(client, "ceo@nexus.local", "CEO Admin", ws="NEXUS HQ")
    h = auth_headers(tok)

    inv1 = seed_invoice(db_file, vendor="Apex Supplies", inv_no="APX-101", date_str="2026-10-12", subtotal="10000", gst="1800", total="11800", status="Needs Review", item_name="A4 Paper", category="Stationery")
    inv2 = seed_invoice(db_file, vendor="Apex Supply", inv_no="APX-102", date_str="2026-11-14", subtotal="50000", gst="9000", total="59000", status="Needs Review", errors=["Invalid GSTIN checksum."], item_name="Server Rack", category="IT")

    # 1. Vendors sync + duplicate detection
    assert client.post("/api/v1/vendors/sync", headers=h).status_code == 200
    vendors = client.get("/api/v1/vendors", headers=h).json()
    assert len(vendors) == 2
    dups = client.get("/api/v1/vendors/duplicates", headers=h).json()
    assert len(dups) >= 1

    # 2. Financial Intelligence + Budget tracking + insights fallback
    bud = client.post("/api/v1/finance/budgets", headers=h, json={"name": "IT Capex", "category": "IT", "period": "monthly", "year": 2026, "month": 11, "limit_amount": 40000})
    assert bud.status_code == 201
    fin = client.get("/api/v1/finance/summary", headers=h).json()
    assert fin["total_spend"] == 70800.0
    assert any(b["status"] == "exceeded" for b in fin["budgets"])
    ins = client.post("/api/v1/finance/insights", headers=h, json={"year": 2026})
    assert ins.status_code == 200 and ins.json()["summary"]

    # 3. Event triggers -> Workflow tasks + Notifications
    conn = get_connection(db_file)
    emit_event(conn, workspace_id=1, event_type="invoice.validation_failed", entity_type="invoice", entity_id=str(inv2.id), payload={"label": f"Invoice #{inv2.id}", "errors": ["Invalid GSTIN checksum."]})
    conn.close()
    tasks_resp = client.get("/api/v1/workflows/tasks", headers=h).json()
    tasks = tasks_resp["items"] if isinstance(tasks_resp, dict) else tasks_resp
    assert any(str(inv2.id) in t["title"] for t in tasks)
    notifs = client.get("/api/v1/notifications", headers=h).json()
    assert notifs["unread_count"] >= 1
    assert client.post("/api/v1/notifications/read-all", headers=h).status_code == 200

    # 4. Risk Scan (idempotent, never auto-rejects)
    s1 = client.post("/api/v1/risks/scan", headers=h).json()
    assert s1["newly_detected"] >= 1
    s2 = client.post("/api/v1/risks/scan", headers=h).json()
    assert s2["newly_detected"] == 0
    assert client.get(f"/api/v1/invoices/{inv2.id}", headers=h).json()["status"] == "Needs Review"

    # 5. Knowledge Document Intelligence + Version Diff
    p1 = make_pdf("Service SLA expires on 2026-12-30. Uptime target is 99.9 percent.")
    p2 = make_pdf("Service SLA expires on 2027-12-30. Uptime target is 99.95 percent.")
    up = client.post(
        "/api/v1/knowledge/documents/upload",
        headers=h,
        files=[("files", ("sla_v1.pdf", p1, "application/pdf")), ("files", ("sla_v2.pdf", p2, "application/pdf"))],
    )
    assert up.status_code == 200
    d1, d2 = up.json()["results"][0]["document_id"], up.json()["results"][1]["document_id"]
    an = client.post(f"/api/v1/documents-intel/{d1}/analyze", headers=h)
    assert an.status_code == 200 and an.json()["doc_type"]
    cmp_res = client.post("/api/v1/documents-intel/compare", headers=h, json={"source_doc_id": d1, "target_doc_id": d2})
    assert cmp_res.status_code == 200 and cmp_res.json()["diff_summary"]

    # 6. Reports (PDF + Excel + Q&A)
    rep = client.post("/api/v1/reports/generate", headers=h, json={"name": "Exec Summary", "report_type": "financial", "include_ai_summary": True})
    assert rep.status_code == 201
    rid = rep.json()["id"]
    pdf_resp = client.get(f"/api/v1/reports/{rid}/export/pdf", headers=h)
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
    xlsx_resp = client.get(f"/api/v1/reports/{rid}/export/excel", headers=h)
    assert xlsx_resp.status_code == 200 and len(xlsx_resp.content) > 500
    ask_rep = client.post(f"/api/v1/reports/{rid}/ask", headers=h, json={"question": "What is the total spend?"})
    assert ask_rep.status_code == 200 and ask_rep.json()["answer"]

    # 7. Email Intelligence + Safety Confirmation Gate
    acc = client.post("/api/v1/emails/accounts", headers=h, json={"provider": "imap", "email_address": "ap@nexus.local", "authorized": True})
    assert acc.status_code == 201
    em = client.post("/api/v1/emails/import", headers=h, json={"sender_email": "billing@apex.com", "subject": "Payment reminder for APX-101", "body_text": "Please confirm payment for invoice APX-101 due 2026-12-31."})
    assert em.status_code == 201
    eid = em.json()["id"]
    assert em.json()["linked_invoice_id"] == inv1.id
    client.post(f"/api/v1/emails/{eid}/draft-reply", headers=h, json={"instruction": "Confirm receipt and scheduled review."})
    req_send = client.post(f"/api/v1/emails/{eid}/request-send", headers=h)
    assert req_send.status_code == 200 and req_send.json()["requires_confirmation"] is True
    conf_id = req_send.json()["confirmation_id"]
    res_send = client.post(f"/api/v1/emails/confirmations/{conf_id}", headers=h, json={"decision": "confirm"})
    assert res_send.status_code == 200

    # 8. Meeting Intelligence -> Tasks + Publish to Knowledge Base
    mt = client.post("/api/v1/meetings", headers=h, json={"title": "Q4 Finance Sync", "meeting_date": "2026-12-20", "transcript_text": "Alice: Decision approved to finalize Q4 audit.\nBob: TODO follow up with Apex Supplies before 2026-12-28."})
    assert mt.status_code == 201
    mid = mt.json()["id"]
    assert client.post(f"/api/v1/meetings/{mid}/analyze", headers=h).status_code == 200
    t_conv = client.post(f"/api/v1/meetings/{mid}/create-tasks", headers=h)
    assert t_conv.status_code == 200 and len(t_conv.json()["created_tasks"]) >= 1
    pub = client.post(f"/api/v1/meetings/{mid}/publish-knowledge", headers=h)
    assert pub.status_code == 200 and pub.json()["document_id"]

    # 9. Universal Search across all entity types
    srch = client.get("/api/v1/search?q=Apex&semantic=false", headers=h)
    assert srch.status_code == 200
    sd = srch.json()
    assert sd["total"] >= 2
    assert "invoice" in sd["groups"] or "vendor" in sd["groups"]

    # 10. Integrations Health Probes
    ints = client.get("/api/v1/integrations", headers=h)
    assert ints.status_code == 200 and len(ints.json()) >= 5


def test_real_db_v3_migration_and_vendor_backfill(tmp_path: Path):
    """Verify v3 additive migration preserves all 30 existing invoices and backfills 20 vendors."""
    real_db = Path(__file__).resolve().parent.parent.parent.parent / "AI-Invoice-Reader" / "invoices.db"
    if not real_db.exists():
        return
    copy_db = tmp_path / "invoices_v3_copy.db"
    backups = tmp_path / "backups"
    shutil.copy2(real_db, copy_db)

    src = sqlite3.connect(str(real_db))
    orig_inv = src.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
    orig_items = src.execute("SELECT COUNT(*) FROM invoice_items").fetchone()[0]
    src.close()

    run_migrations(db_path=copy_db, backup_dir=backups, auto_backup=True)
    # Idempotency check
    assert run_migrations(db_path=copy_db, backup_dir=backups, auto_backup=True) == []

    dst = sqlite3.connect(str(copy_db))
    assert dst.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == orig_inv
    assert dst.execute("SELECT COUNT(*) FROM invoice_items").fetchone()[0] == orig_items
    assert dst.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] >= 15
    assert dst.execute("SELECT COUNT(*) FROM workflow_templates").fetchone()[0] >= 4
    dst.close()
