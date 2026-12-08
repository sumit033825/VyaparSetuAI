import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import (
    AuditLogORM,
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    InvoiceORM,
    PurchaseOrderItemORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)
from app.main import app
from app.models.reconciliation import ReconciliationStatus
from app.services.reconciliation_service import run_three_way_reconciliation


def _fixtures(
    inv_qty=10.0,
    inv_price=100.0,
    inv_sub=1000.0,
    inv_cgst=90.0,
    inv_sgst=90.0,
    inv_igst=0.0,
    inv_total=1180.0,
    inv_gstin="27AABCU9603R1ZN",
    inv_vendor_id="VND-1",
    grn_qtys=(10.0,),
):
    now = datetime.now(timezone.utc)
    po_item_id = uuid.uuid4()
    vendor = VendorORM(
        vendor_id="VND-1",
        name="Bharat Precision",
        gstin="27AABCU9603R1ZN",
        state_code="27",
        created_at=now,
        updated_at=now,
    )
    po = PurchaseOrderORM(
        po_id="PO-1",
        po_number="PO-2026-1",
        vendor_id="VND-1",
        vendor_name="Bharat Precision",
        vendor_gstin="27AABCU9603R1ZN",
        buyer_state_code="27",
        issue_date=date(2026, 12, 1),
        currency="INR",
        line_items=[],
        subtotal=Decimal("1000.00"),
        discount_total=Decimal("0.00"),
        taxable_amount=Decimal("1000.00"),
        cgst_total=Decimal("90.00"),
        sgst_total=Decimal("90.00"),
        igst_total=Decimal("0.00"),
        tax_amount=Decimal("180.00"),
        total_amount=Decimal("1180.00"),
        status="COMPLETED",
        created_at=now,
        updated_at=now,
    )
    po_item = PurchaseOrderItemORM(
        id=po_item_id,
        po_id="PO-1",
        description="Steel Flange 40mm",
        hsn_sac="7307",
        quantity=Decimal("10.000"),
        unit="PCS",
        unit_price=Decimal("100.00"),
        discount=Decimal("0.00"),
        gst_rate=Decimal("18.00"),
        tax_amount=Decimal("180.00"),
        line_total=Decimal("1180.00"),
        received_quantity=Decimal(str(sum(grn_qtys))),
        created_at=now,
        updated_at=now,
    )
    grns = []
    grn_items = []
    for idx, q in enumerate(grn_qtys, 1):
        gid = f"GRN-{idx}"
        grns.append(
            GoodsReceiptORM(
                grn_id=gid,
                grn_number=f"GRN-2026-{idx}",
                po_id="PO-1",
                vendor_id="VND-1",
                receipt_date=date(2026, 12, 2),
                status="FULL" if sum(grn_qtys) >= 10 else "PARTIAL",
                created_at=now,
                updated_at=now,
            )
        )
        grn_items.append(
            GoodsReceiptItemORM(
                id=uuid.uuid4(),
                grn_id=gid,
                po_item_id=po_item_id,
                description="Steel Flange 40mm",
                ordered_quantity=Decimal("10.000"),
                received_quantity=Decimal(str(q)),
                created_at=now,
                updated_at=now,
            )
        )
    invoice = InvoiceORM(
        invoice_id="INV-1",
        document_type="TAX_INVOICE",
        invoice_number="BPC/001",
        vendor_id=inv_vendor_id,
        vendor_name="Bharat Precision",
        vendor_gstin=inv_gstin,
        po_number="PO-2026-1",
        invoice_date=date(2026, 12, 3),
        currency="INR",
        line_items=[
            {
                "description": "Steel Flange 40mm",
                "hsn_sac": "7307",
                "quantity": inv_qty,
                "unit_price": inv_price,
                "taxable_value": inv_sub,
            }
        ],
        subtotal=Decimal(str(inv_sub)) if inv_sub is not None else None,
        cgst_total=Decimal(str(inv_cgst)),
        sgst_total=Decimal(str(inv_sgst)),
        igst_total=Decimal(str(inv_igst)),
        total_amount=Decimal(str(inv_total)) if inv_total is not None else None,
        status="validated",
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    return invoice, po, [po_item], grns, grn_items, vendor


def test_perfect_three_way_match_and_rounding_tolerance():
    settings = Settings(GST_ROUNDING_TOLERANCE=2.0)
    inv, po, po_items, grns, grn_items, vnd = _fixtures(inv_total=1181.00)  # within ₹2 tolerance
    res = run_three_way_reconciliation(inv, po, po_items, grns, grn_items, vnd, settings)
    assert res.status == ReconciliationStatus.MATCHED
    assert res.match_score == Decimal("100.00")
    assert res.discrepancies == []


def test_multiple_grns_and_partial_grn():
    settings = Settings(GST_ROUNDING_TOLERANCE=2.0)
    # Two GRNs: 4 + 6 = 10 -> full match, no double counting
    inv, po, po_items, grns, grn_items, vnd = _fixtures(grn_qtys=(4.0, 6.0))
    # Pass duplicate GRN item to prove deduplication
    res = run_three_way_reconciliation(
        inv, po, po_items, grns + [grns[0]], grn_items + [grn_items[0]], vnd, settings
    )
    assert res.status == ReconciliationStatus.MATCHED
    assert len(res.grn_ids) == 2

    # Partial GRN (6 received, 6 invoiced out of 10 ordered) -> PARTIALLY_MATCHED
    inv_p, po_p, po_items_p, grns_p, grn_items_p, vnd_p = _fixtures(
        inv_qty=6.0, inv_sub=600.0, inv_cgst=54.0, inv_sgst=54.0, inv_total=708.0, grn_qtys=(6.0,)
    )
    res_p = run_three_way_reconciliation(
        inv_p, po_p, po_items_p, grns_p, grn_items_p, vnd_p, settings
    )
    assert res_p.status == ReconciliationStatus.PARTIALLY_MATCHED


def test_mismatches_missing_po_missing_grn_and_missing_evidence():
    settings = Settings(GST_ROUNDING_TOLERANCE=2.0)

    # 1. Missing PO
    inv, po, po_items, grns, grn_items, vnd = _fixtures()
    res_no_po = run_three_way_reconciliation(inv, None, [], [], [], None, settings)
    assert res_no_po.status == ReconciliationStatus.MISSING_PO

    # 2. Missing GRN
    res_no_grn = run_three_way_reconciliation(inv, po, po_items, [], [], vnd, settings)
    assert res_no_grn.status == ReconciliationStatus.MISSING_GRN

    # 3. Vendor GSTIN mismatch
    inv_v, po_v, pi_v, g_v, gi_v, v_v = _fixtures(inv_gstin="24AAEFN4821K1ZB", inv_vendor_id="VND-2")
    res_v = run_three_way_reconciliation(inv_v, po_v, pi_v, g_v, gi_v, v_v, settings)
    assert res_v.status == ReconciliationStatus.MISMATCHED
    assert any(d["field"] == "vendor_gstin" for d in res_v.discrepancies)

    # 4. Quantity exceeds GRN (8 received, 10 invoiced)
    inv_q, po_q, pi_q, g_q, gi_q, v_q = _fixtures(inv_qty=10.0, grn_qtys=(8.0,))
    res_q = run_three_way_reconciliation(inv_q, po_q, pi_q, g_q, gi_q, v_q, settings)
    assert res_q.status == ReconciliationStatus.MISMATCHED
    assert any(d["field"] == "quantity_vs_grn" for d in res_q.discrepancies)

    # 5. Amount & GST mismatch
    inv_a, po_a, pi_a, g_a, gi_a, v_a = _fixtures(inv_cgst=120.0, inv_total=1210.0)
    res_a = run_three_way_reconciliation(inv_a, po_a, pi_a, g_a, gi_a, v_a, settings)
    assert res_a.status == ReconciliationStatus.MISMATCHED
    assert any(d["field"] == "cgst_total" for d in res_a.discrepancies)

    # 6. Missing required evidence (subtotal/total None) -> NEEDS_REVIEW
    inv_m, po_m, pi_m, g_m, gi_m, v_m = _fixtures(inv_sub=None, inv_total=None)
    res_m = run_three_way_reconciliation(inv_m, po_m, pi_m, g_m, gi_m, v_m, settings)
    assert res_m.status == ReconciliationStatus.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_reconciliation_api_duplicate_prevention_confirm_reject_and_audit():
    inv, po, po_items, grns, grn_items, vnd = _fixtures()
    now = datetime.now(timezone.utc)
    rec = ReconciliationORM(
        reconciliation_id="REC-1",
        reconciliation_number="RECON-2026-1",
        invoice_id="INV-1",
        po_id="PO-1",
        vendor_id="VND-1",
        grn_ids=["GRN-1"],
        status="MATCHED",
        review_status="PENDING",
        match_score=Decimal("100.00"),
        discrepancy_summary=[],
        evidence_snapshot={},
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )

    added = []
    session = MagicMock()
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # 1. Duplicate active reconciliation -> 409
            session.scalar = AsyncMock(side_effect=[inv, po, rec])
            dup_resp = await client.post(
                "/api/v1/reconciliation/run", json={"invoice_id": "INV-1"}
            )
            assert dup_resp.status_code == 409
            assert dup_resp.json()["detail"]["existing_reconciliation_id"] == "REC-1"

            # 2. Confirm reconciliation -> CONFIRMED + audit log
            session.scalar = AsyncMock(side_effect=[rec, inv, po])
            session.scalars = AsyncMock(return_value=MagicMock(all=lambda: []))
            conf_resp = await client.post(
                "/api/v1/reconciliation/REC-1/confirm",
                json={"reviewed_by": "qa_reviewer", "notes": "Verified"},
            )
            assert conf_resp.status_code == 200
            assert conf_resp.json()["review_status"] == "CONFIRMED"
            assert inv.status == "approved"
            assert po.invoiced_amount == Decimal("1180.00")

            # 3. Reject reconciliation -> REJECTED + audit log
            session.scalar = AsyncMock(side_effect=[rec, inv])
            rej_resp = await client.post(
                "/api/v1/reconciliation/REC-1/reject",
                json={"reviewed_by": "qa_reviewer", "notes": "Hold"},
            )
            assert rej_resp.status_code == 200
            assert rej_resp.json()["review_status"] == "REJECTED"
            assert inv.status == "rejected"
    finally:
        app.dependency_overrides.clear()

    actions = [x.action for x in added if isinstance(x, AuditLogORM)]
    assert "reconciliation_confirmed" in actions
    assert "reconciliation_rejected" in actions
