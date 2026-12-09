import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import AuditLogORM, PurchaseOrderItemORM, PurchaseOrderORM, VendorORM
from app.models.common import POStatus
from app.models.purchase_order import (
    POActionRequest,
    POCreateRequest,
    POUpdateRequest,
    PurchaseOrder,
)
from app.services.po_service import (
    build_status_history_entry,
    calculate_po_totals,
    validate_po_transition,
)
from app.services.upload_service import detect_magic_type, sanitize_filename

router = APIRouter(tags=["purchase_orders"])


async def _find_po(
    po_id_or_number: str,
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> PurchaseOrderORM:
    row = await session.scalar(
        select(PurchaseOrderORM).where(
            PurchaseOrderORM.workspace_id == workspace_id,
            or_(
                PurchaseOrderORM.po_id == po_id_or_number,
                PurchaseOrderORM.po_number == po_id_or_number,
            ),
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Purchase order '{po_id_or_number}' not found.",
        )
    return row


def _write_po_audit(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: str,
    action: str,
    po_id: str,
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
            target_type="purchase_order",
            target_id=po_id,
            decision=decision,
            details=details or {},
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


def _replace_po_items(
    session: AsyncSession,
    po_id: str,
    workspace_id: uuid.UUID,
    computed_items: list,
    now: datetime,
) -> None:
    for item in computed_items:
        session.add(
            PurchaseOrderItemORM(
                po_id=po_id,
                workspace_id=workspace_id,
                sku=item.get("sku"),
                description=item["description"],
                hsn_sac=item.get("hsn_sac"),
                quantity=Decimal(str(item["quantity"])),
                unit=item.get("unit", "PCS"),
                unit_price=Decimal(str(item["unit_price"])),
                discount=Decimal(str(item.get("discount", 0.0))),
                gst_rate=Decimal(str(item.get("gst_rate", 18.0))),
                tax_amount=Decimal(str(item.get("tax_amount", 0.0))),
                line_total=Decimal(str(item.get("line_total", 0.0))),
                received_quantity=Decimal(str(item.get("received_quantity", 0.0))),
                invoiced_quantity=Decimal(str(item.get("invoiced_quantity", 0.0))),
                is_demo_data=False,
                data_origin="operational",
                created_at=now,
                updated_at=now,
            )
        )


@router.get("/purchase-orders/summary")
async def get_purchase_orders_summary(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Return PO counts by status and total PO value."""
    total_pos = int(
        await session.scalar(
            select(func.count())
            .select_from(PurchaseOrderORM)
            .where(PurchaseOrderORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    total_value = float(
        await session.scalar(
            select(func.coalesce(func.sum(PurchaseOrderORM.total_amount), 0)).where(
                PurchaseOrderORM.workspace_id == ctx.workspace_id
            )
        )
        or 0.0
    )

    stmt = (
        select(
            PurchaseOrderORM.status,
            func.count().label("count"),
            func.coalesce(func.sum(PurchaseOrderORM.total_amount), 0).label("value"),
        )
        .where(PurchaseOrderORM.workspace_id == ctx.workspace_id)
        .group_by(PurchaseOrderORM.status)
    )
    result = await session.execute(stmt)

    by_status = {}
    for status_name, count_val, value_val in result.all():
        by_status[status_name] = {
            "count": int(count_val or 0),
            "total_value": round(float(value_val or 0.0), 2),
        }

    return {
        "total_purchase_orders": total_pos,
        "total_po_value_inr": round(total_value, 2),
        "draft_count": by_status.get("DRAFT", {}).get("count", 0),
        "pending_approval_count": by_status.get("PENDING_APPROVAL", {}).get("count", 0),
        "approved_count": by_status.get("APPROVED", {}).get("count", 0)
        + by_status.get("open", {}).get("count", 0),
        "partially_received_count": by_status.get("PARTIALLY_RECEIVED", {}).get("count", 0),
        "completed_count": by_status.get("COMPLETED", {}).get("count", 0),
        "cancelled_count": by_status.get("CANCELLED", {}).get("count", 0),
        "by_status": by_status,
    }


@router.post("/purchase-orders", status_code=status.HTTP_201_CREATED)
async def create_purchase_order(
    payload: POCreateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Create a new DRAFT purchase order linked to an existing vendor."""
    existing_po = await session.scalar(
        select(PurchaseOrderORM.po_number).where(
            PurchaseOrderORM.workspace_id == ctx.workspace_id,
            PurchaseOrderORM.po_number == payload.po_number,
        )
    )
    if existing_po:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Purchase order number '{payload.po_number}' already exists.",
        )

    vendor = await session.scalar(
        select(VendorORM).where(
            VendorORM.workspace_id == ctx.workspace_id,
            VendorORM.vendor_id == payload.vendor_id,
        )
    )
    if vendor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Vendor '{payload.vendor_id}' not found. Select an existing vendor.",
        )

    totals = calculate_po_totals(
        line_items=payload.line_items,
        vendor_state_code=vendor.state_code,
        buyer_state_code=payload.buyer_state_code,
    )

    now = datetime.now(timezone.utc)
    po_id = f"PO-{uuid.uuid4().hex[:10].upper()}"
    history = [build_status_history_entry(None, POStatus.DRAFT.value, "demo_user", "Created draft PO")]

    po_orm = PurchaseOrderORM(
        po_id=po_id,
        workspace_id=ctx.workspace_id,
        po_number=payload.po_number.strip(),
        vendor_id=vendor.vendor_id,
        vendor_name=vendor.name,
        vendor_gstin=vendor.gstin,
        buyer_state_code=payload.buyer_state_code,
        issue_date=payload.issue_date,
        expected_delivery_date=payload.expected_delivery_date,
        currency=payload.currency,
        billing_address=payload.billing_address,
        shipping_address=payload.shipping_address,
        line_items=totals.computed_items,
        subtotal=totals.subtotal,
        discount_total=totals.discount_total,
        taxable_amount=totals.taxable_amount,
        cgst_total=totals.cgst_total,
        sgst_total=totals.sgst_total,
        igst_total=totals.igst_total,
        tax_amount=totals.tax_amount,
        total_amount=totals.total_amount,
        notes=payload.notes,
        status=POStatus.DRAFT.value,
        status_history=history,
        invoiced_amount=Decimal("0.00"),
        remaining_balance=totals.total_amount,
        received_quantity_total=Decimal("0.00"),
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    session.add(po_orm)
    await session.flush()
    _replace_po_items(session, po_id, ctx.workspace_id, totals.computed_items, now)
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action="po_created",
        po_id=po_id,
        decision="DRAFT",
        details={"po_number": po_orm.po_number, "vendor_id": vendor.vendor_id},
    )

    await session.commit()
    return PurchaseOrder.model_validate(po_orm, from_attributes=True).model_dump(mode="json")


@router.get("/purchase-orders")
async def list_purchase_orders(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    vendor_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(PurchaseOrderORM)
        .where(PurchaseOrderORM.workspace_id == ctx.workspace_id)
        .order_by(PurchaseOrderORM.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(PurchaseOrderORM.status == status_filter)
    if vendor_id:
        stmt = stmt.where(PurchaseOrderORM.vendor_id == vendor_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                PurchaseOrderORM.po_number.ilike(term),
                PurchaseOrderORM.vendor_name.ilike(term),
            )
        )

    rows = (await session.scalars(stmt.offset(offset).limit(limit))).all()
    items = [
        PurchaseOrder.model_validate(r, from_attributes=True).model_dump(mode="json")
        for r in rows
    ]
    return {"items": items, "count": len(items)}


@router.get("/purchase-orders/{po_id}")
async def get_purchase_order_detail(
    po_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await _find_po(po_id, session, ctx.workspace_id)
    po_key = row.po_id or row.po_number
    item_rows = list(
        (
            await session.scalars(
                select(PurchaseOrderItemORM).where(
                    PurchaseOrderItemORM.workspace_id == ctx.workspace_id,
                    PurchaseOrderItemORM.po_id == po_key,
                )
            )
        ).all()
    )
    # Materialize purchase_order_items lazily for legacy Phase 1 seeded POs if needed
    if not item_rows and row.line_items:
        now = datetime.now(timezone.utc)
        for li in row.line_items:
            qty = Decimal(str(li.get("quantity", 1)))
            price = Decimal(str(li.get("unit_price", 0)))
            rate = Decimal(str(li.get("gst_rate", 18)))
            tax = (qty * price * rate / Decimal("100")).quantize(Decimal("0.01"))
            new_item = PurchaseOrderItemORM(
                po_id=po_key,
                workspace_id=ctx.workspace_id,
                sku=li.get("sku"),
                description=li.get("description", "Item"),
                hsn_sac=li.get("hsn_sac"),
                quantity=qty,
                unit=li.get("unit", "PCS"),
                unit_price=price,
                discount=Decimal(str(li.get("discount", 0))),
                gst_rate=rate,
                tax_amount=tax,
                line_total=(qty * price + tax).quantize(Decimal("0.01")),
                received_quantity=Decimal(str(li.get("received_quantity", 0))),
                invoiced_quantity=Decimal(str(li.get("invoiced_quantity", 0))),
                is_demo_data=row.is_demo_data,
                data_origin=row.data_origin,
                created_at=now,
                updated_at=now,
            )
            session.add(new_item)
            item_rows.append(new_item)
        await session.commit()

    data = PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")
    data["po_items"] = [
        {
            "id": str(it.id),
            "description": it.description,
            "hsn_sac": it.hsn_sac,
            "quantity": float(it.quantity),
            "unit": it.unit,
            "received_quantity": float(it.received_quantity or 0),
            "remaining_quantity": float(Decimal(str(it.quantity)) - Decimal(str(it.received_quantity or 0))),
        }
        for it in item_rows
    ]
    return data


@router.put("/purchase-orders/{po_id}")
async def update_draft_purchase_order(
    po_id: str,
    payload: POUpdateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Edit a DRAFT purchase order. Non-draft or cancelled POs cannot be edited."""
    row = await _find_po(po_id, session, ctx.workspace_id)
    if row.status != POStatus.DRAFT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only DRAFT purchase orders can be edited (current status: '{row.status}').",
        )

    vendor = await session.scalar(
        select(VendorORM).where(
            VendorORM.workspace_id == ctx.workspace_id,
            VendorORM.vendor_id == row.vendor_id,
        )
    )
    vendor_state = vendor.state_code if vendor else row.vendor_gstin[:2]

    if payload.expected_delivery_date is not None:
        row.expected_delivery_date = payload.expected_delivery_date
    if payload.buyer_state_code is not None:
        row.buyer_state_code = payload.buyer_state_code
    if payload.billing_address is not None:
        row.billing_address = payload.billing_address
    if payload.shipping_address is not None:
        row.shipping_address = payload.shipping_address
    if payload.notes is not None:
        row.notes = payload.notes

    now = datetime.now(timezone.utc)
    if payload.line_items is not None:
        totals = calculate_po_totals(
            line_items=payload.line_items,
            vendor_state_code=vendor_state,
            buyer_state_code=row.buyer_state_code,
        )
        row.line_items = totals.computed_items
        row.subtotal = totals.subtotal
        row.discount_total = totals.discount_total
        row.taxable_amount = totals.taxable_amount
        row.cgst_total = totals.cgst_total
        row.sgst_total = totals.sgst_total
        row.igst_total = totals.igst_total
        row.tax_amount = totals.tax_amount
        row.total_amount = totals.total_amount
        row.remaining_balance = totals.total_amount

        existing_items = (
            await session.scalars(
                select(PurchaseOrderItemORM).where(
                    PurchaseOrderItemORM.workspace_id == ctx.workspace_id,
                    PurchaseOrderItemORM.po_id == (row.po_id or row.po_number),
                )
            )
        ).all()
        for item_orm in existing_items:
            await session.delete(item_orm)
        await session.flush()
        _replace_po_items(
            session, row.po_id or row.po_number, ctx.workspace_id, totals.computed_items, now
        )

    row.updated_at = now
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action="po_updated",
        po_id=row.po_id or row.po_number,
        decision="DRAFT",
    )
    await session.commit()
    return PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.post("/purchase-orders/{po_id}/submit")
async def submit_purchase_order(
    po_id: str,
    body: POActionRequest = POActionRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await _find_po(po_id, session, ctx.workspace_id)
    validate_po_transition(row.status, POStatus.PENDING_APPROVAL)

    prev = row.status
    row.status = POStatus.PENDING_APPROVAL.value
    row.status_history = list(row.status_history or []) + [
        build_status_history_entry(prev, row.status, body.actor, body.notes)
    ]
    row.updated_at = datetime.now(timezone.utc)
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=body.actor,
        action="po_submitted",
        po_id=row.po_id or row.po_number,
        decision=row.status,
        details={"notes": body.notes},
    )
    await session.commit()
    return PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.post("/purchase-orders/{po_id}/approve")
async def approve_purchase_order(
    po_id: str,
    body: POActionRequest = POActionRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Approve a PENDING_APPROVAL PO (explicitly marked demo-mode until RBAC is added)."""
    row = await _find_po(po_id, session, ctx.workspace_id)
    validate_po_transition(row.status, POStatus.APPROVED)

    prev = row.status
    row.status = POStatus.APPROVED.value
    row.status_history = list(row.status_history or []) + [
        build_status_history_entry(
            prev,
            row.status,
            body.actor,
            body.notes or "Approved in demo mode (RBAC not yet enabled)",
        )
    ]
    row.updated_at = datetime.now(timezone.utc)
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=body.actor,
        action="po_approved",
        po_id=row.po_id or row.po_number,
        decision=row.status,
        details={"auth_mode": "demo_mode_no_auth", "notes": body.notes},
    )
    await session.commit()
    res = PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")
    res["auth_mode"] = "demo_mode_no_auth"
    return res


@router.post("/purchase-orders/{po_id}/cancel")
async def cancel_purchase_order(
    po_id: str,
    body: POActionRequest = POActionRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await _find_po(po_id, session, ctx.workspace_id)
    validate_po_transition(row.status, POStatus.CANCELLED)

    prev = row.status
    row.status = POStatus.CANCELLED.value
    row.status_history = list(row.status_history or []) + [
        build_status_history_entry(prev, row.status, body.actor, body.notes)
    ]
    row.updated_at = datetime.now(timezone.utc)
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=body.actor,
        action="po_cancelled",
        po_id=row.po_id or row.po_number,
        decision=row.status,
        details={"notes": body.notes},
    )
    await session.commit()
    return PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.post("/purchase-orders/{po_id}/attachment")
async def upload_po_attachment(
    po_id: str,
    file: UploadFile = File(...),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Upload a supporting PDF document (max 10 MB) for an existing PO."""
    row = await _find_po(po_id, session, ctx.workspace_id)
    settings = get_settings()
    safe_name = sanitize_filename(file.filename)
    if Path(safe_name).suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Supporting PO document must be a PDF file.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded PDF is empty.")
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )
    if detect_magic_type(content) != ".pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match a valid PDF signature.",
        )

    upload_dir = settings.resolve_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"po_{uuid.uuid4().hex}.pdf"
    stored_path = (upload_dir / stored_filename).resolve()
    if stored_path.parent != upload_dir:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")

    stored_path.write_bytes(content)
    row.attachment_filename = safe_name
    row.attachment_stored_filename = stored_filename
    row.updated_at = datetime.now(timezone.utc)
    _write_po_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor=ctx.user.email,
        action="po_attachment_uploaded",
        po_id=row.po_id or row.po_number,
        details={"filename": safe_name},
    )
    await session.commit()
    return PurchaseOrder.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.get("/purchase-orders/{po_id}/attachment")
async def download_po_attachment(
    po_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await _find_po(po_id, session, ctx.workspace_id)
    if not row.attachment_stored_filename:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No attachment uploaded.")

    settings = get_settings()
    upload_dir = settings.resolve_upload_dir()
    file_path = (upload_dir / row.attachment_stored_filename).resolve()
    if file_path.parent != upload_dir or not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment file missing.")

    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=row.attachment_filename or f"{row.po_number}.pdf",
    )
