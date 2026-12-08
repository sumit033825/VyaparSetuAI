# VyaparSetu AI

Agentic AI-powered Invoice Intelligence and Reconciliation Platform for Indian SMEs.

## Current Status: Phase 2 Enhanced (Multi-Document Invoice Intelligence & Signed Reconciliation)

Implemented:
- **Phase 1**: FastAPI + Pydantic v2 backend, **SQLAlchemy 2.0 Async** + **`asyncpg`** (Supabase Session Pooler port `5432` with TLS CA verification), Alembic migrations with RLS, synthetic demo seed, Dashboard & Read APIs, dark-theme React UI
- **Phase 2 & Multi-Document Enhancement**:
  - Secure upload (`PDF`, `PNG`, `JPG`, `JPEG`, max `10 MB`, magic-byte validation, SHA-256 file-level deduplication with `409 Conflict` & audit logging)
  - **Parent-Child Batch Architecture**: `document_batches` (parent PDF/upload) → `invoices` (1..N independently detected financial documents: `TAX_INVOICE`, `CREDIT_NOTE`, `DEBIT_NOTE`, `UNKNOWN`)
  - Page-by-page boundary detection & continuation-page grouping (prevents cross-page contamination while grouping multi-page documents)
  - Digital PDF text extraction via **PyMuPDF** (`fitz`) and scanned PDF/image OCR via **Tesseract OCR** (`pytesseract` + `Pillow`)
  - Signed financial reconciliation (`Taxable Subtotal + GST + Shipping + Exchange + Other Charges - Discounts = Reconciled Total`), keeping extracted Grand Total separate from Reconciled Total
  - Privacy-aware masking (`mask_sensitive_text` for phone numbers, IMEI/serial numbers, PAN, and emails)
  - Upgraded Invoices UI with Document Batch View, Individual Document View, Document Detail Panel, `Reprocess Batch`, `Reprocess Document`, `View Original PDF`, and `Confirm Human Review`

### Phase 2 API Endpoints
- `POST /api/v1/invoices/upload` — Upload PDF/image, split multi-document PDFs into batch + child documents
- `GET /api/v1/invoices` / `GET /api/v1/invoices/{invoice_id}` / `GET /api/v1/invoices/{invoice_id}/status`
- `POST /api/v1/invoices/{invoice_id}/reprocess`
- `GET /api/v1/document-batches` / `GET /api/v1/document-batches/{batch_id}/documents`
- `GET /api/v1/document-batches/{batch_id}/file` / `POST /api/v1/document-batches/{batch_id}/reprocess`
- `GET /api/v1/documents/{document_id}` / `POST /api/v1/documents/{document_id}/reprocess` / `POST /api/v1/documents/{document_id}/confirm`

Not yet implemented (planned for Phases 3–4):
- Phase 3: Superlinked SIE (`sie-sdk`) embedding generation & reranking + PostgreSQL candidate retrieval
- Phase 4: Grounded Investigation Agent, vendor clarification email drafting, and HITL approval execution

## Security & Row Level Security (RLS)

- RLS is enabled on all six tables (`vendors`, `purchase_orders`, `invoices`, `investigation_reports`, `approval_requests`, `audit_logs`) with **no permissive public (`anon`/`authenticated`) policies**.
- The FastAPI backend connects server-side using `DATABASE_URL` (the trusted backend database role with elevated privileges). Never expose `DATABASE_URL` or any Supabase `service_role` key to the frontend.

## Prerequisites

- **Python** 3.11+
- **Node.js** 18+ (npm)
- **Supabase PostgreSQL** project (Session Pooler connection string on port `5432`)

### Phase 2 OCR System Dependencies (Windows)
Digital text-based PDFs work out of the box with PyMuPDF. For **scanned PDFs and images (PNG/JPG/JPEG)**, install:
1. **Tesseract OCR**:
   - Install from the UB Mannheim Tesseract Windows installer (`tesseract-ocr-w64-setup-*.exe`).
   - Add `C:\Program Files\Tesseract-OCR` to your Windows `PATH`, **or** set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `.env`.
2. **Poppler for Windows (Optional)**:
   - PyMuPDF handles PDF page rasterization natively; if you also configure external tools requiring Poppler, add its `bin\` directory to `PATH` or set `POPPLER_PATH` in `.env`.

### Phase 2 Environment Variables (`.env`)
- `MAX_UPLOAD_SIZE_MB=10` — Maximum allowed upload size in megabytes
- `UPLOAD_DIR=uploads` — Local storage directory resolved under `backend/` (never inside `frontend/`)
- `GST_ROUNDING_TOLERANCE=2.0` — Allowed INR rounding difference when checking tax & grand totals
- `TESSERACT_CMD=` — Optional explicit path to `tesseract.exe`
- `POPPLER_PATH=` — Optional explicit path to Poppler `bin/`

## Local Setup (PowerShell)

1. Copy `.env.example` to `.env` and set `DATABASE_URL` (Supabase Session Pooler on port `5432`) and `DB_SSL_CA_FILE=backend/certs/prod-ca-2021.crt`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Backend setup & database migration:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python -m alembic upgrade head
   python -m uvicorn app.main:app --reload --port 8000
   ```
3. Frontend setup (in a new terminal):
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

### Testing Invoice Upload
1. Open `http://localhost:5173/invoices`.
2. Drag and drop a `.pdf`, `.png`, `.jpg`, or `.jpeg` invoice (under 10 MB).
3. Inspect extracted fields, confidence score, validation warnings, duplicate alerts, and `needs_review` status in the invoice detail panel.
