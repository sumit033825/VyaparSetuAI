# VyaparSetu AI — Phase 4: Enterprise Security & Multi-Tenant Architecture
## Technical Architecture, Database Design & Migration Plan

> **Document Status:** Architecture Planning Only (No code modified, no migrations created/executed, no packages installed, no `.env` modified).
> **Project Root:** `C:\VyaparSetuAI-Fresh`
> **Baseline:** Phases 1–3.6 complete (`74/74` backend `pytest` passing, Vite production build passing, migrations `0001`–`0010` applied).

---

## 1. Executive Summary

VyaparSetu AI currently operates as a single-workspace demo application (`Single-Workspace Demo Mode`) with no user authentication, no role-based access control (RBAC), and no tenant isolation. Phase 4 transforms VyaparSetu AI into a **multi-tenant, enterprise-grade SaaS platform** where:
1. **Authentication** is powered by **Supabase Auth** (email/password, email verification, password reset, session refresh) with **strict server-side JWT validation** in FastAPI (`PyJWT[crypto]` against Supabase JWKS / JWT secret).
2. **Multi-Tenancy** isolates every company into a dedicated **Workspace**, scoped via `workspace_id` on all tenant-owned tables and composite per-workspace unique constraints (e.g., `(workspace_id, gstin)` and `(workspace_id, po_number)`).
3. **Granular RBAC** enforces 6 built-in roles (`Super Admin`, `Workspace Owner`, `Workspace Admin`, `Finance Manager`, `Accountant`, `Viewer`) plus future custom-role extensibility via `roles`, `permissions`, and `role_permissions`.
4. **Defense-in-Depth Database Security** combines FastAPI tenant/permission dependencies with **PostgreSQL Row-Level Security (RLS)** driven by transaction-scoped session context (`app.current_workspace_id`, `app.current_user_id`, `app.is_super_admin`).
5. **Zero-Data-Loss Migration** preserves all existing Phase 1–3.6 operational/demo records by assigning them to a `default-demo-workspace` (`WSP-DEMO-001`) before enforcing `NOT NULL` and RLS constraints.

---

## 2. Existing Architecture Assessment (Verified Findings)

Inspection of the current codebase (`C:\VyaparSetuAI-Fresh`) confirms:
- **Installed Auth Packages:** None (`PyJWT`, `python-jose`, `passlib`, `@supabase/supabase-js` are **not** installed). Backend uses `fastapi`, `sqlalchemy` (async + `asyncpg`), `pydantic v2`, `httpx 0.28.1`, `sie-sdk==0.11.7`. Frontend uses `react 18.3.1`, `react-router-dom 7.1.1`, `axios 1.7.9`, `tailwindcss 3.4.17`.
- **Database Connection (`backend/app/core/database.py`):** Connects to Supabase Session Pooler via `DATABASE_URL` (typically the privileged `postgres` role, which **bypasses RLS** unless a non-superuser role or explicit `SET LOCAL ROLE` + `SET LOCAL app.*` context is used).
- **Existing 16 Tables (`backend/app/db/models.py`):**
  1. `vendors` (`gstin` globally unique)
  2. `purchase_orders` (`po_number` globally unique)
  3. `purchase_order_items` (FK -> `purchase_orders.po_number`)
  4. `goods_receipts` (`grn_number` globally unique, FK -> `purchase_orders.po_id`, `vendors.vendor_id`)
  5. `goods_receipt_items` (FK -> `goods_receipts.grn_id`, `purchase_order_items.id`)
  6. `reconciliations` (`reconciliation_number` globally unique, FK -> `invoices`, `purchase_orders`, `vendors`)
  7. `reconciliation_line_items` (FK -> `reconciliations.reconciliation_id`)
  8. `document_batches` (`batch_id` globally unique)
  9. `invoices` (`invoice_id` globally unique, FK -> `document_batches`, `vendors`, `purchase_orders.po_number`)
  10. `investigation_reports` (`investigation_id` globally unique, FK -> `invoices`, `reconciliations`)
  11. `approval_requests` (`approval_id` globally unique, FK -> `invoices`, `investigation_reports`)
  12. `payment_records` (`payment_id` globally unique, FK -> `invoices`, `vendors`, `payment_records`)
  13. `notifications` (`notification_id`, `dedup_key` globally unique)
  14. `notification_preferences` (`preference_key` globally unique)
  15. `document_embeddings` (`embedding_id`, `(source_type, source_id, embedding_model)` globally unique)
  16. `audit_logs` (`audit_id` globally unique)
- **Existing Identity Model:** Endpoints accept client-supplied `actor`, `recorded_by`, `reviewed_by`, or `updated_by` strings (`"demo_user"`, `"api_user"`) with no JWT verification.

---

## 3. Current Security Gaps

1. **No Authentication:** Any caller reaching `/api/v1/*` can read, upload, approve, or record payments without credentials.
2. **No Tenant Isolation:** All queries (`InvoiceORM`, `VendorORM`, `DocumentEmbeddingORM`, `semantic_search_service.py`, `financial_intelligence_service.py`) scan the entire database without `workspace_id` filtering.
3. **Global Unique Constraints Block Multi-Tenancy:** Two companies cannot both onboard the same vendor `gstin`, create `PO-2026-001`, or store `"default"` in `notification_preferences`.
4. **Privileged DB Role Bypasses RLS:** While `0008` and `0010` enabled `ROW LEVEL SECURITY` on new tables, backend connections using `postgres` bypass RLS, and `0001`–`0007` tables lack tenant-scoped RLS policies.
5. **Cross-Tenant Semantic Search Risk:** `semantic_search_service.py` runs pgvector cosine distance across all rows in `document_embeddings`.
6. **Unauthenticated Audit Trail:** `AuditLogORM.actor` is self-asserted by the client.

---

## 4. Proposed Enterprise Architecture

```mermaid
flowchart TB
    User["User Browser (React + Vite)"] -->|1. Signup / Login / Reset| SupaAuth["Supabase Auth (GoTrue)"]
    SupaAuth -->|2. Access JWT + Refresh Token| User
    User -->|3. API Request + Bearer JWT + X-Workspace-Id| FastAPI["FastAPI Backend"]
    FastAPI -->|4. Verify JWT via JWKS| AuthDep["get_current_user()"]
    AuthDep -->|5. Verify Active Membership| WsDep["get_current_workspace()"]
    WsDep -->|6. Check Role & Permissions| RbacDep["require_permission()"]
    RbacDep -->|7. SET LOCAL app.current_workspace_id| DB["Supabase PostgreSQL + pgvector + RLS"]
    FastAPI -->|8. Masked Queries| SIE["Superlinked SIE / OpenAI"]
```

---

## 5. Authentication Design (Supabase Auth + FastAPI JWT)

- **Provider:** **Supabase Auth** handles signup, password hashing, email verification links, password reset emails, and refresh token rotation.
- **Backend Verification (`PyJWT[crypto]`):**
  - FastAPI **never** trusts `user_id`, `role`, or `workspace_id` from request bodies/headers without verification.
  - Every protected endpoint validates the `Authorization: Bearer <access_token>` header:
    - Signature verified against Supabase JWKS (`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`, cached in memory with TTL) or `SUPABASE_JWT_SECRET` (HS256 fallback).
    - Validates `exp` (not expired), `iss` (`{SUPABASE_URL}/auth/v1`), `aud` (`"authenticated"`), and `sub` (UUID).
  - Maps `sub` (`auth_user_id`) to `user_profiles` in PostgreSQL.
  - **Session Lifecycle:** Short-lived access JWT (1 hour) + Supabase refresh token handled by `@supabase/supabase-js` in the frontend; logout revokes session in Supabase Auth and records a `security_events` entry.

### Authentication Flow Diagram
```mermaid
sequenceDiagram
    actor U as User
    participant FE as React Frontend
    participant SA as Supabase Auth
    participant API as FastAPI Backend
    participant DB as PostgreSQL

    U->>FE: Enter email & password
    FE->>SA: signInWithPassword()
    SA-->>FE: access_token (JWT) + refresh_token
    FE->>API: GET /api/v1/auth/me (Bearer JWT)
    API->>SA: Fetch cached JWKS public keys
    API->>API: Verify signature, iss, aud, exp, sub
    API->>DB: Upsert/load user_profiles + workspace_memberships
    API-->>FE: 200 OK {user_profile, workspaces}
```

---

## 6. Multi-Tenant Workspace Design

### Workspace Ownership Classification of Existing 16 Tables

| Table | Needs `workspace_id`? | Rationale & FK Chain |
|---|---|---|
| `vendors` | **Yes (Direct)** | Company-specific vendor master; unique `(workspace_id, gstin)`. |
| `purchase_orders` | **Yes (Direct)** | Company POs; unique `(workspace_id, po_number)`. |
| `purchase_order_items` | **Inherited** (or denormalized) | Owned by `purchase_orders` (`po_id`/`po_number`); add `workspace_id` for direct RLS without joins. |
| `goods_receipts` | **Yes (Direct)** | Company GRNs; unique `(workspace_id, grn_number)`. |
| `goods_receipt_items` | **Inherited + `workspace_id`** | Owned by `goods_receipts`; `workspace_id` enables fast single-table RLS. |
| `document_batches` | **Yes (Direct)** | Company upload batches. |
| `invoices` | **Yes (Direct)** | Company invoices; unique `(workspace_id, file_hash_sha256)` partial/composite where applicable. |
| `reconciliations` | **Yes (Direct)** | Company 3-way reconciliations; unique `(workspace_id, reconciliation_number)`. |
| `reconciliation_line_items` | **Inherited + `workspace_id`** | Owned by `reconciliations`. |
| `investigation_reports` | **Yes (Direct)** | Company AI investigations. |
| `approval_requests` | **Yes (Direct)** | Company HITL approval gates. |
| `payment_records` | **Yes (Direct)** | Company payment ledger entries. |
| `notifications` | **Yes (Direct)** | Workspace alerts; unique `(workspace_id, dedup_key)`. |
| `notification_preferences` | **Yes (Direct)** | Per-workspace thresholds; unique `(workspace_id, preference_key)`. |
| `document_embeddings` | **Yes (Direct)** | **Critical:** Prevents cross-tenant pgvector leakage; unique `(workspace_id, source_type, source_id, embedding_model)`. |
| `audit_logs` | **Yes (Nullable)** | `workspace_id` nullable for platform-level events (e.g., Super Admin / login); workspace events always carry `workspace_id`. |

*(Note: `purchase_orders.po_number` currently serves as a FK target for `invoices.po_number` and `purchase_order_items.po_number`. When making `(workspace_id, po_number)` composite unique instead of globally unique, FKs referencing `po_number` should reference `purchase_orders.po_id` or composite `(workspace_id, po_number)` — detailed in Section 11.)*

### Workspace Membership & Authorization Flow
```mermaid
flowchart LR
    Req["Request + Bearer JWT + X-Workspace-Id"] --> JwtCheck{"JWT Valid?"}
    JwtCheck -->|No| R401["401 Unauthorized"]
    JwtCheck -->|Yes| SuperCheck{"Is Super Admin?"}
    SuperCheck -->|Yes & Platform Route| AllowPlatform["Allow Platform Action"]
    SuperCheck -->|No / Workspace Route| MemberCheck{"Active Member of X-Workspace-Id?"}
    MemberCheck -->|No / Suspended| R403["403 Forbidden"]
    MemberCheck -->|Yes| LoadRole["Load Role + Permissions"]
    LoadRole --> PermCheck{"Has Required Permission?"}
    PermCheck -->|No| R403
    PermCheck -->|Yes| SetRls["SET LOCAL app.current_workspace_id"]
```

---

## 7. Database Schema & ER Diagram (New Phase 4 Tables)

### New Tables Proposed
1. **`user_profiles`**
   - `id` (UUID PK, matches Supabase `auth.users.id`), `email` (`String(255)` unique, not null), `full_name` (`String(255)`), `is_super_admin` (`Boolean`, default `false`), `is_active` (`Boolean`, default `true`), `email_verified` (`Boolean`, default `false`), `last_login_at` (`DateTime(tz)`), `created_at`, `updated_at`.
2. **`workspaces`**
   - `id` (UUID PK), `workspace_id` (`String(64)` unique, indexed), `name` (`String(255)`), `slug` (`String(100)` unique), `gstin` (`String(15)`, nullable), `owner_user_id` (UUID FK -> `user_profiles.id`), `is_demo_workspace` (`Boolean`, default `false`), `is_active` (`Boolean`, default `true`), `settings_json` (`JSONB`), `created_at`, `updated_at`.
3. **`roles`**
   - `id` (UUID PK), `role_key` (`String(64)` unique — `super_admin`, `workspace_owner`, `workspace_admin`, `finance_manager`, `accountant`, `viewer`), `name` (`String(100)`), `description` (`Text`), `is_system_role` (`Boolean`, default `true`), `workspace_id` (UUID FK -> `workspaces.id`, nullable for system roles, enabling future custom roles per workspace), `created_at`, `updated_at`.
4. **`permissions`**
   - `id` (UUID PK), `permission_key` (`String(100)` unique — e.g. `invoices:read`, `invoices:write`, `payments:record`), `module` (`String(64)`), `description` (`Text`).
5. **`role_permissions`**
   - `role_id` (UUID FK -> `roles.id` `ON DELETE CASCADE`), `permission_id` (UUID FK -> `permissions.id` `ON DELETE CASCADE`), Composite PK `(role_id, permission_id)`.
6. **`workspace_members`**
   - `id` (UUID PK), `workspace_id` (UUID FK -> `workspaces.id` `ON DELETE CASCADE`), `user_id` (UUID FK -> `user_profiles.id` `ON DELETE CASCADE`), `role_id` (UUID FK -> `roles.id`), `status` (`String(32)` — `active`, `suspended`, `removed`), `invited_by` (UUID FK -> `user_profiles.id`, nullable), `joined_at` (`DateTime(tz)`), `created_at`, `updated_at`. Unique `(workspace_id, user_id)`.
7. **`workspace_invitations`**
   - `id` (UUID PK), `invitation_id` (`String(64)` unique), `workspace_id` (UUID FK -> `workspaces.id` `ON DELETE CASCADE`), `email` (`String(255)`, indexed), `role_id` (UUID FK -> `roles.id`), `token_hash` (`String(64)` unique — SHA-256 of opaque token; raw token never stored!), `status` (`String(32)` — `pending`, `accepted`, `rejected`, `expired`, `revoked`), `invited_by` (UUID FK -> `user_profiles.id`), `expires_at` (`DateTime(tz)`), `accepted_at` (`DateTime(tz)`, nullable), `created_at`, `updated_at`.
8. **`security_events`** (Immutable append-only)
   - `id` (UUID PK), `event_id` (`String(64)` unique), `event_type` (`String(64)`, indexed — `login_success`, `login_failed`, `logout`, `role_changed`, `member_invited`, `member_suspended`, `ownership_transferred`, `cross_tenant_denied`), `actor_user_id` (UUID nullable), `workspace_id` (UUID nullable, indexed), `ip_address` (`String(64)`, masked/truncated if required), `user_agent` (`String(255)`), `details` (`JSONB`), `created_at` (`DateTime(tz)`).

### Multi-Tenant ER Diagram
```mermaid
erDiagram
    USER_PROFILES ||--o{ WORKSPACE_MEMBERS : "belongs to"
    WORKSPACES ||--o{ WORKSPACE_MEMBERS : "has"
    ROLES ||--o{ WORKSPACE_MEMBERS : "assigned"
    ROLES ||--o{ ROLE_PERMISSIONS : "grants"
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : "mapped"
    WORKSPACES ||--o{ WORKSPACE_INVITATIONS : "issues"
    WORKSPACES ||--o{ VENDORS : "owns"
    WORKSPACES ||--o{ PURCHASE_ORDERS : "owns"
    WORKSPACES ||--o{ INVOICES : "owns"
    WORKSPACES ||--o{ GOODS_RECEIPTS : "owns"
    WORKSPACES ||--o{ RECONCILIATIONS : "owns"
    WORKSPACES ||--o{ PAYMENT_RECORDS : "owns"
    WORKSPACES ||--o{ DOCUMENT_EMBEDDINGS : "isolates"
    WORKSPACES ||--o{ NOTIFICATIONS : "scopes"
    WORKSPACES ||--o{ AUDIT_LOGS : "records"
    WORKSPACES ||--o{ SECURITY_EVENTS : "audits"
```

---

## 8. RBAC Permission Matrix

**Legend:** `R` = Read, `W` = Create/Edit, `A` = Approve/Decide/Manage, `—` = Denied.

| Module / Capability | Super Admin | Workspace Owner | Workspace Admin | Finance Manager | Accountant | Viewer |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| Dashboard & Overview | R (All) | R | R | R | R | R |
| Invoices (Upload, Extract, View) | R | R/W/A | R/W | R/W/A | R/W | R |
| Vendors (CRUD, Activate) | R | R/W/A | R/W/A | R/W | R | R |
| Purchase Orders (Create, Approve) | R | R/W/A | R/W | R/W/A | R/W | R |
| Goods Receipts (GRN) | R | R/W | R/W | R/W | R/W | R |
| 3-Way Reconciliation | R | R/W/A | R/W | R/W/A | R/W | R |
| AI Investigations & Semantic Search | R | R/W | R/W | R/W | R/W | R |
| HITL Approval Decisions | —* | R/A | R | R/A | R | R |
| Payment Ledger Recording | —* | R/W | R | R/W | R/W | R |
| Financial Intel & Action Center | R | R/W | R/W | R/W | R/W | R |
| Notifications & Preferences | R | R/W | R/W | R/W | R (Own/Read) | R (Read) |
| Team & Invitations | R/A | R/W/A | R/W/A | R | — | — |
| Workspace Settings & Roles | R/A | R/W/A | R/W | — | — | — |
| Audit & Security Center | R (All) | R | R | R (Finance) | — | — |

*\*Super Admin manages platform health/workspaces without silently approving company financial payouts unless explicitly a member of that workspace.*

### RBAC Permission Flow
```mermaid
flowchart TD
    A["Endpoint declares require_permission('payments:record')"] --> B["Resolve WorkspaceMemberORM(user_id, workspace_id, status='active')"]
    B --> C["Fetch role_permissions for member.role_id"]
    C --> D{"'payments:record' in permissions?"}
    D -->|No| E["Log security_event(access_denied) -> HTTP 403"]
    D -->|Yes| F["Execute tenant-scoped handler"]
```

---

## 9. API Authorization Design

```python
# Representative FastAPI Dependency Chain (Pseudocode)
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> UserProfileORM:
    claims = verify_supabase_jwt(credentials.credentials)  # verifies sig, exp, iss, aud -> 401 on fail
    user = await load_active_user_by_auth_id(session, claims["sub"])
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive user.")
    return user

async def get_current_workspace(
    x_workspace_id: str = Header(..., alias="X-Workspace-Id"),
    user: UserProfileORM = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceContext:
    member = await load_active_membership(session, user.id, x_workspace_id)
    if not member:
        await log_security_event(session, "cross_tenant_denied", user.id, x_workspace_id)
        raise HTTPException(status_code=403, detail="Workspace access denied.")
    await session.execute(text("SELECT set_config('app.current_workspace_id', :wid, true)"), {"wid": str(member.workspace_id)})
    return WorkspaceContext(user=user, workspace_id=member.workspace_id, role=member.role, permissions=...)

def require_permission(perm_key: str):
    async def _checker(ctx: WorkspaceContext = Depends(get_current_workspace)) -> WorkspaceContext:
        if perm_key not in ctx.permissions:
            raise HTTPException(status_code=403, detail=f"Missing permission: {perm_key}")
        return ctx
    return _checker
```

- **HTTP `401 Unauthorized`:** Missing, malformed, expired, or invalid-signature JWT.
- **HTTP `403 Forbidden`:** Valid JWT, but user is not an active member of `X-Workspace-Id`, membership is suspended, or role lacks required permission.

---

## 10. PostgreSQL RLS Strategy

### RLS Data Access Flow
```mermaid
sequenceDiagram
    participant API as FastAPI (Non-superuser app_user role)
    participant PG as PostgreSQL RLS Engine
    participant T as Tenant Table (e.g. invoices)

    API->>PG: BEGIN TRANSACTION
    API->>PG: SELECT set_config('app.current_workspace_id', '<uuid>', true)
    API->>PG: SELECT * FROM invoices WHERE invoice_id = ...
    PG->>T: Evaluate USING (workspace_id = current_setting('app.current_workspace_id', true)::uuid)
    T-->>API: Only matching workspace rows returned
    API->>PG: COMMIT
```

- **Critical Infrastructure Fix:** Backend database connection (`DATABASE_URL`) should use a dedicated PostgreSQL role (`vyaparsetu_app`) **without `BYPASSRLS`**, or execute `SET LOCAL ROLE vyaparsetu_app` per transaction, so RLS is genuinely enforced even if an application query omits `.where(Model.workspace_id == ctx.workspace_id)`.
- **Dual-Mode Policy Support:**
  - `USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)` for backend requests.
  - `WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)` on inserts/updates.
  - `audit_logs` & `security_events`: `INSERT` allowed for active context; `UPDATE`/`DELETE` **denied** at DB policy level (append-only immutability).

---

## 11. Existing Data Migration Plan (Zero Data Loss)

Migrations `0001`–`0010` remain **100% untouched**. Multi-tenancy is introduced via two safe additive migrations:

1. **Migration `0011_phase4_auth_workspaces_rbac.py`:**
   - Create `user_profiles`, `workspaces`, `roles`, `permissions`, `role_permissions`, `workspace_members`, `workspace_invitations`, `security_events`.
   - Seed the 6 system roles + permission matrix.
   - Insert `WSP-DEMO-001` (`"VyaparSetu Demo Workspace"`, `is_demo_workspace=True`).
   - Add **nullable** `workspace_id` (`UUID` FK -> `workspaces.id`) to the tenant tables (`vendors`, `purchase_orders`, `purchase_order_items`, `goods_receipts`, `goods_receipt_items`, `reconciliations`, `reconciliation_line_items`, `document_batches`, `invoices`, `investigation_reports`, `approval_requests`, `payment_records`, `notifications`, `notification_preferences`, `document_embeddings`, `audit_logs`).
2. **Data Backfill & Validation (Inside Migration `0011`):**
   - `UPDATE <table> SET workspace_id = (SELECT id FROM workspaces WHERE workspace_id = 'WSP-DEMO-001') WHERE workspace_id IS NULL;`
   - **Validation Queries (must return `0` before proceeding):**
     - `SELECT COUNT(*) FROM invoices WHERE workspace_id IS NULL;`
     - `SELECT COUNT(*) FROM invoices i LEFT JOIN vendors v ON i.vendor_id = v.vendor_id WHERE i.vendor_id IS NOT NULL AND i.workspace_id <> v.workspace_id;`
3. **Migration `0012_phase4_enforce_not_null_and_rls.py`:**
   - Alter `workspace_id` to `NOT NULL` on all tenant tables (except `audit_logs.workspace_id` which stays nullable for platform-level events).
   - Replace global unique constraints (`vendors.gstin`, `purchase_orders.po_number`, `reconciliations.reconciliation_number`, `notifications.dedup_key`, `notification_preferences.preference_key`, `document_embeddings.(source_type, source_id, embedding_model)`) with composite `(workspace_id, ...)` unique constraints.
   -Note on `invoices.po_number` FK: drop global `po_number` unique constraint after updating FK to composite `(workspace_id, po_number)` or `po_id`.
   - Apply `ENABLE ROW LEVEL SECURITY` + `CREATE POLICY` across all tenant tables.
4. **Rollback Strategy:** `downgrade()` of `0012` drops RLS policies and restores nullable `workspace_id`; `downgrade()` of `0011` drops the new tables/columns without touching `0001`–`0010` business rows. Always take a Supabase `pg_dump` snapshot prior to running `0011`/`0012`.

---

## 12. Team Invitation Architecture

- **Creation:** Only `Workspace Owner`, `Workspace Admin`, or `Super Admin` can invite (`POST /api/v1/workspaces/{id}/invitations`). Generates a 256-bit random token, emails/returns the invite link once, and stores only `SHA-256(token)` in `workspace_invitations.token_hash` with `expires_at = now + 72h`.
- **Acceptance (`POST /api/v1/invitations/accept`):** Requires authenticated user whose verified email matches `workspace_invitations.email` (case-insensitive); checks `status == 'pending'` and `expires_at > now`; creates `workspace_members` row in an atomic transaction; marks invitation `accepted`; logs `security_events` + `audit_logs`.
- **Ownership Transfer:** Only current `Workspace Owner` can transfer ownership to an existing `active` member; updates `workspaces.owner_user_id`, swaps roles in `workspace_members`, and writes immutable `security_events`.

---

## 13. Audit and Security Center

- **Tracked Events (`security_events` + `audit_logs`):** `login_success`, `login_failed`, `session_refreshed`, `logout`, `role_changed`, `member_invited`, `member_accepted`, `member_suspended`, `member_removed`, `ownership_transferred`, `cross_tenant_denied`, plus all existing financial/approval/payment audit events.
- **Immutability:** RLS policies forbid `UPDATE` and `DELETE` on `audit_logs` and `security_events`.

---

## 14. Security Threat Model

| Threat | Mitigation | Test Scenario |
|---|---|---|
| **JWT Spoofing** | Verify signature via Supabase JWKS + `iss` + `aud` + `exp` | Forged/expired/wrong-issuer JWT returns `401`. |
| **Workspace Switching / IDOR** | `get_current_workspace` checks `workspace_members` for `(user_id, X-Workspace-Id)` | User A passing Workspace B's ID or `INV-B` gets `403`/`404`. |
| **Privilege Escalation** | `require_permission` enforces role matrix server-side; `Workspace Admin` cannot assign `Super Admin` | `Viewer` or `Accountant` calling `POST /approvals/{id}/decision` gets `403`. |
| **Invitation Token Abuse** | Store `SHA-256(token)`, 72h expiry, email-match check, single-use | Expired, already-accepted, or wrong-email user gets `403`/`400`. |
| **Semantic Search Cross-Tenant Leakage** | Mandatory `workspace_id` filter on `DocumentEmbeddingORM` + RLS on `document_embeddings` | Query in Workspace B never returns Workspace A embeddings. |
| **Service-Role Key Leakage** | `SUPABASE_SERVICE_ROLE_KEY` backend-only; frontend uses `VITE_SUPABASE_ANON_KEY` only | Build & API responses inspected for zero secret leakage. |
| **Background Job Isolation** | Indexing/sync jobs accept explicit `workspace_id` and run per-tenant | Indexing Workspace A never indexes Workspace B documents. |

---

## 15. Testing Strategy

- **Unit & API Tests (`pytest`):** Mocked JWKS/claims + isolated tenant fixtures testing `401`, `403`, all 6 roles across all modules, cross-tenant IDOR, cross-tenant pgvector search, invitation expiry/email mismatch, and regression of all 74 existing Phase 1–3.6 tests.
- **RLS & Migration Tests:** Execute `0011` and `0012` on a staging branch/test DB, verify 0 orphaned rows, verify `vyaparsetu_app` role cannot read Workspace B rows when `app.current_workspace_id` is set to Workspace A.
- **Frontend E2E Tests:** Login/signup/forgot-password flows, workspace switcher, permission-hidden controls, `401` session-expiry redirect, and Team Management UI.

---

## 16. Implementation Milestones (M1–M7)

| Milestone | Scope | Key Deliverables |
|---|---|---|
| **M1: Auth & User Profiles** | Supabase Auth + FastAPI JWT validation (`PyJWT[crypto]`) | `user_profiles`, `auth_service.py`, `api/v1/auth.py`, `401` tests |
| **M2: Multi-Tenant Workspaces & Migration** | `workspaces`, `workspace_members`, `0011` & `0012` migrations, `workspace_id` scoping across services | `workspace_service.py`, `api/v1/workspaces.py`, demo backfill & RLS verification |
| **M3: RBAC & Granular Permissions** | `roles`, `permissions`, `role_permissions`, `require_permission()` across all routers | `rbac_service.py`, full permission matrix enforcement + tests |
| **M4: Database Security & RLS Enforcement** | Non-bypass `vyaparsetu_app` role, transaction-scoped `set_config`, RLS policies on all 16+8 tables | RLS policy verification tests, cross-tenant isolation tests |
| **M5: Team Management & Invitations** | `workspace_invitations`, token hashing, accept/reject, role updates, suspend, ownership transfer | `invitation_service.py`, `api/v1/team.py`, token security tests |
| **M6: Audit & Security Center** | `security_events`, login/failure/role-change logging, immutable RLS, Security Center API | `security_audit_service.py`, `api/v1/security.py` |
| **M7: Frontend Auth, Workspace Switcher & QA** | Login/Signup/Reset pages, `@supabase/supabase-js`, workspace selector, Team/Security UI, E2E QA | `LoginPage.jsx`, `TeamPage.jsx`, `SecurityCenterPage.jsx`, full `pytest` + `npm run build` + browser QA |

---

## 17. Risks & Dependencies

- **New Dependencies Needed (Phase 4 M1/M7):**
  - Backend: `PyJWT[crypto]` (for Supabase JWKS signature verification).
  - Frontend: `@supabase/supabase-js` (for Supabase Auth session & token refresh).
- **Risk — Composite FK Migration on `invoices.po_number`:** Changing `purchase_orders.po_number` from globally unique to `(workspace_id, po_number)` requires updating the existing FK on `invoices` and `purchase_order_items` carefully in `0012` without breaking existing rows.
- **Risk — Legacy Demo Data Access:** New authenticated users signing up will **not** automatically see `WSP-DEMO-001` unless explicitly granted access or given an "Explore Demo Workspace" opt-in.

---

## 18. Open Decisions Requiring Your Approval

1. **Auth Provider & Token Verification:** Approve **Supabase Auth** + `PyJWT[crypto]` (JWKS) on the backend and `@supabase/supabase-js` on the frontend?
2. **Demo Workspace Onboarding:** Should newly registered users start with a **clean empty company workspace** (recommended for SaaS isolation), or have an optional read-only toggle to view `WSP-DEMO-001`?
3. **Purchase Order FK Refactor in `0012`:** Approve updating `invoices.po_number` / `purchase_order_items.po_number` FKs to composite `(workspace_id, po_number)` so different companies can independently use `PO-2026-001`?
4. **Super Admin Scope:** Confirm that `Super Admin` is a platform-level flag (`user_profiles.is_super_admin`) for workspace/system administration and does **not** bypass financial HITL approval rules?

---

## 19. Acceptance Criteria (Phase 4 Overall)

- `100%` of business endpoints require valid JWT (`401` otherwise) and active workspace membership (`403` otherwise).
- Zero cross-tenant leakage across REST APIs, pgvector semantic search, Action Center, and Notifications (enforced by both FastAPI and PostgreSQL RLS).
- All existing Phase 1–3.6 demo records preserved in `WSP-DEMO-001` with `0` orphaned rows.
- All Phase 1–3.6 and Phase 4 tests pass (`pytest` + `npm run build` + browser E2E).
