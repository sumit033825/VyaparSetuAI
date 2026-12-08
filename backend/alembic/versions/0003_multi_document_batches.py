"""Add document_batches parent table and multi-document invoice fields.

Revision ID: 0003_multi_document_batches
Revises: 0002_phase2_invoice_extraction
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_multi_document_batches"
down_revision: Union[str, None] = "0002_phase2_invoice_extraction"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column("stored_filename", sa.String(length=255), nullable=True),
        sa.Column("file_content_type", sa.String(length=128), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("file_hash_sha256", sa.String(length=64), nullable=False),
        sa.Column("total_pages", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("detected_document_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("successful_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("needs_review_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processing_status", sa.String(length=32), nullable=False, server_default="completed"),
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("batch_id", name="uq_document_batches_batch_id"),
    )
    op.create_index("ix_document_batches_batch_id", "document_batches", ["batch_id"], unique=True)
    op.create_index(
        "ix_document_batches_file_hash_sha256", "document_batches", ["file_hash_sha256"], unique=False
    )
    op.create_index("ix_document_batches_is_demo_data", "document_batches", ["is_demo_data"], unique=False)
    op.execute(sa.text("ALTER TABLE document_batches ENABLE ROW LEVEL SECURITY;"))

    op.add_column("invoices", sa.Column("batch_id", sa.String(length=64), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("document_type", sa.String(length=32), nullable=False, server_default="TAX_INVOICE"),
    )
    op.add_column("invoices", sa.Column("original_invoice_number", sa.String(length=100), nullable=True))
    op.add_column("invoices", sa.Column("order_id", sa.String(length=100), nullable=True))
    op.add_column(
        "invoices",
        sa.Column(
            "source_page_numbers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "invoices",
        sa.Column("discounts_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "shipping_adjustment", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"
        ),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "exchange_adjustment", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"
        ),
    )
    op.add_column(
        "invoices",
        sa.Column("other_charges", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
    )
    op.add_column("invoices", sa.Column("reconciled_total", sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("invoices", sa.Column("duplicate_of_invoice_id", sa.String(length=64), nullable=True))

    op.create_foreign_key(
        "fk_invoices_batch_id",
        "invoices",
        "document_batches",
        ["batch_id"],
        ["batch_id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_invoices_batch_id", "invoices", ["batch_id"], unique=False)
    op.create_index("ix_invoices_document_type", "invoices", ["document_type"], unique=False)
    op.create_index("ix_invoices_order_id", "invoices", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_invoices_order_id", table_name="invoices")
    op.drop_index("ix_invoices_document_type", table_name="invoices")
    op.drop_index("ix_invoices_batch_id", table_name="invoices")
    op.drop_constraint("fk_invoices_batch_id", "invoices", type_="foreignkey")

    op.drop_column("invoices", "duplicate_of_invoice_id")
    op.drop_column("invoices", "reconciled_total")
    op.drop_column("invoices", "other_charges")
    op.drop_column("invoices", "exchange_adjustment")
    op.drop_column("invoices", "shipping_adjustment")
    op.drop_column("invoices", "discounts_total")
    op.drop_column("invoices", "source_page_numbers")
    op.drop_column("invoices", "order_id")
    op.drop_column("invoices", "original_invoice_number")
    op.drop_column("invoices", "document_type")
    op.drop_column("invoices", "batch_id")

    op.execute(sa.text("ALTER TABLE document_batches DISABLE ROW LEVEL SECURITY;"))
    op.drop_table("document_batches")
