# VyaparSetu AI — Phase 4 M1: Authentication & User Management
## Detailed Implementation Plan (Planning Only)

> **Status:** Revised Plan — Ready for Final Implementation Approval (No source code, migrations, packages, `.env`, or database records modified).
> **Project Root:** `C:\VyaparSetuAI-Fresh`
> **Scope:** Phase 4 M1 ONLY (Authentication, Explicit-Algorithm JWT/JWKS Verification, `user_profiles` + `vyaparsetu_app` NOBYPASSRLS Coordination, Frontend Auth Flows & Protected Routes). Workspace membership, invitations & full RBAC are deferred to M2/M3.

---

## 1. Existing Authentication Assessment

Inspection of the current codebase confirms:
- **Backend (`backend/app/main.py`, `backend/app/api/v1/router.py`, `backend/app/core/config.py`):**
  - No authentication middleware or FastAPI security dependencies exist.
  - All `/api/v1/*` routes are currently unauthenticated (`Single-Workspace Demo Mode`).
  - `Settings` in `config.py` has no `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, or `AUTH_REQUIRED` fields.
  - `.env.example` does not yet list Supabase Auth variables (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`).
- **Frontend (`frontend/src/api/client.js`, `frontend/src/App.jsx`, `frontend/package.json`):**
  - `apiClient` (`axios.create`) sends no `Authorization: Bearer <token>` header and has no `401` response interceptor.
  - `App.jsx` renders all routes openly inside `<AppShell>` with no `<ProtectedRoute>` wrapper, no auth pages, and no `AuthContext`.
- **Installed Packages:**
  - Backend: No `PyJWT` or `cryptography` installed.
  - Frontend: No `@supabase/supabase-js` installed.

---

## 2. Proposed Architecture

1. **Identity Provider:** **Supabase Auth** (`GoTrue`) manages user registration, password hashing, email verification, password reset emails, and short-lived access JWTs + refresh tokens.
2. **Backend Verification (Fail-Closed, Explicit Algorithms):** FastAPI validates every `Authorization: Bearer <token>` JWT using **`PyJWT[crypto]`** (`jwt.PyJWKClient` against `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` with TTL caching and key-rotation refresh). **Only explicitly configured asymmetric algorithms (`SUPABASE_JWT_ALGORITHMS`, e.g., `["ES256", "RS256"]`) are accepted — automatic HS256 fallback is strictly prohibited.**
3. **Application User Profile Synchronization & Verified Email Gate:** On authenticated requests, FastAPI derives identity strictly from the verified JWT `sub` claim (`auth_user_id`), upserts `user_profiles`, and **never** treats the mere presence of an `email` claim as proof of verification. Business APIs require `require_verified_user` (`403` if unverified), while auth & email-verification flows remain accessible.
4. **Database Role & RLS Coordination:** `user_profiles` RLS policies are coordinated with a dedicated `vyaparsetu_app` (`NOBYPASSRLS`) PostgreSQL role and transaction-scoped `set_config('app.current_user_id', ...)` — never claiming RLS protection over a `BYPASSRLS` owner connection.
5. **Backward Compatibility & Legacy Tests:**
   - Public endpoints: `GET /api/v1/health`, `GET /api/v1/auth/status`.
   - Auth/verification endpoints (JWT required, unverified email allowed): `GET /api/v1/auth/me`, `PATCH /api/v1/auth/me`, `POST /api/v1/auth/logout`.
   - Protected business endpoints: All Phase 1–3.6 business routers require `Depends(require_verified_user)` (`AUTH_REQUIRED=True` in production). Legacy Phase 1–3.6 unit tests use a **pytest-only** dependency override in `tests/conftest.py`, explicitly bypassed/excluded in `tests/test_auth.py` and never present in production startup. Phase 3.5/3.6 HITL approval safeguards remain intact, and new users are never granted access to `WSP-DEMO-001`.

---

## 3. Authentication Flow Diagram

```mermaid
sequenceDiagram
    actor U as User
    participant FE as React App (@supabase/supabase-js)
    participant SA as Supabase Auth
    participant API as FastAPI (PyJWT + JWKS)
    participant DB as PostgreSQL (user_profiles + audit_logs)

    U->>FE: Signup / Login (email, password)
    FE->>SA: auth.signUp() / auth.signInWithPassword()
    SA-->>FE: Session (access_token JWT, refresh_token)
    FE->>API: GET /api/v1/auth/me (Authorization: Bearer JWT)
    API->>SA: Fetch cached JWKS (if cache miss/rotated)
    API->>API: Verify signature, exp, nbf, iss, aud, sub
    API->>DB: Upsert user_profiles (id=sub, email, email_verified) + AuditLogORM
    API-->>FE: 200 OK {user_id, email, full_name, is_active, email_verified}

    Note over FE,API: On 401 (expired/invalid token)
    API-->>FE: 401 Unauthorized
    FE->>SA: auth.refreshSession()
    alt Refresh succeeds
        SA-->>FE: New access_token
        FE->>API: Retry request
    else Refresh fails
        FE->>FE: Clear session & redirect to /login?reason=session_expired
    end
```

---

## 4. Backend File-by-File Implementation Plan

| File | Action | Details |
|---|---|---|
| `backend/app/core/config.py` | Modify | Add `AUTH_REQUIRED: bool = True`, `SUPABASE_URL: str = ""`, `SUPABASE_JWT_AUDIENCE: str = "authenticated"`, `SUPABASE_JWT_ALGORITHMS: str = "RS256,ES256"`, `SUPABASE_JWKS_CACHE_TTL_SECONDS: int = 3600`, `DB_APP_ROLE: Optional[str] = "vyaparsetu_app"`. Never expose `SUPABASE_JWT_SECRET` or service-role keys in frontend variables, responses, or logs. |
| `backend/app/core/database.py` | Modify | When `DB_APP_ROLE` (`vyaparsetu_app`, `NOBYPASSRLS`) is configured, set transaction-scoped `SET LOCAL ROLE vyaparsetu_app` and `set_config('app.current_user_id', ...)` for authenticated user queries. |
| `backend/app/db/models.py` | Modify | Add `UserProfileORM` (`user_profiles`); reuse `AuditLogORM` for auth audit events. |
| `backend/alembic/versions/0011_phase4_m1_user_profiles.py` | Create | Additive migration creating `user_profiles`, creating/granting `vyaparsetu_app` (`NOBYPASSRLS`) role if absent, enabling RLS + `USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)` policy, and documenting `downgrade()` rollback. Does not touch `0001`–`0010` or create M2 workspace tables. |
| `backend/app/services/jwt_service.py` | Create | `JWKSKeyProvider` (TTL cache, single refresh on unknown `kid`, fail-closed on unreachable JWKS), `verify_supabase_jwt(token, settings)` validating signature using **explicitly configured `SUPABASE_JWT_ALGORITHMS` only (no automatic HS256 fallback)**, `exp`, `nbf`, `iss`, `aud`, and `sub` UUID. |
| `backend/app/services/auth_service.py` | Create | `sync_user_profile(session, claims)` (derives identity strictly from `sub`; checks explicit `email_confirmed_at` / `user_metadata.email_verified` — never treats presence of `email` claim as verified), `update_user_profile`, `record_auth_event` (`AuditLogORM` with `mask_sensitive_text`). |
| `backend/app/api/deps.py` | Create | `get_current_user` (`401` on missing/invalid/expired JWT, `403` if `is_active=False`), `require_verified_user` (`403` if `email_verified=False`). |
| `backend/app/api/v1/auth.py` | Create | `GET /api/v1/auth/status` (public), `GET /api/v1/auth/me`, `PATCH /api/v1/auth/me`, `POST /api/v1/auth/logout` (JWT required, unverified email allowed so verification flows work). |
| `backend/app/api/v1/router.py` | Modify | Mount `auth.router` and apply `dependencies=[Depends(require_verified_user)]` to all Phase 1–3.6 business routers, keeping `health.router` public. |
| `.env.example` | Modify | Document `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ALGORITHMS`, `AUTH_REQUIRED`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` (placeholders only; never `SUPABASE_JWT_SECRET` or service-role key in `VITE_*`). |

---

## 5. Frontend File-by-File Implementation Plan

| File | Action | Details |
|---|---|---|
| `frontend/src/lib/supabase.js` | Create | Initializes `createClient(import.meta.env.VITE_SUPABASE_URL, import.meta.env.VITE_SUPABASE_ANON_KEY)` with `persistSession: true`, `autoRefreshToken: true`. Uses **only** public anon key (never service-role key). |
| `frontend/src/context/AuthContext.jsx` | Create | Provides `{ user, profile, session, loading, signIn, signUp, signOut, resetPasswordForEmail, updatePassword, refreshProfile }`, listens to `supabase.auth.onAuthStateChange`, syncs `/api/v1/auth/me`. |
| `frontend/src/api/client.js` | Modify | Add request interceptor attaching `Authorization: Bearer <access_token>` from Supabase session; add response interceptor handling `401` (attempt `refreshSession()`, else sign out & redirect to `/login?expired=1`). |
| `frontend/src/components/auth/ProtectedRoute.jsx` | Create | Shows loading spinner while auth resolves; redirects unauthenticated users to `/login`; optionally gates unverified emails to `/verify-email`. |
| `frontend/src/pages/LoginPage.jsx` | Create | Email/password login, "Forgot password?" link, session-expired banner, error handling. |
| `frontend/src/pages/SignupPage.jsx` | Create | Full name, email, password, confirm password, triggers Supabase `signUp` with email redirect to `/verify-email`. |
| `frontend/src/pages/ForgotPasswordPage.jsx` | Create | Requests password reset email via `supabase.auth.resetPasswordForEmail()`. |
| `frontend/src/pages/ResetPasswordPage.jsx` | Create | Handles Supabase recovery link and calls `supabase.auth.updateUser({ password })`. |
| `frontend/src/pages/VerifyEmailPage.jsx` | Create | Displays verification instructions, resend verification email button, and confirmation state. |
| `frontend/src/components/layout/AppShell.jsx` | Modify | Add User Profile menu (name, email, verification badge, Profile modal, Sign Out button) in header next to `NotificationBell`. |
| `frontend/src/App.jsx` | Modify | Wrap app in `<AuthProvider>`, define public routes (`/login`, `/signup`, `/forgot-password`, `/reset-password`, `/verify-email`) and wrap `<AppShell>` routes in `<ProtectedRoute>`. |

---

## 6. Database Impact & Rollback Strategy (M1 Only)

- **Supabase-Managed (`auth.users`):** Owns credentials, password hashes, email verification tokens, password reset tokens, and refresh tokens.
- **Application-Managed (`user_profiles` — Migration `0011`):**
  - `id` (`UUID` PK, matches `auth.users.id`)
  - `email` (`String(255)`, unique, not null, indexed)
  - `full_name` (`String(255)`, nullable)
  - `is_active` (`Boolean`, default `True`, not null)
  - `email_verified` (`Boolean`, default `False`, not null)
  - `last_login_at` (`DateTime(tz)`, nullable)
  - `created_at`, `updated_at` (`DateTime(tz)`, not null)
- **RLS & Dedicated Role (`vyaparsetu_app`):**
  - Migration `0011` creates/verifies the `vyaparsetu_app` role (`NOSUPERUSER NOBYPASSRLS`), grants `SELECT, INSERT, UPDATE` on `user_profiles` (plus existing operational tables), enables `ROW LEVEL SECURITY` on `user_profiles`, and creates self-scoped policies `USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)`.
  - **Rollback (`downgrade()`):** Drops the `user_profiles` RLS policies, disables RLS on `user_profiles`, and drops `user_profiles` cleanly without touching `0001`–`0010` or any business data.
- **Deferred to M2:** `workspaces`, `workspace_members`, `roles`, `permissions`, and `workspace_id` backfills are **not** created in M1. New users do not gain access to `WSP-DEMO-001`.

---

## 7. Dependencies & Versions

| Side | Package | Recommended Version | Purpose |
|---|---|---|---|
| Backend | `PyJWT[crypto]` | `>=2.9.0,<3.0.0` (with `cryptography>=43.0.0`) | Verify Supabase RS256/ES256 JWKS and HS256 JWTs in FastAPI. |
| Frontend | `@supabase/supabase-js` | `^2.49.0` | Official Supabase Auth SDK (signup, login, email verification, password reset, auto token refresh). |

---

## 8. API Endpoint Specifications (M1)

| Method | Path | Auth | Request / Query | Response (`200 OK`) | Error Codes |
|---|---|---|---|---|---|
| `GET` | `/api/v1/health` | Public | — | Existing health payload | `503` if DB down |
| `GET` | `/api/v1/auth/status` | Public | — | `{auth_required, provider: "supabase", supabase_configured}` (no secrets) | — |
| `GET` | `/api/v1/auth/me` | `Bearer JWT` | — | `{user_id, email, full_name, email_verified, is_active, last_login_at}` | `401` invalid/expired JWT, `403` inactive user |
| `PATCH` | `/api/v1/auth/me` | `Bearer JWT` | `{full_name}` | Updated profile payload | `401`, `422` |
| `POST` | `/api/v1/auth/logout` | `Bearer JWT` | — | `{status: "logged_out"}` (writes `AuditLogORM`) | `401` |

---

## 9. Security Considerations

- **JWT Validation (Fail-Closed):** Strictly validate signature using **explicitly configured `SUPABASE_JWT_ALGORITHMS` only** (no automatic HS256 fallback), `exp`, `nbf`, `iss == "{SUPABASE_URL}/auth/v1"`, `aud == "authenticated"`, and non-empty `sub` UUID.
- **Email Verification Integrity:** Never treat the presence of an `email` claim as verification; require explicit confirmation (`email_confirmed_at` / `user_metadata.email_verified == True`). Unverified users receive `403` on business APIs while retaining access to `/auth/me`, `/auth/logout`, and `/verify-email`.
- **JWKS Rotation & Caching:** Cache JWKS keys in memory for `SUPABASE_JWKS_CACHE_TTL_SECONDS` (1h); on unknown `kid`, force one refresh before failing closed with `401`.
- **Database Role Honesty:** Enforce `user_profiles` RLS via `vyaparsetu_app` (`NOBYPASSRLS`) and `set_config('app.current_user_id', ...)`; never claim RLS protection over a `BYPASSRLS` connection.
- **Token & Secret Hygiene:** Never log raw JWTs, `SUPABASE_JWT_SECRET`, or `SUPABASE_SERVICE_ROLE_KEY`; never expose secrets in `VITE_*` frontend variables or screenshots.
- **Password Reset & Email Verification:** Delegated to Supabase Auth signed recovery/verification links; `require_verified_email` blocks unverified accounts from sensitive actions (`403`).
- **CORS & Rate Limiting:** Restrict `CORS_ORIGINS` to explicit origins (`http://localhost:5173`, `http://127.0.0.1:5173`); rely on Supabase Auth built-in rate limits for login/signup/reset and document FastAPI edge rate-limiting for production deployment.
- **Audit Events:** Log `auth_profile_synced`, `auth_profile_updated`, `auth_logout`, and `auth_denied` to `AuditLogORM` with masked email.

---

## 10. Testing Strategy

- **Backend Auth & JWT Tests (`backend/tests/test_auth.py`):**
  1. Missing `Authorization` header -> `401`.
  2. Malformed/tampered JWT signature -> `401`.
  3. Expired (`exp` in past) & future `nbf` JWT -> `401`.
  4. Wrong `iss` or wrong `aud` -> `401`.
  5. Valid JWT -> auto-creates/syncs `UserProfileORM`, returns `200` on `GET /api/v1/auth/me`, ignores any spoofed `user_id` header/param.
  6. Inactive user (`is_active=False`) -> `403`.
  7. JWKS key rotation (unknown `kid` triggers refresh and succeeds).
  8. Protected existing endpoints (`/invoices`, `/vendors`, `/financial-intelligence/dashboard`, `/action-center`, `/notifications`) reject unauthenticated calls with `401` when `AUTH_REQUIRED=True`.
  9. Full regression of all 74 existing Phase 1–3.6 tests (using clean test dependency override for `get_current_user` where appropriate).
- **Frontend Auth Tests & Browser E2E:**
  - Unauthenticated visit to `/`, `/invoices`, `/financial-intelligence`, `/action-center` redirects to `/login`.
  - Signup, login, forgot password, reset password, email verification, logout, and session expiry (`401` -> redirect to `/login`) verified in live browser with zero console/secret leaks.

---

## 11. Acceptance Criteria (M1)

1. `100%` of protected `/api/v1/*` routes return `401` without a valid JWT when `AUTH_REQUIRED=True`.
2. `GET /api/v1/health` and `GET /api/v1/auth/status` remain accessible without authentication.
3. `UserProfileORM` syncs exclusively from verified JWT `sub`/`email` claims.
4. Frontend enforces `<ProtectedRoute>` and attaches `Authorization: Bearer` automatically via `apiClient`.
5. All 74 existing backend tests + new `test_auth.py` suite pass, and `npm run build` succeeds.

---

## 12. Approved Decisions & Remaining Operational Dependencies

- **Approved Decisions:**
  1. Supabase Auth + `PyJWT[crypto]` + `@supabase/supabase-js` approved.
  2. `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` configured via env vars (zero secrets in frontend).
  3. Verified email required (`403` on business APIs when unverified; auth/verification flows remain accessible).
  4. Pytest-only `conftest.py` dependency override for legacy Phase 1–3.6 tests (never applied to `test_auth.py` or production startup).
- **Remaining Operational Dependency:** `SUPABASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` must be populated in `.env` before live browser E2E testing against Supabase Auth.

---

## 13. Step-by-Step Implementation Sequence

1. Install `PyJWT[crypto]` (backend) and `@supabase/supabase-js` (frontend).
2. Extend `config.py` and `.env.example` with Supabase Auth settings.
3. Add `UserProfileORM` to `models.py` and create + apply migration `0011_phase4_m1_user_profiles.py`.
4. Implement `jwt_service.py`, `auth_service.py`, `api/deps.py`, and `api/v1/auth.py`, and wire `Depends(get_current_user)` in `router.py`.
5. Implement `supabase.js`, `AuthContext.jsx`, `client.js` interceptors, `ProtectedRoute.jsx`, auth pages (`LoginPage`, `SignupPage`, `ForgotPasswordPage`, `ResetPasswordPage`, `VerifyEmailPage`), and `AppShell` profile menu.
6. Run `pytest` (legacy + `test_auth.py`), `npm run build`, and live browser/API E2E verification.
