from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.database import get_db_session
from app.db.models import AuditLogORM, PurchaseOrderORM, VendorORM
from app.main import app
from app.models.purchase_order import POLineItem
from app.services.po_service import calculate_po_totals


def _make_vendor(vendor_id="VND-1", state_code="27"):
    return VendorORM(
        vendor_id=vendor_id,
        name="Bharat Precision Pvt Ltd",
        gstin="27AABCU9603R1ZN",
        state_code=state_code,
        email="billing@example.in",
        category="Manufacturing",
        gst_live_verification_status="unavailable",
        risk_score=Decimal("10.00"),
    )


def _make_po_orm(po_id="PO-1", po_number="PO-2026-100", status="DRAFT"):
    now = datetime.now(timezone.utc)
    return PurchaseOrderORM(
        po_id=po_id,
        po_number=po_number,
        vendor_id="VND-1",
        vendor_name="Bharat Precision Pvt Ltd",
        vendor_gstin="27AABCU9603R1ZN",
        buyer_state_code="27",
        issue_date=date(2026, 12, 1),
        currency="INR",
        line_items=[
            {
                "sku": "SKU-1",
                "description": "Steel Flange",
                "hsn_sac": "7307",
                "quantity": 10.0,
                "unit": "PCS",
                "unit_price": 100.0,
                "discount": 0.0,
                "gst_rate": 18.0,
                "tax_amount": 180.0,
                "line_total": 1180.0,
            }
        ],
        subtotal=Decimal("1000.00"),
        discount_total=Decimal("0.00"),
        taxable_amount=Decimal("1000.00"),
        cgst_total=Decimal("90.00"),
        sgst_total=Decimal("90.00"),
        igst_total=Decimal("0.00"),
        tax_amount=Decimal("180.00"),
        total_amount=Decimal("1180.00"),
        status=status,
        status_history=[],
        invoiced_amount=Decimal("0.00"),
        remaining_balance=Decimal("1180.00"),
        received_quantity_total=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


def test_po_gst_calculations_intra_and_inter_state():
    items = [
        POLineItem(
            description="Machined Gear",
            hsn_sac="8483",
            quantity=10,
            unit_price=500.0,
            discount=500.0,
            gst_rate=18.0,
        )
    ]
    intra = calculate_po_totals(items, vendor_state_code="27", buyer_state_code="27")
    assert intra.subtotal == Decimal("5000.00")
    assert intra.discount_total == Decimal("500.00")
    assert intra.taxable_amount == Decimal("4500.00")
    assert intra.cgst_total == Decimal("405.00")
    assert intra.sgst_total == Decimal("405.00")
    assert intra.igst_total == Decimal("0.00")
    assert intra.total_amount == Decimal("5310.00")

    inter = calculate_po_totals(items, vendor_state_code="24", buyer_state_code="27")
    assert inter.cgst_total == Decimal("0.00")
    assert inter.sgst_total == Decimal("0.00")
    assert inter.igst_total == Decimal("810.00")
    assert inter.total_amount == Decimal("5310.00")


@pytest.mark.asyncio
async def test_create_po_success_and_audit_log():
    vendor = _make_vendor("VND-1", state_code="27")
    added = []
    session = MagicMock()
    # 1st scalar: existing po_number -> None; 2nd scalar: vendor -> vendor
    session.scalar = AsyncMock(side_effect=[None, vendor])
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-2026-5001",
                    "vendor_id": "VND-1",
                    "issue_date": "2026-12-08",
                    "buyer_state_code": "27",
                    "line_items": [
                        {
                            "description": "Flange 40mm",
                            "hsn_sac": "7307",
                            "quantity": 10,
                            "unit_price": 100.0,
                            "gst_rate": 18.0,
                        }
                    ],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 201
    data = resp.json()
    assert data["po_number"] == "PO-2026-5001"
    assert data["status"] == "DRAFT"
    assert data["cgst_total"] == 90.0
    assert data["sgst_total"] == 90.0
    assert data["total_amount"] == 1180.0
    assert any(isinstance(x, AuditLogORM) and x.action == "po_created" for x in added)


@pytest.mark.asyncio
async def test_create_po_rejects_duplicate_po_number_invalid_vendor_and_empty_items():
    session = MagicMock()
    session.scalar = AsyncMock(return_value="PO-2026-5001")

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # 1. Duplicate PO number -> 409
            dup_resp = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-2026-5001",
                    "vendor_id": "VND-1",
                    "issue_date": "2026-12-08",
                    "line_items": [{"description": "Item", "quantity": 1, "unit_price": 10}],
                },
            )
            assert dup_resp.status_code == 409

            # 2. Invalid vendor -> 404
            session.scalar = AsyncMock(side_effect=[None, None])
            inv_vnd_resp = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-2026-5002",
                    "vendor_id": "VND-MISSING",
                    "issue_date": "2026-12-08",
                    "line_items": [{"description": "Item", "quantity": 1, "unit_price": 10}],
                },
            )
            assert inv_vnd_resp.status_code == 404

            # 3. Empty line items -> 422
            empty_resp = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-2026-5003",
                    "vendor_id": "VND-1",
                    "issue_date": "2026-12-08",
                    "line_items": [],
                },
            )
            assert empty_resp.status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_retrieve_and_update_draft_po_and_vendor_history():
    po = _make_po_orm("PO-1", "PO-2026-100", status="DRAFT")
    vendor = _make_vendor("VND-1", state_code="27")
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[po, po, vendor, vendor])
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: []),  # get_purchase_order_detail PurchaseOrderItemORM
            MagicMock(all=lambda: []),  # update_draft_purchase_order PurchaseOrderItemORM
            MagicMock(all=lambda: [po]),  # vendor history
        ]
    )
    session.add = MagicMock()
    session.delete = AsyncMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            get_resp = await client.get("/api/v1/purchase-orders/PO-1")
            assert get_resp.status_code == 200
            assert get_resp.json()["po_number"] == "PO-2026-100"

            put_resp = await client.put(
                "/api/v1/purchase-orders/PO-1",
                json={
                    "notes": "Updated draft",
                    "line_items": [
                        {
                            "description": "Steel Flange Updated",
                            "quantity": 20,
                            "unit_price": 100.0,
                            "gst_rate": 18.0,
                        }
                    ],
                },
            )
            assert put_resp.status_code == 200
            assert put_resp.json()["total_amount"] == 2360.0

            hist_resp = await client.get("/api/v1/vendors/VND-1/purchase-orders")
            assert hist_resp.status_code == 200
            assert hist_resp.json()["count"] == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_po_approval_workflow_invalid_transitions_and_cancelled_restrictions():
    po = _make_po_orm("PO-2", "PO-2026-200", status="DRAFT")
    session = MagicMock()
    session.scalar = AsyncMock(return_value=po)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # Cannot approve DRAFT directly without submitting
            bad_approve = await client.post("/api/v1/purchase-orders/PO-2/approve", json={})
            assert bad_approve.status_code == 400

            # Submit DRAFT -> PENDING_APPROVAL
            sub = await client.post("/api/v1/purchase-orders/PO-2/submit", json={})
            assert sub.status_code == 200
            assert sub.json()["status"] == "PENDING_APPROVAL"

            # Cannot edit PENDING_APPROVAL
            bad_edit = await client.put(
                "/api/v1/purchase-orders/PO-2", json={"notes": "Should fail"}
            )
            assert bad_edit.status_code == 400

            # Approve PENDING_APPROVAL -> APPROVED (demo mode)
            app_resp = await client.post("/api/v1/purchase-orders/PO-2/approve", json={})
            assert app_resp.status_code == 200
            assert app_resp.json()["status"] == "APPROVED"
            assert app_resp.json()["auth_mode"] == "demo_mode_no_auth"

            # Cancel -> CANCELLED
            can_resp = await client.post("/api/v1/purchase-orders/PO-2/cancel", json={})
            assert can_resp.status_code == 200
            assert can_resp.json()["status"] == "CANCELLED"

            # Cancelled PO cannot be edited, submitted, or approved
            assert (await client.put("/api/v1/purchase-orders/PO-2", json={"notes": "x"})).status_code == 400
            assert (await client.post("/api/v1/purchase-orders/PO-2/submit", json={})).status_code == 400
            assert (await client.post("/api/v1/purchase-orders/PO-2/approve", json={})).status_code == 400
    finally:
        app.dependency_overrides.clear()
