"""Phase 4 M2 workspaces, workspace_members, workspace_invitations, and WSP-DEMO-001 backfill.

Revision ID: 0012_phase4_m2_workspaces
Revises: 0011_phase4_m1_user_profiles
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0012_phase4_m2_workspaces"
down_revision: Union[str, None] = "0011_phase4_m1_user_profiles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEMO_WORKSPACE_UUID = "00000000-0000-4000-8000-000000000001"
BUSINESS_TABLES = (
    "vendors",
    "purchase_orders",
    "purchase_order_items",
    "goods_receipts",
    "goods_receipt_items",
    "reconciliations",
    "reconciliation_line_items",
    "document_embeddings",
    "document_batches",
    "invoices",
    "investigation_reports",
    "approval_requests",
    "audit_logs",
    "payment_records",
    "notifications",
    "notification_preferences",
)


def upgrade() -> None:
    op.create_table(
        "workspaces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_demo_workspace", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "settings_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_code", name="uq_workspaces_code"),
        sa.UniqueConstraint("slug", name="uq_workspaces_slug"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["user_profiles.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_workspaces_workspace_code", "workspaces", ["workspace_code"], unique=True)
    op.create_index("ix_workspaces_slug", "workspaces", ["slug"], unique=True)
    op.create_index("ix_workspaces_owner_user_id", "workspaces", ["owner_user_id"])

    op.create_table(
        "workspace_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["user_profiles.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_ws_user"),
        sa.CheckConstraint("role IN ('owner', 'admin', 'member')", name="ck_workspace_members_role"),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'removed')", name="ck_workspace_members_status"
        ),
    )
    op.create_index("ix_workspace_members_workspace_id", "workspace_members", ["workspace_id"])
    op.create_index("ix_workspace_members_user_id", "workspace_members", ["user_id"])
    op.create_index("ix_workspace_members_status", "workspace_members", ["status"])

    op.create_table(
        "workspace_invitations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("invitation_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("invitation_id", name="uq_workspace_invitations_id"),
        sa.UniqueConstraint("token_hash", name="uq_workspace_invitations_token_hash"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["user_profiles.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("role IN ('admin', 'member')", name="ck_workspace_invitations_role"),
    )
    op.create_index(
        "ix_workspace_invitations_invitation_id", "workspace_invitations", ["invitation_id"], unique=True
    )
    op.create_index(
        "ix_workspace_invitations_workspace_id", "workspace_invitations", ["workspace_id"]
    )
    op.create_index("ix_workspace_invitations_email", "workspace_invitations", ["email"])
    op.create_index(
        "ix_workspace_invitations_token_hash", "workspace_invitations", ["token_hash"], unique=True
    )
    op.create_index("ix_workspace_invitations_status", "workspace_invitations", ["status"])

    # Insert default demo workspace WSP-DEMO-001 (no new users are auto-enrolled)
    op.execute(
        sa.text(
            f"""
            INSERT INTO workspaces (id, workspace_code, name, slug, is_demo_workspace, is_active, settings_json, created_at, updated_at)
            VALUES (
                '{DEMO_WORKSPACE_UUID}'::uuid,
                'WSP-DEMO-001',
                'VyaparSetu Demo Workspace',
                'vyaparsetu-demo',
                true,
                true,
                '{{}}'::jsonb,
                now(),
                now()
            );
            """
        )
    )

    # Add nullable workspace_id to all 16 business tables and backfill existing records to WSP-DEMO-001
    for tbl in BUSINESS_TABLES:
        op.add_column(tbl, sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_index(f"ix_{tbl}_workspace_id", tbl, ["workspace_id"])
        op.create_foreign_key(
            f"fk_{tbl}_workspace_id",
            tbl,
            "workspaces",
            ["workspace_id"],
            ["id"],
            ondelete="SET NULL" if tbl == "audit_logs" else "RESTRICT",
        )
        op.execute(
            sa.text(
                f"UPDATE {tbl} SET workspace_id = '{DEMO_WORKSPACE_UUID}'::uuid WHERE workspace_id IS NULL;"
            )
        )

    # Validation check: ensure zero NULL workspace_id rows remain on tenant tables
    for tbl in BUSINESS_TABLES:
        if tbl == "audit_logs":
            continue
        op.execute(
            sa.text(
                f"""
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM {tbl} WHERE workspace_id IS NULL) THEN
                        RAISE EXCEPTION 'Backfill failed: NULL workspace_id found in {tbl}';
                    END IF;
                END
                $$;
                """
            )
        )


def downgrade() -> None:
    for tbl in reversed(BUSINESS_TABLES):
        op.drop_constraint(f"fk_{tbl}_workspace_id", tbl, type_="foreignkey")
        op.drop_index(f"ix_{tbl}_workspace_id", table_name=tbl)
        op.drop_column(tbl, "workspace_id")

    op.drop_table("workspace_invitations")
    op.drop_table("workspace_members")
    op.drop_table("workspaces")
