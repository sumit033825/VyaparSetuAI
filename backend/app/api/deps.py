import uuid
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import apply_rls_workspace_context, get_db_session
from app.db.models import UserProfileORM, WorkspaceMemberORM, WorkspaceORM
from app.services.auth_service import sync_user_profile
from app.services.jwt_service import AuthenticationError, verify_supabase_jwt

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class WorkspaceContext:
    user: UserProfileORM
    workspace: WorkspaceORM
    workspace_id: uuid.UUID
    role: str


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> UserProfileORM:
    """Validate Supabase Bearer JWT and return active UserProfileORM (fail-closed -> 401/403)."""
    settings = get_settings()
    if not settings.AUTH_REQUIRED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AUTH_REQUIRED=false is not permitted for authenticated endpoints.",
        )

    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = await verify_supabase_jwt(credentials.credentials, settings)
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        profile = await sync_user_profile(session, claims, settings)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if not profile.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return profile


async def require_verified_user(
    user: UserProfileORM = Depends(get_current_user),
) -> UserProfileORM:
    """Require verified email before accessing workspace resources (403 if unverified)."""
    if not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required before accessing workspace resources.",
        )
    return user


async def get_current_workspace(
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
    user: UserProfileORM = Depends(require_verified_user),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceContext:
    """Validate X-Workspace-Id against active WorkspaceMemberORM (fail-closed -> 400/403)."""
    if not x_workspace_id or not x_workspace_id.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing X-Workspace-Id workspace context.",
        )

    try:
        ws_uuid = uuid.UUID(x_workspace_id.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-Workspace-Id UUID format.",
        ) from exc

    settings = get_settings()
    await apply_rls_workspace_context(session, str(user.id), str(ws_uuid), settings)

    ws = await session.scalar(
        select(WorkspaceORM).where(WorkspaceORM.id == ws_uuid, WorkspaceORM.is_active.is_(True))
    )
    member = await session.scalar(
        select(WorkspaceMemberORM).where(
            WorkspaceMemberORM.workspace_id == ws_uuid,
            WorkspaceMemberORM.user_id == user.id,
            WorkspaceMemberORM.status == "active",
        )
    )
    if ws is None or member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace access denied.",
        )

    return WorkspaceContext(
        user=user,
        workspace=ws,
        workspace_id=ws.id,
        role=member.role,
    )


def require_workspace_role(*allowed_roles: str):
    """Enforce workspace role (owner, admin, member)."""

    async def _role_checker(
        ctx: WorkspaceContext = Depends(get_current_workspace),
    ) -> WorkspaceContext:
        if ctx.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Workspace role '{ctx.role}' lacks required permission ({', '.join(allowed_roles)}).",
            )
        return ctx

    return _role_checker
