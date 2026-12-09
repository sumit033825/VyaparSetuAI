import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import (
    AuditLogORM,
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    InvoiceORM,
    PurchaseOrderItemORM,
    PurchaseOrderORM,
    ReconciliationLineItemORM,
    ReconciliationORM,
    VendorORM,
)
from app.models.common import InvoiceStatus
from app.models.reconciliation import (
    ReconciliationLineItemResponse,
    ReconciliationResponse,
    ReconciliationReviewRequest,
    ReconciliationRunRequest,
    ReviewStatus,
)
from app.services.reconciliation_service import run_three_way_reconciliation

router = APIRouter(tags=["reconciliation"])


def _serialize_reconciliation(
    rec: ReconciliationORM, line_items: List[ReconciliationLineItemORM]
) -> dict:
    return ReconciliationResponse(
        reconciliation_id=rec.reconciliation_id,
        reconciliation_number=rec.reconciliation_number,
        invoice_id=rec.invoice_id,
        po_id=rec.po_id,
        vendor_id=rec.vendor_id,
        grn_ids=rec.grn_ids or [],
        status=rec.status,
        review_status=rec.review_status,
        match_score=float(rec.match_score or 0),
        discrepancy_summary=rec.discrepancy_summary or [],
        evidence_snapshot=rec.evidence_snapshot or {},
        reviewed_by=rec.reviewed_by,
        reviewed_at=rec.reviewed_at,
        review_notes=rec.review_notes,
        is_demo_data=rec.is_demo_data,
        data_origin=rec.data_origin,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        line_items=[
            ReconciliationLineItemResponse(
                id=str(li.id),
                reconciliation_id=li.reconciliation_id,
                po_item_id=str(li.po_item_id) if li.po_item_id else None,
                description=li.description,
                hsn_sac=li.hsn_sac,
                ordered_quantity=float(li.ordered_quantity) if li.ordered_quantity is not None else None,
                received_quantity=float(li.received_quantity) if li.received_quantity is not None else None,
                invoiced_quantity=float(li.invoiced_quantity) if li.invoiced_quantity is not None else None,
                po_unit_price=float(li.po_unit_price) if li.po_unit_price is not None else None,
                invoice_unit_price=float(li.invoice_unit_price) if li.invoice_unit_price is not None else None,
                po_taxable_amount=float(li.po_taxable_amount) if li.po_taxable_amount is not None else None,
                invoice_taxable_amount=(
                    float(li.invoice_taxable_amount) if li.invoice_taxable_amount is not None else None
                ),
                status=li.status,
                discrepancies=li.discrepancies or [],
            )
            for li in line_items
        ],
    ).model_dump(mode="json")


def _write_recon_audit(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: str,
    action: str,
    reconciliation_id: str,
    decision: Optional[str] = None,
    details: Optional[dict] = None,
) -> None:
    now = datetime.now(timezone.utc)
    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=workspace_id,
            actor=actor,
            action=action,
            target_type="reconciliation",
            target_id=reconciliation_id,
            decision=decision,
            details=details or {},
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


@router.post("/reconciliation/run", status_code=status.HTTP_201_CREATED)
async def run_reconciliation(
    payload: ReconciliationRunRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Run deterministic 3-way reconciliation (PO <-> GRN <-> Invoice) and persist evidence."""
    invoice = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == payload.invoice_id,
        )
    )
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invoice '{payload.invoice_id}' not found.",
        )

    po_lookup = payload.po_id or invoice.po_number
    po: Optional[PurchaseOrderORM] = None
    if po_lookup:
        po = await session.scalar(
            select(PurchaseOrderORM).where(
                PurchaseOrderORM.workspace_id == ctx.workspace_id,
                or_(
                    PurchaseOrderORM.po_id == po_lookup,
                    PurchaseOrderORM.po_number == po_lookup,
                ),
            )
        )
        if payload.po_id and po is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Purchase order '{payload.po_id}' not found.",
            )

    po_key = (po.po_id or po.po_number) if po else None

    # Prevent duplicate active reconciliation records for the same invoice and PO
    dup_stmt = select(ReconciliationORM).where(
        ReconciliationORM.workspace_id == ctx.workspace_id,
        ReconciliationORM.invoice_id == invoice.invoice_id,
        ReconciliationORM.review_status.in_(
            [ReviewStatus.PENDING.value, ReviewStatus.CONFIRMED.value]
        ),
    )
    if po_key:
        dup_stmt = dup_stmt.where(ReconciliationORM.po_id == po_key)
    else:
        dup_stmt = dup_stmt.where(ReconciliationORM.po_id.is_(None))

    existing_active = await session.scalar(dup_stmt)
    if existing_active is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "duplicate_reconciliation",
                "message": (
                    f"Active reconciliation '{existing_active.reconciliation_id}' already exists "
                    f"for invoice '{invoice.invoice_id}'."
                ),
                "existing_reconciliation_id": existing_active.reconciliation_id,
            },
        )

    po_items: List[PurchaseOrderItemORM] = []
    grns: List[GoodsReceiptORM] = []
    grn_items: List[GoodsReceiptItemORM] = []
    vendor: Optional[VendorORM] = None

    if po is not None:
        po_items = list(
            (
                await session.scalars(
                    select(PurchaseOrderItemORM).where(
                        PurchaseOrderItemORM.workspace_id == ctx.workspace_id,
                        PurchaseOrderItemORM.po_id == po_key,
                    )
                )
            ).all()
        )
        grns = list(
            (
                await session.scalars(
                    select(GoodsReceiptORM).where(
                        GoodsReceiptORM.workspace_id == ctx.workspace_id,
                        GoodsReceiptORM.po_id == po_key,
                    )
                )
            ).all()
        )
        grn_id_list = [g.grn_id for g in grns]
        if grn_id_list:
            grn_items = list(
                (
                    await session.scalars(
                        select(GoodsReceiptItemORM).where(
                            GoodsReceiptItemORM.workspace_id == ctx.workspace_id,
                            GoodsReceiptItemORM.grn_id.in_(grn_id_list),
                        )
                    )
                ).all()
            )
        vendor = await session.scalar(
            select(VendorORM).where(
                VendorORM.workspace_id == ctx.workspace_id,
                VendorORM.vendor_id == po.vendor_id,
            )
        )

    settings = get_settings()
    outcome = run_three_way_reconciliation(
        invoice=invoice,
        po=po,
        po_items=po_items,
        grns=grns,
        grn_items=grn_items,
        vendor=vendor,
        settings=settings,
    )

    now = datetime.now(timezone.utc)
    rec_id = f"REC-{uuid.uuid4().hex[:10].upper()}"
    rec_num = f"RECON-{now.year}-{uuid.uuid4().hex[:6].upper()}"

    rec_orm = ReconciliationORM(
        reconciliation_id=rec_id,
        workspace_id=ctx.workspace_id,
        reconciliation_number=rec_num,
        invoice_id=invoice.invoice_id,
        po_id=outcome.po_id,
        vendor_id=outcome.vendor_id,
        grn_ids=outcome.grn_ids,
        status=outcome.status.value,
        review_status=ReviewStatus.PENDING.value,
        match_score=outcome.match_score,
        discrepancy_summary=outcome.discrepancies,
        evidence_snapshot=outcome.evidence_snapshot,
        is_demo_data=invoice.is_demo_data,
        data_origin=invoice.data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(rec_orm)

    line_orms: List[ReconciliationLineItemORM] = []
    for lc in outcome.line_comparisons:
        li_orm = ReconciliationLineItemORM(
            reconciliation_id=rec_id,
            workspace_id=ctx.workspace_id,
            po_item_id=lc.po_item_id,
            description=lc.description,
            hsn_sac=lc.hsn_sac,
            ordered_quantity=lc.ordered_quantity,
            received_quantity=lc.received_quantity,
            invoiced_quantity=lc.invoiced_quantity,
            po_unit_price=lc.po_unit_price,
            invoice_unit_price=lc.invoice_unit_price,
            po_taxable_amount=lc.po_taxable_amount,
            invoice_taxable_amount=lc.invoice_taxable_amount,
            status=lc.status,
            discrepancies=lc.discrepancies,
            is_demo_data=invoice.is_demo_data,
            data_origin=invoice.data_origin,
            created_at=now,
            updated_at=now,
        )
        session.add(li_orm)
        line_orms.append(li_orm)

    _write_recon_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=payload.actor,
        action="reconciliation_run",
        reconciliation_id=rec_id,
        decision=outcome.status.value,
        details={
            "invoice_id": invoice.invoice_id,
            "po_id": outcome.po_id,
            "match_score": float(outcome.match_score),
            "discrepancy_count": len(outcome.discrepancies),
        },
    )
    await session.commit()
    return _serialize_reconciliation(rec_orm, line_orms)


@router.get("/reconciliation")
async def list_reconciliations(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    review_status: Optional[str] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(ReconciliationORM)
        .where(ReconciliationORM.workspace_id == ctx.workspace_id)
        .order_by(ReconciliationORM.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(ReconciliationORM.status == status_filter)
    if review_status:
        stmt = stmt.where(ReconciliationORM.review_status == review_status)
    if vendor_id:
        stmt = stmt.where(ReconciliationORM.vendor_id == vendor_id)

    rows = (await session.scalars(stmt.offset(offset).limit(limit))).all()
    items = []
    for rec in rows:
        lines = list(
            (
                await session.scalars(
                    select(ReconciliationLineItemORM).where(
                        ReconciliationLineItemORM.workspace_id == ctx.workspace_id,
                        ReconciliationLineItemORM.reconciliation_id == rec.reconciliation_id,
                    )
                )
            ).all()
        )
        items.append(_serialize_reconciliation(rec, lines))

    total = int(
        await session.scalar(
            select(func.count())
            .select_from(ReconciliationORM)
            .where(ReconciliationORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    matched = int(
        await session.scalar(
            select(func.count())
            .select_from(ReconciliationORM)
            .where(
                ReconciliationORM.workspace_id == ctx.workspace_id,
                ReconciliationORM.status == "MATCHED",
            )
        )
        or 0
    )
    mismatched = int(
        await session.scalar(
            select(func.count())
            .select_from(ReconciliationORM)
            .where(
                ReconciliationORM.workspace_id == ctx.workspace_id,
                ReconciliationORM.status.in_(["MISMATCHED", "MISSING_PO", "MISSING_GRN"]),
            )
        )
        or 0
    )
    pending_review = int(
        await session.scalar(
            select(func.count())
            .select_from(ReconciliationORM)
            .where(
                ReconciliationORM.workspace_id == ctx.workspace_id,
                ReconciliationORM.review_status == "PENDING",
            )
        )
        or 0
    )

    return {
        "items": items,
        "count": len(items),
        "summary": {
            "total_reconciliations": total,
            "matched_invoices": matched,
            "mismatched_invoices": mismatched,
            "pending_review": pending_review,
        },
    }


@router.get("/reconciliation/invoice/{invoice_id}")
async def get_reconciliation_for_invoice(
    invoice_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    rec = await session.scalar(
        select(ReconciliationORM)
        .where(
            ReconciliationORM.workspace_id == ctx.workspace_id,
            ReconciliationORM.invoice_id == invoice_id,
        )
        .order_by(ReconciliationORM.created_at.desc())
    )
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No reconciliation found for invoice '{invoice_id}'.",
        )
    lines = list(
        (
            await session.scalars(
                select(ReconciliationLineItemORM).where(
                    ReconciliationLineItemORM.workspace_id == ctx.workspace_id,
                    ReconciliationLineItemORM.reconciliation_id == rec.reconciliation_id,
                )
            )
        ).all()
    )
    return _serialize_reconciliation(rec, lines)


@router.get("/reconciliation/{reconciliation_id}")
async def get_reconciliation_detail(
    reconciliation_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    rec = await session.scalar(
        select(ReconciliationORM).where(
            ReconciliationORM.workspace_id == ctx.workspace_id,
            or_(
                ReconciliationORM.reconciliation_id == reconciliation_id,
                ReconciliationORM.reconciliation_number == reconciliation_id,
            ),
        )
    )
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Reconciliation '{reconciliation_id}' not found.",
        )
    lines = list(
        (
            await session.scalars(
                select(ReconciliationLineItemORM).where(
                    ReconciliationLineItemORM.workspace_id == ctx.workspace_id,
                    ReconciliationLineItemORM.reconciliation_id == rec.reconciliation_id,
                )
            )
        ).all()
    )
    audits = list(
        (
            await session.scalars(
                select(AuditLogORM)
                .where(
                    AuditLogORM.workspace_id == ctx.workspace_id,
                    AuditLogORM.target_type == "reconciliation",
                    AuditLogORM.target_id == rec.reconciliation_id,
                )
                .order_by(AuditLogORM.created_at.desc())
            )
        ).all()
    )
    payload = _serialize_reconciliation(rec, lines)
    payload["audit_history"] = [
        {
            "audit_id": a.audit_id,
            "actor": a.actor,
            "action": a.action,
            "decision": a.decision,
            "details": a.details,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in audits
    ]
    return payload


@router.post("/reconciliation/{reconciliation_id}/confirm")
async def confirm_reconciliation(
    reconciliation_id: str,
    body: ReconciliationReviewRequest = ReconciliationReviewRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Human approval gate: confirms reconciliation without executing payments or emails."""
    rec = await session.scalar(
        select(ReconciliationORM).where(
            ReconciliationORM.workspace_id == ctx.workspace_id,
            ReconciliationORM.reconciliation_id == reconciliation_id,
        )
    )
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Reconciliation '{reconciliation_id}' not found.",
        )
    if rec.review_status == ReviewStatus.REJECTED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejected reconciliations cannot be confirmed.",
        )

    now = datetime.now(timezone.utc)
    rec.review_status = ReviewStatus.CONFIRMED.value
    rec.reviewed_by = body.reviewed_by
    rec.reviewed_at = now
    rec.review_notes = body.notes
    rec.updated_at = now

    invoice = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == rec.invoice_id,
        )
    )
    if invoice is not None:
        invoice.status = InvoiceStatus.APPROVED.value
        invoice.updated_at = now
        if rec.po_id and invoice.total_amount is not None:
            po = await session.scalar(
                select(PurchaseOrderORM).where(
                    PurchaseOrderORM.workspace_id == ctx.workspace_id,
                    PurchaseOrderORM.po_id == rec.po_id,
                )
            )
            if po is not None:
                po.invoiced_amount = Decimal(str(po.invoiced_amount or 0)) + Decimal(
                    str(invoice.total_amount)
                )
                po.remaining_balance = max(
                    Decimal("0.00"), Decimal(str(po.total_amount)) - po.invoiced_amount
                )
                po.updated_at = now

    _write_recon_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=body.reviewed_by,
        action="reconciliation_confirmed",
        reconciliation_id=rec.reconciliation_id,
        decision="CONFIRMED",
        details={"notes": body.notes, "payment_executed": False},
    )
    lines = list(
        (
            await session.scalars(
                select(ReconciliationLineItemORM).where(
                    ReconciliationLineItemORM.workspace_id == ctx.workspace_id,
                    ReconciliationLineItemORM.reconciliation_id == rec.reconciliation_id,
                )
            )
        ).all()
    )
    await session.commit()
    return _serialize_reconciliation(rec, lines)


@router.post("/reconciliation/{reconciliation_id}/reject")
async def reject_reconciliation(
    reconciliation_id: str,
    body: ReconciliationReviewRequest = ReconciliationReviewRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Human rejection gate: marks reconciliation REJECTED and flags invoice."""
    rec = await session.scalar(
        select(ReconciliationORM).where(
            ReconciliationORM.workspace_id == ctx.workspace_id,
            ReconciliationORM.reconciliation_id == reconciliation_id,
        )
    )
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Reconciliation '{reconciliation_id}' not found.",
        )

    now = datetime.now(timezone.utc)
    rec.review_status = ReviewStatus.REJECTED.value
    rec.reviewed_by = body.reviewed_by
    rec.reviewed_at = now
    rec.review_notes = body.notes
    rec.updated_at = now

    invoice = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == rec.invoice_id,
        )
    )
    if invoice is not None:
        invoice.status = InvoiceStatus.REJECTED.value
        invoice.updated_at = now

    _write_recon_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=body.reviewed_by,
        action="reconciliation_rejected",
        reconciliation_id=rec.reconciliation_id,
        decision="REJECTED",
        details={"notes": body.notes},
    )
    lines = list(
        (
            await session.scalars(
                select(ReconciliationLineItemORM).where(
                    ReconciliationLineItemORM.workspace_id == ctx.workspace_id,
                    ReconciliationLineItemORM.reconciliation_id == rec.reconciliation_id,
                )
            )
        ).all()
    )
    await session.commit()
    return _serialize_reconciliation(rec, lines)
