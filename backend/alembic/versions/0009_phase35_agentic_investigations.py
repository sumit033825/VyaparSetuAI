"""Phase 3.5 Agentic AI Investigation Engine extensions to investigation_reports and approval_requests.

Revision ID: 0009_phase35_investigations
Revises: 0008_phase3_superlinked_sie
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0009_phase35_investigations"
down_revision: Union[str, None] = "0008_phase3_superlinked_sie"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("investigation_reports", sa.Column("reconciliation_id", sa.String(length=64), nullable=True))
    op.add_column(
        "investigation_reports",
        sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
    )
    op.add_column("investigation_reports", sa.Column("input_hash", sa.String(length=64), nullable=True))
    op.add_column(
        "investigation_reports",
        sa.Column(
            "root_cause_analysis",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "investigation_reports",
        sa.Column(
            "recommended_actions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("investigation_reports", sa.Column("confidence_level", sa.String(length=16), nullable=True))
    op.add_column("investigation_reports", sa.Column("confidence_score", sa.Numeric(5, 4), nullable=True))
    op.add_column("investigation_reports", sa.Column("confidence_explanation", sa.Text(), nullable=True))
    op.add_column("investigation_reports", sa.Column("llm_provider", sa.String(length=64), nullable=True))
    op.add_column("investigation_reports", sa.Column("llm_model", sa.String(length=128), nullable=True))
    op.add_column(
        "investigation_reports",
        sa.Column(
            "execution_trace",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    op.create_foreign_key(
        "fk_investigation_reports_reconciliation_id",
        "investigation_reports",
        "reconciliations",
        ["reconciliation_id"],
        ["reconciliation_id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_investigation_reports_reconciliation_id", "investigation_reports", ["reconciliation_id"])
    op.create_index("ix_investigation_reports_status", "investigation_reports", ["status"])
    op.create_index("ix_investigation_reports_input_hash", "investigation_reports", ["input_hash"])

    op.add_column("approval_requests", sa.Column("investigation_id", sa.String(length=64), nullable=True))
    op.add_column("approval_requests", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_approval_requests_investigation_id",
        "approval_requests",
        "investigation_reports",
        ["investigation_id"],
        ["investigation_id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_approval_requests_investigation_id", "approval_requests", ["investigation_id"])


def downgrade() -> None:
    op.drop_index("ix_approval_requests_investigation_id", table_name="approval_requests")
    op.drop_constraint("fk_approval_requests_investigation_id", "approval_requests", type_="foreignkey")
    op.drop_column("approval_requests", "reviewed_at")
    op.drop_column("approval_requests", "investigation_id")

    op.drop_index("ix_investigation_reports_input_hash", table_name="investigation_reports")
    op.drop_index("ix_investigation_reports_status", table_name="investigation_reports")
    op.drop_index("ix_investigation_reports_reconciliation_id", table_name="investigation_reports")
    op.drop_constraint("fk_investigation_reports_reconciliation_id", "investigation_reports", type_="foreignkey")
    for col in (
        "execution_trace",
        "llm_model",
        "llm_provider",
        "confidence_explanation",
        "confidence_score",
        "confidence_level",
        "recommended_actions",
        "root_cause_analysis",
        "input_hash",
        "status",
        "reconciliation_id",
    ):
        op.drop_column("investigation_reports", col)
