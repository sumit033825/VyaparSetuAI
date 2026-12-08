# VyaparSetu AI — Phase 3.6: Financial Intelligence & Action Center
## Technical Architecture & Implementation Plan (Architecture Planning Only)

> **Status:** Proposed for Review (No code modified, no migrations executed, no packages installed).  
> **Project Root:** `C:\VyaparSetuAI-Fresh`  
> **Baseline:** Phases 1–3.5.1 verified (`61/61` backend `pytest` passing, frontend Vite production build passing, migrations `0001`–`0009` applied).

---

## 1. Existing Architecture Inspection

### 1.1 Backend & Database Baseline
- **Framework & Runtime:** FastAPI + async SQLAlchemy (`asyncpg`) + Pydantic v2 (`pydantic 2.10.4`, `pydantic-settings 2.7.1`) + `httpx 0.28.1` + `sie-sdk==0.11.7`.
- **Migrations Applied (`0001`–`0009`):**
  - `vendors` (`VendorORM`): `vendor_id`, `name`, `gstin`, `state_code`, `is_active`, `payment_terms_days` (default `30`), `pan`, `phone`, `address`, `email`, `category`, `DemoAuditMixin`.
  - `purchase_orders` & `purchase_order_items` (`PurchaseOrderORM`, `PurchaseOrderItemORM`): `po_id`, `po_number`, `vendor_id`, `status`, `total_amount`, `received_quantity_total`, etc.
  - `goods_receipts` & `goods_receipt_items` (`GoodsReceiptORM`, `GoodsReceiptItemORM`): `grn_id`, `grn_number`, `po_id`, `vendor_id`, `receipt_date`, `status`, `ordered_quantity`, `received_quantity`.
  - `invoices` & `document_batches` (`InvoiceORM`, `DocumentBatchORM`): `invoice_id`, `invoice_number`, `vendor_id`, `po_number`, `invoice_date`, `due_date`, `subtotal`, `total_gst`, `total_amount`, `reconciled_total`, `status`, `discrepancy_flags`, `validation_warnings`, `duplicate_of_invoice_id`, `file_hash_sha256`, `DemoAuditMixin`.
  - `reconciliations` & `reconciliation_line_items` (`ReconciliationORM`, `ReconciliationLineItemORM`): `reconciliation_id`, `reconciliation_number`, `invoice_id`, `po_id`, `vendor_id`, `status`, `review_status`, `match_score`, `discrepancy_summary`, `evidence_snapshot`.
  - `document_embeddings` (`DocumentEmbeddingORM`): pgvector (`Vector(1024)`), `BAAI/bge-m3`, `content_hash`.
  - `investigation_reports` & `approval_requests` (`InvestigationReportORM`, `ApprovalRequestORM`): extended in `0009` with `reconciliation_id`, `input_hash`, `root_cause_analysis`, `recommended_actions`, `confidence_level`, `confidence_score`, `confidence_explanation`, `execution_trace`, `investigation_id`, `reviewed_at`.
  - `audit_logs` (`AuditLogORM`): immutable operational audit trail.
- **Key Existing Gaps Identified:**
  1. **No Payment Ledger:** `invoices` has `total_amount` and `due_date`, and `vendors` has `payment_terms_days`, **but there is no `payment_records` table or `paid_amount` / `payment_status` tracking**. An approved or reconciled invoice **must not** be assumed paid.
  2. **No Persistent Alert / Notification State:** No `notifications` or `notification_preferences` tables exist to track read/unread/dismissed alerts or deduplicate recurring alerts.
  3. **No Authentication / RBAC Middleware:** Currently `actor` / `reviewed_by` strings are passed in request payloads (`demo_user`, `qa_verifier`). There is no JWT/session authentication or role enforcement yet.

### 1.2 Frontend Baseline
- **Stack:** React + Vite + Tailwind CSS + `lucide-react` + `react-router-dom`.
- **Navigation (`AppShell.jsx`):** `/` (Dashboard), `/invoices`, `/purchase-orders`, `/reconciliation`, `/semantic-search`, `/vendors`, `/approvals` (`InvestigationsPage.jsx`), `/reports` (`PlaceholderPage.jsx`).

---

## 2. Feature Breakdown

### 2.1 Financial Intelligence Dashboard
All calculations are **100% deterministic SQL/Decimal aggregations** (never LLM-computed):
- **Effective Due Date Formula:**
  $$\text{effective\_due\_date} = \text{COALESCE}(\text{invoices.due\_date},\ \text{invoices.invoice\_date} + \text{COALESCE}(\text{vendors.payment\_terms\_days},\ 30)\text{ days})$$
  If both `due_date` and `invoice_date` are `NULL`, the invoice is placed in an explicit `"undated"` bucket rather than guessing a due date.
- **Total Outstanding Payables:**
  $$\sum (\text{invoices.total\_amount} - \text{COALESCE}(\text{verified\_paid\_amount},\ 0))$$
  for non-cancelled, non-duplicate invoices (`duplicate_of_invoice_id IS NULL`) where `outstanding > 0`.
- **Overdue Invoice Amount:** Sum of `outstanding_amount` where `effective_due_date < CURRENT_DATE` and `outstanding_amount > 0`.
- **Upcoming Payments:** Sum of `outstanding_amount` where `CURRENT_DATE <= effective_due_date <= CURRENT_DATE + 30 days`.
- **Paid vs. Unpaid Summary:**
  - Derived strictly from verified `payment_records` (`status = 'recorded'`).
  - Until payment records exist, `paid_total = 0.00`, `payment_tracking_mode = "no_verified_payments_recorded"`, and the UI explicitly states that approved/reconciled invoices remain **unpaid** until a verified payment record is logged.
- **Vendor-Wise Outstanding Balances:** Grouped by `COALESCE(vendor_id, vendor_name, 'Unlinked Vendor')` with invoice count, outstanding total, and overdue total.
- **Monthly Payable Trends:** Grouped by `DATE_TRUNC('month', COALESCE(effective_due_date, invoice_date, created_at))`.
- **Invoice Ageing Analysis:** Buckets based on `CURRENT_DATE - effective_due_date`: `Current (Not Due)`, `1–30 Days`, `31–60 Days`, `61–90 Days`, `90+ Days`, plus `Undated`.

### 2.2 Vendor Risk Intelligence
Evaluates vendor operational risk using **verified historical evidence only**, separated into **Confirmed Historical Metrics** vs. **Risk Interpretation**:
- **Signals & Weights (0–100 Deterministic Score):**
  1. **Reconciliation Mismatch Rate (30%):** `mismatched_reconciliations / total_reconciliations`
  2. **Invoice Discrepancy Rate (25%):** `invoices_with_discrepancy_flags / total_vendor_invoices`
  3. **Partial / Delayed GRN Rate (20%):** `(partial_grns + late_grns) / total_vendor_grns`
  4. **Duplicate Invoice Attempts (15%):** `duplicate_invoices / total_vendor_invoices`
  5. **Overdue / High Exposure Ratio (10%):** `vendor_overdue_amount / max(vendor_outstanding_amount, 1)`
- **Minimum Evidence Gate (`insufficient_data`):**
  - If a vendor has `< 3` invoices **and** `< 2` reconciliations/GRNs, status is explicitly `"insufficient_data"` (`confidence = "low"`), and no numeric high-risk alert is raised.
- **Governance Rule:** Never label a vendor `"fraudulent"`. Risk bands are `"low"`, `"moderate"`, `"elevated"`, or `"insufficient_data"`, always accompanied by exact supporting counts and record IDs.

### 2.3 Payment Intelligence
- Provides read-only payment planning: upcoming due dates, overdue invoices, vendor payment terms (`VendorORM.payment_terms_days`), outstanding balances, and **Duplicate Payment Risk Indicators** (checking `duplicate_of_invoice_id`, matching `(vendor_id/gstin, invoice_number, total_amount)`, or existing `payment_records`).
- **Priority Scoring (Deterministic):**
  - `Critical`: Overdue + matched/approved + no open discrepancies.
  - `Hold / Review Required`: Any open discrepancy, `mismatch` reconciliation, or `pending` `ApprovalRequestORM`.
  - `Scheduled`: Due within 7–30 days + clean 3-way match.
- **Minimum Payment Ledger Proposal:** A lightweight `payment_records` table (recording *externally executed* payments entered/confirmed by a human, e.g., UTR/NEFT reference, amount, payment date) is **genuinely required** to distinguish paid vs. unpaid invoices without inventing status from `approved` or `matched` flags.
- **Strict Rule:** VyaparSetu AI **never initiates payments** and **never marks an invoice paid automatically**.

### 2.4 Cash Flow Insights
- Uses confirmed and expected payable liabilities only:
  - **Confirmed Liabilities:** Outstanding amounts on invoices that are `approved` or `matched` in 3-way reconciliation.
  - **Expected Liabilities:** Outstanding amounts on non-duplicate invoices in `needs_review` / `uploaded` status, plus open approved Purchase Orders not yet invoiced (`PO.total_amount - invoiced_against_po`).
  - **Estimated Cash Requirements:** Weekly (next 4 weeks) and monthly (next 3 months) outflow schedule combining Confirmed + Expected liabilities.
- **Vendor Concentration:** Top vendors' share (%) of total outstanding payables (flagging concentration `>= 40%`).
- **High-Value Payment Alerts:** Invoices/POs exceeding configurable threshold (e.g., `INR 1,00,000`).
- **No Fabricated Bank Data:** Because no bank feed or ERP cash-balance integration exists, `available_cash_balance` is explicitly returned as `null` (`"bank_integration": "unavailable"`), and the UI displays an informational notice instead of fictional cash balances or revenue.

### 2.5 AI Action Center
Centralized, deduplicated queue consolidating actionable items from existing tables (computed dynamically or materialized by `action_key`):
- Pending investigations (`investigation_reports` where `status = 'degraded_deterministic'` or unreviewed)
- Pending human approvals (`approval_requests` where `status = 'pending'`)
- Reconciliation mismatches (`reconciliations` where `status IN ('mismatch', 'partial_match')` and `review_status = 'pending'`)
- Missing PO / GRN cases (`invoices` with `po_number IS NULL` or open POs without GRNs)
- Overdue invoices & upcoming 7-day payment deadlines
- Elevated vendor risk alerts (excluding `insufficient_data`)
- **Action Schema:** `action_key` (deterministic dedup key, e.g. `OVERDUE::INV-123`), `priority` (`critical` | `high` | `medium` | `low`), `category`, `related_record_type`, `related_record_id`, `explanation`, `evidence_references`, `suggested_next_step`, `status` (`open` | `in_review` | `resolved` | `dismissed`).

### 2.6 Smart Notifications & Alerts
- Generates in-app notifications with deterministic `dedup_key` (preventing duplicate alerts for the same unresolved condition), `severity` (`critical` | `warning` | `info`), `is_read`, `read_at`, `dismissed_at`, and `AuditLogORM` entries on preference changes or dismissals.
- **Notification Preferences:** Configurable thresholds per rule (`due_soon_days=7`, `high_value_threshold_inr=100000`, `vendor_concentration_pct=40`, `enabled_categories`).
- **Strict Rule:** In-app only; **no automatic external emails, SMS, or WhatsApp messages**.

---

## 3. Database Design (`Migration 0010` Assessment)

**Is Migration `0010_phase36_financial_intelligence.py` necessary?**  
**Yes — minimally.** While most analytics compute directly over existing tables (`invoices`, `vendors`, `purchase_orders`, `goods_receipts`, `reconciliations`, `investigation_reports`, `approval_requests`, `audit_logs`), **3 small tables** are genuinely needed to avoid inventing payment state or losing alert/preference state:

1. **`payment_records` (Manual/Verified Payment Ledger — Never Auto-Executed)**
   - `id` (UUID PK), `payment_id` (`String(64)` unique, indexed)
   - `invoice_id` (`String(64)` FK -> `invoices.invoice_id` `ON DELETE CASCADE`, indexed)
   - `vendor_id` (`String(64)` FK -> `vendors.vendor_id` `ON DELETE SET NULL`, nullable, indexed)
   - `amount_paid` (`Numeric(14, 2)`, `CHECK (amount_paid > 0)`)
   - `payment_date` (`Date`, not null)
   - `payment_reference` (`String(128)`, nullable — e.g. UTR/NEFT ref)
   - `payment_method` (`String(32)`, nullable)
   - `recorded_by` (`String(128)`, not null)
   - `status` (`String(32)`, default `"recorded"`, `"voided"`)
   - `notes` (`Text`, nullable)
   - `DemoAuditMixin` (`is_demo_data`, `data_origin`, `created_at`, `updated_at`)
2. **`notifications`**
   - `id` (UUID PK), `notification_id` (`String(64)` unique, indexed)
   - `dedup_key` (`String(128)` unique, indexed — prevents duplicate active alerts)
   - `category` (`String(64)`, indexed), `severity` (`String(16)`, indexed)
   - `title` (`String(255)`), `message` (`Text`)
   - `related_record_type` (`String(64)`), `related_record_id` (`String(64)`, indexed)
   - `is_read` (`Boolean`, default `false`, indexed), `read_at` (`DateTime(timezone=True)`, nullable)
   - `is_dismissed` (`Boolean`, default `false`), `dismissed_at` (`DateTime(timezone=True)`, nullable)
   - `DemoAuditMixin`
3. **`notification_preferences`**
   - `id` (UUID PK), `preference_key` (`String(64)` unique, default `"default"`)
   - `due_soon_days` (`Integer`, default `7`)
   - `high_value_threshold_inr` (`Numeric(14, 2)`, default `100000.00`)
   - `vendor_concentration_pct` (`Numeric(5, 2)`, default `40.00`)
   - `enabled_categories` (`JSONB`, default all enabled)
   - `updated_by` (`String(128)`, nullable)
   - `DemoAuditMixin`

- **RLS & Retention:** Enable Row Level Security (`ENABLE ROW LEVEL SECURITY`) with service-role/app policies matching `0008` on all 3 new tables. `payment_records` and `audit_logs` are append-only (voiding a payment sets `status='voided'` and writes an `AuditLogORM` entry rather than deleting rows).

---

## 4. API Design (`/api/v1/...`)

| Method | URL | Purpose | Key Params / Body | Response Structure & Data Sources |
|---|---|---|---|---|
| `GET` | `/api/v1/financial-intelligence/dashboard` | Consolidated financial KPIs & trends | `date_from`, `date_to`, `vendor_id`, `include_demo` | `{kpis, paid_vs_unpaid, vendor_balances, monthly_trends, ageing_summary, limitations}`. Sources: `invoices`, `vendors`, `payment_records`. |
| `GET` | `/api/v1/financial-intelligence/payables` | Detailed payables list with due dates & paid amounts | `status`, `vendor_id`, `overdue_only`, `limit`, `offset` | `{items: [...], count, totals}`. Sources: `invoices`, `vendors`, `payment_records`. |
| `GET` | `/api/v1/financial-intelligence/ageing` | Invoice ageing buckets & drill-down list | `as_of_date`, `vendor_id` | `{buckets: [...], undated_count, items}`. Sources: `invoices`, `vendors`, `payment_records`. |
| `GET` | `/api/v1/financial-intelligence/vendor-risk` | Explainable vendor risk scores & evidence | `vendor_id`, `risk_band`, `include_insufficient` | `{items: [{vendor_id, score, risk_band, confidence, confirmed_metrics, evidence_ids}], count}`. Sources: `vendors`, `invoices`, `reconciliations`, `goods_receipts`, `investigation_reports`. |
| `GET` | `/api/v1/financial-intelligence/payment-planner` | Payment priority & duplicate-risk queue | `horizon_days=30`, `vendor_id` | `{recommendations, duplicate_payment_risks, payment_tracking_mode}`. Sources: `invoices`, `vendors`, `reconciliations`, `approval_requests`, `payment_records`. |
| `POST` | `/api/v1/financial-intelligence/payments/record` | Record a human-verified external payment (never executes payment) | `{invoice_id, amount_paid, payment_date, payment_reference, recorded_by}` | `{payment_id, invoice_id, remaining_balance, audit_id}`. Validates `amount_paid <= remaining_balance`; writes `AuditLogORM`. |
| `GET` | `/api/v1/financial-intelligence/cash-flow` | Confirmed vs. expected liabilities & concentration | `weeks=8`, `months=3` | `{confirmed_liabilities, expected_liabilities, weekly_schedule, monthly_schedule, vendor_concentration, high_value_alerts, bank_balance_available: false}`. Sources: `invoices`, `purchase_orders`, `reconciliations`, `payment_records`. |
| `GET` | `/api/v1/action-center` | Unified prioritized action queue | `category`, `priority`, `status` | `{items: [{action_key, priority, category, related_record_type, related_record_id, explanation, evidence_references, suggested_next_step, status}], summary}`. Sources: `investigation_reports`, `approval_requests`, `reconciliations`, `invoices`, `purchase_orders`, `vendors`. |
| `GET` | `/api/v1/notifications` | List smart alerts (auto-syncs new alerts via `dedup_key`) | `unread_only`, `severity`, `category` | `{items, unread_count, total}`. Sources: `notifications` + rule evaluators. |
| `POST` | `/api/v1/notifications/{notification_id}/read` | Mark notification read/unread or dismissed | `{is_read, is_dismissed, actor}` | `{notification_id, is_read, is_dismissed}`. Writes `AuditLogORM` on dismissal. |
| `GET` / `PUT` | `/api/v1/notifications/preferences` | Read or update alert thresholds | `{due_soon_days, high_value_threshold_inr, vendor_concentration_pct, enabled_categories, updated_by}` | Updated `notification_preferences` + `AuditLogORM`. |

---

## 5. Frontend Design

Extend `AppShell.jsx` and `App.jsx` cleanly without duplicating existing pages:
- **New / Updated Routes:**
  - `/financial-intelligence` (**Financial Overview** — tabbed or sub-routed workspace covering **Overview**, **Payables & Ageing**, **Vendor Intelligence**, **Payment Planner**, and **Cash Flow**).
  - `/action-center` (**AI Action Center** — unified priority queue with deep links to `/invoices`, `/reconciliation`, `/approvals`, `/purchase-orders`).
  - **Header Notification Bell** in `AppShell.jsx` (unread badge + slide-over drawer + preferences modal) rather than a separate heavy page, keeping sidebar navigation uncluttered.
- **Design & UX Standards:**
  - Reuse existing Tailwind dark/light surface tokens, KPI cards, loading skeletons, empty-state cards, and error banners.
  - Explicit banners for unavailable integrations (`Bank / Cash Balance Integration: Unavailable`, `Payment Ledger: Manual Verification Only`) and `is_demo_data` badges.
  - Drill-down filters: date range, vendor selector, risk band, priority, and search.

---

## 6. AI Agent Integration (Reusing Phase 3.5)

- **Deterministic Calculations First:** All totals, ageing buckets, risk scores, cash flow schedules, and duplicate-payment checks are computed in pure Python/SQL using `Decimal`.
- **AI Explanation Layer (Optional & Grounded):**
  - Reuse `llm_client.py` (`generate_structured_json`) and `privacy_service.py` (`mask_sensitive_text`) to generate natural-language executive summaries for **Vendor Risk** and **Action Center** items *only from verified pre-computed metrics*.
  - Strictly preserve `confirmed_facts` vs. `hypotheses` and `deterministic_fallback` when `LLM_API_KEY` is empty.
  - Agents **cannot** initiate payments, send emails, or mutate approved invoices/POs.

---

## 7. Security & Governance

- **Human Approval & Non-Execution:** Recording a payment (`POST /payments/record`) only logs an already-completed external payment after validation; no payment gateway or bank transfer is triggered.
- **Audit Trail:** Every recorded payment, notification dismissal, and preference update creates an `AuditLogORM` row.
- **Privacy & Secret Hygiene:** `mask_sensitive_text()` applied before any LLM prompt or alert message; API keys never logged or returned.
- **Idempotency & Deduplication:** `dedup_key` unique constraint on `notifications`; `action_key` deduplication in Action Center; `payment_reference` duplicate warning on `payment_records`.
- **Known Security Limitation (Explicitly Documented):** Authentication and RBAC are **not yet implemented** in VyaparSetu AI (`actor` / `recorded_by` are client-supplied). Phase 3.6 will preserve `actor` fields and RLS so future JWT/RBAC middleware (Phase 4) can enforce role checks (`finance_admin`, `reviewer`, `viewer`) cleanly.

---

## 8. Risks & Limitations

| Risk / Limitation | Impact | Mitigation |
|---|---|---|
| **No Bank / Cash Balance Integration** | Cannot compute true net cash position or runway. | Explicitly label cash flow as *Payable Liabilities Only* (`bank_balance_available: false`). |
| **No Payment Records Initially** | Paid vs. unpaid starts at `₹0` paid until payments are recorded. | Add `payment_records` table + clear UI banner explaining approved ≠ paid. |
| **Missing `due_date` on Legacy OCR Invoices** | Ageing/overdue relies on `invoice_date + payment_terms_days`. | Explicit `Undated` ageing bucket + `effective_due_date` fallback rule. |
| **No Auth / RBAC Yet** | Any API caller can record a payment or dismiss alerts. | Document clearly; require `recorded_by` + `AuditLogORM` until Auth/RBAC phase. |

---

## 9. Milestone-Wise Implementation Plan & Acceptance Criteria

| Milestone | Objective | Backend Files | Frontend Files | DB / Endpoints / Tests | Acceptance Criteria |
|---|---|---|---|---|---|
| **M1: Migration `0010` & Payment Ledger** | Add `payment_records`, `notifications`, `notification_preferences` + ORM models | `models.py`, `0010_phase36_financial_intelligence.py` | — | Migration `0010`; `test_financial_models.py` | `alembic upgrade head` succeeds; RLS enabled; existing `0001`–`0009` untouched. |
| **M2: Payables, Ageing & Cash Flow Services** | Deterministic payables, ageing, payment planner, manual payment recording, cash flow | `services/financial_intelligence_service.py`, `api/v1/financial_intelligence.py`, `router.py` | — | `/dashboard`, `/payables`, `/ageing`, `/payment-planner`, `/payments/record`, `/cash-flow`; `test_financial_intelligence.py` | Zero float rounding drift; approved ≠ paid; over-payment rejected; `AuditLogORM` written. |
| **M3: Vendor Risk & Action Center** | Deterministic vendor risk scoring + Action Center + optional grounded LLM summary | `services/vendor_risk_service.py`, `services/action_center_service.py`, `api/v1/action_center.py` | — | `/vendor-risk`, `/action-center`; `test_vendor_risk_and_actions.py` | `insufficient_data` handled; no "fraudulent" labels; no duplicate `action_key`s. |
| **M4: Smart Notifications & Preferences** | Alert generation, `dedup_key` deduplication, read/dismiss, preferences | `services/notification_service.py`, `api/v1/notifications.py` | — | `/notifications`, `/{id}/read`, `/preferences`; `test_notifications.py` | No duplicate alerts; no external emails sent; dismissals audited. |
| **M5: Frontend UI & End-to-End QA** | Financial Intelligence workspace, Action Center page, Notification Bell + full QA | — | `api/client.js`, `App.jsx`, `AppShell.jsx`, `FinancialIntelligencePage.jsx`, `ActionCenterPage.jsx`, `NotificationBell.jsx` | Full `pytest` suite + `npm run build` + live HTTP & browser QA | All tabs render real DB data, loading/empty/error states, and limitation banners; zero console errors. |

---

## 10. Summary Decisions & Open Questions for Approval

1. **Recommended Implementation Order:** `M1 (Migration 0010) → M2 (Payables/Payment/Cash Flow) → M3 (Vendor Risk & Action Center) → M4 (Notifications) → M5 (Frontend & QA)`.
2. **New Dependencies Required:** **None.** All backend calculations, REST endpoints, and frontend UI components use existing installed packages (`SQLAlchemy`, `Pydantic`, `httpx`, `React`, `Tailwind`, `lucide-react`).
3. **Is Migration `0010` Necessary?** **Yes**, strictly for the 3 new tables (`payment_records`, `notifications`, `notification_preferences`); no existing tables are recreated or altered destructively.
4. **Unresolved Assumptions Requiring Your Approval:**
   - **Due-date fallback:** Approve using `COALESCE(invoice.due_date, invoice.invoice_date + vendor.payment_terms_days)` (default 30 days) when `due_date` is missing?
   - **Vendor risk minimum threshold:** Approve requiring `>= 3` invoices (or `>= 2` reconciliations/GRNs) before assigning a risk band above `"insufficient_data"`?
   - **High-value alert default:** Approve `INR 1,00,000` (`100000.00`) as the default configurable high-value payment alert threshold?
   - **Navigation layout:** Approve adding **Financial Intelligence** (`/financial-intelligence`) and **Action Center** (`/action-center`) to the sidebar plus a **Notification Bell** in the header?
