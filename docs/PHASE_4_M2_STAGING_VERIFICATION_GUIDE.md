# Phase 4 M2 – Supabase Staging PostgreSQL 17 Verification Guide

> [!CAUTION]
> **NEVER** point `.env.staging` at your production Supabase project, **NEVER** overwrite root `.env`, and **NEVER** commit `.env.staging` or credentials to Git.

---

## 1. Create a Separate Supabase Staging Project
1. In the Supabase Dashboard, create a **new, disposable project** (e.g. `vyaparsetu-staging`).
2. Record its **Project Reference ID** (`<staging_project_ref>`) and database password (`<staging_db_password>`).
3. Ensure `backend/certs/prod-ca-2021.crt` is present (already included in the repository).

## 2. Enable `pgvector` in Staging
In the **Staging** Supabase SQL Editor, run:
```sql
CREATE EXTENSION IF NOT EXISTS vector;
SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';
```

## 3. Configure `.env.staging`
Copy `.env.staging.example` to `.env.staging` at the repository root (`C:\VyaparSetuAI-Fresh\.env.staging`) and fill in ONLY staging values:

- `APP_ENV=staging`
- `STAGING_EXPECTED_PROJECT_REF=<staging_project_ref>`
- `BLOCKED_DB_PROJECT_REFS=<your_production_project_ref>` *(recommended safety guardrail)*
- `MIGRATION_DATABASE_URL=postgresql+asyncpg://postgres.<staging_project_ref>:<staging_db_password>@aws-0-<region>.pooler.supabase.com:5432/postgres`
- `DATABASE_URL=postgresql+asyncpg://vyaparsetu_runtime.<staging_project_ref>:<staging_runtime_password>@aws-0-<region>.pooler.supabase.com:5432/postgres`
- `SUPABASE_URL=https://<staging_project_ref>.supabase.co`

## 4. Safety Checks Preventing Accidental Production Migration
1. **Separate env file**: `VYAPARSETU_ENV_FILE=.env.staging` leaves root `.env` completely untouched.
2. **`verify_migration_target_safety()` in `backend/alembic/env.py` & `backend/app/core/db_safety.py`**:
   - Blocks placeholder URLs.
   - Blocks any target in `BLOCKED_DB_PROJECT_REFS`.
   - Requires `MIGRATION_DATABASE_URL` `project_ref` to match `STAGING_EXPECTED_PROJECT_REF`.
   - Enforces role separation in staging: `MIGRATION_DATABASE_URL` must use `postgres*`, while `DATABASE_URL` must use `vyaparsetu_runtime*` (never `postgres`).
3. **`init_db_connection()` startup check in `backend/app/core/database.py`**:
   - Refuses to initialize the runtime pool in `APP_ENV=staging` if `DATABASE_URL` uses `postgres` or mismatches `STAGING_EXPECTED_PROJECT_REF`.
4. **`verify_staging_m2.py` CLI confirmation**:
   - Refuses to run if `--env-file` is `.env`, if `APP_ENV != "staging"`, or if `--confirm-ref` does not match the parsed target `project_ref`.

## 5. Exact Execution Commands (PowerShell)

```powershell
cd C:\VyaparSetuAI-Fresh\backend
$env:VYAPARSETU_ENV_FILE = ".env.staging"
$env:STAGING_RUNTIME_PASSWORD = "<staging_runtime_password>"

# 1. Run migrations (0001..0013), provision vyaparsetu_runtime password on staging,
#    verify NOBYPASSRLS/RLS/WSP-DEMO-001, and run real PostgreSQL integration tests:
.\.venv\Scripts\python.exe scripts\verify_staging_m2.py --confirm-ref <staging_project_ref>

# 2. Optional: Also test 0013 -> 0011 downgrade & recovery on disposable staging data:
.\.venv\Scripts\python.exe scripts\verify_staging_m2.py --confirm-ref <staging_project_ref> --test-downgrade
```

To run only the PostgreSQL staging test suite after migrations are applied:
```powershell
cd C:\VyaparSetuAI-Fresh\backend
$env:VYAPARSETU_ENV_FILE = ".env.staging"
$env:RUN_PG_STAGING_TESTS = "1"
.\.venv\Scripts\python.exe -m pytest -m postgres_staging -v
```
