"""Safe, idempotent, backup-first database migrations for NEXUS AI."""

from datetime import datetime, timezone
import logging
from pathlib import Path
import sqlite3
from typing import Optional

from app.database.connection import get_connection

logger = logging.getLogger("nexus.migrations")

LATEST_MIGRATION_VERSION = 3


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    cols = _table_columns(conn, table)
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        logger.info("Added column %s.%s", table, column)


def backup_sqlite_db(db_path: Path, backup_dir: Path, reason: str = "pre_nexus") -> Optional[Path]:
    """Create a consistent online backup of an existing SQLite database."""
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"invoices_{reason}_{stamp}.db"
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
        logger.info("Created SQLite backup at %s", dest)
        return dest
    finally:
        dst.close()
        src.close()


def _ensure_base_legacy_tables(conn: sqlite3.Connection) -> None:
    """Create legacy AI-Invoice-Reader tables if running on a brand-new database."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vendor_name TEXT,
            invoice_number TEXT,
            invoice_date TEXT,
            gstin TEXT,
            subtotal REAL,
            gst_amount REAL,
            total_amount REAL,
            status TEXT NOT NULL,
            rejection_reason TEXT,
            validation_errors TEXT NOT NULL DEFAULT '[]',
            file_path TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(gstin, invoice_number)
        );

        CREATE TABLE IF NOT EXISTS invoice_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER NOT NULL,
            item_name TEXT,
            quantity REAL,
            unit_price REAL,
            item_amount REAL,
            FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS conversations (
            conversation_id TEXT PRIMARY KEY,
            last_context_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conversation_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            tool_calls_json TEXT,
            tool_results_json TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS pending_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            action TEXT NOT NULL,
            invoice_id INTEGER NOT NULL,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE,
            FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
        );
        """
    )


def _apply_v1_unified_schema(conn: sqlite3.Connection) -> None:
    """Add unified auth, workspaces, knowledge metadata, confirmations, and audit tables."""
    _ensure_base_legacy_tables(conn)

    # New shared & module tables
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS workspaces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            currency TEXT NOT NULL DEFAULT 'INR',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS memberships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('Admin', 'Manager', 'Member')),
            created_at TEXT NOT NULL,
            UNIQUE(workspace_id, user_id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            workspace_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            revoked_at TEXT,
            created_at TEXT NOT NULL,
            user_agent TEXT,
            ip_address TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON sessions(token_hash);

        CREATE TABLE IF NOT EXISTS workspace_settings (
            workspace_id INTEGER PRIMARY KEY,
            company_name TEXT NOT NULL DEFAULT 'Default Workspace',
            default_currency TEXT NOT NULL DEFAULT 'INR',
            gst_enabled INTEGER NOT NULL DEFAULT 1,
            chunk_size INTEGER NOT NULL DEFAULT 800,
            chunk_overlap INTEGER NOT NULL DEFAULT 150,
            top_k INTEGER NOT NULL DEFAULT 5,
            similarity_threshold REAL NOT NULL DEFAULT 0.35,
            confirmation_ttl_seconds INTEGER NOT NULL DEFAULT 300,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            color TEXT NOT NULL DEFAULT '#38BDF8',
            created_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(workspace_id, name),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            collection_id INTEGER,
            filename TEXT NOT NULL,
            original_filename TEXT NOT NULL,
            file_type TEXT NOT NULL,
            file_size INTEGER NOT NULL DEFAULT 0,
            file_hash TEXT,
            storage_path TEXT,
            status TEXT NOT NULL DEFAULT 'indexed' CHECK(status IN ('processing', 'indexed', 'failed')),
            error_message TEXT,
            chunks_count INTEGER NOT NULL DEFAULT 0,
            page_count INTEGER,
            version INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER,
            uploaded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            indexed_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE SET NULL,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_documents_ws_status ON documents(workspace_id, status);
        CREATE INDEX IF NOT EXISTS idx_documents_ws_col ON documents(workspace_id, collection_id);
        CREATE INDEX IF NOT EXISTS idx_documents_ws_hash ON documents(workspace_id, file_hash);

        CREATE TABLE IF NOT EXISTS document_jobs (
            id TEXT PRIMARY KEY,
            workspace_id INTEGER NOT NULL,
            document_id TEXT NOT NULL,
            job_type TEXT NOT NULL DEFAULT 'ingest' CHECK(job_type IN ('ingest', 'reindex')),
            status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued', 'running', 'completed', 'failed')),
            stage TEXT NOT NULL DEFAULT 'queued',
            progress INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_doc_jobs_ws_status ON document_jobs(workspace_id, status);

        CREATE TABLE IF NOT EXISTS action_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            conversation_id TEXT NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('approve_invoice', 'reject_invoice', 'delete_invoice', 'delete_document')),
            target_type TEXT NOT NULL CHECK(target_type IN ('invoice', 'document')),
            target_id TEXT NOT NULL,
            target_label TEXT NOT NULL,
            target_snapshot_hash TEXT NOT NULL,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'confirmed', 'cancelled', 'expired')),
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_action_conf_conv ON action_confirmations(conversation_id, status);
        CREATE INDEX IF NOT EXISTS idx_action_conf_ws_user ON action_confirmations(workspace_id, user_id, status);

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER,
            user_name TEXT,
            module TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            summary TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_audit_ws_created ON audit_logs(workspace_id, id DESC);
        """
    )

    # Safe additive columns on legacy `invoices`
    for col, col_def in (
        ("workspace_id", "INTEGER"),
        ("due_date", "TEXT"),
        ("billing_address", "TEXT"),
        ("shipping_address", "TEXT"),
        ("cgst_amount", "REAL"),
        ("sgst_amount", "REAL"),
        ("igst_amount", "REAL"),
        ("gst_rate", "REAL"),
        ("discount_amount", "REAL"),
        ("additional_charges", "REAL"),
        ("round_off", "REAL"),
        ("currency", "TEXT DEFAULT 'INR'"),
        ("category", "TEXT"),
        ("file_hash", "TEXT"),
        ("updated_at", "TEXT"),
        ("created_by", "INTEGER"),
        ("reviewed_by", "INTEGER"),
        ("reviewed_at", "TEXT"),
        ("file_path", "TEXT"),
        ("rejection_reason", "TEXT"),
    ):
        _add_column_if_missing(conn, "invoices", col, col_def)

    # Safe additive columns on legacy `conversations`
    for col, col_def in (
        ("workspace_id", "INTEGER"),
        ("user_id", "INTEGER"),
        ("title", "TEXT"),
        ("scope", "TEXT DEFAULT 'unified'"),
        ("collection_ids_json", "TEXT DEFAULT '[]'"),
        ("is_archived", "INTEGER DEFAULT 0"),
    ):
        _add_column_if_missing(conn, "conversations", col, col_def)

    # Safe additive columns on legacy `conversation_messages`
    for col, col_def in (
        ("sources_json", "TEXT"),
        ("invoice_refs_json", "TEXT"),
        ("feedback", "TEXT"),
        ("meta_json", "TEXT"),
    ):
        _add_column_if_missing(conn, "conversation_messages", col, col_def)

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_conv_messages_conv_id
            ON conversation_messages(conversation_id, id);
        CREATE INDEX IF NOT EXISTS idx_pending_conf_conv_status
            ON pending_confirmations(conversation_id, status);
        CREATE INDEX IF NOT EXISTS idx_invoices_ws_status
            ON invoices(workspace_id, status);
        CREATE INDEX IF NOT EXISTS idx_invoices_ws_date
            ON invoices(workspace_id, invoice_date);
        CREATE INDEX IF NOT EXISTS idx_invoices_ws_vendor
            ON invoices(workspace_id, vendor_name);
        CREATE INDEX IF NOT EXISTS idx_conversations_ws_updated
            ON conversations(workspace_id, updated_at DESC);
        """
    )

    # Seed Default Workspace (id=1) so all existing rows have a valid workspace owner
    now = _utc_now_iso()
    ws = conn.execute("SELECT id FROM workspaces WHERE slug = 'default'").fetchone()
    if ws is None:
        conn.execute(
            "INSERT INTO workspaces (name, slug, currency, created_at) VALUES (?, ?, ?, ?)",
            ("Default Workspace", "default", "INR", now),
        )
        ws_id = int(conn.execute("SELECT id FROM workspaces WHERE slug = 'default'").fetchone()["id"])
    else:
        ws_id = int(ws["id"])

    conn.execute(
        """
        INSERT OR IGNORE INTO workspace_settings (workspace_id, company_name, default_currency, updated_at)
        VALUES (?, 'Default Workspace', 'INR', ?)
        """,
        (ws_id, now),
    )

    # Seed default General collection inside Default Workspace
    conn.execute(
        """
        INSERT OR IGNORE INTO collections (workspace_id, name, description, color, created_at, updated_at)
        VALUES (?, 'General', 'Imported and general organizational documents.', '#38BDF8', ?, ?)
        """,
        (ws_id, now, now),
    )

    # Backfill existing invoices & conversations into Default Workspace without modifying content
    conn.execute("UPDATE invoices SET workspace_id = ? WHERE workspace_id IS NULL", (ws_id,))
    conn.execute("UPDATE invoices SET currency = 'INR' WHERE currency IS NULL OR currency = ''")
    conn.execute("UPDATE invoices SET updated_at = created_at WHERE updated_at IS NULL")
    conn.execute("UPDATE conversations SET workspace_id = ? WHERE workspace_id IS NULL", (ws_id,))
    conn.execute("UPDATE conversations SET scope = 'unified' WHERE scope IS NULL OR scope = ''")
    conn.execute("UPDATE conversations SET is_archived = 0 WHERE is_archived IS NULL")
    conn.execute(
        """
        UPDATE conversations
        SET title = 'Imported Invoice Chat ' || substr(conversation_id, 1, 8)
        WHERE title IS NULL OR TRIM(title) = ''
        """
    )


def _apply_v2_invoice_items_and_indexes(conn: sqlite3.Connection) -> None:
    """Add optional tax metadata columns to invoice_items safely."""
    for col, col_def in (
        ("gst_rate", "REAL"),
        ("tax_amount", "REAL"),
    ):
        _add_column_if_missing(conn, "invoice_items", col, col_def)


def _apply_v3_ecosystem_expansion(conn: sqlite3.Connection) -> None:
    """Add all tables & additive columns for NEXUS AI Business Intelligence Ecosystem."""
    import re as _re

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS vendors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            gstin TEXT,
            email TEXT,
            phone TEXT,
            address TEXT,
            website TEXT,
            category TEXT,
            payment_terms_days INTEGER DEFAULT 30,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'inactive', 'flagged')),
            notes TEXT NOT NULL DEFAULT '',
            performance_score REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(workspace_id, normalized_name),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_vendors_ws_gstin ON vendors(workspace_id, gstin);

        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            category TEXT,
            period TEXT NOT NULL DEFAULT 'monthly' CHECK(period IN ('monthly', 'quarterly', 'yearly')),
            year INTEGER NOT NULL,
            month INTEGER,
            limit_amount REAL NOT NULL,
            alert_threshold_pct REAL NOT NULL DEFAULT 80.0,
            notes TEXT NOT NULL DEFAULT '',
            created_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_budgets_ws_period ON budgets(workspace_id, year, month);

        CREATE TABLE IF NOT EXISTS document_relationships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            source_doc_id TEXT NOT NULL,
            target_doc_id TEXT NOT NULL,
            relation_type TEXT NOT NULL DEFAULT 'related' CHECK(relation_type IN ('related', 'supersedes', 'references', 'appendix')),
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(workspace_id, source_doc_id, target_doc_id, relation_type),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (source_doc_id) REFERENCES documents(id) ON DELETE CASCADE,
            FOREIGN KEY (target_doc_id) REFERENCES documents(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS workflow_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            trigger_event TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            config_json TEXT NOT NULL DEFAULT '{}',
            created_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS workflow_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            template_id INTEGER,
            trigger_event TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            status TEXT NOT NULL DEFAULT 'completed' CHECK(status IN ('completed', 'pending_approval', 'failed')),
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (template_id) REFERENCES workflow_templates(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo', 'in_progress', 'review', 'done', 'cancelled')),
            priority TEXT NOT NULL DEFAULT 'medium' CHECK(priority IN ('low', 'medium', 'high', 'critical')),
            assigned_to INTEGER,
            created_by INTEGER,
            due_date TEXT,
            entity_type TEXT,
            entity_id TEXT,
            workflow_run_id INTEGER,
            tags_json TEXT NOT NULL DEFAULT '[]',
            ai_suggested INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (assigned_to) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY (workflow_run_id) REFERENCES workflow_runs(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tasks_ws_status ON tasks(workspace_id, status);
        CREATE INDEX IF NOT EXISTS idx_tasks_ws_due ON tasks(workspace_id, due_date);

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER,
            category TEXT NOT NULL DEFAULT 'system' CHECK(category IN ('invoice', 'document', 'workflow', 'risk', 'email', 'meeting', 'system')),
            severity TEXT NOT NULL DEFAULT 'info' CHECK(severity IN ('info', 'warning', 'critical')),
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            read_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_notif_ws_read ON notifications(workspace_id, is_read, id DESC);

        CREATE TABLE IF NOT EXISTS notification_preferences (
            user_id INTEGER NOT NULL,
            workspace_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            in_app_enabled INTEGER NOT NULL DEFAULT 1,
            email_enabled INTEGER NOT NULL DEFAULT 0,
            min_severity TEXT NOT NULL DEFAULT 'info',
            PRIMARY KEY (user_id, workspace_id, category),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS notification_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            event_type TEXT NOT NULL,
            category TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'info',
            target_role TEXT NOT NULL DEFAULT 'Manager',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS risk_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            severity TEXT NOT NULL CHECK(severity IN ('low', 'medium', 'high', 'critical')),
            status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'reviewed', 'dismissed', 'resolved')),
            title TEXT NOT NULL,
            reason TEXT NOT NULL,
            recommendation TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            fingerprint TEXT NOT NULL,
            evidence_json TEXT NOT NULL DEFAULT '{}',
            detected_at TEXT NOT NULL,
            resolved_by INTEGER,
            resolved_at TEXT,
            UNIQUE(workspace_id, fingerprint),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (resolved_by) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_risk_ws_status ON risk_alerts(workspace_id, status, severity);

        CREATE TABLE IF NOT EXISTS saved_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            report_type TEXT NOT NULL,
            config_json TEXT NOT NULL DEFAULT '{}',
            ai_summary TEXT,
            metrics_json TEXT NOT NULL DEFAULT '{}',
            created_by INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS email_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            provider TEXT NOT NULL CHECK(provider IN ('imap', 'gmail', 'outlook')),
            email_address TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            host TEXT,
            port INTEGER DEFAULT 993,
            username TEXT,
            secret_env_key TEXT,
            status TEXT NOT NULL DEFAULT 'authorized_manual' CHECK(status IN ('connected', 'authorized_manual', 'disconnected')),
            last_synced_at TEXT,
            created_by INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            account_id INTEGER,
            thread_id TEXT NOT NULL,
            message_id_header TEXT,
            direction TEXT NOT NULL DEFAULT 'inbound' CHECK(direction IN ('inbound', 'outbound', 'draft')),
            sender_name TEXT,
            sender_email TEXT,
            recipients_json TEXT NOT NULL DEFAULT '[]',
            subject TEXT NOT NULL,
            body_text TEXT NOT NULL,
            received_at TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'general',
            status TEXT NOT NULL DEFAULT 'unread' CHECK(status IN ('unread', 'read', 'needs_reply', 'replied', 'archived')),
            due_date TEXT,
            extracted_json TEXT NOT NULL DEFAULT '{}',
            ai_summary TEXT,
            draft_reply TEXT,
            linked_vendor_id INTEGER,
            linked_invoice_id INTEGER,
            is_sent INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (account_id) REFERENCES email_accounts(id) ON DELETE SET NULL,
            FOREIGN KEY (linked_vendor_id) REFERENCES vendors(id) ON DELETE SET NULL,
            FOREIGN KEY (linked_invoice_id) REFERENCES invoices(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_emails_ws_thread ON emails(workspace_id, thread_id);
        CREATE INDEX IF NOT EXISTS idx_emails_ws_cat ON emails(workspace_id, category, status);

        CREATE TABLE IF NOT EXISTS meetings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            meeting_date TEXT,
            duration_seconds INTEGER,
            participants_json TEXT NOT NULL DEFAULT '[]',
            recording_path TEXT,
            recording_mime TEXT,
            transcript_text TEXT NOT NULL DEFAULT '',
            segments_json TEXT NOT NULL DEFAULT '[]',
            summary TEXT,
            decisions_json TEXT NOT NULL DEFAULT '[]',
            action_items_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'uploaded' CHECK(status IN ('uploaded', 'transcribing', 'processed', 'failed')),
            error_message TEXT,
            published_doc_id TEXT,
            created_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_meetings_ws_date ON meetings(workspace_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS search_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            query TEXT NOT NULL,
            result_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_search_hist_ws_user ON search_history(workspace_id, user_id, id DESC);

        CREATE TABLE IF NOT EXISTS integrations_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            provider TEXT NOT NULL,
            is_enabled INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'not_configured',
            updated_at TEXT NOT NULL,
            UNIQUE(workspace_id, provider),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS external_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            target_label TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'confirmed', 'cancelled', 'expired')),
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )

    # Additive columns on existing tables
    _add_column_if_missing(conn, "invoices", "vendor_id", "INTEGER")
    for col, col_def in (
        ("doc_type", "TEXT"),
        ("tags_json", "TEXT DEFAULT '[]'"),
        ("summary", "TEXT"),
        ("important_dates_json", "TEXT DEFAULT '[]'"),
        ("obligations_json", "TEXT DEFAULT '[]'"),
        ("missing_info_json", "TEXT DEFAULT '[]'"),
        ("expires_at", "TEXT"),
        ("parent_document_id", "TEXT"),
        ("extracted_metadata_json", "TEXT DEFAULT '{}'"),
        ("content_preview", "TEXT"),
    ):
        _add_column_if_missing(conn, "documents", col, col_def)

    # Backfill vendors table cleanly from existing invoices (preserves all 20 real vendors!)
    now = _utc_now_iso()
    inv_rows = conn.execute(
        "SELECT id, workspace_id, vendor_name, gstin, category, billing_address FROM invoices WHERE vendor_name IS NOT NULL AND TRIM(vendor_name) != ''"
    ).fetchall()
    for r in inv_rows:
        ws_id = int(r["workspace_id"] or 1)
        vname = str(r["vendor_name"]).strip()
        norm = _re.sub(r"[^a-z0-9]+", " ", vname.lower()).strip()
        if not norm:
            continue
        existing = conn.execute(
            "SELECT id, gstin FROM vendors WHERE workspace_id = ? AND normalized_name = ?",
            (ws_id, norm),
        ).fetchone()
        if existing is None:
            cur = conn.execute(
                """
                INSERT INTO vendors (
                    workspace_id, name, normalized_name, gstin, category, status, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'active', '', ?, ?)
                """,
                (ws_id, vname, norm, r["gstin"], r["category"], now, now),
            )
            vid = int(cur.lastrowid)
        else:
            vid = int(existing["id"])
            if not existing["gstin"] and r["gstin"]:
                conn.execute("UPDATE vendors SET gstin = ?, updated_at = ? WHERE id = ?", (r["gstin"], now, vid))
        conn.execute("UPDATE invoices SET vendor_id = ? WHERE id = ?", (vid, int(r["id"])))

    # Seed default workflow templates & notification rules for every existing workspace
    workspaces = conn.execute("SELECT id FROM workspaces").fetchall()
    default_workflows = [
        ("Invoice Upload Review", "Auto-create a review task whenever a new invoice is uploaded.", "invoice.uploaded", '{"priority":"medium","task_title":"Review uploaded invoice {label}","due_days":3}'),
        ("Validation Failure Escalation", "Create a high-priority task when an invoice fails deterministic validation.", "invoice.validation_failed", '{"priority":"high","task_title":"Resolve validation errors on {label}","due_days":1}'),
        ("Document Expiration Reminder", "Create a renewal review task when a document nears expiration.", "document.expiring", '{"priority":"high","task_title":"Review expiring document {label}","due_days":7}'),
        ("Invoice Approved Archive", "Close matching review tasks and log approval outcome.", "invoice.approved", '{"complete_linked_tasks":true}'),
    ]
    default_rules = [
        ("Invoice Approvals", "invoice.approved", "invoice", "info", "Member"),
        ("Validation Failures", "invoice.validation_failed", "risk", "warning", "Manager"),
        ("Document Processing Failures", "document.failed", "document", "warning", "Manager"),
        ("Expiring Documents", "document.expiring", "document", "warning", "Manager"),
        ("Risk & Anomaly Alerts", "risk.detected", "risk", "critical", "Manager"),
    ]
    for ws in workspaces:
        ws_id = int(ws["id"])
        existing_wf = conn.execute("SELECT COUNT(*) AS c FROM workflow_templates WHERE workspace_id = ?", (ws_id,)).fetchone()["c"]
        if existing_wf == 0:
            for name, desc, trig, cfg in default_workflows:
                conn.execute(
                    """
                    INSERT INTO workflow_templates (workspace_id, name, description, trigger_event, is_active, config_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (ws_id, name, desc, trig, cfg, now, now),
                )
        existing_nr = conn.execute("SELECT COUNT(*) AS c FROM notification_rules WHERE workspace_id = ?", (ws_id,)).fetchone()["c"]
        if existing_nr == 0:
            for name, ev_t, cat, sev, role in default_rules:
                conn.execute(
                    """
                    INSERT INTO notification_rules (workspace_id, name, event_type, category, severity, target_role, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (ws_id, name, ev_t, cat, sev, role, now),
                )


MIGRATIONS = [
    (1, "unified_nexus_schema", _apply_v1_unified_schema),
    (2, "invoice_item_tax_columns", _apply_v2_invoice_items_and_indexes),
    (3, "ecosystem_expansion", _apply_v3_ecosystem_expansion),
]


def run_migrations(
    db_path: Path | None = None,
    backup_dir: Path | None = None,
    auto_backup: bool = True,
) -> list[int]:
    """Run all unapplied schema migrations safely with automatic pre-migration backup."""
    from app.core.config import get_settings

    settings = get_settings()
    target_db = db_path or settings.db_full_path
    target_backup_dir = backup_dir or settings.backup_dir_path

    applied_now: list[int] = []

    # Check if DB has existing data and needs migration before taking backup
    needs_backup = False
    if auto_backup and target_db.exists() and target_db.stat().st_size > 0:
        check_conn = get_connection(target_db)
        try:
            if not _table_exists(check_conn, "schema_migrations"):
                needs_backup = _table_exists(check_conn, "invoices")
            else:
                done = {
                    int(r["version"])
                    for r in check_conn.execute("SELECT version FROM schema_migrations").fetchall()
                }
                needs_backup = any(v not in done for v, _, _ in MIGRATIONS)
        finally:
            check_conn.close()

    if needs_backup:
        backup_sqlite_db(target_db, target_backup_dir, reason="pre_migration")

    conn = get_connection(target_db)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        conn.commit()

        existing_versions = {
            int(row["version"])
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }

        for version, name, fn in MIGRATIONS:
            if version in existing_versions:
                continue
            logger.info("Applying migration v%s: %s", version, name)
            fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, _utc_now_iso()),
            )
            conn.commit()
            applied_now.append(version)

        return applied_now
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
