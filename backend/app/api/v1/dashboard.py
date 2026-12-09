from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace, require_workspace_role
from app.core.database import get_db_session
from app.db.models import ApprovalRequestORM, InvoiceORM, PurchaseOrderORM, VendorORM
from app.seed.seed_data import seed_demo_data_if_empty

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
async def get_dashboard_summary(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Return aggregated invoice, vendor, and PO metrics from Supabase PostgreSQL."""
    total_invoices = int(
        await session.scalar(
            select(func.count())
            .select_from(InvoiceORM)
            .where(InvoiceORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    total_vendors = int(
        await session.scalar(
            select(func.count())
            .select_from(VendorORM)
            .where(VendorORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    total_pos = int(
        await session.scalar(
            select(func.count())
            .select_from(PurchaseOrderORM)
            .where(PurchaseOrderORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    pending_approvals = int(
        await session.scalar(
            select(func.count())
            .select_from(ApprovalRequestORM)
            .where(
                ApprovalRequestORM.workspace_id == ctx.workspace_id,
                ApprovalRequestORM.status == "pending",
            )
        )
        or 0
    )

    stmt = (
        select(
            InvoiceORM.status,
            func.count().label("count"),
            func.coalesce(func.sum(InvoiceORM.total_amount), 0).label("total_value"),
        )
        .where(InvoiceORM.workspace_id == ctx.workspace_id)
        .group_by(InvoiceORM.status)
    )
    result = await session.execute(stmt)

    status_breakdown = []
    total_value = 0.0
    flagged_count = 0

    for status_name, count_val, value_val in result.all():
        status_label = status_name or "unknown"
        count = int(count_val or 0)
        value = float(value_val or 0.0)
        total_value += value
        if status_label in ("flagged", "pending_approval", "needs_review"):
            flagged_count += count
        status_breakdown.append(
            {
                "status": status_label,
                "count": count,
                "total_value": round(value, 2),
            }
        )

    demo_count = int(
        await session.scalar(
            select(func.count())
            .select_from(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.is_demo_data.is_(True),
            )
        )
        or 0
    )

    return {
        "kpis": {
            "total_invoices": total_invoices,
            "total_invoice_value_inr": round(total_value, 2),
            "flagged_or_pending_count": flagged_count,
            "pending_approvals": pending_approvals,
            "total_vendors": total_vendors,
            "total_purchase_orders": total_pos,
        },
        "status_breakdown": status_breakdown,
        "contains_demo_data": demo_count > 0,
    }


@router.post("/seed-demo")
async def seed_demo_data(
    ctx: WorkspaceContext = Depends(require_workspace_role("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
):
    """Populate synthetic Indian SME demo records when tables are empty."""
    inserted = await seed_demo_data_if_empty(session, workspace_id=ctx.workspace_id)
    return {
        "message": "Synthetic demo seed check completed.",
        "is_demo_data": True,
        "inserted": inserted,
    }
