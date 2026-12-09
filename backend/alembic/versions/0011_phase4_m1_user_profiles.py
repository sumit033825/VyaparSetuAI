"""Phase 4 M1 user_profiles table, vyaparsetu_app NOBYPASSRLS role, and RLS policies.

Revision ID: 0011_phase4_m1_user_profiles
Revises: 0010_phase36_fin_intel
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0011_phase4_m1_user_profiles"
down_revision: Union[str, None] = "0010_phase36_fin_intel"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("email", name="uq_user_profiles_email"),
    )
    op.create_index("ix_user_profiles_email", "user_profiles", ["email"], unique=True)

    # Create dedicated NOBYPASSRLS application role if it does not already exist
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vyaparsetu_app') THEN
                    CREATE ROLE vyaparsetu_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                END IF;
                EXECUTE format('GRANT vyaparsetu_app TO %I', current_user);
            END
            $$;
            """
        )
    )
    op.execute(sa.text("GRANT USAGE ON SCHEMA public TO vyaparsetu_app;"))
    op.execute(sa.text("GRANT SELECT, INSERT, UPDATE ON user_profiles TO vyaparsetu_app;"))
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON "
            "vendors, purchase_orders, purchase_order_items, goods_receipts, goods_receipt_items, "
            "reconciliations, reconciliation_line_items, document_embeddings, document_batches, "
            "invoices, investigation_reports, approval_requests, audit_logs, "
            "payment_records, notifications, notification_preferences TO vyaparsetu_app;"
        )
    )

    op.execute(sa.text("ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;"))
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_select ON user_profiles
                FOR SELECT TO vyaparsetu_app
                USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_insert ON user_profiles
                FOR INSERT TO vyaparsetu_app
                WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE POLICY user_profiles_self_update ON user_profiles
                FOR UPDATE TO vyaparsetu_app
                USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)
                WITH CHECK (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_update ON user_profiles;"))
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_insert ON user_profiles;"))
    op.execute(sa.text("DROP POLICY IF EXISTS user_profiles_self_select ON user_profiles;"))
    op.execute(sa.text("ALTER TABLE user_profiles DISABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("REVOKE ALL PRIVILEGES ON user_profiles FROM vyaparsetu_app;"))
    op.drop_index("ix_user_profiles_email", table_name="user_profiles")
    op.drop_table("user_profiles")
