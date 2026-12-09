import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.database import get_db_session
from app.db.models import AuditLogORM, InvoiceORM, PurchaseOrderORM, VendorORM
from app.models.invoice import Invoice
from app.models.purchase_order import PurchaseOrder
from app.models.vendor import (
    Vendor,
    VendorCreateRequest,
    VendorDetailResponse,
    VendorPerformanceStats,
    VendorUpdateRequest,
)

router = APIRouter(tags=["vendors"])


def _write_vendor_audit(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: str,
    action: str,
    vendor_id: str,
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
            target_type="vendor",
            target_id=vendor_id,
            decision=decision,
            details=details or {},
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


async def _find_vendor(
    vendor_id: str,
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> VendorORM:
    vendor = await session.scalar(
        select(VendorORM).where(
            VendorORM.vendor_id == vendor_id,
            VendorORM.workspace_id == workspace_id,
        )
    )
    if vendor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Vendor '{vendor_id}' not found.",
        )
    return vendor


@router.post("/vendors", status_code=status.HTTP_201_CREATED)
async def create_vendor(
    payload: VendorCreateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Create a new vendor with GSTIN checksum & duplicate GSTIN prevention."""
    existing_gstin = await session.scalar(
        select(VendorORM.vendor_id).where(
            VendorORM.workspace_id == ctx.workspace_id,
            VendorORM.gstin == payload.gstin,
        )
    )
    if existing_gstin:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Vendor with GSTIN '{payload.gstin}' already exists (ID: '{existing_gstin}').",
        )

    state_code = payload.state_code or payload.gstin[:2]
    if state_code != payload.gstin[:2]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"State code '{state_code}' does not match GSTIN prefix '{payload.gstin[:2]}'.",
        )

    now = datetime.now(timezone.utc)
    vendor_id = f"VND-{uuid.uuid4().hex[:8].upper()}"

    vendor_orm = VendorORM(
        vendor_id=vendor_id,
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        gstin=payload.gstin,
        state_code=state_code,
        email=payload.email,
        phone=payload.phone,
        pan=payload.pan,
        address=payload.address,
        payment_terms_days=payload.payment_terms_days,
        is_active=True,
        category=payload.category.strip(),
        gst_live_verification_status="unavailable",
        risk_score=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    session.add(vendor_orm)
    _write_vendor_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action="vendor_created",
        vendor_id=vendor_id,
        decision="ACTIVE",
        details={"gstin": vendor_orm.gstin, "name": vendor_orm.name},
    )
    await session.commit()
    return Vendor.model_validate(vendor_orm, from_attributes=True).model_dump(mode="json")


@router.get("/vendors")
async def list_vendors(
    search: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    category: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(VendorORM)
        .where(VendorORM.workspace_id == ctx.workspace_id)
        .order_by(VendorORM.created_at.desc())
    )
    if is_active is not None:
        stmt = stmt.where(VendorORM.is_active.is_(is_active))
    if category and category.strip():
        stmt = stmt.where(VendorORM.category.ilike(category.strip()))
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                VendorORM.name.ilike(term),
                VendorORM.gstin.ilike(term),
                VendorORM.category.ilike(term),
            )
        )

    rows = (await session.scalars(stmt.offset(offset).limit(limit))).all()
    items = [Vendor.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]

    total_vendors = int(
        await session.scalar(
            select(func.count())
            .select_from(VendorORM)
            .where(VendorORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    active_count = int(
        await session.scalar(
            select(func.count())
            .select_from(VendorORM)
            .where(
                VendorORM.workspace_id == ctx.workspace_id,
                VendorORM.is_active.is_(True),
            )
        )
        or 0
    )

    return {
        "items": items,
        "count": len(items),
        "summary": {
            "total_vendors": total_vendors,
            "active_vendors": active_count,
            "inactive_vendors": max(0, total_vendors - active_count),
        },
    }


@router.get("/vendors/{vendor_id}")
async def get_vendor_detail(
    vendor_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    vendor = await _find_vendor(vendor_id, session, ctx.workspace_id)

    po_count = int(
        await session.scalar(
            select(func.count())
            .select_from(PurchaseOrderORM)
            .where(
                PurchaseOrderORM.workspace_id == ctx.workspace_id,
                PurchaseOrderORM.vendor_id == vendor_id,
            )
        )
        or 0
    )
    po_value = float(
        await session.scalar(
            select(func.coalesce(func.sum(PurchaseOrderORM.total_amount), 0)).where(
                PurchaseOrderORM.workspace_id == ctx.workspace_id,
                PurchaseOrderORM.vendor_id == vendor_id,
            )
        )
        or 0.0
    )
    inv_count = int(
        await session.scalar(
            select(func.count())
            .select_from(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.vendor_id == vendor_id,
            )
        )
        or 0
    )
    inv_value = float(
        await session.scalar(
            select(func.coalesce(func.sum(InvoiceORM.total_amount), 0)).where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.vendor_id == vendor_id,
            )
        )
        or 0.0
    )
    flagged_inv = int(
        await session.scalar(
            select(func.count())
            .select_from(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.vendor_id == vendor_id,
                InvoiceORM.status.in_(["flagged", "needs_review", "pending_approval"]),
            )
        )
        or 0
    )
    validated_inv = int(
        await session.scalar(
            select(func.count())
            .select_from(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.vendor_id == vendor_id,
                InvoiceORM.status.in_(["validated", "approved"]),
            )
        )
        or 0
    )

    base = Vendor.model_validate(vendor, from_attributes=True).model_dump(mode="json")
    stats = VendorPerformanceStats(
        total_purchase_orders=po_count,
        total_po_value_inr=round(po_value, 2),
        total_invoices=inv_count,
        total_invoiced_value_inr=round(inv_value, 2),
        flagged_or_review_invoices=flagged_inv,
        validated_invoices=validated_inv,
    )
    base["stats"] = stats.model_dump()
    return VendorDetailResponse(**base).model_dump(mode="json")


@router.put("/vendors/{vendor_id}")
async def update_vendor(
    vendor_id: str,
    payload: VendorUpdateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    vendor = await _find_vendor(vendor_id, session, ctx.workspace_id)

    if payload.gstin is not None and payload.gstin != vendor.gstin:
        conflict_id = await session.scalar(
            select(VendorORM.vendor_id).where(
                VendorORM.workspace_id == ctx.workspace_id,
                VendorORM.gstin == payload.gstin,
                VendorORM.vendor_id != vendor_id,
            )
        )
        if conflict_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"GSTIN '{payload.gstin}' is already assigned to vendor '{conflict_id}'.",
            )
        vendor.gstin = payload.gstin
        vendor.state_code = payload.gstin[:2]

    if payload.name is not None:
        vendor.name = payload.name.strip()
    if payload.email is not None:
        vendor.email = payload.email
    if payload.phone is not None:
        vendor.phone = payload.phone
    if payload.pan is not None:
        vendor.pan = payload.pan
    if payload.address is not None:
        vendor.address = payload.address
    if payload.category is not None:
        vendor.category = payload.category.strip()
    if payload.payment_terms_days is not None:
        vendor.payment_terms_days = payload.payment_terms_days

    vendor.updated_at = datetime.now(timezone.utc)
    _write_vendor_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action="vendor_updated",
        vendor_id=vendor_id,
        details={"name": vendor.name, "gstin": vendor.gstin},
    )
    await session.commit()
    return Vendor.model_validate(vendor, from_attributes=True).model_dump(mode="json")


@router.post("/vendors/{vendor_id}/toggle-active")
async def toggle_vendor_active(
    vendor_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    vendor = await _find_vendor(vendor_id, session, ctx.workspace_id)
    vendor.is_active = not bool(vendor.is_active)
    vendor.updated_at = datetime.now(timezone.utc)
    action = "vendor_activated" if vendor.is_active else "vendor_deactivated"

    _write_vendor_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action=action,
        vendor_id=vendor_id,
        decision="ACTIVE" if vendor.is_active else "INACTIVE",
    )
    await session.commit()
    return Vendor.model_validate(vendor, from_attributes=True).model_dump(mode="json")


@router.get("/vendors/{vendor_id}/purchase-orders")
async def list_vendor_purchase_orders(
    vendor_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    vendor = await _find_vendor(vendor_id, session, ctx.workspace_id)
    rows = (
        await session.scalars(
            select(PurchaseOrderORM)
            .where(
                PurchaseOrderORM.workspace_id == ctx.workspace_id,
                PurchaseOrderORM.vendor_id == vendor_id,
            )
            .order_by(PurchaseOrderORM.created_at.desc())
        )
    ).all()
    items = [
        PurchaseOrder.model_validate(r, from_attributes=True).model_dump(mode="json")
        for r in rows
    ]
    return {"vendor_id": vendor_id, "vendor_name": vendor.name, "items": items, "count": len(items)}


@router.get("/vendors/{vendor_id}/invoices")
async def list_vendor_invoices(
    vendor_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    vendor = await _find_vendor(vendor_id, session, ctx.workspace_id)
    rows = (
        await session.scalars(
            select(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                or_(
                    InvoiceORM.vendor_id == vendor_id,
                    InvoiceORM.vendor_gstin == vendor.gstin,
                ),
            )
            .order_by(InvoiceORM.created_at.desc())
        )
    ).all()
    items = [Invoice.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]
    return {"vendor_id": vendor_id, "vendor_name": vendor.name, "items": items, "count": len(items)}
