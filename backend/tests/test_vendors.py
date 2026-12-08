from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.database import get_db_session
from app.db.models import AuditLogORM, InvoiceORM, PurchaseOrderORM, VendorORM
from app.main import app


def _make_vendor_orm(vendor_id="VND-100", gstin="27AABCU9603R1ZN", is_active=True):
    now = datetime.now(timezone.utc)
    return VendorORM(
        vendor_id=vendor_id,
        name="Alpha Engineering Pvt Ltd",
        gstin=gstin,
        state_code=gstin[:2],
        email="accounts@alpha.example.in",
        phone="+91-9876543210",
        pan="AABCU9603R",
        address="Indore, MP",
        payment_terms_days=30,
        is_active=is_active,
        category="Manufacturing",
        gst_live_verification_status="unavailable",
        risk_score=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_create_vendor_success_and_audit_log():
    added = []
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/vendors",
                json={
                    "name": "Alpha Engineering Pvt Ltd",
                    "gstin": "27AABCU9603R1ZN",
                    "pan": "AABCU9603R",
                    "email": "accounts@alpha.example.in",
                    "phone": "+91-9876543210",
                    "category": "Manufacturing",
                    "payment_terms_days": 45,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 201
    data = resp.json()
    assert data["gstin"] == "27AABCU9603R1ZN"
    assert data["state_code"] == "27"
    assert data["is_active"] is True
    assert data["gst_live_verification_status"] == "unavailable"
    assert any(isinstance(x, AuditLogORM) and x.action == "vendor_created" for x in added)


@pytest.mark.asyncio
async def test_create_vendor_rejects_duplicate_gstin_invalid_gstin_and_invalid_pan():
    session = MagicMock()
    session.scalar = AsyncMock(return_value="VND-EXISTING")

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # 1. Duplicate GSTIN -> 409
            dup = await client.post(
                "/api/v1/vendors",
                json={"name": "Dup Vendor", "gstin": "27AABCU9603R1ZN"},
            )
            assert dup.status_code == 409

            # 2. Invalid GSTIN checksum -> 422
            bad_gstin = await client.post(
                "/api/v1/vendors",
                json={"name": "Bad GSTIN", "gstin": "27AABCU9603R1ZA"},
            )
            assert bad_gstin.status_code == 422

            # 3. Invalid PAN -> 422
            bad_pan = await client.post(
                "/api/v1/vendors",
                json={"name": "Bad PAN", "gstin": "27AABCU9603R1ZN", "pan": "INVALID"},
            )
            assert bad_pan.status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_vendor_detail_stats_update_and_toggle_active():
    vendor = _make_vendor_orm()
    added = []
    session = MagicMock()
    # detail: vendor, po_count, po_val, inv_count, inv_val, flagged, validated
    # update: vendor
    # toggle1: vendor
    # toggle2: vendor
    session.scalar = AsyncMock(
        side_effect=[
            vendor,
            2,
            Decimal("5000.00"),
            3,
            Decimal("7500.00"),
            1,
            2,
            vendor,
            vendor,
            vendor,
        ]
    )
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            detail_resp = await client.get("/api/v1/vendors/VND-100")
            assert detail_resp.status_code == 200
            stats = detail_resp.json()["stats"]
            assert stats["total_purchase_orders"] == 2
            assert stats["total_po_value_inr"] == 5000.0
            assert stats["total_invoices"] == 3
            assert stats["flagged_or_review_invoices"] == 1

            upd_resp = await client.put(
                "/api/v1/vendors/VND-100",
                json={"name": "Alpha Engineering Updated", "payment_terms_days": 60},
            )
            assert upd_resp.status_code == 200
            assert upd_resp.json()["name"] == "Alpha Engineering Updated"

            t1 = await client.post("/api/v1/vendors/VND-100/toggle-active")
            assert t1.status_code == 200
            assert t1.json()["is_active"] is False

            t2 = await client.post("/api/v1/vendors/VND-100/toggle-active")
            assert t2.status_code == 200
            assert t2.json()["is_active"] is True
    finally:
        app.dependency_overrides.clear()

    actions = [x.action for x in added if isinstance(x, AuditLogORM)]
    assert "vendor_updated" in actions
    assert "vendor_deactivated" in actions
    assert "vendor_activated" in actions


@pytest.mark.asyncio
async def test_vendor_search_po_history_and_invoice_history():
    vendor = _make_vendor_orm()
    now = datetime.now(timezone.utc)
    po = PurchaseOrderORM(
        po_id="PO-V1",
        po_number="PO-2026-V1",
        vendor_id="VND-100",
        vendor_name="Alpha Engineering Pvt Ltd",
        vendor_gstin="27AABCU9603R1ZN",
        buyer_state_code="27",
        issue_date=date(2026, 12, 1),
        currency="INR",
        line_items=[],
        subtotal=Decimal("1000.00"),
        discount_total=Decimal("0.00"),
        taxable_amount=Decimal("1000.00"),
        cgst_total=Decimal("0.00"),
        sgst_total=Decimal("0.00"),
        igst_total=Decimal("180.00"),
        tax_amount=Decimal("180.00"),
        total_amount=Decimal("1180.00"),
        status="APPROVED",
        status_history=[],
        invoiced_amount=Decimal("0.00"),
        remaining_balance=Decimal("1180.00"),
        received_quantity_total=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    inv = InvoiceORM(
        invoice_id="INV-V1",
        document_type="TAX_INVOICE",
        invoice_number="ALPHA/001",
        vendor_id="VND-100",
        vendor_name="Alpha Engineering Pvt Ltd",
        vendor_gstin="27AABCU9603R1ZN",
        invoice_date=date(2026, 12, 2),
        currency="INR",
        line_items=[],
        subtotal=Decimal("1000.00"),
        cgst_total=Decimal("0.00"),
        sgst_total=Decimal("0.00"),
        igst_total=Decimal("180.00"),
        discounts_total=Decimal("0.00"),
        shipping_adjustment=Decimal("0.00"),
        exchange_adjustment=Decimal("0.00"),
        other_charges=Decimal("0.00"),
        total_amount=Decimal("1180.00"),
        status="validated",
        processing_status="completed",
        validation_warnings=[],
        discrepancy_flags=[],
        source_page_numbers=[1],
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )

    session = MagicMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: [vendor]),  # list vendors
            MagicMock(all=lambda: [po]),      # PO history
            MagicMock(all=lambda: [inv]),     # Invoice history
        ]
    )
    session.scalar = AsyncMock(side_effect=[1, 1, vendor, vendor])

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            list_resp = await client.get("/api/v1/vendors?search=Alpha&is_active=true")
            assert list_resp.status_code == 200
            assert list_resp.json()["count"] == 1
            assert list_resp.json()["summary"]["active_vendors"] == 1

            po_resp = await client.get("/api/v1/vendors/VND-100/purchase-orders")
            assert po_resp.status_code == 200
            assert po_resp.json()["count"] == 1

            inv_resp = await client.get("/api/v1/vendors/VND-100/invoices")
            assert inv_resp.status_code == 200
            assert inv_resp.json()["count"] == 1
    finally:
        app.dependency_overrides.clear()
