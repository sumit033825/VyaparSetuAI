# VyaparSetu AI — Phase 4 M1 Final Security Audit
## Evidence, Role/RLS Inspection, Migration Review & Test Results

> **Audit Date:** 2026-12-08
> **Live Database Status:** Migration `0011` **NOT** applied (`alembic current` = `0010_phase36_fin_intel`). Live records and migrations `0001`–`0010` remain untouched.

---

## 1. PostgreSQL Role Verification (Live Read-Only Inspection)

Inspected `pg_roles` and session identity on the live Supabase PostgreSQL connection (`DATABASE_URL`):
- **Observed `current_user`, `session_user`:** `('postgres', 'postgres')`
- **Observed Login Role Attributes (`pg_roles`):** `rolname = 'postgres'`, `rolsuper = False`, **`rolbypassrls = True`**
- **Observed `vyaparsetu_app` Role:** Not yet created (`[]`), as migration `0011` has not been applied.
- **Required Role Membership & Grants (Fixed in `0011`):**
  - Because Supabase's `postgres` login role has `rolsuper = False`, it **cannot** execute `SET LOCAL ROLE vyaparsetu_app` unless explicitly granted membership (`GRANT vyaparsetu_app TO postgres` / `EXECUTE format('GRANT vyaparsetu_app TO %I', current_user)`).
  - **Audit Fix Applied:** Added `EXECUTE format('GRANT vyaparsetu_app TO %I', current_user);` to `0011_phase4_m1_user_profiles.py`.
- **Transaction-Scoped Isolation (`apply_rls_user_context`):**
  - `SET LOCAL ROLE vyaparsetu_app` and `SELECT set_config('app.current_user_id', :uid, true)` (the `true` third argument makes `set_config` local to the current transaction, automatically resetting on `COMMIT` or `ROLLBACK`).
- **Honest M1 Execution Scope Finding:**
  - `apply_rls_user_context()` is currently invoked in `auth_service.py` (`sync_user_profile`, `update_user_profile`) for `user_profiles` queries.
  - **Important:** Ordinary business-table queries (`vendors`, `invoices`, `purchase_orders`, etc.) in M1 still execute on `get_db_session()` without `SET LOCAL ROLE vyaparsetu_app` (see Section 2 below).

---

## 2. Existing-Table RLS Compatibility (Live Read-Only Inspection)

Inspected `pg_class` and `pg_policies` across all `public` tables in Supabase:
- **Observed `pg_class` (`relrowsecurity`, `relforcerowsecurity`):**
  - **All 16 business tables** (`approval_requests`, `audit_logs`, `document_batches`, `document_embeddings`, `goods_receipt_items`, `goods_receipts`, `investigation_reports`, `invoices`, `notification_preferences`, `notifications`, `payment_records`, `purchase_order_items`, `purchase_orders`, `reconciliation_line_items`, `reconciliations`, `vendors`) plus `alembic_version` have `relrowsecurity = True` and `relforcerowsecurity = False`.
- **Observed `pg_policies`:** `[]` (**0 policies** exist on any of the 16 tables).
- **Compatibility Impact:**
  - Under PostgreSQL default-deny RLS, a `NOBYPASSRLS` role (`vyaparsetu_app`) querying any table with `relrowsecurity = True` and `0` policies receives **0 rows on `SELECT`** and **`42501` RLS violation on `INSERT`/`UPDATE`**.
  - Therefore, in **M1**, `vyaparsetu_app` + `app.current_user_id` RLS is scoped strictly to `user_profiles` (which has explicit `user_profiles_self_*` policies in `0011`). Business-table queries must remain on the existing `get_db_session()` path until **M2/M4** introduces `workspace_id` and workspace-scoped RLS policies on all 16 business tables — we intentionally did **not** disable RLS or add permissive `USING (true)` policies.

---

## 3. `user_profiles` Security Verification

- **Policies in `0011` (`TO vyaparsetu_app`):**
  - `SELECT`: `USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)`
  - `INSERT`: `WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)`
  - `UPDATE`: `USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)` **AND** `WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)`
- **Fail-Closed & Least Privilege:**
  - Missing or empty `app.current_user_id` evaluates `NULLIF('', '')::uuid` -> `NULL`, and `id = NULL` is `NULL` (falsy -> denied).
  - `DELETE` is **not** granted to `vyaparsetu_app` on `user_profiles`.
  - Application endpoints (`GET/PATCH /api/v1/auth/me`) derive `id` strictly from verified JWT `claims.sub` and never accept a target `user_id` from client input.

---

## 4. Additional Authentication Security Tests (`tests/test_auth.py`)

All 6 test functions in `backend/tests/test_auth.py` run with **zero auth dependency overrides** (`@pytest.mark.no_auth_override`):
1. `test_jwt_validation_failures_and_no_hs256_downgrade`: Valid RS256 passes; tampered signature, expired `exp`, future `nbf`, wrong `iss`, wrong `aud`, and `HS256` downgrade all fail closed (`401`).
2. `test_email_presence_not_proof_of_verification_and_jwks_rotation`: Unknown `kid` triggers JWKS refresh; unreachable JWKS fails closed; presence of `email` without explicit verification yields `email_verified=False`.
3. `test_protected_endpoints_401_and_unverified_403_and_profile_endpoints`: Public `/auth/status` -> `200`; missing JWT on `/auth/me`, `/invoices`, `/financial-intelligence/dashboard` -> `401`; unverified user on `/auth/me` -> `200`, on `/invoices` -> `403`.
4. `test_apply_rls_user_context_executes_role_and_user_id`: Verifies `SET LOCAL ROLE vyaparsetu_app` and `set_config('app.current_user_id', :uid, true)`.
5. `test_inactive_user_403_and_invalid_sub_401`: Non-UUID `sub` -> `401`; `is_active=False` -> `403`.
6. `test_concurrent_requests_do_not_leak_user_identity`: Concurrent `asyncio.gather` requests with User A and User B tokens return strictly isolated `user_id`s.

- **Full `pytest` Suite Result:** **80 passed, 0 failed** (`6` tests in `test_auth.py` + `74` legacy Phase 1–3.6 tests).

---

## 5. Migration `0011` Review

### Complete Source (`backend/alembic/versions/0011_phase4_m1_user_profiles.py`)
```python
"""Phase 4 M1 user_profiles table, vyaparsetu_app NOBYPASSRLS role, and RLS policies.

Revision ID: 0011_phase4_m1_user_profiles
Revises: 0010_phase36_fin_intel
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0011_phase4_m1_user_profiles"
down_revision: Union[str, None] = "0010_phase36_fin_intel"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("email", name="uq_user_profiles_email"),
    )
    op.create_index("ix_user_profiles_email", "user_profiles", ["email"], unique=True)

    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vyaparsetu_app') THEN
                    CREATE ROLE vyaparsetu_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                END IF;
                EXECUTE format('GRANT vyaparsetu_app TO %I', current_user);
            END
            $$;
            """
        )
    )
    op.execute(sa.text("GRANT USAGE ON SCHEMA public TO vyaparsetu_app;"))
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE ON user_profiles TO vyaparsetu_app;"))
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON "
            "vendors, purchase_orders, purchase_order_items, goods_receipts, goods_receipt_items, "
            "reconciliations, reconciliation_line_items, document_embeddings, document_batches, "
            "invoices, investigation_reports, approval_requests, audit_logs, "
            "payment_records, notifications, notification_preferences TO vyaparsetu_app;"
        )
    )

    op.execute(sa.text("ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;"))
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_select ON user_profiles
                FOR SELECT TO vyaparsetu_app
                USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_insert ON user_profiles
                FOR INSERT TO vyaparsetu_app
                WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_update ON user_profiles
                FOR UPDATE TO vyaparsetu_app
                USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)
                WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_update ON user_profiles;"))
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_insert ON user_profiles;"))
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_select ON user_profiles;"))
    op.execute(sa.text("ALTER TABLE user_profiles DISABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("REVOKE ALL PRIVILEGES ON user_profiles FROM vyaparsetu_app;"))
    op.drop_index("ix_user_profiles_email", table_name="user_profiles")
    op.drop_table("user_profiles")
```
- **Downgrade Safety:** Does **not** drop `vyaparsetu_app` or revoke grants on pre-existing tables; migrations `0001`–`0010` are 100% untouched.

---

## 6. Frontend & Integration Verification

- **Supabase Auth Live Flows:** Actual live signup, email verification, token refresh, and password reset against Supabase Auth **cannot** be marked tested until `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` are populated in `.env`.
- **Frontend Build Secret Scan:** Scanned `frontend/dist/assets/*.js` (`1` bundle) for `SUPABASE_JWT_SECRET`, `SERVICE_ROLE`, `postgresql+asyncpg`, `postgresql://`, `sk-proj-`, and `SIE_API_KEY`: **0 hits**.

---

## Summary Checklist & Final Recommendation

| Security Check | Status | Notes |
|---|---|---|
| JWT Signature, `iss`, `aud`, `exp`, `nbf`, `sub` | **PASS** | Tested in `test_auth.py` |
| No HS256 Downgrade & Fail-Closed JWKS | **PASS** | Tested in `test_auth.py` |
| Email Verification Enforcement (`403`) | **PASS** | Mere `email` claim presence rejected |
| Inactive User (`403`) & Concurrent Isolation | **PASS** | Tested in `test_auth.py` |
| `vyaparsetu_app` Role Membership Grant | **PASS (Fixed)** | Added `GRANT vyaparsetu_app TO current_user` in `0011` |
| `user_profiles` RLS (`SELECT`/`INSERT`/`UPDATE`, no `DELETE`) | **PASS** | Verified in `0011` SQL |
| Business-Table RLS Under `vyaparsetu_app` | **DEFERRED TO M2/M4** | 16 existing tables have RLS enabled with 0 policies; business queries stay on existing pool until M2/M4 adds workspace policies |
| Frontend Bundle Secret Scan | **PASS** | 0 secret hits in `frontend/dist/assets/*.js` |
| Live Supabase Auth Signup/Login | **PENDING CONFIG** | Blocked until `SUPABASE_URL` & `VITE_SUPABASE_*` are set in `.env` |

**Exact Test Counts:** `80 passed, 0 failed` (`pytest -v`).
**Final Recommendation:** Migration `0011_phase4_m1_user_profiles` is safe, additive, and ready for your approval to apply to Supabase once `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` are configured in `.env`.

---

## 7. PostgreSQL Role Architecture Clarification & Final Deployment Risks

### 7.1 Exact Runtime Database Role by Query Category (M1)

| Query Category | Underlying Pool Login Role | Transaction `SET LOCAL ROLE` | Effective Role at Execution | RLS Enforced by DB? |
|---|---|---|---|---|
| **User Profiles (`user_profiles`)** | `postgres` (`rolbypassrls = True`) | `SET LOCAL ROLE vyaparsetu_app` + `app.current_user_id` | `vyaparsetu_app` (`NOBYPASSRLS`) | **Yes** (within `auth_service.py` transactions) |
| **Invoices (`invoices`, `document_batches`)** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |
| **Vendors (`vendors`)** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |
| **Purchase Orders & GRNs** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |
| **Reconciliations & Investigations** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |
| **Financial Intelligence & Action Center** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |
| **Semantic Search (`document_embeddings`)** | `postgres` (`rolbypassrls = True`) | None in M1 | `postgres` (`BYPASSRLS`) | No (deferred to M2/M4) |

### 7.2 `user_profiles` Behavior With and Without Restricted Role / Context
- **Under `vyaparsetu_app` (`NOBYPASSRLS`):**
  - If `app.current_user_id` is unset, empty (`''`), or belongs to another user, `NULLIF(current_setting('app.current_user_id', true), '')::uuid` evaluates to `NULL` (or the other UUID): `SELECT` returns `0` rows and `INSERT`/`UPDATE` fails with PostgreSQL `42501` (RLS policy violation).
- **Important Caveat While Pool Uses `postgres`:**
  - Because `DATABASE_URL` still logs in as `postgres` (`rolbypassrls = True`), any hypothetical code path querying `user_profiles` that *forgot* to call `apply_rls_user_context()` would execute as `postgres` and bypass RLS. All M1 `user_profiles` access goes through `auth_service.py` (`sync_user_profile`, `update_user_profile`), which always calls `apply_rls_user_context()` first.

### 7.3 Why `postgres` Is Retained for Business Queries in M1 & Resulting Limitation
- Live inspection proved all 16 existing business tables have `relrowsecurity = True` and **0 policies** (`policies = []`). Executing business queries as `vyaparsetu_app` (`NOBYPASSRLS`) before M2/M4 adds workspace-scoped policies would deny every business query (`0` rows / `42501`).
- **Resulting Security Limitation:** In M1, business-table access control is enforced at the FastAPI layer (`require_verified_user`), not by PostgreSQL RLS.

### 7.4 Explicit Scope Disclaimer (No Multi-Tenant Claim in M1)
- **VyaparSetu AI makes no claim of multi-tenant isolation or production-grade cross-workspace security in M1.** Multi-tenant workspace isolation (`workspace_id`) and cross-workspace RLS enforcement are delivered in **M2–M4**.

### 7.5 Dedicated `NOBYPASSRLS` Runtime Login Role & Safe Migration Path
- **Recommendation:** **Yes** — once M2/M4 adds workspace-scoped RLS policies to all 16 business tables, the runtime `DATABASE_URL` should be switched to a dedicated `vyaparsetu_runtime` role (`LOGIN NOSUPERUSER NOBYPASSRLS`) so **no** application query can ever execute with `BYPASSRLS`, while keeping `postgres` strictly in `MIGRATION_DATABASE_URL` for Alembic DDL.
- **Safe Migration Path:**
  1. **M1 (Current):** `vyaparsetu_app` (`NOLOGIN NOBYPASSRLS`) used for `user_profiles` via `SET LOCAL ROLE`.
  2. **M2–M3:** Add `workspaces`, `workspace_members`, `roles`, `permissions`, `workspace_id` columns, and backfill `WSP-DEMO-001`.
  3. **M4:** Create workspace-scoped RLS policies on all 16 business tables, create `vyaparsetu_runtime` (`LOGIN NOBYPASSRLS`), grant privileges, and switch runtime `DATABASE_URL` to `vyaparsetu_runtime`.

### 7.6 Role Membership Grant Safety
- `EXECUTE format('GRANT vyaparsetu_app TO %I', current_user)` in `0011` only permits the `postgres` migration/pool connection to **downgrade** its privileges via `SET LOCAL ROLE vyaparsetu_app`. `vyaparsetu_app` has `NOLOGIN NOSUPERUSER NOBYPASSRLS`, holds no DDL/owner privileges, and end users (Supabase Auth JWT holders) never receive database credentials or `SET ROLE` access.

### 7.7 Final M1 Deployment Risks
1. **Runtime Pool Uses `BYPASSRLS` (`postgres`) Until M4:** Any query outside `apply_rls_user_context()` is not DB-RLS-enforced until M4 switches `DATABASE_URL` to `vyaparsetu_runtime`.
2. **All Authenticated Verified Users Share Single-Workspace Business Data Until M2:** Do not onboard untrusted external tenants until M2/M4 is complete.
3. **Live Supabase Auth Flows Unverified Until `.env` Configured:** Populate `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` before live signup/login QA.

---

## Section 8 – Final Deployment Readiness

### 8.1 Authenticated User Access Across Shared Records
- **Finding: Yes.** In M1, any two distinct authenticated users with verified emails (`User A` and `User B`) **can currently access and mutate the exact same invoices, vendors, purchase orders, GRNs, reconciliations, financial ledger entries, notifications, and semantic-search results**, because all business tables remain single-tenant until M2/M4.

### 8.2 Business APIs & Jobs Lacking Workspace-Level Authorization
Every business router in `backend/app/api/v1/router.py` enforces `Depends(require_verified_user)` (authentication + email verification) but **lacks workspace-level authorization (`workspace_id` membership + RBAC)**:
1. `dashboard.router` (`/api/v1/dashboard/*`)
2. `records.router` (`/api/v1/invoices/*`, `/api/v1/document-batches/*`)
3. `vendors.router` (`/api/v1/vendors/*`)
4. `purchase_orders.router` (`/api/v1/purchase-orders/*`)
5. `goods_receipts.router` (`/api/v1/goods-receipts/*`)
6. `reconciliation.router` (`/api/v1/reconciliation/*`)
7. `semantic_search.router` (`/api/v1/semantic-search/*` — `document_embeddings` pgvector queries are global)
8. `investigations.router` & `approvals_router` (`/api/v1/investigations/*`, `/api/v1/approvals/*`)
9. `financial_intelligence.router` (`/api/v1/financial-intelligence/*`)
10. `action_center.vendor_risk_router` & `action_center_router` (`/api/v1/financial-intelligence/vendor-risk/*`, `/api/v1/action-center/*`)
11. `notifications.notifications_router` & `preferences_router` (`/api/v1/notifications/*`, `/api/v1/notification-preferences`)
12. **Background / Batch Jobs:** `index_documents()` (`indexing_service.py`) and `sync_notifications()` (`notification_service.py`) scan all records globally without a `workspace_id` scope.

### 8.3 Authentication vs. Authorization
- **Confirmed:** Authentication (valid Supabase JWT + verified email) **alone** currently permits full access to the shared demo workspace data. There is no workspace membership check or RBAC role check in M1.

### 8.4 Safe Migration Path: `postgres` → `vyaparsetu_runtime` (`NOBYPASSRLS`)
1. **M2 (Multi-Tenancy):** Create `workspaces`, `workspace_members`, backfill existing demo records into `WSP-DEMO-001`, and add `workspace_id` filtering to all services/APIs and background jobs (`index_documents`, `sync_notifications`).
2. **M3 (RBAC):** Create `roles`, `permissions`, `role_permissions`, and enforce `require_permission(...)`.
3. **M4 (DB Enforcement):** Create workspace-scoped RLS policies on all 16 business tables, create `vyaparsetu_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS`), grant DML privileges, switch runtime `DATABASE_URL` to `vyaparsetu_runtime`, and reserve `postgres` strictly for `MIGRATION_DATABASE_URL` (Alembic).

### 8.5 Migration `0011` Live Application Safety
- **Role Membership (`GRANT vyaparsetu_app TO current_user`):** Safe on Supabase; allows the non-superuser `postgres` connection to downgrade to `vyaparsetu_app` (`NOLOGIN NOBYPASSRLS`) via `SET LOCAL ROLE`.
- **Grants:** Grants `SELECT, INSERT, UPDATE` on `user_profiles` (no `DELETE`) and standard DML on existing tables to `vyaparsetu_app`.
- **Existing Records:** `0011` does **not** alter, lock, backfill, or delete any rows in the 16 existing tables.
- **Downgrade Behavior:** Drops only `user_profiles` policies, disables RLS on `user_profiles`, revokes `user_profiles` privileges from `vyaparsetu_app`, and drops `user_profiles` — leaving pre-existing tables, grants, and roles intact.

### 8.6 Deployment Classification
- **Current Classification:** **Controlled Single-Workspace Demo** (with M1 Authentication foundation ready for internal/single-tenant testing once Supabase Auth env vars are set).
- *Not* ready for **Private Beta** or **Production Multi-Tenant** deployment until M2–M4 workspace isolation and DB RLS are implemented and tested.

### 8.7 Final Release Recommendation
- **Migration `0011` Live Application:** **GO** *(safe, additive, non-destructive; ready to apply to Supabase once `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` are configured in `.env`)*.
- **Public / Multi-Tenant Production Deployment:** **NO-GO** *(blocked until Phase 4 M2–M4 workspace isolation, RBAC, and `vyaparsetu_runtime` `NOBYPASSRLS` enforcement are implemented and verified)*.
