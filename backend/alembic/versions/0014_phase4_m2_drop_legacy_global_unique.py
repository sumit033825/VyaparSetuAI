"""Phase 4 M2 drop legacy global unique constraints and add uq_grn_ws_grn_number.

Revision ID: 0014_phase4_m2_drop_legacy_uq
Revises: 0013_phase4_m2_rls_runtime
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_phase4_m2_drop_legacy_uq"
down_revision: Union[str, None] = "0013_phase4_m2_rls_runtime"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Fail closed if any duplicate (workspace_id, grn_number) rows exist before altering constraints
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM goods_receipts
                    GROUP BY workspace_id, grn_number
                    HAVING COUNT(*) > 1
                ) THEN
                    RAISE EXCEPTION 'Cannot create uq_grn_ws_grn_number: duplicate (workspace_id, grn_number) rows exist.';
                END IF;
            END
            $$;
            """
        )
    )

    # 2. Guarantee tenant-level uniqueness on goods_receipts(workspace_id, grn_number) first
    op.create_unique_constraint(
        "uq_grn_ws_grn_number", "goods_receipts", ["workspace_id", "grn_number"]
    )

    # 3. Drop the four confirmed legacy global UNIQUE constraints (one statement per op.execute for asyncpg)
    for stmt in (
        "ALTER TABLE vendors DROP CONSTRAINT IF EXISTS uq_vendors_gstin;",
        "ALTER TABLE purchase_orders DROP CONSTRAINT IF EXISTS uq_purchase_orders_po_number;",
        "ALTER TABLE reconciliations DROP CONSTRAINT IF EXISTS uq_reconciliations_reconciliation_number;",
        "ALTER TABLE goods_receipts DROP CONSTRAINT IF EXISTS uq_goods_receipts_grn_number;",
    ):
        op.execute(sa.text(stmt))

    # 4. Replace the global UNIQUE index ix_goods_receipts_grn_number with a NON-UNIQUE index
    op.execute(sa.text("DROP INDEX IF EXISTS ix_goods_receipts_grn_number;"))
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_goods_receipts_grn_number ON goods_receipts (grn_number);"
        )
    )


def downgrade() -> None:
    # Non-destructive downgrade: restore global unique constraints/index if no cross-workspace duplicates exist
    op.execute(sa.text("DROP INDEX IF EXISTS ix_goods_receipts_grn_number;"))
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_goods_receipts_grn_number ON goods_receipts (grn_number);"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE goods_receipts ADD CONSTRAINT uq_goods_receipts_grn_number UNIQUE (grn_number);"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE reconciliations ADD CONSTRAINT uq_reconciliations_reconciliation_number UNIQUE (reconciliation_number);"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE purchase_orders ADD CONSTRAINT uq_purchase_orders_po_number UNIQUE (po_number);"
        )
    )
    op.execute(
        sa.text("ALTER TABLE vendors ADD CONSTRAINT uq_vendors_gstin UNIQUE (gstin);")
    )
    op.drop_constraint("uq_grn_ws_grn_number", "goods_receipts", type_="unique")
