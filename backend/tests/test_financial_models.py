from datetime import date, datetime, timezone
from decimal import Decimal

from app.core.config import Settings
from app.db.models import NotificationORM, NotificationPreferenceORM, PaymentRecordORM


def test_payment_record_supports_partial_and_reversal_entries():
    now = datetime.now(timezone.utc)
    p1 = PaymentRecordORM(
        payment_id="PAY-001",
        invoice_id="INV-001",
        vendor_id="VND-001",
        entry_type="payment",
        amount_paid=Decimal("1500.00"),
        payment_date=date(2026, 12, 8),
        payment_reference="UTR123456",
        payment_method="NEFT",
        recorded_by="finance_user",
        status="recorded",
        created_at=now,
        updated_at=now,
    )
    p2 = PaymentRecordORM(
        payment_id="PAY-002",
        invoice_id="INV-001",
        vendor_id="VND-001",
        entry_type="payment",
        amount_paid=Decimal("1000.00"),
        payment_date=date(2026, 12, 8),
        payment_reference="UTR123457",
        payment_method="NEFT",
        recorded_by="finance_user",
        status="recorded",
        created_at=now,
        updated_at=now,
    )
    rev = PaymentRecordORM(
        payment_id="PAY-003",
        invoice_id="INV-001",
        vendor_id="VND-001",
        entry_type="reversal",
        related_payment_id="PAY-002",
        amount_paid=Decimal("-1000.00"),
        payment_date=date(2026, 12, 8),
        recorded_by="finance_user",
        status="recorded",
        notes="Bank bounce reversal",
        created_at=now,
        updated_at=now,
    )
    net_paid = p1.amount_paid + p2.amount_paid + rev.amount_paid
    assert net_paid == Decimal("1500.00")
    assert rev.related_payment_id == "PAY-002"
    assert isinstance(net_paid, Decimal)


def test_notification_and_preference_models_and_settings_defaults():
    now = datetime.now(timezone.utc)
    notif = NotificationORM(
        notification_id="NTF-001",
        dedup_key="OVERDUE::INV-001",
        category="overdue_invoice",
        severity="critical",
        title="Invoice overdue",
        message="Invoice INV-001 is overdue.",
        related_record_type="invoice",
        related_record_id="INV-001",
        is_read=False,
        is_dismissed=False,
        created_at=now,
        updated_at=now,
    )
    pref = NotificationPreferenceORM(
        preference_key="default",
        due_soon_days=7,
        high_value_threshold_inr=Decimal("100000.00"),
        vendor_concentration_pct=Decimal("40.00"),
        enabled_categories=["overdue_invoice", "due_soon"],
        created_at=now,
        updated_at=now,
    )
    settings = Settings()
    assert notif.dedup_key == "OVERDUE::INV-001"
    assert pref.high_value_threshold_inr == Decimal("100000.00")
    assert settings.HIGH_VALUE_PAYMENT_THRESHOLD_INR == 100000.0
    assert settings.DUE_SOON_DAYS_DEFAULT == 7
    assert settings.VENDOR_CONCENTRATION_PCT_DEFAULT == 40.0
