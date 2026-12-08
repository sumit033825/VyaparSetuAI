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
        "command_timeout": 15,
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
        async_url = build_asyncpg_url(settings.DATABASE_URL)
        engine = create_async_engine(
            async_url,
            pool_pre_ping=True,
            pool_recycle=300,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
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
    """Run a live SELECT 1 against PostgreSQL and update connection state."""
    if db_state.engine is None:
        db_state.connected = False
        return False, db_state.last_error or "database_disconnected"

    try:
        async with db_state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_state.connected = True
        db_state.last_error = None
        return True, None
    except (SQLAlchemyError, OSError) as exc:
        err = redact_db_url(str(exc))
        db_state.connected = False
        db_state.last_error = err
        return False, err


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an AsyncSession or raising 503 if disconnected."""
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
