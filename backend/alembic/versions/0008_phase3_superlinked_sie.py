"""Phase 3.4 Superlinked SIE & pgvector document_embeddings table with RLS.

Revision ID: 0008_phase3_superlinked_sie
Revises: 0007_phase3_reconciliation
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0008_phase3_superlinked_sie"
down_revision: Union[str, None] = "0007_phase3_reconciliation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector;"))

    op.create_table(
        "document_embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("embedding_id", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("vendor_id", sa.String(length=64), nullable=True),
        sa.Column("document_text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("data_origin", sa.String(length=32), nullable=False, server_default="operational"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("embedding_id", name="uq_document_embeddings_embedding_id"),
        sa.UniqueConstraint(
            "source_type",
            "source_id",
            "embedding_model",
            name="uq_document_embeddings_source_model",
        ),
    )
    op.create_index(
        "ix_document_embeddings_embedding_id", "document_embeddings", ["embedding_id"], unique=True
    )
    op.create_index(
        "ix_document_embeddings_source_type", "document_embeddings", ["source_type"], unique=False
    )
    op.create_index(
        "ix_document_embeddings_source_id", "document_embeddings", ["source_id"], unique=False
    )
    op.create_index(
        "ix_document_embeddings_vendor_id", "document_embeddings", ["vendor_id"], unique=False
    )
    op.execute(
        sa.text(
            "CREATE INDEX ix_document_embeddings_vector_hnsw ON document_embeddings "
            "USING hnsw (embedding vector_cosine_ops);"
        )
    )
    op.execute(sa.text("ALTER TABLE document_embeddings ENABLE ROW LEVEL SECURITY;"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE document_embeddings DISABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_document_embeddings_vector_hnsw;"))
    op.drop_table("document_embeddings")
