from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import Settings
from app.db.models import (
    ApprovalRequestORM,
    GoodsReceiptORM,
    InvoiceORM,
    ReconciliationORM,
    VendorORM,
)
from app.services.action_center_service import list_action_center_items, update_action_status
from app.services.vendor_risk_service import _evaluate_single_vendor, get_vendor_risk_summary


def _make_vendor(vendor_id="VND-R1", name="Risk Test Vendor"):
    now = datetime.now(timezone.utc)
    return VendorORM(
        vendor_id=vendor_id,
        name=name,
        gstin="27AABCU9603R1ZM",
        state_code="27",
        is_active=True,
        payment_terms_days=30,
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


def _make_inv(inv_id, total="10000.00", flags=None, dup_of=None, status="approved", po_number="PO-1"):
    now = datetime.now(timezone.utc)
    return InvoiceORM(
        invoice_id=inv_id,
        invoice_number=inv_id,
        vendor_id="VND-R1",
        vendor_name="Risk Test Vendor",
        po_number=po_number,
        invoice_date=date(2026, 11, 1),
        total_amount=Decimal(total),
        status=status,
        discrepancy_flags=flags or [],
        validation_warnings=[],
        duplicate_of_invoice_id=dup_of,
        line_items=[],
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


def _make_rec(rec_id, inv_id, status="mismatch"):
    now = datetime.now(timezone.utc)
    return ReconciliationORM(
        reconciliation_id=rec_id,
        reconciliation_number=rec_id,
        invoice_id=inv_id,
        vendor_id="VND-R1",
        status=status,
        review_status="pending",
        match_score=Decimal("50.00"),
        discrepancy_summary=[],
        evidence_snapshot={},
        created_at=now,
        updated_at=now,
    )


def _make_grn(grn_id, status="partial"):
    now = datetime.now(timezone.utc)
    return GoodsReceiptORM(
        grn_id=grn_id,
        grn_number=grn_id,
        po_id="PO-1",
        vendor_id="VND-R1",
        receipt_date=date(2026, 11, 10),
        received_by="store_user",
        status=status,
        created_at=now,
        updated_at=now,
    )


def test_vendor_risk_evidence_gate_boundaries_and_missing_delivery_dates():
    v = _make_vendor()
    as_of = date(2026, 12, 8)
    conc_pct = Decimal("40.00")

    # 2 invoices + 1 rec/GRN -> BELOW gate (<3 invoices AND <2 recs+GRNs)
    below = _evaluate_single_vendor(
        vendor=v,
        v_invoices=[_make_inv("I1"), _make_inv("I2")],
        v_recs=[_make_rec("R1", "I1")],
        v_grns=[],
        v_pos=[],
        v_investigations=[],
        pay_agg={},
        total_portfolio_outstanding=Decimal("20000.00"),
        as_of_date=as_of,
        concentration_threshold_pct=conc_pct,
    )
    assert below["evidence_gate_met"] is False
    assert below["risk_band"] == "insufficient_data"
    assert below["risk_score"] is None
    assert below["confidence"] == "low"

    # 2 invoices + 2 recs/GRNs -> MEETS gate (>= 2 recs/GRNs)
    gate_recs = _evaluate_single_vendor(
        vendor=v,
        v_invoices=[_make_inv("I1", flags=["Amount mismatch"]), _make_inv("I2", dup_of="I1")],
        v_recs=[_make_rec("R1", "I1", "mismatch"), _make_rec("R2", "I2", "matched")],
        v_grns=[_make_grn("G1", "partial")],
        v_pos=[],
        v_investigations=[],
        pay_agg={},
        total_portfolio_outstanding=Decimal("10000.00"),
        as_of_date=as_of,
        concentration_threshold_pct=conc_pct,
    )
    assert gate_recs["evidence_gate_met"] is True
    assert gate_recs["risk_band"] in {"moderate", "elevated"}
    assert gate_recs["delivery_timing_evidence"] == "unavailable_no_expected_delivery_date"
    assert "fraud" not in gate_recs["risk_prediction_summary"].lower() or "does not imply fraud" in gate_recs["risk_prediction_summary"].lower()

    # Deterministic check: running twice produces identical score
    gate_recs_2 = _evaluate_single_vendor(
        vendor=v,
        v_invoices=[_make_inv("I1", flags=["Amount mismatch"]), _make_inv("I2", dup_of="I1")],
        v_recs=[_make_rec("R1", "I1", "mismatch"), _make_rec("R2", "I2", "matched")],
        v_grns=[_make_grn("G1", "partial")],
        v_pos=[],
        v_investigations=[],
        pay_agg={},
        total_portfolio_outstanding=Decimal("10000.00"),
        as_of_date=as_of,
        concentration_threshold_pct=conc_pct,
    )
    assert gate_recs["risk_score"] == gate_recs_2["risk_score"]


@pytest.mark.asyncio
async def test_action_center_deduplication_resolution_and_audit():
    now = datetime.now(timezone.utc)
    apr = ApprovalRequestORM(
        approval_id="APR-1",
        invoice_id="INV-1",
        investigation_id="INVG-1",
        action_type="request_vendor_clarification",
        status="pending",
        requested_by="system",
        created_at=now,
        updated_at=now,
    )
    inv = _make_inv("INV-1", total="150000.00", status="needs_review", po_number=None)
    rec = _make_rec("REC-1", "INV-1", status="mismatch")

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: []),  # audit overrides
            # payables context
            MagicMock(all=lambda: [inv]),
            MagicMock(all=lambda: [_make_vendor()]),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: [rec]),
            MagicMock(all=lambda: [apr]),
            # vendor risk context
            MagicMock(all=lambda: [_make_vendor()]),
            MagicMock(all=lambda: [inv]),
            MagicMock(all=lambda: [rec]),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            # action center direct queries
            MagicMock(all=lambda: [apr]),
            MagicMock(all=lambda: [rec]),
            MagicMock(all=lambda: [inv]),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
        ]
    )

    res = await list_action_center_items(session, Settings(), as_of_date=date(2026, 12, 8))
    ids = [it["action_id"] for it in res["items"]]
    assert len(ids) == len(set(ids))  # Strictly deduplicated
    assert "ACT-APPROVAL-APR-1" in ids
    assert "ACT-MISMATCH-REC-1" in ids
    assert "ACT-MISSING-PO-INV-1" in ids
    assert "ACT-HIGHVAL-INV-1" in ids
    for it in res["items"]:
        assert len(it["evidence_references"]) >= 1
        assert it["governance"]["auto_executed"] is False

    # Test status update writes AuditLogORM
    added = []
    upd_session = MagicMock()
    upd_session.add = MagicMock(side_effect=lambda o: added.append(o))
    upd_session.commit = AsyncMock()
    with patch("app.services.action_center_service.get_action_detail", AsyncMock(return_value=res["items"][0])):
        updated = await update_action_status(
            upd_session,
            Settings(),
            action_id=res["items"][0]["action_id"],
            new_status="resolved",
            actor="qa_reviewer",
            notes="Verified contact 9876543210",
        )
    assert updated["status"] == "resolved"
    assert len(added) == 1
    assert "9876543210" not in (added[0].details.get("notes") or "")
