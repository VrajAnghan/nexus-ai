"""Unified AI orchestrator tests: cross-module tools, context, and TOCTOU-safe confirmations."""

from types import SimpleNamespace
from unittest.mock import patch

from app.database.connection import get_connection
from app.database.repositories.invoices import update_invoice_status
from conftest import auth_headers, register_user, seed_invoice


def _fake_resp(fcs=None, text=""):
    return SimpleNamespace(function_calls=fcs or [], text=text, candidates=[])


def _fc(name: str, args: dict):
    return SimpleNamespace(name=name, args=args)


def test_unified_hybrid_tools_and_toctou_confirmation(nexus_env):
    client, db_file, *_ = nexus_env
    tok, user = register_user(client, "lead@nexus.local", "Lead Admin")
    h = auth_headers(tok)

    inv1 = seed_invoice(db_file, vendor="SkyTravels", inv_no="TRV-101", date_str="2026-11-12", subtotal="10000", gst="1800", total="11800", status="Needs Review", item_name="Flight ticket", category="Travel")
    # Upload policy doc
    client.post(
        "/api/v1/knowledge/documents/upload",
        headers=h,
        files=[("files", ("travel_policy.txt", b"Employee travel reimbursement limit is 5000 per day for hotel and flight.", "text/plain"))],
    )

    # 1. Hybrid cross-module query: invokes BOTH knowledge + invoice tools
    with patch(
        "app.services.ai.orchestrator.UnifiedAIOrchestrator._generate",
        side_effect=[
            _fake_resp([
                _fc("retrieve_document_chunks", {"query": "travel reimbursement limit"}),
                _fc("calculate_total", {"category_keyword": "travel", "month": 11, "year": 2026}),
            ]),
            _fake_resp(text="Policy limit is ₹5,000/day. Travel invoice total in Nov 2026 is ₹11,800.00 across 1 invoice."),
        ],
    ):
        r = client.post(
            "/api/v1/assistant/chat",
            headers=h,
            json={"message": "Compare our travel policy with November travel invoices.", "scope": "unified"},
        )
    assert r.status_code == 200, r.text
    d = r.json()
    conv_id = d["conversation_id"]
    assert d["verification_mode"] == "hybrid"
    assert len(d["sources"]) >= 1
    assert len(d["invoice_refs"]) == 1

    # 2. Follow-up: stage approve_invoice using remembered context
    with patch(
        "app.services.ai.orchestrator.UnifiedAIOrchestrator._generate",
        side_effect=[
            _fake_resp([_fc("approve_invoice", {"invoice_id": inv1.id})]),
            _fake_resp(text=f"Please confirm approving Invoice #{inv1.id}. (Yes/No)"),
        ],
    ):
        r2 = client.post(
            "/api/v1/assistant/chat",
            headers=h,
            json={"conversation_id": conv_id, "message": "Approve the first one.", "scope": "unified"},
        )
    assert r2.json()["requires_confirmation"] is True
    conf_id = r2.json()["pending_confirmation"]["confirmation_id"]

    # 3. TOCTOU protection: simulate external DB change after staging confirmation
    conn = get_connection(db_file)
    update_invoice_status(conn, workspace_id=1, invoice_id=inv1.id, status="Rejected", rejection_reason="Changed externally")
    conn.close()

    r_toctou = client.post(
        f"/api/v1/assistant/confirmations/{conf_id}/resolve",
        headers=h,
        json={"decision": "confirm"},
    )
    assert r_toctou.json()["success"] is False
    assert "modified" in r_toctou.json()["message"].lower()

    # 4. Reset back to clean Needs Review, stage again, confirm via "Yes"
    conn = get_connection(db_file)
    update_invoice_status(conn, workspace_id=1, invoice_id=inv1.id, status="Needs Review", rejection_reason=None)
    conn.close()

    with patch(
        "app.services.ai.orchestrator.UnifiedAIOrchestrator._generate",
        side_effect=[
            _fake_resp([_fc("approve_invoice", {"invoice_id": inv1.id})]),
            _fake_resp(text=f"Confirm approving Invoice #{inv1.id}?"),
        ],
    ):
        r3 = client.post(
            "/api/v1/assistant/chat",
            headers=h,
            json={"conversation_id": conv_id, "message": f"Approve invoice #{inv1.id}"},
        )
    assert r3.json()["requires_confirmation"] is True

    # Ambiguous reply must NOT execute
    r_amb = client.post("/api/v1/assistant/chat", headers=h, json={"conversation_id": conv_id, "message": "hmm maybe"})
    assert r_amb.json()["requires_confirmation"] is True

    # Explicit Yes executes cleanly
    r_yes = client.post("/api/v1/assistant/chat", headers=h, json={"conversation_id": conv_id, "message": "Yes"})
    assert r_yes.json()["requires_confirmation"] is False
    assert "approved successfully" in r_yes.json()["response"].lower()

    # Verify history persists
    hist = client.get(f"/api/v1/assistant/conversations/{conv_id}", headers=h)
    assert hist.status_code == 200
    assert len(hist.json()["messages"]) >= 6
