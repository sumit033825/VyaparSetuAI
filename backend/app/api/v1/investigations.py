import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import WorkspaceContext, get_current_workspace, require_workspace_role
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import ApprovalRequestORM, AuditLogORM, InvestigationReportORM, ReconciliationORM
from app.services.agents.orchestrator import run_investigation, serialize_investigation
from app.services.llm_client import get_llm_status
from app.services.privacy_service import mask_sensitive_text
from app.services.sie_service import check_sie_status

router = APIRouter(prefix="/investigations", tags=["investigations"])
approvals_router = APIRouter(prefix="/approvals", tags=["approvals"])


class RunInvestigationRequest(BaseModel):
    invoice_id: Optional[str] = None
    reconciliation_id: Optional[str] = None
    force_refresh: bool = False

    @model_validator(mode="after")
    def require_identifier(self):
        if not (self.invoice_id and self.invoice_id.strip()) and not (
            self.reconciliation_id and self.reconciliation_id.strip()
        ):
            raise ValueError("Either invoice_id or reconciliation_id is required.")
        return self


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    reviewed_by: str = Field(..., min_length=2, max_length=128)
    decision_notes: Optional[str] = Field(default=None, max_length=2000)
    email_subject: Optional[str] = Field(default=None, max_length=255)
    email_body: Optional[str] = Field(default=None, max_length=8000)


@router.get("/status")
async def get_investigation_engine_status(
    _ctx: WorkspaceContext = Depends(get_current_workspace),
):
    settings = get_settings()
    llm_status = get_llm_status(settings)
    sie_status = await check_sie_status(settings)
    return {
        "llm": llm_status,
        "sie": sie_status,
        "governance": {
            "human_approval_required": True,
            "auto_email_enabled": False,
            "auto_payment_enabled": False,
            "auto_modify_approved_records": False,
        },
    }


@router.post("/run")
async def trigger_investigation(
    payload: RunInvestigationRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    try:
        result = await run_investigation(
            session=session,
            settings=settings,
            invoice_id=payload.invoice_id.strip() if payload.invoice_id else None,
            reconciliation_id=payload.reconciliation_id.strip() if payload.reconciliation_id else None,
            force_refresh=payload.force_refresh,
            actor=ctx.user.email,
            workspace_id=ctx.workspace_id,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("")
async def list_investigations(
    invoice_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    confidence_level: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(InvestigationReportORM)
        .options(selectinload(InvestigationReportORM.invoice))
        .where(InvestigationReportORM.workspace_id == ctx.workspace_id)
        .order_by(InvestigationReportORM.created_at.desc())
        .limit(limit)
    )
    if invoice_id:
        stmt = stmt.where(InvestigationReportORM.invoice_id == invoice_id)
    if status_filter:
        stmt = stmt.where(InvestigationReportORM.status == status_filter)
    if confidence_level:
        stmt = stmt.where(InvestigationReportORM.confidence_level == confidence_level)

    reports = (await session.scalars(stmt)).all()
    if not reports:
        return {"items": [], "count": 0}

    inv_ids = [r.investigation_id for r in reports]
    approvals = (
        await session.scalars(
            select(ApprovalRequestORM).where(
                ApprovalRequestORM.workspace_id == ctx.workspace_id,
                ApprovalRequestORM.investigation_id.in_(inv_ids),
            )
        )
    ).all()
    approval_map = {a.investigation_id: a for a in approvals}

    rec_ids = [r.reconciliation_id for r in reports if r.reconciliation_id]
    rec_map = {}
    if rec_ids:
        recs = (
            await session.scalars(
                select(ReconciliationORM).where(
                    ReconciliationORM.workspace_id == ctx.workspace_id,
                    ReconciliationORM.reconciliation_id.in_(rec_ids),
                )
            )
        ).all()
        rec_map = {rc.reconciliation_id: rc for rc in recs}

    items = []
    for rep in reports:
        rec = rec_map.get(rep.reconciliation_id) if rep.reconciliation_id else None
        items.append(
            serialize_investigation(
                rep,
                bundle_meta={
                    "invoice_number": rep.invoice.invoice_number if rep.invoice else None,
                    "reconciliation_status": rec.status if rec else "not_reconciled",
                    "discrepancies": list(rec.discrepancy_summary or []) if rec else [],
                },
                approval=approval_map.get(rep.investigation_id),
            )
        )
    return {"items": items, "count": len(items)}


@router.get("/{investigation_id}")
async def get_investigation_detail(
    investigation_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    rep = await session.scalar(
        select(InvestigationReportORM)
        .options(selectinload(InvestigationReportORM.invoice))
        .where(
            InvestigationReportORM.workspace_id == ctx.workspace_id,
            InvestigationReportORM.investigation_id == investigation_id,
        )
    )
    if rep is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Investigation '{investigation_id}' not found.",
        )
    approval = await session.scalar(
        select(ApprovalRequestORM)
        .where(
            ApprovalRequestORM.workspace_id == ctx.workspace_id,
            ApprovalRequestORM.investigation_id == rep.investigation_id,
        )
        .order_by(ApprovalRequestORM.created_at.desc())
    )
    rec = None
    if rep.reconciliation_id:
        rec = await session.scalar(
            select(ReconciliationORM).where(
                ReconciliationORM.workspace_id == ctx.workspace_id,
                ReconciliationORM.reconciliation_id == rep.reconciliation_id,
            )
        )
    return serialize_investigation(
        rep,
        bundle_meta={
            "invoice_number": rep.invoice.invoice_number if rep.invoice else None,
            "reconciliation_status": rec.status if rec else "not_reconciled",
            "discrepancies": list(rec.discrepancy_summary or []) if rec else [],
        },
        approval=approval,
    )


@approvals_router.get("")
async def list_approvals(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    invoice_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(ApprovalRequestORM)
        .options(selectinload(ApprovalRequestORM.invoice))
        .where(ApprovalRequestORM.workspace_id == ctx.workspace_id)
        .order_by(ApprovalRequestORM.created_at.desc())
        .limit(limit)
    )
    if status_filter:
        stmt = stmt.where(ApprovalRequestORM.status == status_filter)
    if invoice_id:
        stmt = stmt.where(ApprovalRequestORM.invoice_id == invoice_id)

    rows = (await session.scalars(stmt)).all()
    items = [
        {
            "approval_id": row.approval_id,
            "invoice_id": row.invoice_id,
            "invoice_number": row.invoice.invoice_number if row.invoice else None,
            "investigation_id": row.investigation_id,
            "action_type": row.action_type,
            "status": row.status,
            "requested_by": row.requested_by,
            "reviewed_by": row.reviewed_by,
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "decision_notes": row.decision_notes,
            "email_subject": row.email_subject,
            "email_body": row.email_body,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for row in rows
    ]
    return {"items": items, "count": len(items)}


@approvals_router.post("/{approval_id}/decision")
async def submit_approval_decision(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    _ctx: WorkspaceContext = Depends(require_workspace_role("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
):
    """Record a human approval or rejection decision without auto-sending emails or modifying invoices/POs."""
    row = await session.scalar(
        select(ApprovalRequestORM).where(
            ApprovalRequestORM.workspace_id == _ctx.workspace_id,
            ApprovalRequestORM.approval_id == approval_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval request '{approval_id}' not found.",
        )

    now = datetime.now(timezone.utc)
    row.status = payload.decision
    row.reviewed_by = payload.reviewed_by.strip()
    row.reviewed_at = now
    row.decision_notes = mask_sensitive_text(payload.decision_notes) if payload.decision_notes else None
    if payload.email_subject is not None:
        row.email_subject = mask_sensitive_text(payload.email_subject)[:255]
    if payload.email_body is not None:
        row.email_body = mask_sensitive_text(payload.email_body)
    row.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=_ctx.workspace_id,
            actor=row.reviewed_by,
            action=f"approval_{payload.decision}",
            target_type="approval_request",
            target_id=row.approval_id,
            decision=payload.decision,
            details={
                "invoice_id": row.invoice_id,
                "investigation_id": row.investigation_id,
                "action_type": row.action_type,
                "auto_email_sent": False,
                "auto_payment_executed": False,
            },
            is_demo_data=row.is_demo_data,
            data_origin=row.data_origin,
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()

    return {
        "approval_id": row.approval_id,
        "invoice_id": row.invoice_id,
        "investigation_id": row.investigation_id,
        "action_type": row.action_type,
        "status": row.status,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "decision_notes": row.decision_notes,
        "email_subject": row.email_subject,
        "email_body": row.email_body,
        "governance_note": "Decision recorded. No email was auto-sent and no invoice/PO was modified.",
    }
