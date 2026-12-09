import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import apply_rls_user_context, apply_rls_workspace_context
from app.db.models import (
    AuditLogORM,
    UserProfileORM,
    WorkspaceInvitationORM,
    WorkspaceMemberORM,
    WorkspaceORM,
)
from app.services.privacy_service import mask_sensitive_text


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "workspace"
    return f"{base[:70]}-{uuid.uuid4().hex[:6]}"


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _write_ws_audit(
    session: AsyncSession,
    workspace_id: Optional[uuid.UUID],
    actor_user_id: uuid.UUID,
    action: str,
    target_type: str,
    target_id: str,
    decision: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    now = datetime.now(timezone.utc)
    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=workspace_id,
            actor=str(actor_user_id),
            action=action,
            target_type=target_type,
            target_id=target_id,
            decision=decision,
            details=details or {},
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


def _serialize_workspace(ws: WorkspaceORM, role: str) -> Dict[str, Any]:
    return {
        "id": str(ws.id),
        "workspace_code": ws.workspace_code,
        "name": ws.name,
        "slug": ws.slug,
        "gstin": ws.gstin,
        "description": (ws.settings_json or {}).get("description"),
        "is_demo_workspace": ws.is_demo_workspace,
        "is_active": ws.is_active,
        "role": role,
        "created_at": ws.created_at.isoformat() if ws.created_at else None,
    }


async def list_user_workspaces(
    session: AsyncSession,
    user: UserProfileORM,
    settings: Settings,
) -> List[Dict[str, Any]]:
    """List only workspaces where user has active membership (new users start with [])."""
    await apply_rls_user_context(session, str(user.id), settings, user_email=user.email)
    rows = (
        await session.execute(
            select(WorkspaceORM, WorkspaceMemberORM.role)
            .join(WorkspaceMemberORM, WorkspaceMemberORM.workspace_id == WorkspaceORM.id)
            .where(
                WorkspaceMemberORM.user_id == user.id,
                WorkspaceMemberORM.status == "active",
                WorkspaceORM.is_active.is_(True),
            )
            .order_by(WorkspaceORM.created_at.asc())
        )
    ).all()
    return [_serialize_workspace(ws, role) for ws, role in rows]


async def create_workspace(
    session: AsyncSession,
    user: UserProfileORM,
    name: str,
    gstin: Optional[str],
    settings: Settings,
    description: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a clean isolated workspace owned by user (never grants WSP-DEMO-001)."""
    ws_id = uuid.uuid4()
    await apply_rls_workspace_context(session, str(user.id), str(ws_id), settings)

    now = datetime.now(timezone.utc)
    settings_payload = {}
    if description and description.strip():
        settings_payload["description"] = description.strip()

    ws = WorkspaceORM(
        id=ws_id,
        workspace_code=f"WSP-{uuid.uuid4().hex[:8].upper()}",
        name=name.strip(),
        slug=_slugify(name),
        gstin=gstin.strip().upper() if gstin else None,
        owner_user_id=user.id,
        is_demo_workspace=False,
        is_active=True,
        settings_json=settings_payload,
        created_at=now,
        updated_at=now,
    )
    session.add(ws)
    await session.flush()

    member = WorkspaceMemberORM(
        id=uuid.uuid4(),
        workspace_id=ws.id,
        user_id=user.id,
        role="owner",
        status="active",
        invited_by=user.id,
        joined_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(member)
    _write_ws_audit(
        session,
        workspace_id=ws.id,
        actor_user_id=user.id,
        action="workspace_created",
        target_type="workspace",
        target_id=str(ws.id),
        decision="created",
        details={"workspace_code": ws.workspace_code, "name": ws.name},
    )
    await session.commit()
    return _serialize_workspace(ws, "owner")


async def update_workspace(
    session: AsyncSession,
    ws: WorkspaceORM,
    user: UserProfileORM,
    name: Optional[str],
    gstin: Optional[str],
    description: Optional[str] = None,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    if name is not None and name.strip():
        ws.name = name.strip()
    if gstin is not None:
        ws.gstin = gstin.strip().upper() or None
    if description is not None:
        next_settings = dict(ws.settings_json or {})
        if description.strip():
            next_settings["description"] = description.strip()
        else:
            next_settings.pop("description", None)
        ws.settings_json = next_settings
    ws.updated_at = now
    _write_ws_audit(
        session,
        workspace_id=ws.id,
        actor_user_id=user.id,
        action="workspace_updated",
        target_type="workspace",
        target_id=str(ws.id),
        decision="updated",
        details={"name": ws.name},
    )
    await session.commit()
    return _serialize_workspace(ws, "owner")


async def list_workspace_members(
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> List[Dict[str, Any]]:
    rows = (
        await session.execute(
            select(WorkspaceMemberORM, UserProfileORM)
            .join(UserProfileORM, UserProfileORM.id == WorkspaceMemberORM.user_id)
            .where(WorkspaceMemberORM.workspace_id == workspace_id)
            .order_by(WorkspaceMemberORM.created_at.asc())
        )
    ).all()
    return [
        {
            "member_id": str(m.id),
            "user_id": str(m.user_id),
            "email": u.email,
            "full_name": u.full_name,
            "role": m.role,
            "status": m.status,
            "joined_at": m.joined_at.isoformat() if m.joined_at else None,
        }
        for m, u in rows
    ]


async def create_invitation(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    inviter: UserProfileORM,
    email: str,
    role: str,
    settings: Settings,
) -> Dict[str, Any]:
    if role not in ("admin", "member"):
        raise ValueError("Invitation role must be 'admin' or 'member'.")
    clean_email = email.strip().lower()
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=int(settings.INVITATION_EXPIRY_HOURS))

    inv = WorkspaceInvitationORM(
        id=uuid.uuid4(),
        invitation_id=f"INVIT-{uuid.uuid4().hex[:10].upper()}",
        workspace_id=workspace_id,
        email=clean_email,
        role=role,
        token_hash=_hash_token(raw_token),
        status="pending",
        invited_by=inviter.id,
        expires_at=expires_at,
        created_at=now,
        updated_at=now,
    )
    session.add(inv)
    _write_ws_audit(
        session,
        workspace_id=workspace_id,
        actor_user_id=inviter.id,
        action="workspace_invitation_created",
        target_type="workspace_invitation",
        target_id=inv.invitation_id,
        decision="pending",
        details={"email_masked": mask_sensitive_text(clean_email), "role": role},
    )
    await session.commit()
    return {
        "invitation_id": inv.invitation_id,
        "workspace_id": str(workspace_id),
        "email": clean_email,
        "role": role,
        "status": inv.status,
        "expires_at": expires_at.isoformat(),
        "invite_token": raw_token,
        "email_sent": False,
        "delivery_mode": "manual_invite_link",
    }


async def accept_invitation(
    session: AsyncSession,
    user: UserProfileORM,
    raw_token: str,
    settings: Settings,
) -> Dict[str, Any]:
    """Single-use invitation acceptance requiring verified email match & non-expired token."""
    await apply_rls_user_context(session, str(user.id), settings, user_email=user.email)
    token_hash = _hash_token(raw_token.strip())
    inv = await session.scalar(
        select(WorkspaceInvitationORM).where(WorkspaceInvitationORM.token_hash == token_hash)
    )
    if inv is None:
        raise LookupError("Invalid invitation token.")
    if inv.status != "pending":
        raise FileExistsError(f"Invitation already {inv.status}.")

    now = datetime.now(timezone.utc)
    exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        inv.status = "expired"
        inv.updated_at = now
        await session.commit()
        raise ValueError("Invitation token has expired.")

    if inv.email.strip().lower() != user.email.strip().lower():
        raise PermissionError("Invitation email does not match authenticated user email.")

    await apply_rls_workspace_context(session, str(user.id), str(inv.workspace_id), settings)

    existing_member = await session.scalar(
        select(WorkspaceMemberORM).where(
            WorkspaceMemberORM.workspace_id == inv.workspace_id,
            WorkspaceMemberORM.user_id == user.id,
        )
    )
    if existing_member is not None:
        existing_member.role = inv.role
        existing_member.status = "active"
        existing_member.updated_at = now
    else:
        session.add(
            WorkspaceMemberORM(
                id=uuid.uuid4(),
                workspace_id=inv.workspace_id,
                user_id=user.id,
                role=inv.role,
                status="active",
                invited_by=inv.invited_by,
                joined_at=now,
                created_at=now,
                updated_at=now,
            )
        )

    inv.status = "accepted"
    inv.accepted_at = now
    inv.updated_at = now
    _write_ws_audit(
        session,
        workspace_id=inv.workspace_id,
        actor_user_id=user.id,
        action="workspace_invitation_accepted",
        target_type="workspace_invitation",
        target_id=inv.invitation_id,
        decision="accepted",
        details={"role": inv.role},
    )
    await session.commit()
    return {
        "workspace_id": str(inv.workspace_id),
        "role": inv.role,
        "status": "accepted",
    }


async def _count_active_owners(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    owners = (
        await session.scalars(
            select(WorkspaceMemberORM).where(
                WorkspaceMemberORM.workspace_id == workspace_id,
                WorkspaceMemberORM.role == "owner",
                WorkspaceMemberORM.status == "active",
            )
        )
    ).all()
    return len(owners)


async def update_member_role_or_status(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: UserProfileORM,
    member_id: uuid.UUID,
    new_role: Optional[str] = None,
    new_status: Optional[str] = None,
    actor_role: Optional[str] = None,
) -> Dict[str, Any]:
    member = await session.scalar(
        select(WorkspaceMemberORM).where(
            WorkspaceMemberORM.id == member_id,
            WorkspaceMemberORM.workspace_id == workspace_id,
        )
    )
    if member is None:
        raise LookupError("Workspace member not found.")

    if actor_role is not None and actor_role != "owner":
        if member.role == "owner":
            raise PermissionError("Only workspace owners can modify an owner's role or status.")
        if new_role == "owner":
            raise PermissionError("Only workspace owners can assign owner role.")

    if member.role == "owner" and member.status == "active":
        demoting = new_role is not None and new_role != "owner"
        deactivating = new_status is not None and new_status != "active"
        if (demoting or deactivating) and (await _count_active_owners(session, workspace_id)) <= 1:
            raise ValueError("Workspace must retain at least one active owner.")

    now = datetime.now(timezone.utc)
    if new_role is not None:
        if new_role not in ("owner", "admin", "member"):
            raise ValueError("Invalid workspace role.")
        member.role = new_role
    if new_status is not None:
        if new_status not in ("active", "suspended", "removed"):
            raise ValueError("Invalid member status.")
        member.status = new_status
    member.updated_at = now

    _write_ws_audit(
        session,
        workspace_id=workspace_id,
        actor_user_id=actor.id,
        action="workspace_member_updated",
        target_type="workspace_member",
        target_id=str(member.id),
        decision=f"{member.role}:{member.status}",
    )
    await session.commit()
    return {
        "member_id": str(member.id),
        "user_id": str(member.user_id),
        "role": member.role,
        "status": member.status,
    }
