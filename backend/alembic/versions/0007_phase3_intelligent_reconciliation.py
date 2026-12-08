"""Phase 3.3 Intelligent 3-Way Reconciliation tables with RLS.

Revision ID: 0007_phase3_intelligent_reconciliation
Revises: 0006_phase3_goods_receipts
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_phase3_reconciliation"
down_revision: Union[str, None] = "0006_phase3_goods_receipts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "reconciliations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("reconciliation_id", sa.String(length=64), nullable=False),
        sa.Column("reconciliation_number", sa.String(length=64), nullable=False),
        sa.Column("invoice_id", sa.String(length=64), nullable=False),
        sa.Column("po_id", sa.String(length=64), nullable=True),
        sa.Column("vendor_id", sa.String(length=64), nullable=True),
        sa.Column(
            "grn_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("match_score", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0.00"),
        sa.Column(
            "discrepancy_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "evidence_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("reviewed_by", sa.String(length=128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.invoice_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.po_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.vendor_id"], ondelete="SET NULL"),
        sa.UniqueConstraint("reconciliation_id", name="uq_reconciliations_reconciliation_id"),
        sa.UniqueConstraint("reconciliation_number", name="uq_reconciliations_reconciliation_number"),
    )
    op.create_index(
        "ix_reconciliations_reconciliation_id", "reconciliations", ["reconciliation_id"], unique=True
    )
    op.create_index("ix_reconciliations_invoice_id", "reconciliations", ["invoice_id"], unique=False)
    op.create_index("ix_reconciliations_po_id", "reconciliations", ["po_id"], unique=False)
    op.create_index("ix_reconciliations_vendor_id", "reconciliations", ["vendor_id"], unique=False)
    op.create_index("ix_reconciliations_status", "reconciliations", ["status"], unique=False)
    op.create_index("ix_reconciliations_review_status", "reconciliations", ["review_status"], unique=False)
    op.execute(sa.text("ALTER TABLE reconciliations ENABLE ROW LEVEL SECURITY;"))

    op.create_table(
        "reconciliation_line_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("reconciliation_id", sa.String(length=64), nullable=False),
        sa.Column("po_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("hsn_sac", sa.String(length=16), nullable=True),
        sa.Column("ordered_quantity", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("received_quantity", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("invoiced_quantity", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("po_unit_price", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("invoice_unit_price", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("po_taxable_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("invoice_taxable_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "discrepancies",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["reconciliation_id"], ["reconciliations.reconciliation_id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_reconciliation_line_items_reconciliation_id",
        "reconciliation_line_items",
        ["reconciliation_id"],
        unique=False,
    )
    op.execute(sa.text("ALTER TABLE reconciliation_line_items ENABLE ROW LEVEL SECURITY;"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE reconciliation_line_items DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("reconciliation_line_items")
    op.execute(sa.text("ALTER TABLE reconciliations DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("reconciliations")
