import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.database import get_db_session
from app.db.models import (
    AuditLogORM,
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    PurchaseOrderItemORM,
    PurchaseOrderORM,
)
from app.models.common import POStatus
from app.models.goods_receipt import GRNCreateRequest, GRNItemResponse, GoodsReceipt
from app.services.po_service import build_status_history_entry

router = APIRouter(tags=["goods_receipts"])

ELIGIBLE_GRN_PO_STATUSES = {
    POStatus.APPROVED.value,
    POStatus.SENT_TO_VENDOR.value,
    POStatus.PARTIALLY_RECEIVED.value,
    "open",
}


def _serialize_grn(grn: GoodsReceiptORM, items: List[GoodsReceiptItemORM]) -> dict:
    return GoodsReceipt(
        grn_id=grn.grn_id,
        grn_number=grn.grn_number,
        po_id=grn.po_id,
        vendor_id=grn.vendor_id,
        receipt_date=grn.receipt_date,
        received_by=grn.received_by,
        status=grn.status,
        notes=grn.notes,
        is_demo_data=grn.is_demo_data,
        data_origin=grn.data_origin,
        created_at=grn.created_at,
        updated_at=grn.updated_at,
        items=[
            GRNItemResponse(
                id=str(it.id),
                grn_id=it.grn_id,
                po_item_id=str(it.po_item_id),
                description=it.description,
                ordered_quantity=float(it.ordered_quantity),
                received_quantity=float(it.received_quantity),
            )
            for it in items
        ],
    ).model_dump(mode="json")


@router.post("/goods-receipts", status_code=status.HTTP_201_CREATED)
async def create_goods_receipt(
    payload: GRNCreateRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Record a partial or full Goods Receipt Note (GRN) against an eligible PO.
    Uses SELECT ... FOR UPDATE to prevent concurrent over-receipt.
    """
    po = await session.scalar(
        select(PurchaseOrderORM)
        .where(
            PurchaseOrderORM.workspace_id == ctx.workspace_id,
            or_(
                PurchaseOrderORM.po_id == payload.po_id,
                PurchaseOrderORM.po_number == payload.po_id,
            ),
        )
        .with_for_update()
    )
    if po is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Purchase order '{payload.po_id}' not found.",
        )

    if po.status not in ELIGIBLE_GRN_PO_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Purchase order '{po.po_number}' with status '{po.status}' is not eligible for goods receipt. "
                "PO must be APPROVED, SENT_TO_VENDOR, or PARTIALLY_RECEIVED."
            ),
        )

    if payload.vendor_id != po.vendor_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Vendor mismatch: GRN vendor '{payload.vendor_id}' does not match "
                f"PO vendor '{po.vendor_id}'."
            ),
        )

    po_key = po.po_id or po.po_number
    po_items = list(
        (
            await session.scalars(
                select(PurchaseOrderItemORM)
                .where(
                    PurchaseOrderItemORM.workspace_id == ctx.workspace_id,
                    PurchaseOrderItemORM.po_id == po_key,
                )
                .with_for_update()
            )
        ).all()
    )
    if not po_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Purchase order '{po.po_number}' has no line items to receive.",
        )

    items_by_id: Dict[str, PurchaseOrderItemORM] = {str(it.id): it for it in po_items}

    grn_number = (
        payload.grn_number.strip()
        if payload.grn_number and payload.grn_number.strip()
        else f"GRN-{datetime.now(timezone.utc).year}-{uuid.uuid4().hex[:6].upper()}"
    )
    existing_grn = await session.scalar(
        select(GoodsReceiptORM.grn_id).where(
            GoodsReceiptORM.workspace_id == ctx.workspace_id,
            GoodsReceiptORM.grn_number == grn_number,
        )
    )
    if existing_grn:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"GRN number '{grn_number}' already exists.",
        )

    seen_item_ids = set()
    now = datetime.now(timezone.utc)
    grn_id = f"GRN-{uuid.uuid4().hex[:10].upper()}"
    created_items: List[GoodsReceiptItemORM] = []

    for req_item in payload.items:
        if req_item.po_item_id in seen_item_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate line item '{req_item.po_item_id}' in GRN request.",
            )
        seen_item_ids.add(req_item.po_item_id)

        po_item = items_by_id.get(req_item.po_item_id)
        if po_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"PO line item '{req_item.po_item_id}' not found on PO '{po.po_number}'.",
            )

        qty_to_receive = Decimal(str(req_item.received_quantity))
        if qty_to_receive <= Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Received quantity must be greater than 0.",
            )

        ordered_qty = Decimal(str(po_item.quantity))
        already_received = Decimal(str(po_item.received_quantity or 0))
        remaining_qty = ordered_qty - already_received

        if qty_to_receive > remaining_qty:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Over-receipt rejected for '{po_item.description}': "
                    f"requested {qty_to_receive}, remaining {remaining_qty} "
                    f"(ordered {ordered_qty}, already received {already_received})."
                ),
            )

        po_item.received_quantity = already_received + qty_to_receive
        po_item.updated_at = now

        created_items.append(
            GoodsReceiptItemORM(
                grn_id=grn_id,
                workspace_id=ctx.workspace_id,
                po_item_id=po_item.id,
                description=po_item.description,
                ordered_quantity=ordered_qty,
                received_quantity=qty_to_receive,
                is_demo_data=False,
                data_origin="operational",
                created_at=now,
                updated_at=now,
            )
        )

    # Check if all PO line items are now fully received
    all_fully_received = all(
        Decimal(str(it.received_quantity or 0)) >= Decimal(str(it.quantity)) for it in po_items
    )
    grn_status = "FULL" if all_fully_received else "PARTIAL"
    new_po_status = POStatus.COMPLETED.value if all_fully_received else POStatus.PARTIALLY_RECEIVED.value

    grn_orm = GoodsReceiptORM(
        grn_id=grn_id,
        workspace_id=ctx.workspace_id,
        grn_number=grn_number,
        po_id=po_key,
        vendor_id=po.vendor_id,
        receipt_date=payload.receipt_date,
        received_by=payload.received_by.strip(),
        status=grn_status,
        notes=payload.notes,
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    session.add(grn_orm)
    for item_orm in created_items:
        session.add(item_orm)

    # Sync PO aggregate received quantity, JSONB line items, and status
    total_received = sum((Decimal(str(it.received_quantity or 0)) for it in po_items), Decimal("0.00"))
    po.received_quantity_total = total_received

    recv_by_desc = {it.description: float(it.received_quantity or 0) for it in po_items}
    updated_json_items = []
    for li in list(po.line_items or []):
        li_copy = dict(li)
        if li_copy.get("description") in recv_by_desc:
            li_copy["received_quantity"] = recv_by_desc[li_copy["description"]]
        updated_json_items.append(li_copy)
    po.line_items = updated_json_items

    prev_status = po.status
    if prev_status != new_po_status:
        po.status = new_po_status
        po.status_history = list(po.status_history or []) + [
            build_status_history_entry(
                prev_status,
                new_po_status,
                payload.received_by.strip(),
                f"GRN {grn_number} ({grn_status})",
            )
        ]
    po.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=ctx.workspace_id,
            actor=payload.received_by.strip(),
            action="grn_created",
            target_type="goods_receipt",
            target_id=grn_id,
            decision=grn_status,
            details={
                "grn_number": grn_number,
                "po_id": po_key,
                "po_status": po.status,
                "items_count": len(created_items),
            },
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )

    await session.commit()
    return _serialize_grn(grn_orm, created_items)


@router.get("/goods-receipts")
async def list_goods_receipts(
    po_id: Optional[str] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(GoodsReceiptORM)
        .where(GoodsReceiptORM.workspace_id == ctx.workspace_id)
        .order_by(GoodsReceiptORM.created_at.desc())
    )
    if po_id:
        stmt = stmt.where(GoodsReceiptORM.po_id == po_id)
    if vendor_id:
        stmt = stmt.where(GoodsReceiptORM.vendor_id == vendor_id)
    rows = (await session.scalars(stmt.limit(limit))).all()

    results = []
    for grn in rows:
        items = list(
            (
                await session.scalars(
                    select(GoodsReceiptItemORM).where(
                        GoodsReceiptItemORM.workspace_id == ctx.workspace_id,
                        GoodsReceiptItemORM.grn_id == grn.grn_id,
                    )
                )
            ).all()
        )
        results.append(_serialize_grn(grn, items))
    return {"items": results, "count": len(results)}


@router.get("/goods-receipts/{grn_id}")
async def get_goods_receipt_detail(
    grn_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    grn = await session.scalar(
        select(GoodsReceiptORM).where(
            GoodsReceiptORM.workspace_id == ctx.workspace_id,
            or_(GoodsReceiptORM.grn_id == grn_id, GoodsReceiptORM.grn_number == grn_id),
        )
    )
    if grn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Goods receipt '{grn_id}' not found.",
        )
    items = list(
        (
            await session.scalars(
                select(GoodsReceiptItemORM).where(
                    GoodsReceiptItemORM.workspace_id == ctx.workspace_id,
                    GoodsReceiptItemORM.grn_id == grn.grn_id,
                )
            )
        ).all()
    )
    return _serialize_grn(grn, items)


@router.get("/purchase-orders/{po_id}/goods-receipts")
async def list_po_goods_receipts(
    po_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    po = await session.scalar(
        select(PurchaseOrderORM).where(
            PurchaseOrderORM.workspace_id == ctx.workspace_id,
            or_(PurchaseOrderORM.po_id == po_id, PurchaseOrderORM.po_number == po_id),
        )
    )
    if po is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Purchase order '{po_id}' not found.",
        )
    po_key = po.po_id or po.po_number
    rows = (
        await session.scalars(
            select(GoodsReceiptORM)
            .where(
                GoodsReceiptORM.workspace_id == ctx.workspace_id,
                GoodsReceiptORM.po_id == po_key,
            )
            .order_by(GoodsReceiptORM.created_at.desc())
        )
    ).all()

    results = []
    for grn in rows:
        items = list(
            (
                await session.scalars(
                    select(GoodsReceiptItemORM).where(
                        GoodsReceiptItemORM.workspace_id == ctx.workspace_id,
                        GoodsReceiptItemORM.grn_id == grn.grn_id,
                    )
                )
            ).all()
        )
        results.append(_serialize_grn(grn, items))

    return {"po_id": po_key, "po_number": po.po_number, "items": results, "count": len(results)}
