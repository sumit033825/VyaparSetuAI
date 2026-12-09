import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import apply_rls_user_context
from app.db.models import AuditLogORM, UserProfileORM
from app.services.jwt_service import VerifiedTokenClaims
from app.services.privacy_service import mask_sensitive_text


def record_auth_event(
    session: AsyncSession,
    action: str,
    user_id: Optional[uuid.UUID],
    email: Optional[str],
    decision: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    now = datetime.now(timezone.utc)
    safe_details = dict(details or {})
    if email:
        safe_details["email_masked"] = mask_sensitive_text(email)
    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor=str(user_id) if user_id else "anonymous",
            action=action,
            target_type="user_profile",
            target_id=str(user_id) if user_id else "unknown",
            decision=decision,
            details=safe_details,
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


async def sync_user_profile(
    session: AsyncSession,
    claims: VerifiedTokenClaims,
    settings: Settings,
) -> UserProfileORM:
    """Sync UserProfileORM exclusively from verified JWT sub/email claims."""
    await apply_rls_user_context(session, str(claims.sub), settings)

    now = datetime.now(timezone.utc)
    profile = await session.scalar(select(UserProfileORM).where(UserProfileORM.id == claims.sub))
    if profile is None:
        if not claims.email:
            raise ValueError("Verified token missing email claim for initial profile creation.")
        profile = UserProfileORM(
            id=claims.sub,
            email=claims.email.strip().lower(),
            full_name=None,
            is_active=True,
            email_verified=claims.email_verified,
            last_login_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(profile)
        record_auth_event(
            session,
            action="auth_profile_created",
            user_id=claims.sub,
            email=claims.email,
            decision="created",
            details={"email_verified": claims.email_verified},
        )
        await session.commit()
        return profile

    changed = False
    if claims.email and profile.email != claims.email.strip().lower():
        profile.email = claims.email.strip().lower()
        changed = True
    if claims.email_verified and not profile.email_verified:
        profile.email_verified = True
        changed = True
    last_login = profile.last_login_at
    if last_login is not None and last_login.tzinfo is None:
        last_login = last_login.replace(tzinfo=timezone.utc)
    login_stale = last_login is None or (now - last_login).total_seconds() >= 300

    if changed or login_stale:
        profile.last_login_at = now
        profile.updated_at = now
        if changed:
            record_auth_event(
                session,
                action="auth_profile_synced",
                user_id=profile.id,
                email=profile.email,
                decision="synced",
                details={"email_verified": profile.email_verified},
            )
        await session.commit()
    return profile


async def update_user_profile(
    session: AsyncSession,
    profile: UserProfileORM,
    full_name: Optional[str],
    settings: Settings,
) -> UserProfileORM:
    await apply_rls_user_context(session, str(profile.id), settings)
    now = datetime.now(timezone.utc)
    profile.full_name = full_name.strip() if full_name else None
    profile.updated_at = now
    record_auth_event(
        session,
        action="auth_profile_updated",
        user_id=profile.id,
        email=profile.email,
        decision="updated",
    )
    await session.commit()
    return profile
