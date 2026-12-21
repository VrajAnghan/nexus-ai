"""Auth, RBAC, workspace isolation, and real-DB additive migration tests."""

from pathlib import Path
import shutil
import sqlite3

from app.database.migrations import run_migrations
from conftest import auth_headers, register_user, seed_invoice


def test_first_user_admin_rbac_and_workspace_isolation(nexus_env):
    client, db_file, *_ = nexus_env

    # Unauthenticated access is blocked
    assert client.get("/api/v1/overview").status_code == 401
    assert client.get("/api/v1/invoices").status_code == 401
    assert client.get("/invoices").status_code == 401

    st = client.get("/api/v1/auth/status").json()
    assert st["needs_setup"] is True

    # First user becomes Admin of Default Workspace (id=1)
    admin_tok, admin = register_user(client, "admin@nexus.local", "Admin User", ws="HQ")
    assert admin["role"] == "Admin"
    assert admin["workspace_id"] == 1

    inv = seed_invoice(db_file, workspace_id=1, vendor="Alpha Corp", inv_no="ALP-1")

    # Second public user gets a completely isolated workspace
    other_tok, other = register_user(client, "other@nexus.local", "Other User", ws="Other Org")
    assert other["workspace_id"] != admin["workspace_id"]

    # Isolation: Other workspace cannot see HQ's invoice
    assert client.get("/api/v1/invoices", headers=auth_headers(other_tok)).json()["total"] == 0
    assert client.get(f"/api/v1/invoices/{inv.id}", headers=auth_headers(other_tok)).status_code == 404

    # Admin adds a Member to HQ
    r_mem = client.post(
        "/api/v1/admin/members",
        headers=auth_headers(admin_tok),
        json={"email": "member@nexus.local", "full_name": "Member User", "password": "MemberPass123!", "role": "Member"},
    )
    assert r_mem.status_code == 201

    login_mem = client.post("/api/v1/auth/login", json={"email": "member@nexus.local", "password": "MemberPass123!"})
    assert login_mem.status_code == 200
    mem_tok = login_mem.json()["token"]

    # Member CAN view invoices, CANNOT approve/reject/delete or modify settings
    assert client.get("/api/v1/invoices", headers=auth_headers(mem_tok)).json()["total"] == 1
    assert client.post(f"/api/v1/invoices/{inv.id}/decision", headers=auth_headers(mem_tok), json={"action": "approve"}).status_code == 403
    assert client.delete(f"/api/v1/invoices/{inv.id}", headers=auth_headers(mem_tok)).status_code == 403
    assert client.patch("/api/v1/admin/settings", headers=auth_headers(mem_tok), json={"top_k": 8}).status_code == 403

    # Logout revokes session immediately
    assert client.post("/api/v1/auth/logout", headers=auth_headers(mem_tok)).status_code == 200
    assert client.get("/api/v1/auth/me", headers=auth_headers(mem_tok)).status_code == 401


def test_real_legacy_db_migration_preserves_all_records(tmp_path: Path):
    """Run additive migrations against a COPY of the real AI-Invoice-Reader/invoices.db."""
    real_db = Path(__file__).resolve().parent.parent.parent.parent / "AI-Invoice-Reader" / "invoices.db"
    if not real_db.exists():
        return
    copy_db = tmp_path / "invoices_copy.db"
    backups = tmp_path / "backups"
    shutil.copy2(real_db, copy_db)

    src_conn = sqlite3.connect(str(real_db))
    orig_inv = src_conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
    orig_items = src_conn.execute("SELECT COUNT(*) FROM invoice_items").fetchone()[0]
    orig_convs = src_conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    orig_msgs = src_conn.execute("SELECT COUNT(*) FROM conversation_messages").fetchone()[0]
    src_conn.close()

    applied = run_migrations(db_path=copy_db, backup_dir=backups, auto_backup=True)
    assert isinstance(applied, list)
    if applied:
        assert any(backups.glob("invoices_pre_migration_*.db"))

    # Running migrations again is completely idempotent
    assert run_migrations(db_path=copy_db, backup_dir=backups, auto_backup=True) == []

    dst = sqlite3.connect(str(copy_db))
    assert dst.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == orig_inv
    assert dst.execute("SELECT COUNT(*) FROM invoice_items").fetchone()[0] == orig_items
    assert dst.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == orig_convs
    assert dst.execute("SELECT COUNT(*) FROM conversation_messages").fetchone()[0] == orig_msgs
    assert dst.execute("SELECT COUNT(*) FROM invoices WHERE workspace_id = 1").fetchone()[0] == orig_inv
    dst.close()
