import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import WorkspaceContext, get_current_workspace, require_verified_user
from app.core.database import get_db_session
from app.db.models import UserProfileORM, WorkspaceORM
from app.main import app
from app.services.reports_service import export_report_csv, export_report_pdf


class _FakeScalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _FakeResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _FakeScalars(self._items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None


def _mock_empty_session():
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_FakeResult([]))
    session.scalars = AsyncMock(return_value=_FakeScalars([]))
    session.scalar = AsyncMock(return_value=None)
    return session


@pytest.mark.asyncio
async def test_all_six_report_types_return_expected_shape():
    session = _mock_empty_session()
    app.dependency_overrides[get_db_session] = lambda: session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for report_type in (
                "reconciliation",
                "invoice_processing",
                "vendor",
                "financial",
                "approval",
                "audit_trail",
            ):
                resp = await client.get(f"/api/v1/reports/{report_type}")
                assert resp.status_code == 200, f"{report_type} failed: {resp.text}"
                body = resp.json()
                assert body["report_type"] == report_type
                assert "summary" in body
                assert "columns" in body
                assert "rows" in body
                assert isinstance(body["rows"], list)
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def test_csv_export_neutralizes_formula_injection():
    report = {
        "report_type": "audit_trail",
        "columns": [
            {"key": "actor", "label": "Actor"},
            {"key": "notes", "label": "Notes"},
        ],
        "rows": [
            {"actor": "=CMD|'/C calc'!A0", "notes": "+1234"},
            {"actor": "-malicious", "notes": "@evil"},
            {"actor": "normal@user.com", "notes": "ok"},
        ],
    }
    csv_text = export_report_csv(report).decode("utf-8")
    assert "'=CMD" in csv_text
    assert "'+1234" in csv_text
    assert "'-malicious" in csv_text
    assert "'@evil" in csv_text
    assert "normal@user.com" in csv_text


def test_pdf_export_generates_valid_pdf_bytes():
    report = {
        "report_type": "financial",
        "title": "Financial Report",
        "summary": {"total_billed_inr": "10000.00", "outstanding_payables_inr": "2500.00"},
        "columns": [
            {"key": "invoice_number", "label": "Invoice"},
            {"key": "amount", "label": "Amount"},
        ],
        "rows": [
            {"invoice_number": "INV-001", "amount": "10000.00"},
        ],
    }
    pdf_bytes = export_report_pdf(report, workspace_label="Demo Corp (WSP-DEMO-001)")
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 500


@pytest.mark.asyncio
async def test_report_export_endpoints_csv_and_pdf():
    session = _mock_empty_session()
    app.dependency_overrides[get_db_session] = lambda: session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            csv_resp = await client.get("/api/v1/reports/reconciliation/export?format=csv")
            assert csv_resp.status_code == 200
            assert "text/csv" in csv_resp.headers["content-type"]
            assert "attachment;" in csv_resp.headers["content-disposition"]

            pdf_resp = await client.get("/api/v1/reports/reconciliation/export?format=pdf")
            assert pdf_resp.status_code == 200
            assert "application/pdf" in pdf_resp.headers["content-type"]
            assert pdf_resp.content.startswith(b"%PDF-")
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest.mark.no_auth_override
@pytest.mark.asyncio
async def test_reports_require_authenticated_workspace():
    session = _mock_empty_session()
    app.dependency_overrides[get_db_session] = lambda: session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/v1/reports/reconciliation")
            assert resp.status_code in (401, 403, 503)
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest.mark.no_auth_override
@pytest.mark.asyncio
async def test_workspace_creation_accepts_optional_description():
    now = datetime.now(timezone.utc)
    user = UserProfileORM(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        email="owner@vyaparsetu.local",
        full_name="Owner User",
        is_active=True,
        email_verified=True,
        last_login_at=now,
        created_at=now,
        updated_at=now,
    )
    created_ws = WorkspaceORM(
        id=uuid.uuid4(),
        workspace_code="WSP-TEST-DESC",
        name="Acme Finance",
        slug="acme-finance",
        owner_user_id=user.id,
        is_demo_workspace=False,
        is_active=True,
        settings_json={"description": "FY26 AP team"},
        created_at=now,
        updated_at=now,
    )
    session = AsyncMock()
    app.dependency_overrides[require_verified_user] = lambda: user
    app.dependency_overrides[get_db_session] = lambda: session
    try:
        with patch("app.api.v1.workspaces.create_workspace", new=AsyncMock(return_value=created_ws)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/api/v1/workspaces",
                    json={"name": "Acme Finance", "description": "FY26 AP team"},
                )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        assert data["name"] == "Acme Finance"
        assert data["settings_json"]["description"] == "FY26 AP team"
    finally:
        app.dependency_overrides.pop(require_verified_user, None)
        app.dependency_overrides.pop(get_db_session, None)
