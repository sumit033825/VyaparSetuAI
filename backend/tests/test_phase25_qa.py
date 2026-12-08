from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import PurchaseOrderORM, VendorORM
from app.main import app
from app.models.purchase_order import POLineItem
from app.services.po_service import calculate_po_totals


def _make_po_orm(po_id="PO-QA-1", po_number="PO-2026-QA1", status="DRAFT"):
    now = datetime.now(timezone.utc)
    return PurchaseOrderORM(
        po_id=po_id,
        po_number=po_number,
        vendor_id="VND-DEMO-001",
        vendor_name="Bharat Precision Components Pvt Ltd",
        vendor_gstin="27AABCU9603R1ZN",
        buyer_state_code="27",
        issue_date=date(2026, 12, 8),
        currency="INR",
        line_items=[
            {
                "description": "Item A",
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


def test_qa_exact_item_a_and_multi_line_decimal_calculations():
    # Exact Item A: Qty 10, Unit Price 100, GST 18% -> Taxable 1000, CGST 90, SGST 90, Total 1180
    item_a = [POLineItem(description="Item A", quantity=10, unit_price=100.0, gst_rate=18.0)]
    res_a = calculate_po_totals(item_a, vendor_state_code="27", buyer_state_code="27")
    assert res_a.taxable_amount == Decimal("1000.00")
    assert res_a.cgst_total == Decimal("90.00")
    assert res_a.sgst_total == Decimal("90.00")
    assert res_a.igst_total == Decimal("0.00")
    assert res_a.total_amount == Decimal("1180.00")

    # Multi-line + discount + decimal precision + IGST
    multi = [
        POLineItem(description="Part X", quantity=3.5, unit_price=99.99, discount=10.00, gst_rate=18.0),
        POLineItem(description="Part Y", quantity=2, unit_price=250.00, discount=0.0, gst_rate=12.0),
    ]
    res_multi = calculate_po_totals(multi, vendor_state_code="24", buyer_state_code="27")
    # Line 1: 3.5 * 99.99 = 349.965 -> 349.97 - 10 = 339.97; tax = 61.19
    # Line 2: 500.00; tax = 60.00
    assert res_multi.subtotal == Decimal("849.97")
    assert res_multi.discount_total == Decimal("10.00")
    assert res_multi.taxable_amount == Decimal("839.97")
    assert res_multi.igst_total == Decimal("121.19")
    assert res_multi.total_amount == Decimal("961.16")


@pytest.mark.asyncio
async def test_qa_rejects_zero_quantity_and_negative_price():
    session = MagicMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            zero_qty = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-ZERO",
                    "vendor_id": "VND-1",
                    "issue_date": "2026-12-08",
                    "line_items": [{"description": "Bad", "quantity": 0, "unit_price": 100}],
                },
            )
            assert zero_qty.status_code == 422

            neg_price = await client.post(
                "/api/v1/purchase-orders",
                json={
                    "po_number": "PO-NEG",
                    "vendor_id": "VND-1",
                    "issue_date": "2026-12-08",
                    "line_items": [{"description": "Bad", "quantity": 1, "unit_price": -50}],
                },
            )
            assert neg_price.status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_qa_po_summary_and_search_filtering():
    po = _make_po_orm()
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[1, Decimal("1180.00")])
    session.execute = AsyncMock(
        return_value=MagicMock(all=lambda: [("DRAFT", 1, Decimal("1180.00"))])
    )
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [po]))

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            sum_resp = await client.get("/api/v1/purchase-orders/summary")
            assert sum_resp.status_code == 200
            assert sum_resp.json()["total_purchase_orders"] == 1
            assert sum_resp.json()["draft_count"] == 1
            assert sum_resp.json()["total_po_value_inr"] == 1180.0

            list_resp = await client.get("/api/v1/purchase-orders?status=DRAFT&search=QA1")
            assert list_resp.status_code == 200
            assert list_resp.json()["count"] == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_qa_po_attachment_upload_and_download(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    po = _make_po_orm()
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
            # Reject non-PDF
            bad_resp = await client.post(
                "/api/v1/purchase-orders/PO-QA-1/attachment",
                files={"file": ("notes.txt", b"hello", "text/plain")},
            )
            assert bad_resp.status_code == 400

            # Upload valid PDF
            ok_resp = await client.post(
                "/api/v1/purchase-orders/PO-QA-1/attachment",
                files={"file": ("supporting_po.pdf", b"%PDF-1.4\n%test", "application/pdf")},
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["attachment_filename"] == "supporting_po.pdf"

            # Download uploaded PDF
            dl_resp = await client.get("/api/v1/purchase-orders/PO-QA-1/attachment")
            assert dl_resp.status_code == 200
            assert dl_resp.content.startswith(b"%PDF-1.4")
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
