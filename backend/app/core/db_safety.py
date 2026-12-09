from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse


@dataclass(frozen=True)
class DbTargetSummary:
    host: str
    port: int
    database: str
    username: str
    project_ref: Optional[str]

    def format_safe(self) -> str:
        ref = self.project_ref or "unknown"
        return (
            f"host={self.host} port={self.port} db={self.database} "
            f"user={self.username} project_ref={ref}"
        )


def extract_db_target_summary(database_url: str) -> DbTargetSummary:
    """Parse a PostgreSQL URL without exposing any password."""
    parsed = urlparse(database_url)
    host = (parsed.hostname or "").strip()
    port = parsed.port or 5432
    database = (parsed.path or "/postgres").lstrip("/") or "postgres"
    username = (parsed.username or "").strip()

    project_ref: Optional[str] = None
    if "." in username:
        # Supabase Session Pooler format: postgres.<project_ref> or vyaparsetu_runtime.<project_ref>
        project_ref = username.split(".", 1)[1].strip() or None
    elif host.startswith("db.") and ".supabase.co" in host:
        # Supabase Direct Connection format: db.<project_ref>.supabase.co
        project_ref = host.split(".")[1].strip() or None

    return DbTargetSummary(
        host=host,
        port=port,
        database=database,
        username=username,
        project_ref=project_ref,
    )


def _has_placeholder(url: str) -> bool:
    lowered = url.lower()
    return any(
        token in lowered
        for token in (
            "<project_ref>",
            "<staging_project_ref>",
            "<password>",
            "<staging_db_password>",
            "<staging_runtime_password>",
            "<region>",
        )
    )


def verify_migration_target_safety(
    migration_url: str,
    runtime_url: Optional[str] = None,
    app_env: str = "development",
    expected_project_ref: Optional[str] = None,
    blocked_project_refs: Optional[str] = None,
) -> DbTargetSummary:
    """
    Validate migration target URL before Alembic connects.
    Prevents placeholder URLs, blocked/production project refs, and staging/prod mixups.
    """
    if not migration_url or not migration_url.strip():
        raise RuntimeError("Migration database URL is empty.")
    if _has_placeholder(migration_url):
        raise RuntimeError("Migration database URL still contains template placeholders.")

    summary = extract_db_target_summary(migration_url)
    if not summary.host:
        raise RuntimeError("Migration database URL is missing a valid hostname.")
    if any(ch in summary.host for ch in ("<", ">", " ", "\t")):
        raise RuntimeError(
            f"SAFETY BLOCK: Migration target hostname {summary.host!r} contains invalid characters."
        )

    blocked = {
        ref.strip().lower()
        for ref in (blocked_project_refs or "").split(",")
        if ref.strip()
    }
    if summary.project_ref and summary.project_ref.lower() in blocked:
        raise RuntimeError(
            f"SAFETY BLOCK: Migration target project_ref '{summary.project_ref}' is in BLOCKED_DB_PROJECT_REFS."
        )

    if expected_project_ref and expected_project_ref.strip():
        if _has_placeholder(expected_project_ref):
            raise RuntimeError("SAFETY BLOCK: STAGING_EXPECTED_PROJECT_REF contains template placeholders.")
        exp = expected_project_ref.strip().lower()
        if not summary.project_ref or summary.project_ref.lower() != exp:
            raise RuntimeError(
                f"SAFETY BLOCK: Migration target project_ref '{summary.project_ref}' "
                f"does not match STAGING_EXPECTED_PROJECT_REF '{expected_project_ref}'."
            )

    if app_env.strip().lower() == "staging":
        if not expected_project_ref or not expected_project_ref.strip():
            raise RuntimeError(
                "SAFETY BLOCK: STAGING_EXPECTED_PROJECT_REF is mandatory when APP_ENV=staging."
            )
        if not summary.username.startswith("postgres"):
            raise RuntimeError(
                f"SAFETY BLOCK: Staging migration role must be 'postgres*' (got '{summary.username}')."
            )
        if not runtime_url or not runtime_url.strip():
            raise RuntimeError(
                "SAFETY BLOCK: Staging runtime DATABASE_URL is mandatory when APP_ENV=staging."
            )
        if _has_placeholder(runtime_url):
            raise RuntimeError(
                "SAFETY BLOCK: Staging runtime DATABASE_URL still contains template placeholders."
            )
        rt_summary = extract_db_target_summary(runtime_url)
        if not rt_summary.host:
            raise RuntimeError("SAFETY BLOCK: Staging runtime DATABASE_URL is missing a valid hostname.")
        if any(ch in rt_summary.host for ch in ("<", ">", " ", "\t")):
            raise RuntimeError(
                f"SAFETY BLOCK: Staging runtime hostname {rt_summary.host!r} contains invalid characters."
            )
        if rt_summary.project_ref and rt_summary.project_ref.lower() in blocked:
            raise RuntimeError(
                f"SAFETY BLOCK: Runtime target project_ref '{rt_summary.project_ref}' is in BLOCKED_DB_PROJECT_REFS."
            )
        if not (rt_summary.username == "vyaparsetu_runtime" or rt_summary.username.startswith("vyaparsetu_runtime.")):
            raise RuntimeError(
                "SAFETY BLOCK: Staging runtime DATABASE_URL must use 'vyaparsetu_runtime', not 'postgres'."
            )
        exp = expected_project_ref.strip().lower()
        if not rt_summary.project_ref or rt_summary.project_ref.lower() != exp:
            raise RuntimeError(
                f"SAFETY BLOCK: Runtime target project_ref '{rt_summary.project_ref}' "
                f"does not match STAGING_EXPECTED_PROJECT_REF '{expected_project_ref}'."
            )
        if summary.project_ref.lower() != rt_summary.project_ref.lower():
            raise RuntimeError(
                "SAFETY BLOCK: MIGRATION_DATABASE_URL and DATABASE_URL point to different Supabase project refs."
            )

    return summary
