import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.core.database import _build_connect_args, build_asyncpg_url
from app.core.db_safety import verify_migration_target_safety
from app.db.base import Base
import app.db.models  # noqa: F401  # Register all ORM models on Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_database_url(offline: bool = False) -> str:
    settings = get_settings()
    raw_url = (settings.MIGRATION_DATABASE_URL or "").strip()
    if offline:
        return build_asyncpg_url(raw_url) if raw_url else "postgresql+asyncpg://localhost/postgres"
    if not raw_url:
        raise RuntimeError(
            "SAFETY BLOCK: MIGRATION_DATABASE_URL is required for Alembic migrations "
            "(will not silently fall back to DATABASE_URL)."
        )
    summary = verify_migration_target_safety(
        migration_url=raw_url,
        runtime_url=settings.DATABASE_URL,
        app_env=settings.APP_ENV,
        expected_project_ref=settings.STAGING_EXPECTED_PROJECT_REF,
        blocked_project_refs=settings.BLOCKED_DB_PROJECT_REFS,
    )
    print(f"[alembic] Verified migration target: {summary.format_safe()} (APP_ENV={settings.APP_ENV})")
    return build_asyncpg_url(raw_url)


def run_migrations_offline() -> None:
    url = _get_database_url(offline=True)
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    settings = get_settings()
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _get_database_url(offline=False)

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=_build_connect_args(settings),
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
