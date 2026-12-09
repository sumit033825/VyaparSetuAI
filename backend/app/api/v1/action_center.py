from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.services.action_center_service import (
    get_action_detail,
    list_action_center_items,
    update_action_status,
)
from app.services.vendor_risk_service import (
    get_vendor_risk_detail,
    get_vendor_risk_history,
    get_vendor_risk_summary,
)

vendor_risk_router = APIRouter(prefix="/financial-intelligence/vendor-risk", tags=["vendor_risk"])
action_center_router = APIRouter(prefix="/action-center", tags=["action_center"])


class ActionStatusUpdateRequest(BaseModel):
    status: Literal["open", "in_review", "resolved", "dismissed"]
    actor: str = Field(..., min_length=2, max_length=128)
    notes: Optional[str] = Field(default=None, max_length=1000)


@vendor_risk_router.get("")
async def vendor_risk_summary_endpoint(
    risk_band: Optional[Literal["low", "moderate", "elevated", "insufficient_data"]] = Query(default=None),
    as_of_date: Optional[date] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_vendor_risk_summary(
        session=session,
        settings=settings,
        risk_band_filter=risk_band,
        as_of_date=as_of_date,
        workspace_id=ctx.workspace_id,
    )


@vendor_risk_router.get("/{vendor_id}")
async def vendor_risk_detail_endpoint(
    vendor_id: str,
    as_of_date: Optional[date] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await get_vendor_risk_detail(
            session=session,
            settings=settings,
            vendor_id=vendor_id,
            as_of_date=as_of_date,
            workspace_id=ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@vendor_risk_router.get("/{vendor_id}/history")
async def vendor_risk_history_endpoint(
    vendor_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        return await get_vendor_risk_history(
            session=session, vendor_id=vendor_id, workspace_id=ctx.workspace_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@action_center_router.get("")
async def list_actions_endpoint(
    category: Optional[str] = Query(default=None),
    priority: Optional[Literal["critical", "high", "medium", "low"]] = Query(default=None),
    status_filter: Optional[Literal["open", "in_review", "resolved", "dismissed"]] = Query(
        default=None, alias="status"
    ),
    as_of_date: Optional[date] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await list_action_center_items(
        session=session,
        settings=settings,
        category=category,
        priority=priority,
        status_filter=status_filter,
        as_of_date=as_of_date,
        workspace_id=ctx.workspace_id,
    )


@action_center_router.get("/{action_id}")
async def get_action_detail_endpoint(
    action_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await get_action_detail(
            session=session,
            settings=settings,
            action_id=action_id,
            workspace_id=ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@action_center_router.post("/{action_id}/status")
async def update_action_status_endpoint(
    action_id: str,
    payload: ActionStatusUpdateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await update_action_status(
            session=session,
            settings=settings,
            action_id=action_id,
            new_status=payload.status,
            actor=payload.actor,
            notes=payload.notes,
            workspace_id=ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
