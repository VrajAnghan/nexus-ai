"""Shared pytest fixtures for NEXUS AI backend tests."""

from decimal import Decimal
import math
from pathlib import Path
import sys
from typing import List

from fastapi.testclient import TestClient
import pymupdf as fitz
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.deps import get_embedding_service, get_orchestrator, get_rag_pipeline, get_vector_store
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.database.connection import get_connection, get_db
from app.database.migrations import run_migrations
from app.database.repositories.invoices import save_invoice
from app.main import create_app
from app.schemas.invoice import NormalizedInvoice, NormalizedItem, ValidationResult
from app.services.ai.orchestrator import UnifiedAIOrchestrator
from app.services.knowledge.rag_pipeline import NOT_AVAILABLE_MESSAGE, RAGPipeline
from app.services.knowledge.vector_store import VectorStore


class DeterministicEmbeddingService:
    VOCAB = [
        "travel", "reimbursement", "limit", "hotel", "flight", "leave", "annual",
        "policy", "expense", "days", "stationery", "invoice", "receipt", "approval",
        "remote", "vpn", "security", "onboarding", "budget", "gst",
    ]

    def _embed(self, text: str) -> List[float]:
        low = text.lower()
        vec = [float(low.count(w)) for w in self.VOCAB]
        norm = math.sqrt(sum(x * x for x in vec))
        if norm == 0.0:
            return [0.0] * (len(self.VOCAB) - 1) + [1e-6]
        return [x / norm for x in vec]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, query: str) -> List[float]:
        return self._embed(query)


class StubResp:
    def __init__(self, text: str):
        self.text = text
        self.usage_metadata = None


class StubModels:
    def generate_content(self, model: str, contents, config=None):
        blob = str(contents).lower()
        if "reimbursement" in blob and "5000" in blob:
            return StubResp("Employee travel reimbursement limit is ₹5,000 per day (Source: travel_policy.txt).")
        if "annual leave" in blob and "20 days" in blob:
            return StubResp("Employees receive 20 days of annual leave (Source: policy.pdf, Page 1).")
        return StubResp(NOT_AVAILABLE_MESSAGE)


class StubClient:
    def __init__(self):
        self.models = StubModels()


@pytest.fixture()
def nexus_env(tmp_path: Path):
    rate_limiter.reset()
    db_file = tmp_path / "nexus_test.db"
    inv_dir = tmp_path / "inv_uploads"
    kb_dir = tmp_path / "kb_uploads"
    chroma_dir = tmp_path / "chroma_db"
    backup_dir = tmp_path / "backups"
    for d in (inv_dir, kb_dir, chroma_dir, backup_dir):
        d.mkdir(parents=True, exist_ok=True)

    run_migrations(db_path=db_file, backup_dir=backup_dir, auto_backup=False)

    cfg = Settings(
        DATABASE_PATH=str(db_file),
        BACKUP_DIR=str(backup_dir),
        INVOICE_UPLOAD_DIR=str(inv_dir),
        KNOWLEDGE_UPLOAD_DIR=str(kb_dir),
        CHROMA_DB_DIR=str(chroma_dir),
        CHROMA_COLLECTION_NAME=f"nexus_test_{tmp_path.name[-8:]}",
        GEMINI_API_KEY="test-key-fake",
        SIMILARITY_THRESHOLD=0.2,
        ALLOW_PUBLIC_REGISTRATION=True,
        RATE_LIMIT_AUTH_PER_MIN=200,
        RATE_LIMIT_API_PER_MIN=2000,
        RATE_LIMIT_AI_PER_MIN=200,
    )

    def _override_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    vs = VectorStore(settings=cfg)
    emb = DeterministicEmbeddingService()
    rag = RAGPipeline(embedding_service=emb, vector_store=vs, settings=cfg)
    rag._client = StubClient()
    orch = UnifiedAIOrchestrator(vector_store=vs, rag_pipeline=rag, settings=cfg)

    app = create_app(skip_bootstrap=True)
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_vector_store] = lambda: vs
    app.dependency_overrides[get_embedding_service] = lambda: emb
    app.dependency_overrides[get_rag_pipeline] = lambda: rag
    app.dependency_overrides[get_orchestrator] = lambda: orch

    with TestClient(app) as client:
        yield client, db_file, cfg, vs, orch

    app.dependency_overrides.clear()


def register_user(client: TestClient, email: str, name: str, password: str = "StrongPass123!", ws: str | None = None):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": password, "workspace_name": ws},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    return data["token"], data["user"]


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def seed_invoice(db_file: Path, workspace_id: int = 1, vendor: str = "ABC Traders", inv_no: str = "ABC-001", date_str: str = "2026-11-10", subtotal: str = "10000.00", gst: str = "1800.00", total: str = "11800.00", status: str = "Needs Review", errors: list[str] | None = None, item_name: str = "A4 Printing Paper", category: str = "Stationery"):
    conn = get_connection(db_file)
    try:
        rec = save_invoice(
            conn,
            workspace_id=workspace_id,
            invoice=NormalizedInvoice(
                vendor_name=vendor,
                invoice_number=inv_no,
                invoice_date=date_str,
                raw_invoice_date=date_str,
                gstin="27AAPFU0939F1ZV",
                category=category,
                subtotal=Decimal(subtotal),
                gst_amount=Decimal(gst),
                cgst_amount=(Decimal(gst) / 2),
                sgst_amount=(Decimal(gst) / 2),
                total_amount=Decimal(total),
                items=[NormalizedItem(item_name=item_name, quantity=Decimal("1"), unit_price=Decimal(subtotal), item_amount=Decimal(subtotal))],
            ),
            validation=ValidationResult(
                status=status,
                validation_errors=errors or [],
                date_valid=True,
                total_valid=True,
                gstin_structurally_valid=True,
            ),
        )
        return rec
    finally:
        conn.close()


def make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    b = doc.tobytes()
    doc.close()
    return b
