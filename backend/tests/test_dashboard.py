import httpx
import pytest

from app.core.database import db_state, get_db_session
from app.main import app


class _FakeExecuteResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeAsyncSession:
    def __init__(self):
        self._scalar_values = iter([3, 3, 2, 1, 3])

    async def scalar(self, _stmt):
        return next(self._scalar_values)

    async def execute(self, _stmt):
        return _FakeExecuteResult(
            [
                ("validated", 1, 53100.0),
                ("flagged", 1, 40120.0),
                ("pending_approval", 1, 21240.0),
            ]
        )


@pytest.mark.asyncio
async def test_dashboard_returns_503_when_database_disconnected():
    db_state.connected = False
    db_state.session_factory = None
    db_state.last_error = "connection refused"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
        response = await client.get("/api/v1/dashboard/summary")

    assert response.status_code == 503
    assert response.json()["detail"]["error"] == "database_disconnected"


@pytest.mark.asyncio
async def test_dashboard_summary_aggregates_metrics():
    async def _override_session():
        yield _FakeAsyncSession()

    app.dependency_overrides[get_db_session] = _override_session
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            response = await client.get("/api/v1/dashboard/summary")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["kpis"]["total_invoices"] == 3
    assert data["kpis"]["total_invoice_value_inr"] == 114460.0
    assert data["kpis"]["flagged_or_pending_count"] == 2
    assert data["contains_demo_data"] is True
