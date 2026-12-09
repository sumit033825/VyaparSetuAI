import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    WorkspaceContext,
    get_current_workspace,
    require_verified_user,
    require_workspace_role,
)
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import UserProfileORM
from app.services.workspace_service import (
    accept_invitation,
    create_invitation,
    create_workspace,
    list_user_workspaces,
    list_workspace_members,
    update_member_role_or_status,
    update_workspace,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    gstin: Optional[str] = Field(default=None, min_length=15, max_length=15)
    description: Optional[str] = Field(default=None, max_length=500)


class WorkspaceUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    gstin: Optional[str] = Field(default=None, max_length=15)
    description: Optional[str] = Field(default=None, max_length=500)


class InviteMemberRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    role: Literal["admin", "member"] = "member"


class AcceptInvitationRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=256)


class UpdateMemberRequest(BaseModel):
    role: Optional[Literal["owner", "admin", "member"]] = None
    status: Optional[Literal["active", "suspended", "removed"]] = None


@router.get("")
async def get_my_workspaces(
    user: UserProfileORM = Depends(require_verified_user),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    items = await list_user_workspaces(session, user, settings)
    return {"items": items, "count": len(items)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_new_workspace(
    payload: WorkspaceCreateRequest,
    user: UserProfileORM = Depends(require_verified_user),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await create_workspace(
        session=session,
        user=user,
        name=payload.name,
        gstin=payload.gstin,
        settings=settings,
        description=payload.description,
    )


@router.post("/invitations/accept")
async def accept_workspace_invitation(
    payload: AcceptInvitationRequest,
    user: UserProfileORM = Depends(require_verified_user),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await accept_invitation(session, user, payload.token, settings)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/current")
async def get_active_workspace(ctx: WorkspaceContext = Depends(get_current_workspace)):
    return {
        "id": str(ctx.workspace.id),
        "workspace_code": ctx.workspace.workspace_code,
        "name": ctx.workspace.name,
        "slug": ctx.workspace.slug,
        "gstin": ctx.workspace.gstin,
        "description": (ctx.workspace.settings_json or {}).get("description"),
        "is_demo_workspace": ctx.workspace.is_demo_workspace,
        "role": ctx.role,
    }


@router.patch("/current")
async def update_active_workspace(
    payload: WorkspaceUpdateRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("owner")),
    session: AsyncSession = Depends(get_db_session),
):
    return await update_workspace(
        session=session,
        ws=ctx.workspace,
        user=ctx.user,
        name=payload.name,
        gstin=payload.gstin,
        description=payload.description,
    )


@router.get("/current/members")
async def get_current_workspace_members(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    items = await list_workspace_members(session, ctx.workspace_id)
    return {"items": items, "count": len(items)}


@router.post("/current/invitations", status_code=status.HTTP_201_CREATED)
async def invite_workspace_member(
    payload: InviteMemberRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        return await create_invitation(
            session=session,
            workspace_id=ctx.workspace_id,
            inviter=ctx.user,
            email=payload.email,
            role=payload.role,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/current/members/{member_id}")
async def update_current_workspace_member(
    member_id: uuid.UUID,
    payload: UpdateMemberRequest,
    ctx: WorkspaceContext = Depends(require_workspace_role("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
):
    if payload.role == "owner" and ctx.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace owners can assign owner role.",
        )
    try:
        return await update_member_role_or_status(
            session=session,
            workspace_id=ctx.workspace_id,
            actor=ctx.user,
            member_id=member_id,
            new_role=payload.role,
            new_status=payload.status,
            actor_role=ctx.role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
