from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    GoodsReceiptORM,
    InvoiceORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)
from app.services.agents.schemas import EvidenceBundle, EvidenceItem
from app.services.privacy_service import mask_sensitive_text
from app.services.semantic_search_service import semantic_search


async def gather_evidence(
    session: AsyncSession,
    settings: Settings,
    invoice_id: Optional[str] = None,
    reconciliation_id: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> EvidenceBundle:
    """Retrieve structured DB records and Superlinked semantic evidence without inventing missing data."""
    rec: Optional[ReconciliationORM] = None
    inv: Optional[InvoiceORM] = None

    if reconciliation_id:
        rec_stmt = select(ReconciliationORM).where(ReconciliationORM.reconciliation_id == reconciliation_id)
        if workspace_id is not None:
            rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        rec = await session.scalar(rec_stmt)
        if rec is None:
            raise ValueError(f"Reconciliation '{reconciliation_id}' not found.")
        invoice_id = rec.invoice_id

    if not invoice_id:
        raise ValueError("Either invoice_id or reconciliation_id must be provided.")

    inv_stmt = select(InvoiceORM).where(InvoiceORM.invoice_id == invoice_id)
    if workspace_id is not None:
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
    inv = await session.scalar(inv_stmt)
    if inv is None:
        raise ValueError(f"Invoice '{invoice_id}' not found.")

    if rec is None:
        rec_stmt = (
            select(ReconciliationORM)
            .where(ReconciliationORM.invoice_id == inv.invoice_id)
            .order_by(ReconciliationORM.created_at.desc())
        )
        if workspace_id is not None:
            rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        rec = await session.scalar(rec_stmt)

    items: List[EvidenceItem] = []

    inv_summary = mask_sensitive_text(
        f"Invoice {inv.invoice_number or inv.invoice_id} | Vendor {inv.vendor_name or 'unknown'} "
        f"({inv.vendor_gstin or 'no GSTIN'}) | Subtotal {inv.subtotal} | GST {inv.total_gst} | "
        f"Total {inv.total_amount} | PO {inv.po_number or 'none'} | Status {inv.status}"
    )
    items.append(
        EvidenceItem(
            evidence_id=f"EV-INV-{inv.invoice_id}",
            source_type="invoice",
            source_id=inv.invoice_id,
            origin="structured_db",
            summary=inv_summary,
            structured_fields={
                "invoice_id": inv.invoice_id,
                "invoice_number": inv.invoice_number,
                "vendor_id": inv.vendor_id,
                "vendor_name": inv.vendor_name,
                "vendor_gstin": inv.vendor_gstin,
                "po_number": inv.po_number,
                "subtotal": str(inv.subtotal) if inv.subtotal is not None else None,
                "total_gst": str(inv.total_gst) if inv.total_gst is not None else None,
                "total_amount": str(inv.total_amount) if inv.total_amount is not None else None,
                "status": inv.status,
                "discrepancy_flags": list(inv.discrepancy_flags or []),
                "validation_warnings": [mask_sensitive_text(w) for w in (inv.validation_warnings or [])],
            },
        )
    )

    discrepancies: List[Dict[str, Any]] = []
    if rec is not None:
        discrepancies = list(rec.discrepancy_summary or [])
        rec_summary = mask_sensitive_text(
            f"Reconciliation {rec.reconciliation_number} | Status {rec.status} | "
            f"Review {rec.review_status} | Match score {rec.match_score} | "
            f"Discrepancies: {len(discrepancies)}"
        )
        items.append(
            EvidenceItem(
                evidence_id=f"EV-REC-{rec.reconciliation_id}",
                source_type="reconciliation",
                source_id=rec.reconciliation_id,
                origin="structured_db",
                summary=rec_summary,
                structured_fields={
                    "reconciliation_id": rec.reconciliation_id,
                    "reconciliation_number": rec.reconciliation_number,
                    "status": rec.status,
                    "review_status": rec.review_status,
                    "match_score": float(rec.match_score) if rec.match_score is not None else None,
                    "discrepancy_count": len(discrepancies),
                },
            )
        )
    else:
        for flag in inv.discrepancy_flags or []:
            discrepancies.append(
                {
                    "field": "invoice_validation",
                    "severity": "warning",
                    "explanation": mask_sensitive_text(str(flag)),
                }
            )
        for warn in inv.validation_warnings or []:
            discrepancies.append(
                {
                    "field": "validation_warning",
                    "severity": "warning",
                    "explanation": mask_sensitive_text(str(warn)),
                }
            )

    vendor: Optional[VendorORM] = None
    v_id = inv.vendor_id or (rec.vendor_id if rec else None)
    if v_id:
        v_stmt = select(VendorORM).where(VendorORM.vendor_id == v_id)
        if workspace_id is not None:
            v_stmt = v_stmt.where(VendorORM.workspace_id == workspace_id)
        vendor = await session.scalar(v_stmt)
    elif inv.vendor_gstin:
        v_stmt = select(VendorORM).where(VendorORM.gstin == inv.vendor_gstin)
        if workspace_id is not None:
            v_stmt = v_stmt.where(VendorORM.workspace_id == workspace_id)
        vendor = await session.scalar(v_stmt)

    if vendor is not None:
        items.append(
            EvidenceItem(
                evidence_id=f"EV-VND-{vendor.vendor_id}",
                source_type="vendor",
                source_id=vendor.vendor_id,
                origin="structured_db",
                summary=mask_sensitive_text(
                    f"Vendor {vendor.name} ({vendor.vendor_id}) | GSTIN {vendor.gstin} | "
                    f"Active {vendor.is_active} | Terms {vendor.payment_terms_days}d"
                ),
                structured_fields={
                    "vendor_id": vendor.vendor_id,
                    "name": vendor.name,
                    "gstin": vendor.gstin,
                    "is_active": vendor.is_active,
                    "payment_terms_days": vendor.payment_terms_days,
                },
            )
        )

    po: Optional[PurchaseOrderORM] = None
    if rec and rec.po_id:
        po_stmt = select(PurchaseOrderORM).where(PurchaseOrderORM.po_id == rec.po_id)
        if workspace_id is not None:
            po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
        po = await session.scalar(po_stmt)
    elif inv.po_number:
        po_stmt = select(PurchaseOrderORM).where(PurchaseOrderORM.po_number == inv.po_number)
        if workspace_id is not None:
            po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
        po = await session.scalar(po_stmt)

    if po is not None:
        po_key = po.po_id or po.po_number
        items.append(
            EvidenceItem(
                evidence_id=f"EV-PO-{po_key}",
                source_type="purchase_order",
                source_id=po_key,
                origin="structured_db",
                summary=mask_sensitive_text(
                    f"Purchase Order {po.po_number} | Status {po.status} | "
                    f"Vendor {po.vendor_name} ({po.vendor_gstin}) | Total {po.total_amount}"
                ),
                structured_fields={
                    "po_id": po_key,
                    "po_number": po.po_number,
                    "status": po.status,
                    "total_amount": str(po.total_amount),
                },
            )
        )
        grn_stmt = select(GoodsReceiptORM).where(GoodsReceiptORM.po_id == po_key)
        if workspace_id is not None:
            grn_stmt = grn_stmt.where(GoodsReceiptORM.workspace_id == workspace_id)
        grns = (await session.scalars(grn_stmt)).all()
        for grn in grns:
            items.append(
                EvidenceItem(
                    evidence_id=f"EV-GRN-{grn.grn_id}",
                    source_type="goods_receipt",
                    source_id=grn.grn_id,
                    origin="structured_db",
                    summary=mask_sensitive_text(
                        f"GRN {grn.grn_number} | PO {grn.po_id} | Status {grn.status} | Date {grn.receipt_date}"
                    ),
                    structured_fields={
                        "grn_id": grn.grn_id,
                        "grn_number": grn.grn_number,
                        "status": grn.status,
                    },
                )
            )

    sie_status = "unavailable"
    query_parts = [
        inv.vendor_name or "",
        inv.invoice_number or inv.invoice_id,
        inv.po_number or "",
        str(inv.total_amount or ""),
    ]
    semantic_query = mask_sensitive_text(" ".join(p for p in query_parts if p).strip())
    if semantic_query:
        try:
            sem_res = await semantic_search(
                query=semantic_query,
                session=session,
                settings=settings,
                source_types=None,
                limit=5,
                rerank=False,
                workspace_id=workspace_id or inv.workspace_id,
            )
            sie_status = sem_res.get("status", "unavailable")
            for match in sem_res.get("results", []):
                ev_id = f"EV-SEM-{match['source_type'].upper()}-{match['source_id']}"
                if ev_id in {it.evidence_id for it in items}:
                    continue
                items.append(
                    EvidenceItem(
                        evidence_id=ev_id,
                        source_type=match["source_type"],
                        source_id=match["source_id"],
                        origin="semantic_search",
                        summary=mask_sensitive_text(match.get("snippet", "")),
                        relevance_score=match.get("relevance_score"),
                        structured_fields=match.get("metadata", {}),
                    )
                )
        except Exception:
            sie_status = "unavailable"

    valid_ids = {it.evidence_id for it in items}
    return EvidenceBundle(
        invoice_id=inv.invoice_id,
        invoice_number=inv.invoice_number,
        vendor_id=vendor.vendor_id if vendor else inv.vendor_id,
        vendor_name=vendor.name if vendor else inv.vendor_name,
        reconciliation_id=rec.reconciliation_id if rec else None,
        reconciliation_status=rec.status if rec else "not_reconciled",
        discrepancies=discrepancies,
        items=items,
        valid_evidence_ids=valid_ids,
        sie_status=sie_status,
        is_demo_data=inv.is_demo_data,
        data_origin=inv.data_origin,
    )
