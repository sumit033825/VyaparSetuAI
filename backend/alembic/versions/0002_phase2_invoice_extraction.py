"""Phase 2 invoice extraction, metadata, and nullable field support.

Revision ID: 0002_phase2_invoice_extraction
Revises: 0001_initial_schema
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_phase2_invoice_extraction"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Allow incomplete/corrupted extractions to store NULL instead of inventing values.
    op.alter_column("invoices", "invoice_number", existing_type=sa.String(length=100), nullable=True)
    op.alter_column("invoices", "vendor_name", existing_type=sa.String(length=255), nullable=True)
    op.alter_column("invoices", "invoice_date", existing_type=sa.Date(), nullable=True)
    op.alter_column("invoices", "subtotal", existing_type=sa.Numeric(precision=14, scale=2), nullable=True)
    op.alter_column("invoices", "total_amount", existing_type=sa.Numeric(precision=14, scale=2), nullable=True)

    op.add_column("invoices", sa.Column("buyer_name", sa.String(length=255), nullable=True))
    op.add_column("invoices", sa.Column("place_of_supply", sa.String(length=128), nullable=True))
    op.add_column("invoices", sa.Column("total_gst", sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("processing_status", sa.String(length=32), nullable=False, server_default="completed"),
    )
    op.add_column(
        "invoices",
        sa.Column("extraction_confidence", sa.Numeric(precision=4, scale=3), nullable=True),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "validation_warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("invoices", sa.Column("source_filename", sa.String(length=255), nullable=True))
    op.add_column("invoices", sa.Column("stored_filename", sa.String(length=255), nullable=True))
    op.add_column("invoices", sa.Column("file_content_type", sa.String(length=128), nullable=True))
    op.add_column("invoices", sa.Column("file_size_bytes", sa.Integer(), nullable=True))
    op.add_column("invoices", sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "uploaded_at")
    op.drop_column("invoices", "file_size_bytes")
    op.drop_column("invoices", "file_content_type")
    op.drop_column("invoices", "stored_filename")
    op.drop_column("invoices", "source_filename")
    op.drop_column("invoices", "validation_warnings")
    op.drop_column("invoices", "extraction_confidence")
    op.drop_column("invoices", "processing_status")
    op.drop_column("invoices", "total_gst")
    op.drop_column("invoices", "place_of_supply")
    op.drop_column("invoices", "buyer_name")

    op.alter_column("invoices", "total_amount", existing_type=sa.Numeric(precision=14, scale=2), nullable=False)
    op.alter_column("invoices", "subtotal", existing_type=sa.Numeric(precision=14, scale=2), nullable=False)
    op.alter_column("invoices", "invoice_date", existing_type=sa.Date(), nullable=False)
    op.alter_column("invoices", "vendor_name", existing_type=sa.String(length=255), nullable=False)
    op.alter_column("invoices", "invoice_number", existing_type=sa.String(length=100), nullable=False)
