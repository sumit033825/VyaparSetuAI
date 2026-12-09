"""
Staging-only migration, runtime-role provisioning, and PostgreSQL 17 M2 verification script.

Usage (from C:\\VyaparSetuAI-Fresh\\backend):
  $env:VYAPARSETU_ENV_FILE=".env.staging"
  .\\.venv\\Scripts\\python.exe scripts\\verify_staging_m2.py --confirm-ref <staging_project_ref>
"""

import argparse
import asyncio
import getpass
import os
from pathlib import Path
import subprocess
import sys
from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.database import _build_connect_args, build_asyncpg_url  # noqa: E402
from app.core.db_safety import extract_db_target_summary, verify_migration_target_safety  # noqa: E402


def _run_cmd(cmd: list[str], env: dict[str, str]) -> None:
    print(f"\n>>> Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {proc.returncode}: {' '.join(cmd)}")


def _extract_url_password(database_url: str) -> Optional[str]:
    """Extract raw password from DATABASE_URL in memory without logging it."""
    if not database_url or not database_url.strip():
        return None
    return make_url(build_asyncpg_url(database_url)).password


def _with_runtime_password(database_url: str, runtime_password: str) -> str:
    """Return an in-memory asyncpg URL with the provisioned runtime password, without logging it."""
    normalized = build_asyncpg_url(database_url)
    return make_url(normalized).set(password=runtime_password).render_as_string(hide_password=False)


def _resolve_runtime_password(
    database_url: str,
    *,
    prompt_password: bool = False,
    use_env_password: bool = False,
    project_ref: Optional[str] = None,
) -> tuple[str, str]:
    """Deterministically resolve runtime password without silently using stale env vars."""
    url_pw = _extract_url_password(database_url) or ""
    env_pw = os.environ.get("STAGING_RUNTIME_PASSWORD", "").strip()

    if prompt_password:
        pw = getpass.getpass(
            f"Enter staging vyaparsetu_runtime password for '{project_ref}' (hidden): "
        ).strip()
        if not pw:
            raise SystemExit("SAFETY BLOCK: --prompt-runtime-password was set but no password was entered.")
        return pw, "INTERACTIVE_GETPASS"

    if use_env_password:
        if not env_pw:
            raise SystemExit(
                "SAFETY BLOCK: --use-env-runtime-password was set but STAGING_RUNTIME_PASSWORD is empty."
            )
        return env_pw, "STAGING_RUNTIME_PASSWORD_ENV"

    if url_pw:
        if env_pw and env_pw != url_pw:
            print(
                "[staging] Ignoring stale STAGING_RUNTIME_PASSWORD env var; "
                "using DATABASE_URL password (pass --use-env-runtime-password to override)."
            )
        return url_pw, "DATABASE_URL_FROM_ENV_FILE"

    pw = getpass.getpass(
        f"Enter staging vyaparsetu_runtime password for '{project_ref}' (hidden): "
    ).strip()
    if not pw:
        raise SystemExit("SAFETY BLOCK: No runtime password available in DATABASE_URL or prompt.")
    return pw, "INTERACTIVE_GETPASS"


async def _verify_pg_state(
    settings: Settings,
    runtime_password: Optional[str] = None,
    password_source: str = "unknown",
) -> None:
    mig_url = build_asyncpg_url(settings.MIGRATION_DATABASE_URL or "")
    rt_url = (
        _with_runtime_password(settings.DATABASE_URL or "", runtime_password)
        if runtime_password
        else build_asyncpg_url(settings.DATABASE_URL or "")
    )
    mig_summary = extract_db_target_summary(mig_url)
    rt_summary = extract_db_target_summary(rt_url)
    url_pw = _extract_url_password(settings.DATABASE_URL or "")
    matches_url_pw = (runtime_password == url_pw) if (runtime_password is not None and url_pw is not None) else False
    print(
        "[staging] Auth diagnostics: "
        f"mig_user={mig_summary.username} rt_user={rt_summary.username} "
        f"host={rt_summary.host} project_ref={rt_summary.project_ref} "
        f"password_source={password_source} matches_database_url_pw={matches_url_pw}"
    )
    connect_args = _build_connect_args(settings)

    mig_engine = create_async_engine(mig_url, connect_args=connect_args)
    try:
        async with mig_engine.begin() as conn:
            ver_num_raw = (await conn.execute(text("SHOW server_version_num"))).scalar_one()
            ver_str = (await conn.execute(text("SHOW server_version"))).scalar_one()
            ver_num = int(str(ver_num_raw).strip())
            print(f"[staging] PostgreSQL server version: {ver_str} (server_version_num={ver_num})")
            if not (170000 <= ver_num < 180000):
                raise RuntimeError(
                    f"SAFETY BLOCK: Staging target must be PostgreSQL 17.x (got {ver_str})."
                )

            ext = (
                await conn.execute(
                    text("SELECT extname, extversion FROM pg_extension WHERE extname = 'vector'")
                )
            ).first()
            if ext is None:
                raise RuntimeError("pgvector extension ('vector') is not enabled on staging DB.")
            print(f"[staging] pgvector verified: {ext.extname} v{ext.extversion}")

            if runtime_password:
                # Password-only ALTER ROLE: Supabase postgres lacks SUPERUSER, so role flags must not be altered here.
                escaped = runtime_password.replace("'", "''")
                await conn.exec_driver_sql(
                    f"ALTER ROLE vyaparsetu_runtime WITH PASSWORD '{escaped}'"
                )
                print(
                    f"[staging] Provisioned vyaparsetu_runtime password on staging DB (source={password_source})."
                )

            role_row = (
                await conn.execute(
                    text(
                        "SELECT rolname, rolsuper, rolcanlogin, rolbypassrls "
                        "FROM pg_roles WHERE rolname = 'vyaparsetu_runtime'"
                    )
                )
            ).first()
            if role_row is None:
                raise RuntimeError("Role 'vyaparsetu_runtime' not found.")
            print(
                f"[staging] Role vyaparsetu_runtime: super={role_row.rolsuper}, "
                f"login={role_row.rolcanlogin}, bypassrls={role_row.rolbypassrls}"
            )
            if role_row.rolsuper or role_row.rolbypassrls or not role_row.rolcanlogin:
                raise RuntimeError("vyaparsetu_runtime attributes violate NOBYPASSRLS/NOSUPERUSER/LOGIN!")

            rls_rows = (
                await conn.execute(
                    text(
                        "SELECT relname, relrowsecurity FROM pg_class "
                        "WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
                        "AND relname NOT IN ('alembic_version', 'user_profiles') "
                        "ORDER BY relname"
                    )
                )
            ).all()
            missing_rls = [r.relname for r in rls_rows if not r.relrowsecurity]
            if missing_rls:
                raise RuntimeError(f"Tables missing RLS: {missing_rls}")
            print(f"[staging] RLS enabled on all {len(rls_rows)} business/workspace tables.")

            demo_ws = (
                await conn.execute(
                    text("SELECT id, workspace_code FROM workspaces WHERE workspace_code = 'WSP-DEMO-001'")
                )
            ).first()
            if demo_ws is None:
                raise RuntimeError("WSP-DEMO-001 workspace was not backfilled.")
            print(f"[staging] Verified backfill workspace: {demo_ws.workspace_code} (id={demo_ws.id})")
    finally:
        await mig_engine.dispose()

    # Verify vyaparsetu_runtime connection (retry once in case pooler auth cache refreshes after ALTER ROLE)
    rt_engine = create_async_engine(rt_url, connect_args=connect_args)
    try:
        for attempt in (1, 2):
            try:
                async with rt_engine.connect() as conn:
                    who = (await conn.execute(text("SELECT current_user, session_user"))).first()
                    print(f"[staging] Runtime connection verified: current_user={who[0]}, session_user={who[1]}")
                    if who[0] != "vyaparsetu_runtime":
                        raise RuntimeError(f"Expected current_user 'vyaparsetu_runtime', got '{who[0]}'")
                break
            except Exception as exc:
                if attempt == 1:
                    await asyncio.sleep(1.5)
                    continue
                raise RuntimeError(
                    f"Runtime connection failed for rt_user={rt_summary.username} host={rt_summary.host} "
                    f"project_ref={rt_summary.project_ref} password_source={password_source} "
                    f"matches_database_url_pw={matches_url_pw}: {type(exc).__name__}"
                ) from exc
    finally:
        await rt_engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="VyaparSetu AI Staging PostgreSQL 17 M2 Verifier")
    parser.add_argument("--confirm-ref", required=True, help="Explicit staging Supabase project_ref")
    parser.add_argument("--env-file", default=".env.staging", help="Staging env file (default: .env.staging)")
    parser.add_argument(
        "--test-downgrade",
        action="store_true",
        help="Also test 0013->0011 downgrade & re-upgrade on disposable staging DB",
    )
    parser.add_argument(
        "--confirm-downgrade",
        action="store_true",
        help="Explicitly confirm running destructive downgrade test on disposable staging DB",
    )
    parser.add_argument(
        "--prompt-runtime-password",
        action="store_true",
        help="Interactively prompt for vyaparsetu_runtime password instead of using DATABASE_URL",
    )
    parser.add_argument(
        "--use-env-runtime-password",
        action="store_true",
        help="Explicitly use STAGING_RUNTIME_PASSWORD env var instead of DATABASE_URL",
    )
    args = parser.parse_args()

    env_path = (ROOT_DIR / args.env_file).resolve()
    if not env_path.exists():
        raise SystemExit(f"Staging env file not found: {env_path}")
    if env_path.name == ".env":
        raise SystemExit("SAFETY BLOCK: Refusing to run staging verifier against root .env!")

    os.environ["VYAPARSETU_ENV_FILE"] = str(env_path)
    settings = Settings()

    if settings.APP_ENV.strip().lower() != "staging":
        raise SystemExit(f"SAFETY BLOCK: APP_ENV must be 'staging' (got '{settings.APP_ENV}').")

    summary = verify_migration_target_safety(
        migration_url=settings.MIGRATION_DATABASE_URL or "",
        runtime_url=settings.DATABASE_URL,
        app_env=settings.APP_ENV,
        expected_project_ref=settings.STAGING_EXPECTED_PROJECT_REF,
        blocked_project_refs=settings.BLOCKED_DB_PROJECT_REFS,
    )
    if (summary.project_ref or "").lower() != args.confirm_ref.strip().lower():
        raise SystemExit(
            f"SAFETY BLOCK: --confirm-ref '{args.confirm_ref}' != target project_ref '{summary.project_ref}'."
        )

    rt_summary = extract_db_target_summary(settings.DATABASE_URL)
    print(f"[staging] Migration target: {summary.format_safe()}")
    print(f"[staging] Runtime target:   {rt_summary.format_safe()}")
    print(f"[staging] Diagnostic hostnames: mig_host={summary.host!r}, rt_host={rt_summary.host!r}")

    if args.test_downgrade and not args.confirm_downgrade:
        raise SystemExit(
            "SAFETY BLOCK: --test-downgrade requires --confirm-downgrade and interactive confirmation."
        )

    child_env = dict(os.environ)
    child_env["VYAPARSETU_ENV_FILE"] = str(env_path)
    child_env["RUN_PG_STAGING_TESTS"] = "1"
    py = sys.executable

    _run_cmd([py, "-m", "alembic", "current"], child_env)
    _run_cmd([py, "-m", "alembic", "upgrade", "head"], child_env)
    _run_cmd([py, "-m", "alembic", "current"], child_env)

    rt_pw, password_source = _resolve_runtime_password(
        settings.DATABASE_URL,
        prompt_password=args.prompt_runtime_password,
        use_env_password=args.use_env_runtime_password,
        project_ref=summary.project_ref,
    )

    child_env["DATABASE_URL"] = _with_runtime_password(settings.DATABASE_URL, rt_pw)
    asyncio.run(_verify_pg_state(settings, runtime_password=rt_pw, password_source=password_source))

    _run_cmd([py, "-m", "pytest", "-m", "postgres_staging", "-v"], child_env)

    if args.test_downgrade:
        expected_phrase = f"DOWNGRADE {summary.project_ref}"
        typed = input(
            f"\nType '{expected_phrase}' to confirm disposable staging downgrade 0013 -> 0011: "
        ).strip()
        if typed != expected_phrase:
            raise SystemExit("SAFETY BLOCK: Downgrade confirmation did not match; aborting without downgrade.")
        print("\n[staging] Testing downgrade 0013 -> 0011 and recovery to head...")
        _run_cmd([py, "-m", "alembic", "downgrade", "0011_phase4_m1_user_profiles"], child_env)
        _run_cmd([py, "-m", "alembic", "upgrade", "head"], child_env)
        asyncio.run(_verify_pg_state(settings, runtime_password=rt_pw, password_source=password_source))

    print("\n[staging] ALL STAGING VERIFICATION CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
