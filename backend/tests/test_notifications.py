from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import (
    ApprovalRequestORM,
    InvoiceORM,
    NotificationORM,
    NotificationPreferenceORM,
    ReconciliationORM,
)
from app.main import app
from app.services.notification_service import (
    dismiss_notification,
    get_notification_preferences,
    mark_all_notifications_read,
    set_notification_read,
    sync_notifications,
    update_notification_preferences,
)


def _mock_sync_session(
    payables_items,
    vendor_risk_items,
    approvals,
    reconciliations,
    invoices,
    existing_notifications,
    pref=None,
):
    session = MagicMock()
    session.scalar = AsyncMock(return_value=pref)
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: approvals),
            MagicMock(all=lambda: reconciliations),
            MagicMock(all=lambda: invoices),
            MagicMock(all=lambda: existing_notifications),
        ]
    )
    added = []
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.flush = AsyncMock()
    session.commit = AsyncMock()

    nested_cm = MagicMock()
    nested_cm.__aenter__ = AsyncMock(return_value=None)
    nested_cm.__aexit__ = AsyncMock(return_value=False)
    session.begin_nested = MagicMock(return_value=nested_cm)

    return session, added, payables_items, vendor_risk_items


@pytest.mark.asyncio
async def test_sync_generates_all_seven_categories_deduplicates_and_auto_resolves():
    now = datetime.now(timezone.utc)
    today = date(2026, 12, 8)
    due_soon_dt = (today + timedelta(days=5)).isoformat()

    payables = {
        "items": [
            {
                "invoice_id": "INV-OVER",
                "invoice_number": "INV-OVER",
                "vendor_name": "Vendor A",
                "outstanding_amount": "5000.00",
                "days_overdue": 10,
                "effective_due_date": "2026-11-28",
            },
            {
                "invoice_id": "INV-SOON",
                "invoice_number": "INV-SOON",
                "vendor_name": "Vendor B",
                "outstanding_amount": "150000.00",
                "days_overdue": -5,
                "effective_due_date": due_soon_dt,
            },
        ]
    }
    vendor_risk = {
        "items": [
            {
                "vendor_id": "VND-RISK",
                "vendor_name": "Risky Vendor",
                "risk_band": "elevated",
                "risk_prediction_summary": "Elevated operational risk.",
            }
        ]
    }
    apr = ApprovalRequestORM(
        approval_id="APR-1",
        invoice_id="INV-OVER",
        action_type="request_vendor_clarification",
        status="pending",
        requested_by="system",
        created_at=now,
        updated_at=now,
    )
    rec = ReconciliationORM(
        reconciliation_id="REC-1",
        reconciliation_number="REC-1",
        invoice_id="INV-OVER",
        status="mismatch",
        review_status="pending",
        match_score=Decimal("40.00"),
        discrepancy_summary=[],
        evidence_snapshot={},
        created_at=now,
        updated_at=now,
    )
    dup_inv = InvoiceORM(
        invoice_id="INV-DUP",
        invoice_number="INV-DUP",
        duplicate_of_invoice_id="INV-OVER",
        status="needs_review",
        discrepancy_flags=[],
        validation_warnings=[],
        line_items=[],
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    stale_notif = NotificationORM(
        notification_id="NTF-STALE",
        dedup_key="OVERDUE::INV-RESOLVED",
        category="overdue_invoice",
        severity="critical",
        title="Resolved",
        message="Resolved",
        related_record_type="invoice",
        related_record_id="INV-RESOLVED",
        is_read=False,
        is_dismissed=False,
        created_at=now,
        updated_at=now,
    )

    session, added, _, _ = _mock_sync_session(
        payables, vendor_risk, [apr], [rec], [dup_inv], [stale_notif]
    )

    with patch(
        "app.services.notification_service.get_payables_summary",
        AsyncMock(return_value=payables),
    ), patch(
        "app.services.notification_service.get_vendor_risk_summary",
        AsyncMock(return_value=vendor_risk),
    ):
        res = await sync_notifications(session, Settings(), as_of_date=today)

    # 7 distinct notifications: OVERDUE, DUE_SOON, HIGH_VALUE, RECON_MISMATCH, PENDING_APPROVAL, DUPLICATE_INVOICE, VENDOR_RISK
    assert res["created"] == 7
    assert res["auto_resolved"] == 1
    assert stale_notif.is_dismissed is True
    assert len({n.category for n in added if hasattr(n, "category")}) == 7
    assert any(getattr(o, "action", None) == "notification_system_resolved" for o in added)

    # Repeated generation with all 7 already existing -> created == 0
    existing_notifs = [o for o in added if hasattr(o, "dedup_key") and hasattr(o, "category")]
    session2, added2, _, _ = _mock_sync_session(
        payables, vendor_risk, [apr], [rec], [dup_inv], existing_notifs
    )
    with patch(
        "app.services.notification_service.get_payables_summary",
        AsyncMock(return_value=payables),
    ), patch(
        "app.services.notification_service.get_vendor_risk_summary",
        AsyncMock(return_value=vendor_risk),
    ):
        res2 = await sync_notifications(session2, Settings(), as_of_date=today)
    assert res2["created"] == 0
    assert len(added2) == 0


@pytest.mark.asyncio
async def test_concurrent_notification_integrity_error_handled_safely():
    payables = {
        "items": [
            {
                "invoice_id": "INV-C1",
                "invoice_number": "INV-C1",
                "vendor_name": "V1",
                "outstanding_amount": "5000.00",
                "days_overdue": 2,
                "effective_due_date": "2026-12-06",
            }
        ]
    }
    session, _, _, _ = _mock_sync_session(payables, {"items": []}, [], [], [], [])
    session.flush = AsyncMock(side_effect=IntegrityError("dup", {}, Exception("dup")))

    with patch(
        "app.services.notification_service.get_payables_summary",
        AsyncMock(return_value=payables),
    ), patch(
        "app.services.notification_service.get_vendor_risk_summary",
        AsyncMock(return_value={"items": []}),
    ):
        res = await sync_notifications(session, Settings(), as_of_date=date(2026, 12, 8))
    assert res["created"] == 0


@pytest.mark.asyncio
async def test_read_dismiss_mark_all_read_and_audit_logging():
    now = datetime.now(timezone.utc)
    n1 = NotificationORM(
        notification_id="NTF-1",
        dedup_key="OVERDUE::INV-1",
        category="overdue_invoice",
        severity="critical",
        title="Overdue",
        message="Overdue",
        related_record_type="invoice",
        related_record_id="INV-1",
        is_read=False,
        is_dismissed=False,
        created_at=now,
        updated_at=now,
    )
    added_audits = []
    session = MagicMock()
    session.scalar = AsyncMock(return_value=n1)
    session.add = MagicMock(side_effect=lambda o: added_audits.append(o))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    r1 = await set_notification_read(session, "NTF-1", is_read=True, actor="demo_user")
    assert r1["is_read"] is True
    assert added_audits[-1].details["identity_trust"] == "demo_client_supplied_unauthenticated"

    d1 = await dismiss_notification(session, "NTF-1", actor="demo_user", notes="Handled")
    assert d1["is_dismissed"] is True
    assert added_audits[-1].action == "notification_dismissed"

    n2 = NotificationORM(
        notification_id="NTF-2",
        dedup_key="OVERDUE::INV-2",
        category="overdue_invoice",
        severity="critical",
        title="Overdue 2",
        message="Overdue 2",
        related_record_type="invoice",
        related_record_id="INV-2",
        is_read=False,
        is_dismissed=False,
        created_at=now,
        updated_at=now,
    )
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: [n2]))
    m_res = await mark_all_notifications_read(session, actor="demo_user")
    assert m_res["marked_read_count"] == 1
    assert n2.is_read is True


@pytest.mark.asyncio
async def test_preferences_crud_and_validation():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    added = []
    session.add = MagicMock(side_effect=lambda o: added.append(o))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    defaults = await get_notification_preferences(session, Settings())
    assert defaults["high_value_threshold_inr"] == "100000.00"
    assert defaults["is_default"] is True

    updated = await update_notification_preferences(
        session=session,
        settings=Settings(),
        due_soon_days=14,
        high_value_threshold_inr=Decimal("250000.00"),
        vendor_concentration_pct=Decimal("35.00"),
        enabled_categories=["overdue_invoice", "high_value_payment"],
        updated_by="demo_admin",
    )
    assert updated["due_soon_days"] == 14
    assert updated["high_value_threshold_inr"] == "250000.00"

    with pytest.raises(ValueError, match="Unsupported notification categories"):
        await update_notification_preferences(
            session=session,
            settings=Settings(),
            due_soon_days=7,
            high_value_threshold_inr=Decimal("100000.00"),
            vendor_concentration_pct=Decimal("40.00"),
            enabled_categories=["invalid_cat"],
            updated_by="demo_admin",
        )

    async def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bad = await client.put(
                "/api/v1/notification-preferences",
                json={
                    "due_soon_days": 0,
                    "high_value_threshold_inr": "100000.00",
                    "vendor_concentration_pct": "40.00",
                    "enabled_categories": ["overdue_invoice"],
                },
            )
            assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()
