from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import (
    InvoiceORM,
    NotificationPreferenceORM,
    PaymentRecordORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)
from app.main import app
from app.services.financial_intelligence_service import (
    compute_due_date_info,
    get_cash_flow_insights,
    get_financial_dashboard,
    get_invoice_ageing,
    get_payables_summary,
    get_payment_planner,
    record_payment_entry,
)


def _make_vendor(vendor_id="VND-1", name="Acme Supplies", terms=45):
    now = datetime.now(timezone.utc)
    return VendorORM(
        vendor_id=vendor_id,
        name=name,
        gstin="27AABCU9603R1ZM",
        state_code="27",
        is_active=True,
        payment_terms_days=terms,
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


def _make_invoice(
    invoice_id,
    total="1000.00",
    invoice_date=None,
    due_date=None,
    status="approved",
    vendor_id="VND-1",
    vendor_name="Acme Supplies",
    invoice_number=None,
    po_number=None,
):
    now = datetime.now(timezone.utc)
    return InvoiceORM(
        invoice_id=invoice_id,
        invoice_number=invoice_number or invoice_id,
        vendor_id=vendor_id,
        vendor_name=vendor_name,
        po_number=po_number,
        invoice_date=invoice_date,
        due_date=due_date,
        total_amount=Decimal(total),
        status=status,
        discrepancy_flags=[],
        validation_warnings=[],
        line_items=[],
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )


def _make_payment(payment_id, invoice_id, amount, entry_type="payment", related_id=None, ref=None):
    now = datetime.now(timezone.utc)
    return PaymentRecordORM(
        payment_id=payment_id,
        invoice_id=invoice_id,
        vendor_id="VND-1",
        entry_type=entry_type,
        related_payment_id=related_id,
        amount_paid=Decimal(amount),
        payment_date=date(2026, 12, 1),
        payment_reference=ref,
        recorded_by="tester",
        status="recorded",
        created_at=now,
        updated_at=now,
    )


def _mock_session(invoices, vendors, payments, reconciliations=None, approvals=None, pos=None, pref=None):
    session = MagicMock()
    session.scalar = AsyncMock(return_value=pref)
    seq = [
        MagicMock(all=lambda: invoices),
        MagicMock(all=lambda: vendors),
        MagicMock(all=lambda: payments),
        MagicMock(all=lambda: reconciliations or []),
        MagicMock(all=lambda: approvals or []),
    ]
    if pos is not None:
        seq.append(MagicMock(all=lambda: pos))
    session.scalars = AsyncMock(side_effect=seq)
    return session


def test_due_date_fallback_and_all_ageing_buckets():
    as_of = date(2026, 12, 8)
    v45 = _make_vendor(terms=45)

    # Actual due date (current)
    d_cur = compute_due_date_info(_make_invoice("I1", due_date=date(2026, 12, 15)), v45, as_of)
    assert d_cur["ageing_bucket"] == "current"
    assert d_cur["is_due_date_calculated"] is False
    assert d_cur["due_date_source"] == "actual"

    # Calculated from vendor 45d terms -> 2026-10-15 + 45d = 2026-11-29 (9 days overdue -> 1_30_days)
    d_1_30 = compute_due_date_info(_make_invoice("I2", invoice_date=date(2026, 10, 15)), v45, as_of)
    assert d_1_30["ageing_bucket"] == "1_30_days"
    assert d_1_30["is_due_date_calculated"] is True
    assert d_1_30["due_date_source"] == "calculated_from_vendor_terms"

    # Default 30d terms when vendor is None -> 2026-09-20 + 30d = 2026-10-20 (49 days overdue -> 31_60_days)
    d_31_60 = compute_due_date_info(_make_invoice("I3", invoice_date=date(2026, 9, 20), vendor_id=None), None, as_of)
    assert d_31_60["ageing_bucket"] == "31_60_days"
    assert d_31_60["due_date_source"] == "calculated_default_30d"

    # 61-90 days overdue
    d_61_90 = compute_due_date_info(_make_invoice("I4", due_date=date(2026, 9, 20)), v45, as_of)
    assert d_61_90["ageing_bucket"] == "61_90_days"

    # >90 days overdue
    d_90p = compute_due_date_info(_make_invoice("I5", due_date=date(2026, 8, 1)), v45, as_of)
    assert d_90p["ageing_bucket"] == "over_90_days"

    # Missing both invoice_date and due_date -> undated
    d_undated = compute_due_date_info(_make_invoice("I6", invoice_date=None, due_date=None), v45, as_of)
    assert d_undated["ageing_bucket"] == "undated"
    assert d_undated["effective_due_date"] is None


@pytest.mark.asyncio
async def test_payables_partial_multiple_reversal_adjustment_and_decimal_precision():
    as_of = date(2026, 12, 8)
    v = _make_vendor("VND-1", "Precision Corp", 30)
    # Approved invoice without payments MUST remain unpaid!
    inv_approved_unpaid = _make_invoice("INV-1", total="1000.10", due_date=date(2026, 12, 1), status="approved")
    # Multiple payments + reversal + adjustment with Decimal precision
    inv_partial = _make_invoice("INV-2", total="500.30", due_date=date(2026, 12, 20), status="approved")
    # Fully paid invoice
    inv_paid = _make_invoice("INV-3", total="250.00", due_date=date(2026, 11, 1), status="approved")

    payments = [
        _make_payment("P1", "INV-2", "100.10", "payment", ref="UTR-1"),
        _make_payment("P2", "INV-2", "200.20", "payment", ref="UTR-2"),
        _make_payment("P3", "INV-2", "-100.10", "reversal", related_id="P1"),
        _make_payment("P4", "INV-2", "50.00", "adjustment"),
        _make_payment("P5", "INV-3", "250.00", "payment", ref="UTR-3"),
    ]
    # Net paid for INV-2 = 100.10 + 200.20 - 100.10 + 50.00 = 250.20 -> outstanding = 250.10
    session = _mock_session([inv_approved_unpaid, inv_partial, inv_paid], [v], payments)
    res = await get_payables_summary(session, Settings(), as_of_date=as_of)

    by_id = {it["invoice_id"]: it for it in res["items"]}
    assert by_id["INV-1"]["payment_status"] == "unpaid"
    assert by_id["INV-1"]["outstanding_amount"] == "1000.10"
    assert by_id["INV-2"]["payment_status"] == "partially_paid"
    assert by_id["INV-2"]["paid_amount"] == "250.20"
    assert by_id["INV-2"]["outstanding_amount"] == "250.10"
    assert by_id["INV-3"]["payment_status"] == "paid"
    assert by_id["INV-3"]["outstanding_amount"] == "0.00"
    assert res["totals"]["paid_amount_inr"] == "500.20"
    assert res["totals"]["outstanding_amount_inr"] == "1250.20"


@pytest.mark.asyncio
async def test_dashboard_vendor_balances_and_cash_flow_with_configurable_threshold():
    as_of = date(2026, 12, 8)
    v1 = _make_vendor("VND-1", "Alpha Ltd", 30)
    v2 = _make_vendor("VND-2", "Beta LLP", 30)
    inv1 = _make_invoice("INV-A", total="80000.00", due_date=date(2026, 12, 1), status="approved", vendor_id="VND-1", vendor_name="Alpha Ltd")
    inv2 = _make_invoice("INV-B", total="20000.00", due_date=date(2026, 12, 15), status="needs_review", vendor_id="VND-2", vendor_name="Beta LLP")

    now = datetime.now(timezone.utc)
    custom_pref = NotificationPreferenceORM(
        preference_key="default",
        due_soon_days=10,
        high_value_threshold_inr=Decimal("50000.00"),
        vendor_concentration_pct=Decimal("40.00"),
        enabled_categories=[],
        created_at=now,
        updated_at=now,
    )
    po = PurchaseOrderORM(
        po_id="PO-1",
        po_number="PO-2026-99",
        vendor_id="VND-1",
        vendor_name="Alpha Ltd",
        vendor_gstin="27AABCU9603R1ZM",
        issue_date=date(2026, 12, 1),
        status="approved",
        line_items=[],
        subtotal=Decimal("10000.00"),
        cgst_total=Decimal("0.00"),
        sgst_total=Decimal("0.00"),
        igst_total=Decimal("0.00"),
        total_amount=Decimal("10000.00"),
        created_at=now,
        updated_at=now,
    )

    dash_session = _mock_session([inv1, inv2], [v1, v2], [], pref=custom_pref)
    dash = await get_financial_dashboard(dash_session, Settings(), as_of_date=as_of)
    assert dash["kpis"]["total_outstanding_payables_inr"] == "100000.00"
    assert dash["kpis"]["overdue_invoice_amount_inr"] == "80000.00"
    assert dash["kpis"]["upcoming_payments_inr"] == "20000.00"
    assert dash["limitations"]["bank_balance_available"] is False
    assert len(dash["vendor_balances"]) == 2

    cf_session = _mock_session([inv1, inv2], [v1, v2], [], pos=[po], pref=custom_pref)
    cf = await get_cash_flow_insights(cf_session, Settings(), as_of_date=as_of)
    assert cf["bank_balance_available"] is False
    assert cf["available_cash_balance_inr"] is None
    assert cf["confirmed_liabilities_inr"] == "80000.00"
    # Expected = 20000.00 (needs_review invoice) + 10000.00 (unbilled approved PO)
    assert cf["expected_liabilities_inr"] == "30000.00"
    assert cf["estimated_cash_requirements_inr"] == "110000.00"
    assert len(cf["high_value_alerts"]) == 1  # custom threshold 50,000 caught 80,000 invoice
    assert cf["vendor_concentration"][0]["exceeds_threshold"] is True


@pytest.mark.asyncio
async def test_record_payment_duplicate_prevention_and_api_validation():
    inv = _make_invoice("INV-PAY", total="1000.00")
    existing_p = _make_payment("PAY-EXIST", "INV-PAY", "400.00", ref="UTR-DUP-1")

    session = MagicMock()
    session.scalar = AsyncMock(return_value=inv)
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [existing_p]))

    # Duplicate payment_reference -> FileExistsError (409)
    with pytest.raises(FileExistsError):
        await record_payment_entry(
            session=session,
            invoice_id="INV-PAY",
            entry_type="payment",
            amount_paid=Decimal("200.00"),
            payment_date=date(2026, 12, 8),
            recorded_by="tester",
            payment_reference="UTR-DUP-1",
        )

    # Overpayment -> ValueError (400)
    with pytest.raises(ValueError):
        await record_payment_entry(
            session=session,
            invoice_id="INV-PAY",
            entry_type="payment",
            amount_paid=Decimal("700.00"),
            payment_date=date(2026, 12, 8),
            recorded_by="tester",
            payment_reference="UTR-NEW",
        )

    # API test for 409 conflict
    async def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/financial-intelligence/payments/record",
                json={
                    "invoice_id": "INV-PAY",
                    "entry_type": "payment",
                    "amount_paid": "200.00",
                    "payment_date": "2026-12-08",
                    "recorded_by": "tester",
                    "payment_reference": "UTR-DUP-1",
                },
            )
        assert resp.status_code == 409
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_m2_safeguards_reversal_cap_adjustment_reason_and_unverified_status():
    inv = _make_invoice("INV-SAFE", total="1000.00")
    p1 = _make_payment("PAY-1", "INV-SAFE", "500.00", ref="UTR-1")
    p2 = _make_payment("PAY-2", "INV-SAFE", "500.00", ref="UTR-2")
    rev1 = _make_payment("REV-1", "INV-SAFE", "-500.00", entry_type="reversal", related_id="PAY-1")

    # 1. Cannot reverse PAY-1 a second time even though PAY-2 leaves net paid > 0
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[inv, p1])
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [p1, p2, rev1]))
    with pytest.raises(ValueError, match="already been fully reversed"):
        await record_payment_entry(
            session=session,
            invoice_id="INV-SAFE",
            entry_type="reversal",
            amount_paid=Decimal("-100.00"),
            payment_date=date(2026, 12, 8),
            recorded_by="tester",
            related_payment_id="PAY-1",
        )

    # 2. Adjustment without reason/audit reference rejected
    session2 = MagicMock()
    session2.scalar = AsyncMock(return_value=inv)
    with pytest.raises(ValueError, match="requires both a reason"):
        await record_payment_entry(
            session=session2,
            invoice_id="INV-SAFE",
            entry_type="adjustment",
            amount_paid=Decimal("50.00"),
            payment_date=date(2026, 12, 8),
            recorded_by="tester",
            payment_reference=None,
            notes=None,
        )

    # 3. Unverified (non-'recorded') payment entries must not reduce outstanding balance
    unverified_p = _make_payment("PAY-UNV", "INV-SAFE", "400.00", ref="UTR-UNV")
    unverified_p.status = "pending"
    s_unv = _mock_session([inv], [_make_vendor()], [unverified_p])
    pay_res = await get_payables_summary(s_unv, Settings(), as_of_date=date(2026, 12, 8))
    assert pay_res["items"][0]["paid_amount"] == "0.00"
    assert pay_res["items"][0]["outstanding_amount"] == "1000.00"
