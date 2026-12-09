import asyncio
import re
import ssl
from dataclasses import dataclass
from typing import AsyncGenerator, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


@dataclass
class DatabaseState:
    """Tracks the SQLAlchemy async engine lifecycle and connectivity."""

    engine: Optional[AsyncEngine] = None
    session_factory: Optional[async_sessionmaker[AsyncSession]] = None
    connected: bool = False
    last_error: Optional[str] = None


db_state = DatabaseState()


def redact_db_url(message: str) -> str:
    """Redact credentials from any PostgreSQL URI before storing or returning errors."""
    return re.sub(
        r"postgres(?:ql)?(?:\+[a-zA-Z0-9_]+)?://[^@\s]+@",
        "postgresql+asyncpg://<REDACTED>@",
        message,
    )


def build_asyncpg_url(raw_url: str) -> str:
    """Normalize PostgreSQL URL to postgresql+asyncpg:// and strip incompatible sslmode query."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    parsed = urlparse(url)
    filtered_query = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() != "sslmode"]
    return urlunparse(parsed._replace(query=urlencode(filtered_query)))


def _build_connect_args(settings: Settings) -> dict:
    connect_args: dict = {
        "timeout": settings.DB_CONNECT_TIMEOUT_SECONDS,
        "command_timeout": 20,
        "statement_cache_size": 0,
    }
    if settings.DB_SSL_REQUIRED:
        # Strict TLS verification using configured Root CA or system CA certificates (never CERT_NONE).
        ca_path = settings.resolve_ssl_ca_path()
        ssl_ctx = (
            ssl.create_default_context(cafile=str(ca_path))
            if ca_path is not None
            else ssl.create_default_context()
        )
        ssl_ctx.check_hostname = True
        ssl_ctx.verify_mode = ssl.CERT_REQUIRED
        connect_args["ssl"] = ssl_ctx
    return connect_args


async def connect_to_db(settings: Settings) -> None:
    """Initialize SQLAlchemy async engine for Supabase Session Pooler and verify connectivity."""
    if (
        not settings.DATABASE_URL
        or "<project_ref>" in settings.DATABASE_URL
        or "<password>" in settings.DATABASE_URL
        or "<region>" in settings.DATABASE_URL
    ):
        db_state.engine = None
        db_state.session_factory = None
        db_state.connected = False
        db_state.last_error = "DATABASE_URL is not configured"
        return

    engine: Optional[AsyncEngine] = None
    try:
        from app.core.db_safety import extract_db_target_summary

        target = extract_db_target_summary(settings.DATABASE_URL)
        if settings.APP_ENV.strip().lower() == "staging":
            if target.username.startswith("postgres"):
                raise ValueError(
                    "SAFETY BLOCK: Staging runtime DATABASE_URL must use 'vyaparsetu_runtime', not 'postgres'."
                )
            if (
                settings.STAGING_EXPECTED_PROJECT_REF
                and target.project_ref
                and target.project_ref.lower() != settings.STAGING_EXPECTED_PROJECT_REF.strip().lower()
            ):
                raise ValueError(
                    f"SAFETY BLOCK: Runtime project_ref '{target.project_ref}' "
                    f"!= STAGING_EXPECTED_PROJECT_REF '{settings.STAGING_EXPECTED_PROJECT_REF}'."
                )

        async_url = build_asyncpg_url(settings.DATABASE_URL)
        engine = create_async_engine(
            async_url,
            pool_pre_ping=True,
            pool_recycle=300,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
            pool_timeout=15,
            connect_args=_build_connect_args(settings),
        )
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

        db_state.engine = engine
        db_state.session_factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        db_state.connected = True
        db_state.last_error = None
    except (SQLAlchemyError, OSError, ValueError) as exc:
        if engine is not None:
            await engine.dispose()
        db_state.engine = None
        db_state.session_factory = None
        db_state.connected = False
        db_state.last_error = redact_db_url(str(exc))


async def close_db_connection() -> None:
    """Gracefully dispose SQLAlchemy async engine on shutdown."""
    if db_state.engine is not None:
        await db_state.engine.dispose()
    db_state.engine = None
    db_state.session_factory = None
    db_state.connected = False


async def ping_db() -> tuple[bool, Optional[str]]:
    """Run a live SELECT 1 against PostgreSQL with 1 transient retry and update connection state."""
    if db_state.engine is None:
        db_state.connected = False
        return False, db_state.last_error or "database_disconnected"

    last_exc: Optional[Exception] = None
    for attempt in range(2):
        try:
            async with db_state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            db_state.connected = True
            db_state.last_error = None
            return True, None
        except (SQLAlchemyError, OSError) as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.15)

    err = redact_db_url(str(last_exc))
    db_state.connected = False
    db_state.last_error = err
    return False, err


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an AsyncSession, attempting recovery before raising 503."""
    if not db_state.connected and db_state.engine is not None and db_state.session_factory is not None:
        await ping_db()
    if not db_state.connected or db_state.session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "database_disconnected",
                "message": "Supabase PostgreSQL is currently disconnected.",
                "reason": db_state.last_error,
            },
        )
    async with db_state.session_factory() as session:
        yield session


async def apply_rls_user_context(
    session: AsyncSession,
    user_id: str,
    settings: Settings,
    user_email: Optional[str] = None,
) -> None:
    """Bind transaction-local NOBYPASSRLS role and verified user_id/email for PostgreSQL RLS."""
    if not isinstance(session, AsyncSession):
        return
    role = (settings.DB_APP_ROLE or "").strip()
    if role:
        if not re.match(r"^[a-z_][a-z0-9_]{0,62}$", role):
            raise ValueError("Invalid DB_APP_ROLE identifier.")
        await session.execute(text(f"SET LOCAL ROLE {role}"))
    await session.execute(
        text("SELECT set_config('app.current_user_id', :uid, true)"),
        {"uid": str(user_id)},
    )
    if user_email is not None:
        await session.execute(
            text("SELECT set_config('app.current_user_email', :uemail, true)"),
            {"uemail": user_email.strip().lower()},
        )


async def apply_rls_workspace_context(
    session: AsyncSession,
    user_id: str,
    workspace_id: str,
    settings: Settings,
) -> None:
    """Bind transaction-local NOBYPASSRLS role, user_id, and workspace_id for PostgreSQL RLS."""
    if not isinstance(session, AsyncSession):
        return
    await apply_rls_user_context(session, user_id, settings)
    await session.execute(
        text("SELECT set_config('app.current_workspace_id', :wid, true)"),
        {"wid": str(workspace_id)},
    )
