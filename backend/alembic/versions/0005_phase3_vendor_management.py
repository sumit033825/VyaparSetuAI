"""Phase 3.1 Vendor Management columns, index, and unique GSTIN constraint.

Revision ID: 0005_phase3_vendor_management
Revises: 0004_phase25_purchase_orders
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_phase3_vendor_management"
down_revision: Union[str, None] = "0004_phase25_purchase_orders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "vendors",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column("vendors", sa.Column("pan", sa.String(length=10), nullable=True))
    op.add_column("vendors", sa.Column("phone", sa.String(length=32), nullable=True))
    op.add_column("vendors", sa.Column("address", sa.Text(), nullable=True))
    op.add_column(
        "vendors",
        sa.Column("payment_terms_days", sa.Integer(), nullable=False, server_default="30"),
    )

    op.create_index("ix_vendors_is_active", "vendors", ["is_active"], unique=False)
    op.create_unique_constraint("uq_vendors_gstin", "vendors", ["gstin"])


def downgrade() -> None:
    op.drop_constraint("uq_vendors_gstin", "vendors", type_="unique")
    op.drop_index("ix_vendors_is_active", table_name="vendors")
    op.drop_column("vendors", "payment_terms_days")
    op.drop_column("vendors", "address")
    op.drop_column("vendors", "phone")
    op.drop_column("vendors", "pan")
    op.drop_column("vendors", "is_active")
