from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import UserProfileORM
from app.services.auth_service import record_auth_event, update_user_profile

router = APIRouter(prefix="/auth", tags=["auth"])


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=255)


def _serialize_user(user: UserProfileORM) -> dict:
    return {
        "user_id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "is_active": user.is_active,
        "email_verified": user.email_verified,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("/status")
async def auth_status():
    """Public sanitized authentication status (never exposes secrets)."""
    settings = get_settings()
    supabase_configured = bool((settings.SUPABASE_URL or "").strip())
    return {
        "auth_required": bool(settings.AUTH_REQUIRED),
        "provider": "supabase",
        "supabase_configured": supabase_configured,
        "allowed_algorithms": settings.supabase_jwt_algorithms_list,
    }


@router.get("/me")
async def get_my_profile(user: UserProfileORM = Depends(get_current_user)):
    """Return current authenticated user profile (accessible during email verification)."""
    return _serialize_user(user)


@router.patch("/me")
async def update_my_profile(
    payload: ProfileUpdateRequest,
    user: UserProfileORM = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    updated = await update_user_profile(session, user, payload.full_name, settings)
    return _serialize_user(updated)


@router.post("/logout")
async def logout_audit(
    user: UserProfileORM = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
):
    record_auth_event(
        session,
        action="auth_logout",
        user_id=user.id,
        email=user.email,
        decision="logged_out",
    )
    await session.commit()
    return {"status": "logged_out"}
