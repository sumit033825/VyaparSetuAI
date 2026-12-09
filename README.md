# 🚀 VyaparSetu AI
### Agentic AI-Powered Invoice Intelligence & Automated Reconciliation Platform

**VyaparSetu AI** is an intelligent invoice management and reconciliation platform designed to help businesses automate financial workflows, detect discrepancies, manage vendors, and make informed decisions through AI-powered investigation.

It connects purchase orders, goods receipt notes, and invoices to simplify three-way matching and improve financial transparency.

---

## 🌟 Key Features

### 📊 1. Intelligent Dashboard
- Centralized financial overview.
- Invoice and outstanding amount tracking.
- Vendor and reconciliation insights.
- Flagged transactions and pending actions.

### 🧾 2. Invoice Management
- Invoice processing and tracking.
- Invoice-to-purchase-order matching.
- Discrepancy identification.
- Invoice status monitoring.

### 🔄 3. Three-Way Reconciliation
- Purchase Order (PO) verification.
- Goods Receipt Note (GRN) verification.
- Invoice validation.
- Detection of missing records, vendor mismatches, and quantity or amount discrepancies.

### 🤖 4. AI-Powered Investigation
- Automated investigation of financial discrepancies.
- Evidence-based investigation reports.
- Confidence-based findings.
- Deterministic fallback when live LLM services are unavailable.

### 🏢 5. Vendor Intelligence
- Vendor management.
- Vendor risk evaluation.
- Vendor performance insights.

### 👥 6. Workspace & Team Management
- Multi-tenant workspace architecture.
- User authentication and role-based access.
- Workspace invitations.
- Workspace-level data isolation.

### ✅ 7. Human-in-the-Loop Approvals
- Approval request management.
- Approve or reject workflows.
- Role-based authorization.

### 📈 8. Financial Intelligence & Reports
- Financial performance summaries.
- Invoice and vendor reports.
- Approval and audit reports.
- CSV and PDF exports.

---

## 🛠️ Tech Stack

| Layer | Technologies |
|---|---|
| Frontend | React.js, Vite, Tailwind CSS |
| Backend | Python, FastAPI |
| Database | Supabase PostgreSQL |
| Vector Search | pgvector |
| ORM | SQLAlchemy |
| Authentication | Supabase Auth, JWT |
| Database Migrations | Alembic |
| AI Integration | OpenAI API (optional) |
| Testing | Pytest |
| Version Control | Git & GitHub |

---

## 🏗️ Project Architecture

```text
VyaparSetuAI/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   ├── core/
│   │   ├── db/
│   │   ├── seed/
│   │   └── services/
│   ├── alembic/
│   ├── scripts/
│   ├── tests/
│   └── pyproject.toml
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── context/
│   │   ├── lib/
│   │   └── pages/
│   ├── package.json
│   └── vite.config.js
│
├── docs/
├── .env.example
├── .env.staging.example
└── .gitignore
```

---

## ⚙️ Getting Started

### Prerequisites

Make sure you have installed:

- Python 3.12+
- Node.js and npm
- Git
- Supabase account and PostgreSQL database

### 1. Clone the Repository

```bash
git clone https://github.com/sumit033825/VyaparSetuAI.git
cd VyaparSetuAI
```

### 2. Backend Setup

```powershell
cd backend

python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

pip install -e .
```

Configure the required environment variables using the root `.env.example` and the staging template `.env.staging.example`.

Create your local `.env.staging` configuration with your own staging database and Supabase credentials.

Never commit actual credentials or secret keys.

Run the backend:

```powershell
$env:VYAPARSETU_ENV_FILE=".env.staging"

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Backend API documentation:

http://127.0.0.1:8000/docs

### 3. Frontend Setup

Open another terminal:

```powershell
cd frontend
npm install
```

Create a local `.env.local` file with the frontend Supabase configuration:

```env
VITE_SUPABASE_URL=your_supabase_url
VITE_SUPABASE_ANON_KEY=your_publishable_or_anon_key
```

Run the frontend:

```bash
npm run dev
```

Frontend:

http://127.0.0.1:5173

---

## 🔐 Security

Security and workspace isolation are important parts of VyaparSetu AI.

- JWT-based authentication.
- Role-based authorization.
- Workspace-level data isolation.
- PostgreSQL Row-Level Security (RLS).
- Restricted database runtime role.
- Environment-based configuration.
- Secure handling of application credentials.

**Important:** Never expose database passwords, Supabase service-role keys, JWT secrets, or LLM API keys in the frontend or GitHub repository.

Database migrations should be reviewed and applied only to the intended environment.

---

## 🧪 Testing

Backend test suite:

```powershell
cd backend
python -m pytest -v
```

Frontend production build:

```powershell
cd frontend
npm run build
```

The project has undergone backend testing, staging database integration checks, and authenticated browser-based module verification.

---

## 🔄 Core Workflow

```text
Purchase Order
      ↓
Goods Receipt Note
      ↓
Invoice Upload
      ↓
Three-Way Reconciliation
      ↓
Discrepancy Detection
      ↓
AI Investigation
      ↓
Human Approval
      ↓
Financial Intelligence & Reports
```

---

## 🛣️ Future Scope

- Live LLM-powered investigation and reasoning.
- Automated email notifications and invitation delivery.
- Advanced vendor risk prediction.
- More intelligent document extraction and OCR.
- Enhanced financial forecasting.
- Production deployment and monitoring.
- Additional accounting and ERP integrations.

---

## 🎯 Project Objective

The objective of VyaparSetu AI is to reduce manual financial verification, improve invoice accuracy, identify discrepancies early, and provide businesses with a more transparent and intelligent financial operations workflow.

---

## 👨‍💻 Development

**Project:** VyaparSetu AI  
**Repository:** [GitHub – VyaparSetuAI](https://github.com/sumit033825/VyaparSetuAI)

Built with ❤️ using React, FastAPI, PostgreSQL, and AI technologies.

---

⭐ If you find this project interesting, consider giving the repository a star!