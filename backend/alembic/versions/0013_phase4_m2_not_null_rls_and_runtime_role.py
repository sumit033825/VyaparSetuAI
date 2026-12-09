"""Phase 4 M2 NOT NULL enforcement, composite FKs, RLS policies, and vyaparsetu_runtime NOBYPASSRLS role.

Revision ID: 0013_phase4_m2_rls_runtime
Revises: 0012_phase4_m2_workspaces
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0013_phase4_m2_rls_runtime"
down_revision: Union[str, None] = "0012_phase4_m2_workspaces"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_BUSINESS_TABLES = (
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
    "payment_records",
    "notifications",
    "notification_preferences",
)


def upgrade() -> None:
    # 1. Enforce NOT NULL on workspace_id for all 15 tenant business tables (audit_logs stays nullable)
    for tbl in TENANT_BUSINESS_TABLES:
        op.alter_column(tbl, "workspace_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)

    # 2. Drop legacy global unique constraints/indexes that conflict with workspace-scoped uniqueness (F6)
    for stmt in (
        "ALTER TABLE invoices DROP CONSTRAINT IF EXISTS invoices_po_number_fkey;",
        "DROP INDEX IF EXISTS ix_vendors_gstin;",
        "ALTER TABLE vendors DROP CONSTRAINT IF EXISTS vendors_gstin_key;",
        "ALTER TABLE vendors DROP CONSTRAINT IF EXISTS uq_vendors_gstin;",
        "CREATE INDEX IF NOT EXISTS ix_vendors_gstin ON vendors (gstin);",
        "DROP INDEX IF EXISTS ix_purchase_orders_po_number;",
        "ALTER TABLE purchase_orders DROP CONSTRAINT IF EXISTS purchase_orders_po_number_key;",
        "ALTER TABLE purchase_orders DROP CONSTRAINT IF EXISTS uq_purchase_orders_po_number;",
        "CREATE INDEX IF NOT EXISTS ix_purchase_orders_po_number ON purchase_orders (po_number);",
        "DROP INDEX IF EXISTS ix_reconciliations_reconciliation_number;",
        "ALTER TABLE reconciliations DROP CONSTRAINT IF EXISTS reconciliations_reconciliation_number_key;",
        "ALTER TABLE reconciliations DROP CONSTRAINT IF EXISTS uq_reconciliations_reconciliation_number;",
        "CREATE INDEX IF NOT EXISTS ix_reconciliations_reconciliation_number ON reconciliations (reconciliation_number);",
        "DROP INDEX IF EXISTS ix_notifications_dedup_key;",
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS uq_notifications_dedup_key;",
        "CREATE INDEX IF NOT EXISTS ix_notifications_dedup_key ON notifications (dedup_key);",
        "ALTER TABLE notification_preferences DROP CONSTRAINT IF EXISTS uq_notification_preferences_key;",
        "ALTER TABLE document_embeddings DROP CONSTRAINT IF EXISTS uq_document_embeddings_source_model;",
    ):
        op.execute(sa.text(stmt))

    # 3. Parent composite unique constraints required before composite FKs
    op.create_unique_constraint("uq_vendors_ws_vendor_id", "vendors", ["workspace_id", "vendor_id"])
    op.create_unique_constraint("uq_vendors_ws_gstin", "vendors", ["workspace_id", "gstin"])
    op.create_unique_constraint("uq_po_ws_po_id", "purchase_orders", ["workspace_id", "po_id"])
    op.create_unique_constraint("uq_po_ws_po_number", "purchase_orders", ["workspace_id", "po_number"])
    op.create_unique_constraint("uq_po_items_ws_id", "purchase_order_items", ["workspace_id", "id"])
    op.create_unique_constraint("uq_grn_ws_grn_id", "goods_receipts", ["workspace_id", "grn_id"])
    op.create_unique_constraint("uq_batch_ws_batch_id", "document_batches", ["workspace_id", "batch_id"])
    op.create_unique_constraint("uq_inv_ws_invoice_id", "invoices", ["workspace_id", "invoice_id"])
    op.create_unique_constraint("uq_rec_ws_rec_id", "reconciliations", ["workspace_id", "reconciliation_id"])
    op.create_unique_constraint("uq_rec_ws_rec_num", "reconciliations", ["workspace_id", "reconciliation_number"])
    op.create_unique_constraint("uq_invg_ws_invg_id", "investigation_reports", ["workspace_id", "investigation_id"])
    op.create_unique_constraint("uq_pay_ws_pay_id", "payment_records", ["workspace_id", "payment_id"])
    op.create_unique_constraint("uq_notif_ws_dedup", "notifications", ["workspace_id", "dedup_key"])
    op.create_unique_constraint("uq_notif_pref_ws_key", "notification_preferences", ["workspace_id", "preference_key"])
    op.create_unique_constraint(
        "uq_doc_emb_ws_src_model",
        "document_embeddings",
        ["workspace_id", "source_type", "source_id", "embedding_model"],
    )

    # 3. Composite workspace-aware foreign keys (all 20 business FKs; PG 15+ column-list SET NULL)
    for fk_stmt in (
        """
        ALTER TABLE purchase_orders
            ADD CONSTRAINT fk_po_ws_vendor FOREIGN KEY (workspace_id, vendor_id)
            REFERENCES vendors (workspace_id, vendor_id) ON DELETE RESTRICT;
        """,
        """
        ALTER TABLE purchase_order_items
            ADD CONSTRAINT fk_po_items_ws_po FOREIGN KEY (workspace_id, po_id)
            REFERENCES purchase_orders (workspace_id, po_id) ON DELETE CASCADE;
        """,
        """
        ALTER TABLE goods_receipts
            ADD CONSTRAINT fk_grn_ws_po FOREIGN KEY (workspace_id, po_id)
            REFERENCES purchase_orders (workspace_id, po_id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_grn_ws_vendor FOREIGN KEY (workspace_id, vendor_id)
            REFERENCES vendors (workspace_id, vendor_id) ON DELETE RESTRICT;
        """,
        """
        ALTER TABLE goods_receipt_items
            ADD CONSTRAINT fk_grn_items_ws_grn FOREIGN KEY (workspace_id, grn_id)
            REFERENCES goods_receipts (workspace_id, grn_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_grn_items_ws_po_item FOREIGN KEY (workspace_id, po_item_id)
            REFERENCES purchase_order_items (workspace_id, id) ON DELETE RESTRICT;
        """,
        """
        ALTER TABLE invoices
            ADD CONSTRAINT fk_inv_ws_batch FOREIGN KEY (workspace_id, batch_id)
            REFERENCES document_batches (workspace_id, batch_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_inv_ws_vendor FOREIGN KEY (workspace_id, vendor_id)
            REFERENCES vendors (workspace_id, vendor_id) ON DELETE SET NULL (vendor_id),
            ADD CONSTRAINT fk_inv_ws_po_num FOREIGN KEY (workspace_id, po_number)
            REFERENCES purchase_orders (workspace_id, po_number) ON DELETE SET NULL (po_number);
        """,
        """
        ALTER TABLE reconciliations
            ADD CONSTRAINT fk_rec_ws_inv FOREIGN KEY (workspace_id, invoice_id)
            REFERENCES invoices (workspace_id, invoice_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_rec_ws_po FOREIGN KEY (workspace_id, po_id)
            REFERENCES purchase_orders (workspace_id, po_id) ON DELETE SET NULL (po_id),
            ADD CONSTRAINT fk_rec_ws_vendor FOREIGN KEY (workspace_id, vendor_id)
            REFERENCES vendors (workspace_id, vendor_id) ON DELETE SET NULL (vendor_id);
        """,
        """
        ALTER TABLE reconciliation_line_items
            ADD CONSTRAINT fk_rec_items_ws_rec FOREIGN KEY (workspace_id, reconciliation_id)
            REFERENCES reconciliations (workspace_id, reconciliation_id) ON DELETE CASCADE;
        """,
        """
        ALTER TABLE investigation_reports
            ADD CONSTRAINT fk_invg_ws_inv FOREIGN KEY (workspace_id, invoice_id)
            REFERENCES invoices (workspace_id, invoice_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_invg_ws_rec FOREIGN KEY (workspace_id, reconciliation_id)
            REFERENCES reconciliations (workspace_id, reconciliation_id) ON DELETE SET NULL (reconciliation_id);
        """,
        """
        ALTER TABLE approval_requests
            ADD CONSTRAINT fk_apr_ws_inv FOREIGN KEY (workspace_id, invoice_id)
            REFERENCES invoices (workspace_id, invoice_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_apr_ws_invg FOREIGN KEY (workspace_id, investigation_id)
            REFERENCES investigation_reports (workspace_id, investigation_id) ON DELETE SET NULL (investigation_id);
        """,
        """
        ALTER TABLE payment_records
            ADD CONSTRAINT fk_pay_ws_inv FOREIGN KEY (workspace_id, invoice_id)
            REFERENCES invoices (workspace_id, invoice_id) ON DELETE CASCADE,
            ADD CONSTRAINT fk_pay_ws_vendor FOREIGN KEY (workspace_id, vendor_id)
            REFERENCES vendors (workspace_id, vendor_id) ON DELETE SET NULL (vendor_id),
            ADD CONSTRAINT fk_pay_ws_rel FOREIGN KEY (workspace_id, related_payment_id)
            REFERENCES payment_records (workspace_id, payment_id) ON DELETE SET NULL (related_payment_id);
        """,
    ):
        op.execute(sa.text(fk_stmt))

    # 4. Revoke UPDATE/DELETE on append-only audit_logs & payment_records + create vyaparsetu_runtime LOGIN NOBYPASSRLS (F2)
    # Note: Do NOT hardcode or generate passwords in migration; DBA provisions password out-of-band via ALTER ROLE / Vault.
    op.execute(sa.text("REVOKE UPDATE, DELETE ON audit_logs, payment_records FROM vyaparsetu_app;"))
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vyaparsetu_runtime') THEN
                    CREATE ROLE vyaparsetu_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                ELSE
                    ALTER ROLE vyaparsetu_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                END IF;
                GRANT vyaparsetu_app TO vyaparsetu_runtime;
            END
            $$;
            """
        )
    )
    op.execute(sa.text("REVOKE UPDATE, DELETE ON audit_logs, payment_records FROM vyaparsetu_runtime;"))
    op.execute(sa.text("GRANT USAGE ON SCHEMA public TO vyaparsetu_runtime, vyaparsetu_app;"))
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON "
            "workspaces, workspace_members, workspace_invitations, "
            "vendors, purchase_orders, purchase_order_items, goods_receipts, goods_receipt_items, "
            "reconciliations, reconciliation_line_items, document_embeddings, document_batches, "
            "invoices, investigation_reports, approval_requests, notifications, notification_preferences "
            "TO vyaparsetu_app;"
        )
    )
    op.execute(sa.text("GRANT SELECT, INSERT ON audit_logs, payment_records TO vyaparsetu_app;"))
    op.execute(sa.text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO vyaparsetu_app;"))

    # 5. Workspace-scoped RLS policies on all 16 business tables + 3 workspace tables
    op.execute(sa.text("ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE workspace_members ENABLE ROW LEVEL SECURITY;"))
    op.execute(sa.text("ALTER TABLE workspace_invitations ENABLE ROW LEVEL SECURITY;"))

    for policy_stmt in (
        """
        CREATE POLICY workspaces_member_select ON workspaces FOR SELECT TO vyaparsetu_app
            USING (id IN (
                SELECT workspace_id FROM workspace_members
                WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                AND status = 'active'
            ));
        """,
        """
        CREATE POLICY workspaces_owner_insert ON workspaces FOR INSERT TO vyaparsetu_app
            WITH CHECK (owner_user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
        """,
        """
        CREATE POLICY workspaces_current_update ON workspaces FOR UPDATE TO vyaparsetu_app
            USING (id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
            WITH CHECK (id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);
        """,
        """
        CREATE POLICY workspace_members_scope ON workspace_members FOR ALL TO vyaparsetu_app
            USING (
                workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            )
            WITH CHECK (
                workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            );
        """,
        """
        CREATE POLICY workspace_invitations_select ON workspace_invitations FOR SELECT TO vyaparsetu_app
            USING (
                workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                OR lower(email) = lower(NULLIF(current_setting('app.current_user_email', true), ''))
            );
        """,
        """
        CREATE POLICY workspace_invitations_insert ON workspace_invitations FOR INSERT TO vyaparsetu_app
            WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);
        """,
        """
        CREATE POLICY workspace_invitations_update ON workspace_invitations FOR UPDATE TO vyaparsetu_app
            USING (
                workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                OR lower(email) = lower(NULLIF(current_setting('app.current_user_email', true), ''))
            )
            WITH CHECK (
                workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                OR lower(email) = lower(NULLIF(current_setting('app.current_user_email', true), ''))
            );
        """,
    ):
        op.execute(sa.text(policy_stmt))

    for tbl in TENANT_BUSINESS_TABLES:
        op.execute(sa.text(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;"))
        if tbl == "payment_records":
            op.execute(
                sa.text(
                    f"CREATE POLICY {tbl}_ws_select ON {tbl} FOR SELECT TO vyaparsetu_app "
                    "USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);"
                )
            )
            op.execute(
                sa.text(
                    f"CREATE POLICY {tbl}_ws_insert ON {tbl} FOR INSERT TO vyaparsetu_app "
                    "WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);"
                )
            )
        else:
            op.execute(
                sa.text(
                    f"""
                    CREATE POLICY {tbl}_ws_all ON {tbl} FOR ALL TO vyaparsetu_app
                        USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
                        WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);
                    """
                )
            )

    op.execute(sa.text("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;"))
    op.execute(
        sa.text(
            "CREATE POLICY audit_logs_ws_select ON audit_logs FOR SELECT TO vyaparsetu_app "
            "USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid);"
        )
    )
    op.execute(
        sa.text(
            "CREATE POLICY audit_logs_ws_insert ON audit_logs FOR INSERT TO vyaparsetu_app "
            "WITH CHECK ("
            "workspace_id IS NULL "
            "OR workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid"
            ");"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP POLICY IF EXISTS audit_logs_ws_insert ON audit_logs;"))
    op.execute(sa.text("DROP POLICY IF EXISTS audit_logs_ws_select ON audit_logs;"))
    for tbl in reversed(TENANT_BUSINESS_TABLES):
        if tbl == "payment_records":
            op.execute(sa.text(f"DROP POLICY IF EXISTS {tbl}_ws_insert ON {tbl};"))
            op.execute(sa.text(f"DROP POLICY IF EXISTS {tbl}_ws_select ON {tbl};"))
        else:
            op.execute(sa.text(f"DROP POLICY IF EXISTS {tbl}_ws_all ON {tbl};"))

    op.execute(sa.text("DROP POLICY IF EXISTS workspace_invitations_update ON workspace_invitations;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspace_invitations_insert ON workspace_invitations;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspace_invitations_select ON workspace_invitations;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspace_members_scope ON workspace_members;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_current_update ON workspaces;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_owner_insert ON workspaces;"))
    op.execute(sa.text("DROP POLICY IF EXISTS workspaces_member_select ON workspaces;"))

    for constraint, tbl in (
        ("fk_pay_ws_rel", "payment_records"),
        ("fk_pay_ws_vendor", "payment_records"),
        ("fk_pay_ws_inv", "payment_records"),
        ("fk_apr_ws_invg", "approval_requests"),
        ("fk_apr_ws_inv", "approval_requests"),
        ("fk_invg_ws_rec", "investigation_reports"),
        ("fk_invg_ws_inv", "investigation_reports"),
        ("fk_rec_items_ws_rec", "reconciliation_line_items"),
        ("fk_rec_ws_vendor", "reconciliations"),
        ("fk_rec_ws_po", "reconciliations"),
        ("fk_rec_ws_inv", "reconciliations"),
        ("fk_inv_ws_po_num", "invoices"),
        ("fk_inv_ws_vendor", "invoices"),
        ("fk_inv_ws_batch", "invoices"),
        ("fk_grn_items_ws_po_item", "goods_receipt_items"),
        ("fk_grn_items_ws_grn", "goods_receipt_items"),
        ("fk_grn_ws_vendor", "goods_receipts"),
        ("fk_grn_ws_po", "goods_receipts"),
        ("fk_po_items_ws_po", "purchase_order_items"),
        ("fk_po_ws_vendor", "purchase_orders"),
    ):
        op.drop_constraint(constraint, tbl, type_="foreignkey")

    for constraint, tbl in (
        ("uq_doc_emb_ws_src_model", "document_embeddings"),
        ("uq_notif_pref_ws_key", "notification_preferences"),
        ("uq_notif_ws_dedup", "notifications"),
        ("uq_pay_ws_pay_id", "payment_records"),
        ("uq_invg_ws_invg_id", "investigation_reports"),
        ("uq_rec_ws_rec_num", "reconciliations"),
        ("uq_rec_ws_rec_id", "reconciliations"),
        ("uq_inv_ws_invoice_id", "invoices"),
        ("uq_batch_ws_batch_id", "document_batches"),
        ("uq_grn_ws_grn_id", "goods_receipts"),
        ("uq_po_items_ws_id", "purchase_order_items"),
        ("uq_po_ws_po_number", "purchase_orders"),
        ("uq_po_ws_po_id", "purchase_orders"),
        ("uq_vendors_ws_gstin", "vendors"),
        ("uq_vendors_ws_vendor_id", "vendors"),
    ):
        op.drop_constraint(constraint, tbl, type_="unique")

    for tbl in reversed(TENANT_BUSINESS_TABLES):
        op.alter_column(tbl, "workspace_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
