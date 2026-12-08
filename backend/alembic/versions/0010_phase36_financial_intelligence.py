"""Phase 3.6 Financial Intelligence payment_records, notifications, and notification_preferences tables with RLS.

Revision ID: 0010_phase36_fin_intel
Revises: 0009_phase35_investigations
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0010_phase36_fin_intel"
down_revision: Union[str, None] = "0009_phase35_investigations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payment_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("payment_id", sa.String(length=64), nullable=False),
        sa.Column("invoice_id", sa.String(length=64), nullable=False),
        sa.Column("vendor_id", sa.String(length=64), nullable=True),
        sa.Column("entry_type", sa.String(length=24), nullable=False, server_default="payment"),
        sa.Column("related_payment_id", sa.String(length=64), nullable=True),
        sa.Column("amount_paid", sa.Numeric(14, 2), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("payment_reference", sa.String(length=128), nullable=True),
        sa.Column("payment_method", sa.String(length=32), nullable=True),
        sa.Column("recorded_by", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="recorded"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("payment_id", name="uq_payment_records_payment_id"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.invoice_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.vendor_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["related_payment_id"], ["payment_records.payment_id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint("amount_paid <> 0", name="ck_payment_records_nonzero_amount"),
        sa.CheckConstraint(
            "entry_type IN ('payment', 'reversal', 'adjustment')",
            name="ck_payment_records_entry_type",
        ),
    )
    op.create_index("ix_payment_records_payment_id", "payment_records", ["payment_id"], unique=True)
    op.create_index("ix_payment_records_invoice_id", "payment_records", ["invoice_id"])
    op.create_index("ix_payment_records_vendor_id", "payment_records", ["vendor_id"])
    op.create_index("ix_payment_records_related_payment_id", "payment_records", ["related_payment_id"])
    op.create_index("ix_payment_records_payment_date", "payment_records", ["payment_date"])
    op.create_index("ix_payment_records_payment_reference", "payment_records", ["payment_reference"])
    op.create_index("ix_payment_records_status", "payment_records", ["status"])

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("notification_id", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("related_record_type", sa.String(length=64), nullable=False),
        sa.Column("related_record_id", sa.String(length=64), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_dismissed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("notification_id", name="uq_notifications_notification_id"),
        sa.UniqueConstraint("dedup_key", name="uq_notifications_dedup_key"),
    )
    op.create_index("ix_notifications_notification_id", "notifications", ["notification_id"], unique=True)
    op.create_index("ix_notifications_dedup_key", "notifications", ["dedup_key"], unique=True)
    op.create_index("ix_notifications_category", "notifications", ["category"])
    op.create_index("ix_notifications_severity", "notifications", ["severity"])
    op.create_index("ix_notifications_related_record_id", "notifications", ["related_record_id"])
    op.create_index("ix_notifications_is_read", "notifications", ["is_read"])
    op.create_index("ix_notifications_is_dismissed", "notifications", ["is_dismissed"])

    op.create_table(
        "notification_preferences",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("preference_key", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("due_soon_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column(
            "high_value_threshold_inr",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="100000.00",
        ),
        sa.Column(
            "vendor_concentration_pct",
            sa.Numeric(5, 2),
            nullable=False,
            server_default="40.00",
        ),
        sa.Column(
            "enabled_categories",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("preference_key", name="uq_notification_preferences_key"),
    )

    op.execute(sa.text("ALTER TABLE payment_records ENABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE notification_preferences ENABLE ROW LEVEL SECURITY;"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE notification_preferences DISABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE notifications DISABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE payment_records DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("notification_preferences")
    op.drop_table("notifications")
    op.drop_table("payment_records")
