"""Phase 2.5 Purchase Order Management schema and purchase_order_items table.

Revision ID: 0004_phase25_purchase_orders
Revises: 0003_multi_document_batches
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004_phase25_purchase_orders"
down_revision: Union[str, None] = "0003_multi_document_batches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("purchase_orders", sa.Column("po_id", sa.String(length=64), nullable=True))
    op.add_column("purchase_orders", sa.Column("expected_delivery_date", sa.Date(), nullable=True))
    op.add_column("purchase_orders", sa.Column("billing_address", sa.Text(), nullable=True))
    op.add_column("purchase_orders", sa.Column("shipping_address", sa.Text(), nullable=True))
    op.add_column(
        "purchase_orders",
        sa.Column("discount_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("taxable_amount", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("cgst_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("sgst_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("igst_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column("purchase_orders", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column("purchase_orders", sa.Column("attachment_filename", sa.String(length=255), nullable=True))
    op.add_column(
        "purchase_orders", sa.Column("attachment_stored_filename", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "purchase_orders",
        sa.Column(
            "status_history",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("invoiced_amount", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "purchase_orders", sa.Column("remaining_balance", sa.Numeric(precision=14, scale=2), nullable=True)
    )
    op.add_column(
        "purchase_orders",
        sa.Column(
            "received_quantity_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"
        ),
    )

    # Backfill existing seeded POs safely
    op.execute(
        sa.text(
            "UPDATE purchase_orders SET po_id = po_number, taxable_amount = subtotal, "
            "remaining_balance = total_amount WHERE po_id IS NULL;"
        )
    )
    op.create_unique_constraint("uq_purchase_orders_po_id", "purchase_orders", ["po_id"])
    op.create_index("ix_purchase_orders_po_id", "purchase_orders", ["po_id"], unique=True)

    op.create_table(
        "purchase_order_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("po_id", sa.String(length=64), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("hsn_sac", sa.String(length=16), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False, server_default="PCS"),
        sa.Column("unit_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("discount", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
        sa.Column("gst_rate", sa.Numeric(precision=5, scale=2), nullable=False, server_default="18.00"),
        sa.Column("tax_amount", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
        sa.Column("line_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
        sa.Column("received_quantity", sa.Numeric(precision=14, scale=3), nullable=False, server_default="0.000"),
        sa.Column("invoiced_quantity", sa.Numeric(precision=14, scale=3), nullable=False, server_default="0.000"),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.po_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_purchase_order_items_po_id", "purchase_order_items", ["po_id"], unique=False)
    op.create_index(
        "ix_purchase_order_items_is_demo_data", "purchase_order_items", ["is_demo_data"], unique=False
    )
    op.execute(sa.text("ALTER TABLE purchase_order_items ENABLE ROW LEVEL SECURITY;"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE purchase_order_items DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("purchase_order_items")

    op.drop_index("ix_purchase_orders_po_id", table_name="purchase_orders")
    op.drop_constraint("uq_purchase_orders_po_id", "purchase_orders", type_="unique")
    for col in (
        "received_quantity_total",
        "remaining_balance",
        "invoiced_amount",
        "status_history",
        "attachment_stored_filename",
        "attachment_filename",
        "notes",
        "igst_total",
        "sgst_total",
        "cgst_total",
        "taxable_amount",
        "discount_total",
        "shipping_address",
        "billing_address",
        "expected_delivery_date",
        "po_id",
    ):
        op.drop_column("purchase_orders", col)
