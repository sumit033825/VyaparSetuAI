from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.services.notification_service import (
    dismiss_notification,
    get_notification_detail,
    get_notification_preferences,
    get_unread_count,
    list_notifications,
    mark_all_notifications_read,
    set_notification_read,
    sync_notifications,
    update_notification_preferences,
)

notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])
preferences_router = APIRouter(prefix="/notification-preferences", tags=["notification_preferences"])


class ReadToggleRequest(BaseModel):
    is_read: bool = True
    actor: str = Field(default="demo_user", min_length=2, max_length=128)


class DismissRequest(BaseModel):
    actor: str = Field(default="demo_user", min_length=2, max_length=128)
    notes: Optional[str] = Field(default=None, max_length=1000)


class MarkAllReadRequest(BaseModel):
    actor: str = Field(default="demo_user", min_length=2, max_length=128)


class PreferenceUpdateRequest(BaseModel):
    due_soon_days: int = Field(..., ge=1, le=365)
    high_value_threshold_inr: Decimal = Field(..., gt=0)
    vendor_concentration_pct: Decimal = Field(..., gt=0, le=100)
    enabled_categories: List[str]
    updated_by: str = Field(default="demo_user", min_length=2, max_length=128)


@notifications_router.get("")
async def list_notifications_endpoint(
    unread_only: bool = Query(default=False),
    include_dismissed: bool = Query(default=False),
    severity: Optional[Literal["critical", "warning", "info"]] = Query(default=None),
    category: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Read-only notification listing (use POST /notifications/sync to evaluate new alerts)."""
    settings = get_settings()
    return await list_notifications(
        session=session,
        settings=settings,
        unread_only=unread_only,
        include_dismissed=include_dismissed,
        severity=severity,
        category=category,
        limit=limit,
        sync=False,
        workspace_id=ctx.workspace_id,
    )


@notifications_router.post("/sync")
async def sync_notifications_endpoint(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Evaluate source records and persist deduplicated notifications."""
    settings = get_settings()
    return await sync_notifications(session=session, settings=settings, workspace_id=ctx.workspace_id)


@notifications_router.get("/unread-count")
async def get_unread_count_endpoint(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    return await get_unread_count(session, workspace_id=ctx.workspace_id)


@notifications_router.post("/mark-all-read")
async def mark_all_read_endpoint(
    payload: MarkAllReadRequest = MarkAllReadRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    return await mark_all_notifications_read(
        session=session, actor=payload.actor, workspace_id=ctx.workspace_id
    )


@notifications_router.get("/{notification_id}")
async def get_notification_detail_endpoint(
    notification_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        return await get_notification_detail(
            session=session, notification_id=notification_id, workspace_id=ctx.workspace_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@notifications_router.post("/{notification_id}/read")
async def mark_notification_read_endpoint(
    notification_id: str,
    payload: ReadToggleRequest = ReadToggleRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        return await set_notification_read(
            session=session,
            notification_id=notification_id,
            is_read=payload.is_read,
            actor=payload.actor,
            workspace_id=ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@notifications_router.post("/{notification_id}/dismiss")
async def dismiss_notification_endpoint(
    notification_id: str,
    payload: DismissRequest = DismissRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        return await dismiss_notification(
            session=session,
            notification_id=notification_id,
            actor=payload.actor,
            notes=payload.notes,
            workspace_id=ctx.workspace_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@preferences_router.get("")
async def get_preferences_endpoint(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await get_notification_preferences(
        session=session, settings=settings, workspace_id=ctx.workspace_id
    )


@preferences_router.put("")
async def update_preferences_endpoint(
    payload: PreferenceUpdateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await update_notification_preferences(
            session=session,
            settings=settings,
            due_soon_days=payload.due_soon_days,
            high_value_threshold_inr=payload.high_value_threshold_inr,
            vendor_concentration_pct=payload.vendor_concentration_pct,
            enabled_categories=payload.enabled_categories,
            updated_by=payload.updated_by,
            workspace_id=ctx.workspace_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
