import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import ApprovalRequestORM, AuditLogORM, InvestigationReportORM
from app.services.agents.communication_agent import draft_vendor_communication
from app.services.agents.discrepancy_agent import analyze_discrepancies
from app.services.agents.evidence_agent import gather_evidence
from app.services.agents.recommendation_agent import build_recommendations
from app.services.agents.schemas import AgentTraceStep, EvidenceBundle
from app.services.llm_client import is_llm_configured
from app.services.privacy_service import mask_sensitive_text


def _compute_input_hash(bundle: EvidenceBundle, agent_mode: str) -> str:
    payload = {
        "invoice_id": bundle.invoice_id,
        "reconciliation_id": bundle.reconciliation_id,
        "reconciliation_status": bundle.reconciliation_status,
        "discrepancies": bundle.discrepancies,
        "evidence_ids": sorted(bundle.valid_evidence_ids),
        "evidence_summaries": sorted((it.evidence_id, it.summary) for it in bundle.items),
        "agent_mode": agent_mode,
    }
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def serialize_investigation(
    report: InvestigationReportORM,
    bundle_meta: Optional[Dict[str, Any]] = None,
    approval: Optional[ApprovalRequestORM] = None,
    deduplicated: bool = False,
) -> Dict[str, Any]:
    meta = bundle_meta or {}
    return {
        "investigation_id": report.investigation_id,
        "invoice_id": report.invoice_id,
        "invoice_number": meta.get("invoice_number") or (report.invoice.invoice_number if report.invoice else None),
        "reconciliation_id": report.reconciliation_id,
        "reconciliation_status": meta.get("reconciliation_status"),
        "status": report.status,
        "agent_mode": report.agent_mode,
        "llm_provider": report.llm_provider,
        "llm_model": report.llm_model,
        "deduplicated": deduplicated,
        "detected_discrepancies": meta.get("discrepancies", []),
        "findings": report.findings or [],
        "evidence": report.evidence or [],
        "root_cause_analysis": report.root_cause_analysis or {},
        "confidence_level": report.confidence_level,
        "confidence_score": float(report.confidence_score) if report.confidence_score is not None else None,
        "confidence_explanation": report.confidence_explanation,
        "recommended_action": report.recommended_action,
        "recommended_actions": report.recommended_actions or [],
        "draft_communication": (
            {
                "approval_id": approval.approval_id,
                "status": approval.status,
                "action_type": approval.action_type,
                "email_subject": approval.email_subject,
                "email_body": approval.email_body,
            }
            if approval is not None
            else None
        ),
        "human_approval_status": approval.status if approval is not None else "not_required",
        "execution_trace": report.execution_trace or [],
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "updated_at": report.updated_at.isoformat() if report.updated_at else None,
    }


async def run_investigation(
    session: AsyncSession,
    settings: Settings,
    invoice_id: Optional[str] = None,
    reconciliation_id: Optional[str] = None,
    force_refresh: bool = False,
    actor: str = "system_orchestrator",
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Coordinate all 5 investigation agents with deduplication, privacy masking, and audit logging."""
    trace: List[AgentTraceStep] = []

    t0 = time.perf_counter()
    bundle = await gather_evidence(
        session=session,
        settings=settings,
        invoice_id=invoice_id,
        reconciliation_id=reconciliation_id,
        workspace_id=workspace_id,
    )
    trace.append(
        AgentTraceStep(
            agent="EvidenceRetrievalAgent",
            status="completed",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            notes=f"Collected {len(bundle.items)} evidence items (SIE={bundle.sie_status}).",
        )
    )

    llm_ok, _ = is_llm_configured(settings)
    planned_mode = "llm" if llm_ok else "deterministic_fallback"
    input_hash = _compute_input_hash(bundle, planned_mode)

    if not force_refresh:
        existing_stmt = (
            select(InvestigationReportORM)
            .where(
                InvestigationReportORM.invoice_id == bundle.invoice_id,
                InvestigationReportORM.input_hash == input_hash,
            )
            .order_by(InvestigationReportORM.created_at.desc())
        )
        if workspace_id is not None:
            existing_stmt = existing_stmt.where(InvestigationReportORM.workspace_id == workspace_id)
        existing = await session.scalar(existing_stmt)
        if existing is not None:
            app_stmt = (
                select(ApprovalRequestORM)
                .where(ApprovalRequestORM.investigation_id == existing.investigation_id)
                .order_by(ApprovalRequestORM.created_at.desc())
            )
            if workspace_id is not None:
                app_stmt = app_stmt.where(ApprovalRequestORM.workspace_id == workspace_id)
            existing_approval = await session.scalar(app_stmt)
            return serialize_investigation(
                existing,
                bundle_meta={
                    "invoice_number": bundle.invoice_number,
                    "reconciliation_status": bundle.reconciliation_status,
                    "discrepancies": bundle.discrepancies,
                },
                approval=existing_approval,
                deduplicated=True,
            )

    t1 = time.perf_counter()
    analysis = await analyze_discrepancies(bundle, settings)
    trace.append(
        AgentTraceStep(
            agent="DiscrepancyAnalysisAgent",
            status="completed",
            duration_ms=round((time.perf_counter() - t1) * 1000, 2),
            notes=(
                f"Mode={analysis.analysis_mode}; "
                f"{len(analysis.confirmed_facts)} confirmed fact(s), {len(analysis.hypotheses)} hypothesis(es)."
            ),
        )
    )

    t2 = time.perf_counter()
    actions, confidence, needs_draft = build_recommendations(bundle, analysis)
    trace.append(
        AgentTraceStep(
            agent="RecommendationAgent",
            status="completed",
            duration_ms=round((time.perf_counter() - t2) * 1000, 2),
            notes=f"Confidence={confidence.level} ({confidence.score}); {len(actions)} action(s).",
        )
    )

    t3 = time.perf_counter()
    draft = None
    if needs_draft:
        draft = await draft_vendor_communication(bundle, analysis, actions, settings)
    trace.append(
        AgentTraceStep(
            agent="CommunicationDraftingAgent",
            status="completed" if draft is not None else "skipped",
            duration_ms=round((time.perf_counter() - t3) * 1000, 2),
            notes="Draft prepared for human approval (not sent)." if draft else "No vendor draft required.",
        )
    )

    now = datetime.now(timezone.utc)
    inv_rep_id = f"INVG-{uuid.uuid4().hex[:10].upper()}"
    primary_action = actions[0].action_type if actions else "human_final_approval"
    report_status = "completed" if analysis.analysis_mode == "llm" else "degraded_deterministic"

    report = InvestigationReportORM(
        investigation_id=inv_rep_id,
        workspace_id=workspace_id,
        invoice_id=bundle.invoice_id,
        reconciliation_id=bundle.reconciliation_id,
        status=report_status,
        input_hash=input_hash,
        findings=[f.fact for f in analysis.confirmed_facts],
        evidence=[it.model_dump() for it in bundle.items],
        root_cause_analysis={
            "summary": analysis.root_cause_summary,
            "confirmed_facts": [f.model_dump() for f in analysis.confirmed_facts],
            "hypotheses": [h.model_dump() for h in analysis.hypotheses],
        },
        recommended_action=primary_action,
        recommended_actions=[a.model_dump() for a in actions],
        confidence_level=confidence.level,
        confidence_score=Decimal(str(confidence.score)),
        confidence_explanation=confidence.explanation,
        agent_mode=analysis.analysis_mode,
        llm_provider=settings.LLM_PROVIDER.strip() if llm_ok else None,
        llm_model=settings.LLM_MODEL.strip() if llm_ok else None,
        execution_trace=[step.model_dump() for step in trace],
        is_demo_data=bundle.is_demo_data,
        data_origin=bundle.data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(report)
    await session.flush()

    approval = ApprovalRequestORM(
        approval_id=f"APR-{uuid.uuid4().hex[:10].upper()}",
        workspace_id=workspace_id,
        invoice_id=bundle.invoice_id,
        investigation_id=inv_rep_id,
        action_type=primary_action,
        status="pending",
        requested_by=actor,
        email_subject=draft.subject if draft else None,
        email_body=draft.body if draft else None,
        is_demo_data=bundle.is_demo_data,
        data_origin=bundle.data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(approval)

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=workspace_id,
            actor=actor,
            action="investigation_completed",
            target_type="investigation",
            target_id=inv_rep_id,
            decision=primary_action,
            details={
                "invoice_id": bundle.invoice_id,
                "reconciliation_id": bundle.reconciliation_id,
                "agent_mode": analysis.analysis_mode,
                "confidence_level": confidence.level,
                "approval_id": approval.approval_id,
                "summary": mask_sensitive_text(analysis.root_cause_summary),
            },
            is_demo_data=bundle.is_demo_data,
            data_origin=bundle.data_origin,
            created_at=now,
            updated_at=now,
        )
    )

    await session.commit()

    return serialize_investigation(
        report,
        bundle_meta={
            "invoice_number": bundle.invoice_number,
            "reconciliation_status": bundle.reconciliation_status,
            "discrepancies": bundle.discrepancies,
        },
        approval=approval,
        deduplicated=False,
    )
