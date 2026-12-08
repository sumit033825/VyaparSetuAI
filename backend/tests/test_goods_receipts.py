import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.database import get_db_session
from app.db.models import (
    AuditLogORM,
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    PurchaseOrderItemORM,
    PurchaseOrderORM,
)
from app.main import app


def _make_po_and_item(status="APPROVED", ordered_qty=10, received_qty=0):
    now = datetime.now(timezone.utc)
    item_id = uuid.uuid4()
    po = PurchaseOrderORM(
        po_id="PO-GRN-1",
        po_number="PO-2026-GRN1",
        vendor_id="VND-1",
        vendor_name="Bharat Precision",
        vendor_gstin="27AABCU9603R1ZN",
        buyer_state_code="27",
        issue_date=date(2026, 12, 1),
        currency="INR",
        line_items=[
            {
                "description": "Steel Flange",
                "quantity": float(ordered_qty),
                "unit_price": 100.0,
                "gst_rate": 18.0,
                "received_quantity": float(received_qty),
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
        received_quantity_total=Decimal(str(received_qty)),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    po_item = PurchaseOrderItemORM(
        id=item_id,
        po_id="PO-GRN-1",
        description="Steel Flange",
        quantity=Decimal(str(ordered_qty)),
        unit="PCS",
        unit_price=Decimal("100.00"),
        discount=Decimal("0.00"),
        gst_rate=Decimal("18.00"),
        tax_amount=Decimal("180.00"),
        line_total=Decimal("1180.00"),
        received_quantity=Decimal(str(received_qty)),
        invoiced_quantity=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    return po, po_item


@pytest.mark.asyncio
async def test_partial_then_exact_remaining_full_receipt_and_audit_log():
    po, po_item = _make_po_and_item(status="APPROVED", ordered_qty=10, received_qty=0)
    added = []
    executed_stmts = []

    session = MagicMock()

    async def _scalar(stmt):
        executed_stmts.append(str(stmt))
        if "goods_receipts.grn_id" in str(stmt):
            return None
        return po

    session.scalar = AsyncMock(side_effect=_scalar)
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [po_item]))
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # 1. Partial receipt of 4 out of 10
            r1 = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 4}],
                },
            )
            assert r1.status_code == 201
            assert r1.json()["status"] == "PARTIAL"
            assert po.status == "PARTIALLY_RECEIVED"
            assert po_item.received_quantity == Decimal("4")

            # Verify FOR UPDATE locking was used for concurrency safety
            assert any("FOR UPDATE" in s.upper() for s in executed_stmts)

            # 2. Second receipt for exact remaining 6 -> FULL & PO COMPLETED
            r2 = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-09",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 6}],
                },
            )
            assert r2.status_code == 201
            assert r2.json()["status"] == "FULL"
            assert po.status == "COMPLETED"
            assert po_item.received_quantity == Decimal("10")
            assert po.received_quantity_total == Decimal("10")
    finally:
        app.dependency_overrides.clear()

    assert sum(1 for x in added if isinstance(x, AuditLogORM) and x.action == "grn_created") == 2


@pytest.mark.asyncio
async def test_over_receipt_vendor_mismatch_and_invalid_po_rejections():
    po, po_item = _make_po_and_item(status="APPROVED", ordered_qty=10, received_qty=7)
    draft_po, _ = _make_po_and_item(status="DRAFT", ordered_qty=10, received_qty=0)

    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [po_item]))

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # 1. Zero quantity -> 422
            z = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 0}],
                },
            )
            assert z.status_code == 422

            # 2. Missing PO -> 404
            session.scalar = AsyncMock(return_value=None)
            m = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-MISSING",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 1}],
                },
            )
            assert m.status_code == 404

            # 3. Ineligible DRAFT PO -> 400
            session.scalar = AsyncMock(return_value=draft_po)
            d = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 1}],
                },
            )
            assert d.status_code == 400

            # 4. Vendor mismatch -> 400
            session.scalar = AsyncMock(return_value=po)
            vm = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-WRONG",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 1}],
                },
            )
            assert vm.status_code == 400
            assert "Vendor mismatch" in vm.json()["detail"]

            # 5. Over-receipt (remaining is 3, requesting 4) -> 400
            session.scalar = AsyncMock(side_effect=[po, None])
            ov = await client.post(
                "/api/v1/goods-receipts",
                json={
                    "po_id": "PO-GRN-1",
                    "vendor_id": "VND-1",
                    "receipt_date": "2026-12-08",
                    "items": [{"po_item_id": str(po_item.id), "received_quantity": 4}],
                },
            )
            assert ov.status_code == 400
            assert "Over-receipt rejected" in ov.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_and_retrieve_grns_and_po_history():
    now = datetime.now(timezone.utc)
    po, po_item = _make_po_and_item(status="PARTIALLY_RECEIVED", ordered_qty=10, received_qty=5)
    grn = GoodsReceiptORM(
        grn_id="GRN-1",
        grn_number="GRN-2026-001",
        po_id="PO-GRN-1",
        vendor_id="VND-1",
        receipt_date=date(2026, 12, 8),
        received_by="demo_user",
        status="PARTIAL",
        notes="Batch 1",
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    grn_item = GoodsReceiptItemORM(
        id=uuid.uuid4(),
        grn_id="GRN-1",
        po_item_id=po_item.id,
        description="Steel Flange",
        ordered_quantity=Decimal("10.000"),
        received_quantity=Decimal("5.000"),
        created_at=now,
        updated_at=now,
    )

    session = MagicMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: [grn]),       # list_goods_receipts
            MagicMock(all=lambda: [grn_item]),  # items for list
            MagicMock(all=lambda: [grn_item]),  # items for detail
            MagicMock(all=lambda: [grn]),       # list_po_goods_receipts
            MagicMock(all=lambda: [grn_item]),  # items for po history
        ]
    )
    session.scalar = AsyncMock(side_effect=[grn, po])

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            l = await client.get("/api/v1/goods-receipts")
            assert l.status_code == 200
            assert l.json()["count"] == 1

            d = await client.get("/api/v1/goods-receipts/GRN-1")
            assert d.status_code == 200
            assert d.json()["grn_number"] == "GRN-2026-001"
            assert len(d.json()["items"]) == 1

            p = await client.get("/api/v1/purchase-orders/PO-GRN-1/goods-receipts")
            assert p.status_code == 200
            assert p.json()["count"] == 1
    finally:
        app.dependency_overrides.clear()
