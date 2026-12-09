import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    ApprovalRequestORM,
    AuditLogORM,
    GoodsReceiptORM,
    InvestigationReportORM,
    InvoiceORM,
    PurchaseOrderORM,
    ReconciliationORM,
)
from app.services.financial_intelligence_service import (
    get_effective_thresholds,
    get_payables_summary,
)
from app.services.privacy_service import mask_sensitive_text
from app.services.vendor_risk_service import get_vendor_risk_summary

PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


async def _load_action_status_overrides(
    session: AsyncSession,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Dict[str, Any]]:
    """Read latest human status overrides for Action Center items from AuditLogORM."""
    stmt = (
        select(AuditLogORM)
        .where(AuditLogORM.target_type == "action_center_item")
        .order_by(AuditLogORM.created_at.desc())
    )
    if workspace_id is not None:
        stmt = stmt.where(AuditLogORM.workspace_id == workspace_id)
    logs = (await session.scalars(stmt)).all()
    overrides: Dict[str, Dict[str, Any]] = {}
    for lg in logs:
        if lg.target_id not in overrides:
            overrides[lg.target_id] = {
                "status": lg.decision or "open",
                "updated_at": lg.created_at.isoformat() if lg.created_at else None,
                "updated_by": lg.actor,
                "notes": (lg.details or {}).get("notes"),
            }
    return overrides


async def list_action_center_items(
    session: AsyncSession,
    settings: Settings,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    status_filter: Optional[str] = None,
    as_of_date: Optional[date] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Consolidate deduplicated, evidence-grounded actions across VyaparSetu AI."""
    ref_date = as_of_date or date.today()
    now_iso = datetime.now(timezone.utc).isoformat()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    due_soon_days = thresholds["due_soon_days"]

    overrides = await _load_action_status_overrides(session, workspace_id=workspace_id)
    payables = await get_payables_summary(
        session, settings, as_of_date=ref_date, workspace_id=workspace_id
    )
    vendor_risk = await get_vendor_risk_summary(
        session, settings, as_of_date=ref_date, workspace_id=workspace_id
    )

    app_stmt = select(ApprovalRequestORM).where(ApprovalRequestORM.status == "pending")
    rec_stmt = select(ReconciliationORM)
    inv_stmt = select(InvoiceORM)
    invg_stmt = select(InvestigationReportORM)
    po_stmt = select(PurchaseOrderORM)
    grn_stmt = select(GoodsReceiptORM)
    if workspace_id is not None:
        app_stmt = app_stmt.where(ApprovalRequestORM.workspace_id == workspace_id)
        rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
        invg_stmt = invg_stmt.where(InvestigationReportORM.workspace_id == workspace_id)
        po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
        grn_stmt = grn_stmt.where(GoodsReceiptORM.workspace_id == workspace_id)

    approvals = (await session.scalars(app_stmt)).all()
    reconciliations = (await session.scalars(rec_stmt)).all()
    invoices = (await session.scalars(inv_stmt)).all()
    investigations = (await session.scalars(invg_stmt)).all()
    pos = (await session.scalars(po_stmt)).all()
    grns = (await session.scalars(grn_stmt)).all()

    actions_by_id: Dict[str, Dict[str, Any]] = {}

    def _add_action(
        action_id: str,
        cat: str,
        prio: Literal["critical", "high", "medium", "low"],
        rel_type: str,
        rel_id: str,
        explanation: str,
        evidence_refs: List[str],
        suggested_next_step: str,
        created_ts: Optional[str],
        updated_ts: Optional[str],
    ) -> None:
        if action_id in actions_by_id:
            return
        valid_refs = [r for r in evidence_refs if r]
        if not valid_refs:
            return  # Reject unsupported actions without evidence references
        ov = overrides.get(action_id)
        item_status = ov["status"] if ov else "open"
        actions_by_id[action_id] = {
            "action_id": action_id,
            "category": cat,
            "priority": prio,
            "related_record_type": rel_type,
            "related_record_id": rel_id,
            "explanation": mask_sensitive_text(explanation),
            "evidence_references": sorted(set(valid_refs)),
            "suggested_next_step": suggested_next_step,
            "status": item_status,
            "created_at": created_ts or now_iso,
            "updated_at": (ov["updated_at"] if ov and ov.get("updated_at") else updated_ts) or now_iso,
            "governance": {"human_approval_required": True, "auto_executed": False},
        }

    # 1. Pending Human Approvals
    for apr in approvals:
        _add_action(
            action_id=f"ACT-APPROVAL-{apr.approval_id}",
            cat="pending_approval",
            prio="high",
            rel_type="approval_request",
            rel_id=apr.approval_id,
            explanation=f"Approval request {apr.approval_id} ({apr.action_type}) is awaiting human review for invoice {apr.invoice_id}.",
            evidence_refs=[apr.approval_id, apr.invoice_id, apr.investigation_id or ""],
            suggested_next_step="Review investigation findings and record approval or rejection in /approvals.",
            created_ts=apr.created_at.isoformat() if apr.created_at else None,
            updated_ts=apr.updated_at.isoformat() if apr.updated_at else None,
        )

    # 2. Pending Investigations (flagged/needs_review invoices without an investigation report)
    investigated_inv_ids = {ig.invoice_id for ig in investigations}
    for inv in invoices:
        if (
            inv.status in ("needs_review", "flagged")
            and inv.duplicate_of_invoice_id is None
            and inv.invoice_id not in investigated_inv_ids
        ):
            _add_action(
                action_id=f"ACT-INVESTIGATE-{inv.invoice_id}",
                cat="pending_investigation",
                prio="high",
                rel_type="invoice",
                rel_id=inv.invoice_id,
                explanation=f"Invoice {inv.invoice_number or inv.invoice_id} is marked '{inv.status}' and has not been investigated yet.",
                evidence_refs=[inv.invoice_id],
                suggested_next_step="Run Agentic AI Investigation in /approvals.",
                created_ts=inv.created_at.isoformat() if inv.created_at else None,
                updated_ts=inv.updated_at.isoformat() if inv.updated_at else None,
            )

    # 3. Reconciliation Mismatches
    for rec in reconciliations:
        if rec.status in ("mismatch", "partial_match") and rec.review_status == "pending":
            _add_action(
                action_id=f"ACT-MISMATCH-{rec.reconciliation_id}",
                cat="invoice_mismatch",
                prio="critical" if rec.status == "mismatch" else "high",
                rel_type="reconciliation",
                rel_id=rec.reconciliation_id,
                explanation=f"3-way reconciliation {rec.reconciliation_number} reported '{rec.status}' (score {rec.match_score}).",
                evidence_refs=[rec.reconciliation_id, rec.invoice_id, rec.po_id or ""],
                suggested_next_step="Inspect line-item variance in /reconciliation or trigger AI investigation.",
                created_ts=rec.created_at.isoformat() if rec.created_at else None,
                updated_ts=rec.updated_at.isoformat() if rec.updated_at else None,
            )

    # 4. Missing PO / GRN
    grn_po_ids = {g.po_id for g in grns}
    for inv in invoices:
        if inv.status != "cancelled" and inv.duplicate_of_invoice_id is None and not inv.po_number:
            _add_action(
                action_id=f"ACT-MISSING-PO-{inv.invoice_id}",
                cat="missing_po_grn",
                prio="medium",
                rel_type="invoice",
                rel_id=inv.invoice_id,
                explanation=f"Invoice {inv.invoice_number or inv.invoice_id} has no linked Purchase Order reference.",
                evidence_refs=[inv.invoice_id],
                suggested_next_step="Verify PO reference with vendor or confirm non-PO approval.",
                created_ts=inv.created_at.isoformat() if inv.created_at else None,
                updated_ts=inv.updated_at.isoformat() if inv.updated_at else None,
            )
    for po in pos:
        po_key = po.po_id or po.po_number
        if po.status in ("approved", "open") and po_key not in grn_po_ids:
            _add_action(
                action_id=f"ACT-MISSING-GRN-{po_key}",
                cat="missing_po_grn",
                prio="medium",
                rel_type="purchase_order",
                rel_id=po_key,
                explanation=f"Approved Purchase Order {po.po_number} has no Goods Receipt Note (GRN) recorded yet.",
                evidence_refs=[po_key],
                suggested_next_step="Record Goods Receipt Note when items arrive in /purchase-orders.",
                created_ts=po.created_at.isoformat() if po.created_at else None,
                updated_ts=po.updated_at.isoformat() if po.updated_at else None,
            )

    # 5, 6, 7. Overdue Invoices, Upcoming Payments, and High-Value Payment Alerts
    for row in payables["items"]:
        out_dec = Decimal(row["outstanding_amount"])
        if out_dec <= Decimal("0.00"):
            continue
        days_over = row["days_overdue"]
        if days_over is not None and days_over > 0:
            _add_action(
                action_id=f"ACT-OVERDUE-{row['invoice_id']}",
                cat="overdue_invoice",
                prio="critical",
                rel_type="invoice",
                rel_id=row["invoice_id"],
                explanation=(
                    f"Invoice {row['invoice_number']} is overdue by {days_over} day(s) "
                    f"(outstanding INR {row['outstanding_amount']})."
                ),
                evidence_refs=[row["invoice_id"], row["vendor_id"] or ""],
                suggested_next_step="Review payment readiness in Payment Planner and record verified payment.",
                created_ts=None,
                updated_ts=None,
            )
        elif days_over is not None and -due_soon_days <= days_over <= 0:
            _add_action(
                action_id=f"ACT-UPCOMING-{row['invoice_id']}",
                cat="upcoming_payment",
                prio="medium",
                rel_type="invoice",
                rel_id=row["invoice_id"],
                explanation=(
                    f"Invoice {row['invoice_number']} is due on {row['effective_due_date']} "
                    f"(outstanding INR {row['outstanding_amount']})."
                ),
                evidence_refs=[row["invoice_id"], row["vendor_id"] or ""],
                suggested_next_step="Verify 3-way match and schedule manual payment.",
                created_ts=None,
                updated_ts=None,
            )

        if row["is_high_value"]:
            _add_action(
                action_id=f"ACT-HIGHVAL-{row['invoice_id']}",
                cat="high_value_payment",
                prio="high",
                rel_type="invoice",
                rel_id=row["invoice_id"],
                explanation=(
                    f"High-value payable: Invoice {row['invoice_number']} has INR {row['outstanding_amount']} "
                    f"outstanding (threshold INR {thresholds['high_value_threshold_inr']})."
                ),
                evidence_refs=[row["invoice_id"], row["vendor_id"] or ""],
                suggested_next_step="Perform senior finance sign-off before releasing payment.",
                created_ts=None,
                updated_ts=None,
            )

    # 8. Elevated Vendor Risk Alerts
    for vr in vendor_risk["items"]:
        if vr["risk_band"] == "elevated":
            _add_action(
                action_id=f"ACT-VRISK-{vr['vendor_id']}",
                cat="vendor_risk_alert",
                prio="high",
                rel_type="vendor",
                rel_id=vr["vendor_id"],
                explanation=vr["risk_prediction_summary"],
                evidence_refs=vr["evidence_references"][:10] or [vr["vendor_id"]],
                suggested_next_step="Inspect Vendor Risk History and review open discrepancies.",
                created_ts=None,
                updated_ts=None,
            )

    items = list(actions_by_id.values())
    if category:
        items = [it for it in items if it["category"] == category]
    if priority:
        items = [it for it in items if it["priority"] == priority]
    if status_filter:
        items = [it for it in items if it["status"] == status_filter]

    items.sort(key=lambda x: (PRIORITY_ORDER.get(x["priority"], 9), x["category"], x["action_id"]))
    return {
        "as_of_date": ref_date.isoformat(),
        "count": len(items),
        "items": items,
    }


async def get_action_detail(
    session: AsyncSession,
    settings: Settings,
    action_id: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    res = await list_action_center_items(session, settings, workspace_id=workspace_id)
    match = next((it for it in res["items"] if it["action_id"] == action_id), None)
    if match is None:
        raise LookupError(f"Action '{action_id}' not found.")
    return match


async def update_action_status(
    session: AsyncSession,
    settings: Settings,
    action_id: str,
    new_status: Literal["open", "in_review", "resolved", "dismissed"],
    actor: str,
    notes: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    # Verify action exists
    item = await get_action_detail(session, settings, action_id, workspace_id=workspace_id)
    now = datetime.now(timezone.utc)
    audit = AuditLogORM(
        audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
        workspace_id=workspace_id,
        actor=actor.strip(),
        action=f"action_center_{new_status}",
        target_type="action_center_item",
        target_id=action_id,
        decision=new_status,
        details={
            "category": item["category"],
            "related_record_id": item["related_record_id"],
            "notes": mask_sensitive_text(notes) if notes else None,
            "auto_executed": False,
        },
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    session.add(audit)
    await session.commit()
    return {
        **item,
        "status": new_status,
        "updated_at": now.isoformat(),
        "audit_id": audit.audit_id,
    }
