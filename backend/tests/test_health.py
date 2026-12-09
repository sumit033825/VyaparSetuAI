import ssl
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.core.config import Settings
from app.core.database import _build_connect_args, build_asyncpg_url, db_state, redact_db_url
from app.main import app


@pytest.mark.asyncio
async def test_health_reports_disconnected_when_postgres_unavailable():
    db_state.engine = None
    db_state.session_factory = None
    db_state.connected = False
    db_state.last_error = "DATABASE_URL is not configured"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database"] == "disconnected"
    assert payload["capabilities"]["gst_live_verification"] == "unavailable"


@pytest.mark.asyncio
async def test_health_reports_connected_when_ping_succeeds():
    with patch("app.api.v1.health.ping_db", new=AsyncMock(return_value=(True, None))):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            response = await client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "connected"
    assert payload["database_error"] is None


def test_url_normalization_and_credential_redaction():
    normalized = build_asyncpg_url(
        "postgresql://user:secret@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"
    )
    assert normalized == "postgresql+asyncpg://user:secret@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"

    redacted = redact_db_url("Failed connecting to postgresql+asyncpg://user:supersecret@host:5432/db")
    assert "supersecret" not in redacted
    assert "<REDACTED>@" in redacted


def test_ssl_ca_file_resolves_across_working_directories(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        DATABASE_URL="postgresql+asyncpg://user:pass@localhost:5432/postgres",
        DB_SSL_REQUIRED=True,
        DB_SSL_CA_FILE="backend/certs/prod-ca-2021.crt",
    )
    connect_args = _build_connect_args(settings)
    ssl_ctx = connect_args["ssl"]
    assert isinstance(ssl_ctx, ssl.SSLContext)
    assert ssl_ctx.verify_mode == ssl.CERT_REQUIRED
    assert ssl_ctx.check_hostname is True


def test_missing_ssl_ca_file_raises_error():
    settings = Settings(
        DATABASE_URL="postgresql+asyncpg://user:pass@localhost:5432/postgres",
        DB_SSL_REQUIRED=True,
        DB_SSL_CA_FILE="backend/certs/does-not-exist.crt",
    )
    with pytest.raises(FileNotFoundError):
        _build_connect_args(settings)


@pytest.mark.asyncio
async def test_ping_db_retries_transient_error_and_recovers():
    from unittest.mock import MagicMock
    from sqlalchemy.exc import OperationalError
    from app.core.database import db_state, ping_db

    attempts = {"n": 0}

    class _Conn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, stmt):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise OperationalError("SELECT 1", {}, Exception("transient pooler blip"))
            return MagicMock()

    fake_engine = MagicMock()
    fake_engine.connect = MagicMock(side_effect=lambda: _Conn())

    orig_engine = db_state.engine
    orig_connected = db_state.connected
    try:
        db_state.engine = fake_engine
        db_state.connected = False
        ok, err = await ping_db()
        assert ok is True
        assert err is None
        assert db_state.connected is True
        assert attempts["n"] == 2
    finally:
        db_state.engine = orig_engine
        db_state.connected = orig_connected
