"""Phase 3.2 Goods Receipt Note (GRN) tables with RLS.

Revision ID: 0006_phase3_goods_receipts
Revises: 0005_phase3_vendor_management
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_phase3_goods_receipts"
down_revision: Union[str, None] = "0005_phase3_vendor_management"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "goods_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("grn_id", sa.String(length=64), nullable=False),
        sa.Column("grn_number", sa.String(length=64), nullable=False),
        sa.Column("po_id", sa.String(length=64), nullable=False),
        sa.Column("vendor_id", sa.String(length=64), nullable=False),
        sa.Column("receipt_date", sa.Date(), nullable=False),
        sa.Column("received_by", sa.String(length=128), nullable=False, server_default="demo_user"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PARTIAL"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.po_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.vendor_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("grn_id", name="uq_goods_receipts_grn_id"),
        sa.UniqueConstraint("grn_number", name="uq_goods_receipts_grn_number"),
    )
    op.create_index("ix_goods_receipts_grn_id", "goods_receipts", ["grn_id"], unique=True)
    op.create_index("ix_goods_receipts_grn_number", "goods_receipts", ["grn_number"], unique=True)
    op.create_index("ix_goods_receipts_po_id", "goods_receipts", ["po_id"], unique=False)
    op.create_index("ix_goods_receipts_vendor_id", "goods_receipts", ["vendor_id"], unique=False)
    op.create_index("ix_goods_receipts_is_demo_data", "goods_receipts", ["is_demo_data"], unique=False)
    op.execute(sa.text("ALTER TABLE goods_receipts ENABLE ROW LEVEL SECURITY;"))

    op.create_table(
        "goods_receipt_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("grn_id", sa.String(length=64), nullable=False),
        sa.Column("po_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("ordered_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("received_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["grn_id"], ["goods_receipts.grn_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["po_item_id"], ["purchase_order_items.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_goods_receipt_items_grn_id", "goods_receipt_items", ["grn_id"], unique=False)
    op.create_index("ix_goods_receipt_items_po_item_id", "goods_receipt_items", ["po_item_id"], unique=False)
    op.create_index(
        "ix_goods_receipt_items_is_demo_data", "goods_receipt_items", ["is_demo_data"], unique=False
    )
    op.execute(sa.text("ALTER TABLE goods_receipt_items ENABLE ROW LEVEL SECURITY;"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE goods_receipt_items DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("goods_receipt_items")
    op.execute(sa.text("ALTER TABLE goods_receipts DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("goods_receipts")
