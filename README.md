# NEXUS AI — Unified AI Business Workspace

**NEXUS AI** unifies `AI-Invoice-Reader` and `knowledge-assistant` into one production-grade, workspace-isolated platform combining deterministic GST invoice intelligence with source-cited RAG knowledge management and a unified Gemini tool-calling assistant.

Both original repositories remain intact and untouched. By default, NEXUS AI safely backs up and additively migrates `AI-Invoice-Reader/invoices.db` and reuses existing `AI-Invoice-Reader/uploads/`, `knowledge-assistant/backend/data/chroma_db/`, and `knowledge-assistant/backend/data/uploads/` without losing or duplicating records.

---

## 1. Architecture

```text
nexus-ai/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── deps.py               # Shared service DI providers
│   │   │   ├── legacy.py             # Authenticated backward-compatible route aliases
│   │   │   └── v1/                   # auth, overview, invoices, analytics, exports,
│   │   │                             # knowledge, collections, assistant, admin, health
│   │   ├── core/                     # config, scrypt+session security, RBAC, rate limit, logging
│   │   ├── database/                 # connection (WAL + FK), backup-first migrations, repositories
│   │   ├── schemas/                  # Pydantic v2 contracts
│   │   ├── services/
│   │   │   ├── invoice/              # Gemini multimodal extractor, normalizer, validator, Excel
│   │   │   ├── knowledge/            # PDF/DOCX/TXT/CSV/XLSX extractor, chunker, embeddings,
│   │   │   │                         # scoped ChromaDB, RAG pipeline, background job worker
│   │   │   ├── ai/                   # Unified Gemini tool orchestrator, prompts, invoice & kb tools
│   │   │   └── analytics/            # Decimal financial analytics & executive overview
│   │   └── main.py
│   ├── tests/                        # Automated pytest suite
│   ├── .env.example
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                         # Vite + React 19 + TypeScript + Tailwind v4 + Framer Motion + Recharts
│   ├── src/
│   │   ├── components/               # AmbientCanvas, AssistantPanel, CitationDrawer,
│   │   │                             # CommandPalette, InvoiceDetailModal, UI Primitives
│   │   ├── pages/                    # Auth, Overview, Invoices, Upload, Analytics, Exports,
│   │   │                             # Knowledge Dashboard, Documents, Collections, Chat History,
│   │   │                             # Team & Members, Activity Logs, Settings
│   │   ├── lib/                      # Typed API client & formatting helpers
│   │   └── types/                    # TypeScript interfaces
│   └── Dockerfile
├── backups/                          # Automatic pre-migration SQLite backups
└── docker-compose.yml
```

---

## 2. Installation & Setup

### Backend (Python 3.11+)

```powershell
cd nexus-ai/backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` and a strong random `SESSION_SECRET` in `nexus-ai/backend/.env`.

### Frontend (Node 22+)

```powershell
cd nexus-ai/frontend
npm install
```

---

## 3. Running Locally

### Start Backend

```powershell
cd nexus-ai/backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

On first startup:
1. Creates an automatic online SQLite backup inside `nexus-ai/backups/`.
2. Runs idempotent additive migrations (`schema_migrations` tracks applied versions).
3. Syncs existing ChromaDB vectors into SQLite `documents` metadata (zero re-embedding).

### Start Frontend

```powershell
cd nexus-ai/frontend
npm run dev
```

Open `http://localhost:5173`. On first visit, the **Create Admin Account** screen initializes your Admin user and assigns all migrated Default Workspace invoices and documents to your account.

---

## 4. Environment Variables

See `backend/.env.example`:

- `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_INVOICE_MODEL`, `GEMINI_EMBEDDING_MODEL`
- `SESSION_SECRET`, `SESSION_TTL_HOURS`, `COOKIE_SECURE`, `ALLOW_PUBLIC_REGISTRATION`
- `DATABASE_PATH`, `BACKUP_DIR`, `INVOICE_UPLOAD_DIR`, `KNOWLEDGE_UPLOAD_DIR`, `CHROMA_DB_DIR`
- `CHUNK_SIZE`, `CHUNK_OVERLAP`, `TOP_K`, `SIMILARITY_THRESHOLD`
- `CONFIRMATION_TTL_SECONDS`, `CORS_ORIGINS`

---

## 5. Running Tests & Production Build

```powershell
# Backend pytest suite
cd nexus-ai/backend
.\.venv\Scripts\pytest.exe tests -v

# Frontend TypeScript check + production bundle
cd nexus-ai/frontend
npm run build
```

---

## 6. Key API Routes (`/api/v1`)

| Module | Endpoints |
| :--- | :--- |
| Health | `GET /api/v1/health` |
| Auth | `GET /auth/status`, `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/switch-workspace`, `POST /auth/workspaces` |
| Overview | `GET /overview` |
| Invoices | `GET /invoices`, `GET /invoices/facets`, `POST /invoices/upload`, `POST /invoices/upload/batch`, `POST /invoices/bulk-action`, `GET/PATCH/DELETE /invoices/{id}`, `GET /invoices/{id}/file`, `GET /invoices/{id}/activity`, `POST /invoices/{id}/decision` |
| Analytics & Exports | `GET /analytics/invoices`, `GET /exports/excel?report_type=all\|filtered\|approved\|vendor\|monthly\|gst` |
| Knowledge | `GET /knowledge/documents`, `POST /knowledge/documents/upload`, `GET/PATCH/DELETE /knowledge/documents/{id}`, `GET /knowledge/documents/{id}/chunks`, `GET /knowledge/documents/{id}/file`, `POST /knowledge/documents/{id}/reindex`, `GET /knowledge/jobs`, `POST /knowledge/ask`, `POST /knowledge/ask/stream` |
| Collections | `GET/POST /collections`, `PATCH/DELETE /collections/{id}` |
| Unified AI | `POST /assistant/chat`, `POST /assistant/chat/stream`, `GET /assistant/conversations`, `GET/PATCH/DELETE /assistant/conversations/{id}`, `POST /assistant/confirmations/{id}/resolve`, `POST /assistant/messages/{id}/feedback` |
| Admin | `GET/POST /admin/members`, `PATCH/DELETE /admin/members/{user_id}`, `GET /admin/activity`, `GET/PATCH /admin/settings` |

Authenticated backward-compatible aliases are also mounted at `/invoices`, `/upload`, `/upload/batch`, `/export/excel`, `/chat`, `/upload-doc`, `/documents`, `/ask`, and `/ask/stream`.

---

## 7. Security & Reliability Notes

- Passwords hashed with salted stdlib **`scrypt`**; sessions use opaque CSPRNG tokens stored only as **SHA-256 hashes** in SQLite (`sessions` table) with instant logout revocation.
- RBAC enforced server-side (`Member < Manager < Admin`) and every DB/vector query is filtered by `workspace_id`.
- Uploaded documents and invoices are treated as **untrusted data** inside `<DOCUMENT_CONTEXT>` delimiters; prompt-injection patterns are refused prior to tool dispatch.
- Consequential AI actions (`approve_invoice`, `reject_invoice`, `delete_invoice`, `delete_document`) require explicit confirmation and verify a **SHA-256 target snapshot hash** (TOCTOU protection) plus TTL expiration before executing.
- Never commit `.env` files. *(Security note: rotate any API key previously committed in legacy `knowledge-assistant/backend/.env.example`.)*
- To back up production state, copy the SQLite backup generated via SQLite's online backup API alongside `CHROMA_DB_DIR` and both upload directories.
