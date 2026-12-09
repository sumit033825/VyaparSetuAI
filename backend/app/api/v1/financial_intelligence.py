from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace, require_workspace_role
from app.core.config import get_settings
from app.core.database import get_db_session
from app.services.financial_intelligence_service import (
    get_cash_flow_insights,
    get_financial_dashboard,
    get_invoice_ageing,
    get_payables_summary,
    get_payment_planner,
    record_payment_entry,
)

router = APIRouter(prefix="/financial-intelligence", tags=["financial_intelligence"])


class RecordPaymentRequest(BaseModel):
    invoice_id: str = Field(..., min_length=2, max_length=64)
    entry_type: Literal["payment", "reversal", "adjustment"] = "payment"
    amount_paid: Decimal
    payment_date: date
    recorded_by: str = Field(..., min_length=2, max_length=128)
    payment_reference: Optional[str] = Field(default=None, max_length=128)
    payment_method: Optional[str] = Field(default=None, max_length=32)
    related_payment_id: Optional[str] = Field(default=None, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=1000)


@router.get("/dashboard")
async def financial_dashboard_endpoint(
    as_of_date: Optional[date] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    include_demo: bool = Query(default=True),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_financial_dashboard(
        session=session,
        settings=settings,
        as_of_date=as_of_date,
        vendor_id=vendor_id,
        include_demo=include_demo,
        workspace_id=ctx.workspace_id,
    )


@router.get("/payables")
async def payables_summary_endpoint(
    as_of_date: Optional[date] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    overdue_only: bool = Query(default=False),
    payment_status: Optional[Literal["paid", "partially_paid", "unpaid"]] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_payables_summary(
        session=session,
        settings=settings,
        as_of_date=as_of_date,
        vendor_id=vendor_id,
        overdue_only=overdue_only,
        payment_status=payment_status,
        workspace_id=ctx.workspace_id,
    )


@router.get("/ageing")
async def invoice_ageing_endpoint(
    as_of_date: Optional[date] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_invoice_ageing(
        session=session,
        settings=settings,
        as_of_date=as_of_date,
        vendor_id=vendor_id,
        workspace_id=ctx.workspace_id,
    )


@router.get("/payment-planner")
async def payment_planner_endpoint(
    as_of_date: Optional[date] = Query(default=None),
    horizon_days: int = Query(default=30, ge=1, le=365),
    vendor_id: Optional[str] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_payment_planner(
        session=session,
        settings=settings,
        as_of_date=as_of_date,
        horizon_days=horizon_days,
        vendor_id=vendor_id,
        workspace_id=ctx.workspace_id,
    )


@router.get("/cash-flow")
async def cash_flow_insights_endpoint(
    as_of_date: Optional[date] = Query(default=None),
    weeks: int = Query(default=8, ge=1, le=26),
    months: int = Query(default=3, ge=1, le=12),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_cash_flow_insights(
        session=session,
        settings=settings,
        as_of_date=as_of_date,
        weeks=weeks,
        months=months,
        workspace_id=ctx.workspace_id,
    )


@router.post("/payments/record")
async def record_payment_endpoint(
    payload: RecordPaymentRequest,
    _ctx: WorkspaceContext = Depends(require_workspace_role("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        return await record_payment_entry(
            session=session,
            invoice_id=payload.invoice_id.strip(),
            entry_type=payload.entry_type,
            amount_paid=payload.amount_paid,
            payment_date=payload.payment_date,
            recorded_by=payload.recorded_by,
            payment_reference=payload.payment_reference,
            payment_method=payload.payment_method,
            related_payment_id=payload.related_payment_id,
            notes=payload.notes,
            workspace_id=_ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
