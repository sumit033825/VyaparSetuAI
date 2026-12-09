# VyaparSetu AI — Phase 4 M2: Multi-Tenant Workspace Management
## Architecture & Implementation Plan (Planning Only)

> **Status:** Planning Only — Ready for Manual Review (No code, migrations, `.env`, or live database records modified).
> **Project Root:** `C:\VyaparSetuAI-Fresh`
> **Baseline:** Phase 4 M1 applied (`0011_phase4_m1_user_profiles`, `80/80` backend `pytest` passing, Vite build passing).

---

## 1. Proposed Schema & Relationships

### 1.1 New Tables
1. **`workspaces`**
   - `id`: `UUID` PK (internal canonical identifier referenced by all `workspace_id` foreign keys, `X-Workspace-Id` header, and `app.current_workspace_id` RLS setting; `WSP-DEMO-001` uses deterministic UUID `00000000-0000-4000-8000-000000000001`)
   - `workspace_code`: `String(64)` unique, not null, indexed (human-readable code, e.g., `WSP-DEMO-001`, `WSP-A1B2C3D4E5`)
   - `name`: `String(255)` not null
   - `slug`: `String(100)` unique, not null, indexed
   - `gstin`: `String(15)` nullable
   - `owner_user_id`: `UUID` FK -> `user_profiles.id` (`ON DELETE RESTRICT`), not null, indexed (100% compatible with M1 `user_profiles`)
   - `is_demo_workspace`: `Boolean` default `false`, not null
   - `is_active`: `Boolean` default `true`, not null
   - `settings_json`: `JSONB` default `{}`
   - `created_at`, `updated_at`: `DateTime(timezone=True)` not null
2. **`workspace_members`**
   - `id`: `UUID` PK
   - `workspace_id`: `UUID` FK -> `workspaces.id` (`ON DELETE CASCADE`), not null, indexed
   - `user_id`: `UUID` FK -> `user_profiles.id` (`ON DELETE CASCADE`), not null, indexed
   - `role`: `String(32)` not null (`owner` | `admin` | `member`) with `CHECK (role IN ('owner', 'admin', 'member'))`
   - `status`: `String(32)` not null default `'active'` (`active` | `suspended` | `removed`)
   - `invited_by`: `UUID` FK -> `user_profiles.id` (`ON DELETE SET NULL`), nullable
   - `joined_at`, `created_at`, `updated_at`: `DateTime(timezone=True)` not null
   - `UniqueConstraint('workspace_id', 'user_id', name='uq_workspace_members_ws_user')`
3. **`workspace_invitations`**
   - `id`: `UUID` PK
   - `invitation_id`: `String(64)` unique, not null, indexed
   - `workspace_id`: `UUID` FK -> `workspaces.id` (`ON DELETE CASCADE`), not null, indexed
   - `email`: `String(255)` not null, indexed
   - `role`: `String(32)` not null (`admin` | `member`)
   - `token_hash`: `String(64)` unique, not null (SHA-256 of 256-bit random token; raw token never stored)
   - `status`: `String(32)` not null default `'pending'` (`pending` | `accepted` | `rejected` | `expired` | `revoked`)
   - `invited_by`: `UUID` FK -> `user_profiles.id` (`ON DELETE RESTRICT`), not null
   - `expires_at`: `DateTime(timezone=True)` not null (72h default)
   - `accepted_at`: `DateTime(timezone=True)` nullable
   - `created_at`, `updated_at`: `DateTime(timezone=True)` not null

### 1.2 Workspace Ownership Across All 16 Existing Business Tables
Add `workspace_id` (`UUID` FK -> `workspaces.id` `ON DELETE RESTRICT`, indexed) to all 16 business tables:
- `vendors`, `purchase_orders`, `purchase_order_items`, `goods_receipts`, `goods_receipt_items`, `reconciliations`, `reconciliation_line_items`, `document_batches`, `invoices`, `investigation_reports`, `approval_requests`, `payment_records`, `notifications`, `notification_preferences`, `document_embeddings`, `audit_logs` (nullable on `audit_logs` for auth/platform events; non-null for all workspace events).
- **Composite Unique Constraints (Replacing Global Uniques):**
  - `vendors`: `(workspace_id, gstin)`
  - `purchase_orders`: `(workspace_id, po_number)` (update `invoices.po_number` FK to composite `(workspace_id, po_number)` or `po_id` so two companies can both use `PO-2026-001`)
  - `reconciliations`: `(workspace_id, reconciliation_number)`
  - `notifications`: `(workspace_id, dedup_key)`
  - `notification_preferences`: `(workspace_id, preference_key)`
  - `document_embeddings`: `(workspace_id, source_type, source_id, embedding_model)`

### 1.3 Workspace Roles & Permissions (M2 Baseline)
| Capability | `owner` | `admin` | `member` |
|---|:---:|:---:|:---:|
| Read workspace data & analytics | Yes | Yes | Yes |
| Create/edit invoices, vendors, POs, GRNs, investigations | Yes | Yes | Yes |
| Approve/reject HITL approvals & record payments | Yes | Yes | No (`403`) |
| Invite/remove members & change roles (`admin`/`member`) | Yes | Yes | No (`403`) |
| Workspace profile/settings & ownership transfer | Yes | No (`403`) | No (`403`) |

---

## 2. Migration Sequence (Preserving `0001`–`0011` & All Existing Records)

1. **`0012_phase4_m2_workspaces_and_backfill.py` (Revises `0011_phase4_m1_user_profiles`):**
   - Create `workspaces`, `workspace_members`, `workspace_invitations` with RLS enabled.
   - Insert `WSP-DEMO-001` (`"VyaparSetu Demo Workspace"`, `slug="vyaparsetu-demo"`, `is_demo_workspace=True`) owned by a system/placeholder UUID or first configured admin profile.
   - Add **nullable** `workspace_id` (`UUID`) to all 16 business tables.
   - Backfill: `UPDATE <table> SET workspace_id = (SELECT id FROM workspaces WHERE workspace_id = 'WSP-DEMO-001') WHERE workspace_id IS NULL;`
   - Run validation assertions inside migration: fail/abort if any business table (other than `audit_logs`) has `workspace_id IS NULL` or cross-workspace FK mismatch.
2. **`0013_phase4_m2_not_null_rls_and_runtime_role.py` (Revises `0012_phase4_m2_workspaces_and_backfill`):**
   - Alter `workspace_id` to `NOT NULL` on the 15 tenant business tables (`audit_logs.workspace_id` remains nullable).
   - Replace global unique constraints with composite `(workspace_id, ...)` constraints.
   - **Security Hardening (Tracked from M1 Audit):** `REVOKE DELETE ON audit_logs, payment_records FROM vyaparsetu_app;` (append-only protection).
   - Create workspace-scoped RLS policies on all 16 business tables + `workspaces`, `workspace_members`, `workspace_invitations` using `workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid`.
   - Create dedicated `vyaparsetu_runtime` role (`LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`) and grant `vyaparsetu_app` membership / least-privilege DML so runtime `DATABASE_URL` no longer connects as `postgres` (`BYPASSRLS`).
   - Full `downgrade()` scripts for `0013` and `0012` preserving `0001`–`0011` data.

---

## 3. Backend & Frontend File-Level Implementation Plan

### Backend
- `backend/app/core/config.py`: Add `MIGRATION_DATABASE_URL` (optional, for Alembic) alongside `DATABASE_URL` (`vyaparsetu_runtime` `NOBYPASSRLS`), `INVITATION_EXPIRY_HOURS: int = 72`.
- `backend/app/core/database.py`: Add `apply_rls_workspace_context(session, user_id, workspace_id, settings)` setting `SET LOCAL ROLE vyaparsetu_app`, `app.current_user_id`, and `app.current_workspace_id` (transaction-local).
- `backend/app/db/models.py`: Add `WorkspaceORM`, `WorkspaceMemberORM`, `WorkspaceInvitationORM`; add `workspace_id` to all 16 business ORMs.
- `backend/app/api/deps.py`:
  - Add `get_current_workspace(x_workspace_id: UUID = Header(..., alias="X-Workspace-Id"), user=Depends(require_verified_user), session=Depends(get_db_session)) -> WorkspaceContext`
  - Validates active `WorkspaceMemberORM` for `(user.id, x_workspace_id)` — **fail-closed `403`** if missing, suspended, or invalid UUID (`400`/`403`).
  - Calls `apply_rls_workspace_context()` for the transaction.
  - Add `require_workspace_role(*allowed_roles)` dependency.
- `backend/app/services/workspace_service.py` & `backend/app/api/v1/workspaces.py`:
  - `POST /api/v1/workspaces` (creates clean empty workspace + `owner` membership; **never** grants `WSP-DEMO-001` access)
  - `GET /api/v1/workspaces` (lists only workspaces where `user` has `status='active'` membership)
  - `GET / PATCH /api/v1/workspaces/{workspace_id}`
  - `POST /api/v1/workspaces/{workspace_id}/invitations`, `POST /api/v1/workspaces/invitations/accept`, `GET / PATCH / DELETE /api/v1/workspaces/{workspace_id}/members/{member_id}`
  - Every workspace/member/invitation change writes `AuditLogORM` (`workspace_id` set).
- **Scoping All 12 Business Router Groups & Background Jobs:**
  - Update `router.py` business routes to depend on `get_current_workspace` (and `require_workspace_role('owner', 'admin')` for `/approvals/*/decision` and `/financial-intelligence/payments/record`).
  - Pass `workspace_id=ctx.workspace_id` into every service & query: `dashboard`, `records` (`invoices`, `document_batches`), `vendors`, `purchase_orders`, `goods_receipts`, `reconciliation`, `semantic_search` (`DocumentEmbeddingORM.workspace_id == ctx.workspace_id`), `investigations`, `financial_intelligence`, `action_center`, `notifications`.
  - Background/sync jobs (`index_documents(..., workspace_id=...)`, `sync_notifications(..., workspace_id=...)`) require explicit `workspace_id` — never run globally across tenants.

### Frontend
- `frontend/src/context/WorkspaceContext.jsx`: Loads `GET /api/v1/workspaces`, persists active `workspace_id` in `localStorage` (validated against server-returned memberships), prompts clean onboarding ("Create Your Company Workspace") when `workspaces.length === 0`.
- `frontend/src/api/client.js`: Attaches `X-Workspace-Id` header on all business API requests.
- `frontend/src/components/layout/AppShell.jsx`: Adds Workspace Selector dropdown in header + `/team` (`TeamManagementPage.jsx`) & `/workspace-settings` routes in `App.jsx`.
- `frontend/src/pages/TeamManagementPage.jsx` & `AcceptInvitationPage.jsx`: Invite by email, manage member roles (`admin`/`member`), suspend/remove members, accept invitation token.

---

## 4. Security Risks & Mitigations

| Risk | Mitigation |
|---|---|
| **Client-spoofed `X-Workspace-Id`** | `get_current_workspace` verifies `(user.id, workspace_id)` in `workspace_members` (`status='active'`); never trusts header alone. |
| **pgvector Cross-Tenant Leakage** | Mandatory `DocumentEmbeddingORM.workspace_id == ctx.workspace_id` in `semantic_search_service.py` + PostgreSQL RLS policy on `document_embeddings`. |
| **Invitation Hijacking** | Store `SHA-256(token)` only; verify `inv.email.lower() == user.email.lower()`, `email_verified=True`, `status='pending'`, and `expires_at > now`. |
| **Privileged `postgres` Pool Bypassing RLS** | Migration `0013` introduces `vyaparsetu_runtime` (`LOGIN NOBYPASSRLS`) for `DATABASE_URL`. |
| **Accidental `DELETE` on Financial Ledger/Audit** | `0013` revokes `DELETE` on `audit_logs` and `payment_records`. |

---

## 5. Backward Compatibility Strategy

- Existing Phase 1–3.6 demo records are safely preserved under `WSP-DEMO-001`.
- New authenticated users start with `0` workspaces (no automatic access to `WSP-DEMO-001`) and create their own clean workspace via `POST /api/v1/workspaces`.
- Existing `tests/conftest.py` legacy override will supply a test `WorkspaceContext` (`WSP-TEST-001`) for Phase 1–3.6 unit tests, while `tests/test_workspaces.py` runs with **zero overrides** to test real cross-tenant isolation.

---

## 6. Cross-Tenant Test Plan

1. **Missing/Invalid `X-Workspace-Id`:** Business APIs fail closed (`400`/`403`).
2. **Cross-Workspace IDOR:** User A (Owner of Workspace A) calling `GET /invoices/{inv_in_B}`, `GET /vendors/{vnd_in_B}`, `POST /reconciliation/run` with Workspace B ID or `X-Workspace-Id: B` -> `403`/`404`.
3. **Cross-Tenant Semantic Search:** Index doc in Workspace A, query in Workspace B -> `0` results from Workspace A.
4. **Cross-Tenant Background Jobs:** `index_documents(workspace_id=A)` and `sync_notifications(workspace_id=A)` never touch Workspace B rows.
5. **Role Enforcement:** `member` cannot call `POST /approvals/{id}/decision`, `POST /payments/record`, or `POST /workspaces/{id}/invitations` (`403`).
6. **Invitation Security:** Expired, already-accepted, or wrong-email user attempting `POST /invitations/accept` -> `403`/`400`.
7. **Live `vyaparsetu_runtime` (`NOBYPASSRLS`) RLS Test:** Even a raw SQL `SELECT` without `WHERE workspace_id = ...` returns only `app.current_workspace_id` rows.

---

## 7. GO / NO-GO Recommendation

- **Recommendation:** **GO for Phase 4 M2 Implementation** (following the two-step migration sequence `0012` → `0013`, with `0012`/`0013` tested offline/staging before live application).
- **Multi-Tenant Production Claim:** Remains **NO-GO** until M2 + M3 + M4 (`vyaparsetu_runtime` `NOBYPASSRLS` + cross-tenant test suite) are implemented and verified.

---

## 8. Complete Foreign-Key Integrity Audit (All 20 Business FKs)

### 8.1 Required Parent Composite Unique Constraints (Created in `0013` Before FKs)
Before creating any composite FK, `0013` adds these `UNIQUE (workspace_id, <key>)` constraints on parent tables:
- `vendors`: `UNIQUE (workspace_id, vendor_id)`
- `purchase_orders`: `UNIQUE (workspace_id, po_id)` and `UNIQUE (workspace_id, po_number)`
- `purchase_order_items`: `UNIQUE (workspace_id, id)`
- `goods_receipts`: `UNIQUE (workspace_id, grn_id)`
- `document_batches`: `UNIQUE (workspace_id, batch_id)`
- `invoices`: `UNIQUE (workspace_id, invoice_id)`
- `reconciliations`: `UNIQUE (workspace_id, reconciliation_id)`
- `investigation_reports`: `UNIQUE (workspace_id, investigation_id)`
- `payment_records`: `UNIQUE (workspace_id, payment_id)`

### 8.2 All 20 Composite Workspace-Aware Foreign Keys
PostgreSQL 15+ `ON DELETE SET NULL (<nullable_col>)` column-list syntax ensures **only** the nullable reference column becomes `NULL` on parent deletion; `workspace_id` (`NOT NULL`) can **never** become `NULL`:

| # | Child Table | Child Columns | Parent Table & Target Columns | `ON DELETE` Rule |
|---:|---|---|---|---|
| 1 | `purchase_orders` | `(workspace_id, vendor_id)` | `vendors(workspace_id, vendor_id)` | `RESTRICT` |
| 2 | `purchase_order_items` | `(workspace_id, po_id)` | `purchase_orders(workspace_id, po_id)` | `CASCADE` |
| 3 | `goods_receipts` | `(workspace_id, po_id)` | `purchase_orders(workspace_id, po_id)` | `RESTRICT` |
| 4 | `goods_receipts` | `(workspace_id, vendor_id)` | `vendors(workspace_id, vendor_id)` | `RESTRICT` |
| 5 | `goods_receipt_items` | `(workspace_id, grn_id)` | `goods_receipts(workspace_id, grn_id)` | `CASCADE` |
| 6 | `goods_receipt_items` | `(workspace_id, po_item_id)` | `purchase_order_items(workspace_id, id)` | `RESTRICT` |
| 7 | `invoices` | `(workspace_id, batch_id)` | `document_batches(workspace_id, batch_id)` | `CASCADE` |
| 8 | `invoices` | `(workspace_id, vendor_id)` | `vendors(workspace_id, vendor_id)` | `SET NULL (vendor_id)` |
| 9 | `invoices` | `(workspace_id, po_number)` | `purchase_orders(workspace_id, po_number)` | `SET NULL (po_number)` |
| 10 | `reconciliations` | `(workspace_id, invoice_id)` | `invoices(workspace_id, invoice_id)` | `CASCADE` |
| 11 | `reconciliations` | `(workspace_id, po_id)` | `purchase_orders(workspace_id, po_id)` | `SET NULL (po_id)` |
| 12 | `reconciliations` | `(workspace_id, vendor_id)` | `vendors(workspace_id, vendor_id)` | `SET NULL (vendor_id)` |
| 13 | `reconciliation_line_items` | `(workspace_id, reconciliation_id)` | `reconciliations(workspace_id, reconciliation_id)` | `CASCADE` |
| 14 | `investigation_reports` | `(workspace_id, invoice_id)` | `invoices(workspace_id, invoice_id)` | `CASCADE` |
| 15 | `investigation_reports` | `(workspace_id, reconciliation_id)` | `reconciliations(workspace_id, reconciliation_id)` | `SET NULL (reconciliation_id)` |
| 16 | `approval_requests` | `(workspace_id, invoice_id)` | `invoices(workspace_id, invoice_id)` | `CASCADE` |
| 17 | `approval_requests` | `(workspace_id, investigation_id)` | `investigation_reports(workspace_id, investigation_id)` | `SET NULL (investigation_id)` |
| 18 | `payment_records` | `(workspace_id, invoice_id)` | `invoices(workspace_id, invoice_id)` | `CASCADE` |
| 19 | `payment_records` | `(workspace_id, vendor_id)` | `vendors(workspace_id, vendor_id)` | `SET NULL (vendor_id)` |
| 20 | `payment_records` | `(workspace_id, related_payment_id)` | `payment_records(workspace_id, payment_id)` | `SET NULL (related_payment_id)` |

---

## 9. RLS Policy Matrix (`vyaparsetu_app` / `vyaparsetu_runtime` `NOBYPASSRLS`)

Every policy evaluates `NULLIF(current_setting('app.current_workspace_id', true), '')::uuid` (missing/empty context -> `NULL` -> **fail-closed**):

| Table Group | `SELECT` (`USING`) | `INSERT` (`WITH CHECK`) | `UPDATE` (`USING` + `WITH CHECK`) | `DELETE` |
|---|---|---|---|---|
| `workspaces` | `id IN (SELECT workspace_id FROM workspace_members WHERE user_id = current_user_id AND status = 'active')` | Authenticated user (`owner_user_id = current_user_id`) | `id = current_workspace_id` (Owner only in app) | Denied (`REVOKE DELETE`) |
| `workspace_members` | `workspace_id = current_workspace_id` OR `user_id = current_user_id` | `workspace_id = current_workspace_id` | `workspace_id = current_workspace_id` | `workspace_id = current_workspace_id` |
| `workspace_invitations` | `workspace_id = current_workspace_id` OR `lower(email) = current_user_email` | `workspace_id = current_workspace_id` | `workspace_id = current_workspace_id` OR `lower(email) = current_user_email` | Denied |
| **14 Mutable Business Tables** | `workspace_id = current_workspace_id` | `workspace_id = current_workspace_id` | `USING (workspace_id = current_workspace_id) WITH CHECK (workspace_id = current_workspace_id)` | `workspace_id = current_workspace_id` (where allowed) |
| **`audit_logs` & `payment_records`** | `workspace_id = current_workspace_id` | `workspace_id = current_workspace_id` | **Denied** (append-only) | **Denied (`REVOKE DELETE`)** |

---

## 10. Migration Dependency Diagram, Atomic Deployment & Rollback

```mermaid
flowchart TD
    M1["0011_phase4_m1_user_profiles (Applied)"] --> M2A["0012: Create workspaces, members, invitations + WSP-DEMO-001"]
    M2A --> M2B["0012: Add nullable workspace_id to all 16 business tables"]
    M2B --> M2C["0012: Backfill all existing rows -> WSP-DEMO-001 + Assert 0 NULLs"]
    M2C --> M3A["0013: Enforce NOT NULL + Composite Uniques + Composite FKs"]
    M3A --> M3B["0013: REVOKE DELETE on audit_logs & payment_records"]
    M3B --> M3C["0013: Enable Workspace RLS Policies + Create vyaparsetu_runtime (NOBYPASSRLS)"]
```

### Controlled Deployment Sequence (No Partial State Exposure)
1. **Maintenance Window:** Stop backend traffic (`uvicorn` paused) so the app **never** runs between `0012` and `0013`.
2. **Backup:** Take `pg_dump` / Supabase snapshot before running migrations.
3. **Apply `0012` then `0013` back-to-back** using `MIGRATION_DATABASE_URL` (`postgres`).
4. **Switch Runtime `DATABASE_URL`:** Update `.env` `DATABASE_URL` to `vyaparsetu_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS`) and deploy M2 backend + frontend code together.
5. **Rollback:** Restore `DATABASE_URL` to previous tag if needed, run `alembic downgrade 0011_phase4_m1_user_profiles` (reversing `0013` then `0012` cleanly while preserving `0001`–`0011` data).

---

## 11. Runtime Security, Connection Pool Isolation & Background Jobs

- `apply_rls_workspace_context()` executes `SET LOCAL ROLE vyaparsetu_app`, `set_config('app.current_user_id', ..., true)`, and `set_config('app.current_workspace_id', ..., true)` inside the transaction — automatically reset on `COMMIT`/`ROLLBACK` before the connection returns to the `asyncpg` pool.
- `semantic_search()` and `index_documents()` require `workspace_id: uuid.UUID` and filter `DocumentEmbeddingORM.workspace_id == workspace_id` inside SQL + pgvector queries.
- `sync_notifications()` requires `workspace_id: uuid.UUID` and scopes `dedup_key` per `(workspace_id, dedup_key)`.

---

## 12. Invitation Security & Last-Owner Protection

- **Token Security:** 256-bit random token (`secrets.token_urlsafe(32)`), stored as `SHA-256(token)` only; 72h `expires_at`; `lower(invite.email) == lower(user.email)` enforced on accept; single-use (`status='accepted'`, replay returns `409`); revocable by `owner`/`admin`.
- **Last-Owner Protection:** Removing, suspending, or demoting the **last active `owner`** of a workspace is rejected with `400 Bad Request` (`"Workspace must retain at least one active owner."`).

---

## 13. Security Test Scenarios *(Status: Designed – Not Yet Executed)*

All 9 scenarios below are **Designed – Not Yet Executed** until M2 implementation is complete:

| # | Attack / Isolation Scenario | Expected Result | Status |
|---:|---|---|---|
| 1 | User A attempts to access User B's workspace | `HTTP 403 Forbidden` | Designed – Not Yet Executed |
| 2 | `member` attempts `admin`/`owner`-only operation (`POST /approvals/{id}/decision`, `POST /payments/record`, `POST /invitations`) | `HTTP 403 Forbidden` | Designed – Not Yet Executed |
| 3 | Workspace A invoice references Workspace B vendor | Rejected (`400`/`404` in API; `IntegrityError` at DB composite FK) | Designed – Not Yet Executed |
| 4 | Workspace A reconciliation references Workspace B invoice | Rejected (`404`/`403`; `IntegrityError` at DB) | Designed – Not Yet Executed |
| 5 | Direct API request spoofs `X-Workspace-Id` header | `get_current_workspace` checks `workspace_members` -> `HTTP 403` | Designed – Not Yet Executed |
| 6 | Missing or invalid `X-Workspace-Id` header | Fails closed -> `HTTP 400` / `403` | Designed – Not Yet Executed |
| 7 | Concurrent requests (`asyncio.gather`) using Workspace A & B | Zero cross-workspace leakage; each receives own workspace data | Designed – Not Yet Executed |
| 8 | Background jobs (`index_documents`, `sync_notifications`) across multiple workspaces | Strictly isolated per `workspace_id`; zero cross-tenant writes | Designed – Not Yet Executed |
| 9 | Semantic search cross-workspace retrieval | `0` results returned from other workspaces | Designed – Not Yet Executed |

---

## 14. Risk Register & Review Checklist

| Check | Status | Notes |
|---|---|---|
| All 20 business FKs identified & mapped to composite `(workspace_id, ...)` | **PASS** | PostgreSQL 15+ `ON DELETE SET NULL (col)` vs `RESTRICT` noted for `0013` |
| RLS `USING` + `WITH CHECK` + fail-closed `NULLIF` | **PASS** | Missing/empty `app.current_workspace_id` denies all rows |
| `DELETE` revoked on `audit_logs` & `payment_records` | **PASS** | Scheduled in `0013` |
| `vyaparsetu_runtime` (`LOGIN NOBYPASSRLS`) transition defined | **PASS** | Switched atomically after `0013` |
| Atomic deployment window between `0012` and `0013` | **NEEDS ATTENTION** | Must stop app traffic during `0012` -> `0013` upgrade |
| `tests/conftest.py` legacy override updated for `get_current_workspace` | **NEEDS ATTENTION** | Keep `test_workspaces.py` with zero overrides |

---

## 15. Final M2 Implementation Checklist
- [ ] Add `WorkspaceORM`, `WorkspaceMemberORM`, `WorkspaceInvitationORM` (`workspaces.id` UUID PK + `workspace_code` unique) and `workspace_id: UUID` across all 16 business ORMs.
- [ ] Create `0012_phase4_m2_workspaces_and_backfill.py` (creates tables, inserts `WSP-DEMO-001` with UUID `00000000-0000-4000-8000-000000000001`, backfills all 16 tables, asserts 0 NULLs).
- [ ] Create `0013_phase4_m2_not_null_rls_and_runtime_role.py` (creates 9 parent `UNIQUE(workspace_id, ...)` constraints, 20 composite FKs with `ON DELETE SET NULL (<col>)`, revokes `DELETE` on `audit_logs` & `payment_records`, enables workspace RLS policies, creates `vyaparsetu_runtime` `NOBYPASSRLS`).
- [ ] Implement `get_current_workspace()`, `require_workspace_role()`, `workspace_service.py`, `api/v1/workspaces.py`, and scope all 12 business router groups + `index_documents()` + `sync_notifications()`.
- [ ] Update `tests/conftest.py` for legacy Phase 1–3.6 tests while keeping `tests/test_workspaces.py` override-free to execute all 9 cross-tenant attack scenarios.
- [ ] Implement frontend `WorkspaceContext.jsx`, `X-Workspace-Id` header injection, Workspace Switcher, `TeamManagementPage.jsx`, and `AcceptInvitationPage.jsx`.
- [ ] Execute `0012` → `0013` back-to-back inside a controlled maintenance window (backend traffic paused) and switch `DATABASE_URL` to `vyaparsetu_runtime`.
