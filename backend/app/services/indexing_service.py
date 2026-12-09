import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    DocumentEmbeddingORM,
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    InvoiceORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)
from app.services.privacy_service import mask_sensitive_text
from app.services.sie_service import SIERequestError, SIEUnavailableError, encode_texts

SUPPORTED_SOURCE_TYPES = (
    "vendor",
    "invoice",
    "purchase_order",
    "goods_receipt",
    "reconciliation",
)


@dataclass
class IndexCandidate:
    source_type: str
    source_id: str
    vendor_id: Optional[str]
    document_text: str
    content_hash: str
    metadata: Dict[str, Any]
    is_demo_data: bool
    data_origin: str
    workspace_id: Optional[uuid.UUID] = None


def _compute_hash(text: str, model_name: str) -> str:
    return hashlib.sha256(f"{model_name}::{text}".encode("utf-8")).hexdigest()


def _build_vendor_text(v: VendorORM) -> str:
    return mask_sensitive_text(
        f"Vendor {v.vendor_id}: {v.name} | GSTIN {v.gstin} | State {v.state_code} | "
        f"Category {v.category} | Active {v.is_active} | Terms {v.payment_terms_days}d"
    )


def _build_invoice_text(inv: InvoiceORM) -> str:
    items_desc = ", ".join(
        str(li.get("description", "")) for li in (inv.line_items or []) if li.get("description")
    )
    flags = ", ".join(inv.discrepancy_flags or [])
    warnings = "; ".join(inv.validation_warnings or [])
    return mask_sensitive_text(
        f"{inv.document_type} {inv.invoice_number or inv.invoice_id} | "
        f"Vendor {inv.vendor_name or 'unknown'} ({inv.vendor_gstin or 'no GSTIN'}) | "
        f"Date {inv.invoice_date} | PO {inv.po_number or 'none'} | "
        f"Subtotal {inv.subtotal} | GST {inv.total_gst} | Total {inv.total_amount} | "
        f"Status {inv.status} | Flags: {flags or 'none'} | Warnings: {warnings or 'none'} | "
        f"Items: {items_desc or 'none'}"
    )


def _build_po_text(po: PurchaseOrderORM) -> str:
    items_desc = ", ".join(
        f"{li.get('description', '')} (HSN {li.get('hsn_sac', '-')}, Qty {li.get('quantity', '-')})"
        for li in (po.line_items or [])
    )
    return mask_sensitive_text(
        f"Purchase Order {po.po_number} ({po.po_id or po.po_number}) | "
        f"Vendor {po.vendor_name} ({po.vendor_gstin}) | Date {po.issue_date} | "
        f"Status {po.status} | Total {po.total_amount} | Items: {items_desc or 'none'}"
    )


def _build_grn_text(grn: GoodsReceiptORM, items: List[GoodsReceiptItemORM]) -> str:
    items_desc = ", ".join(
        f"{it.description} (ordered {it.ordered_quantity}, received {it.received_quantity})"
        for it in items
    )
    return mask_sensitive_text(
        f"Goods Receipt {grn.grn_number} | PO {grn.po_id} | Vendor {grn.vendor_id} | "
        f"Date {grn.receipt_date} | Status {grn.status} | Notes: {grn.notes or 'none'} | "
        f"Items: {items_desc or 'none'}"
    )


def _build_reconciliation_text(rec: ReconciliationORM) -> str:
    discs = "; ".join(
        f"{d.get('field')}: {d.get('explanation')}" for d in (rec.discrepancy_summary or [])
    )
    return mask_sensitive_text(
        f"Reconciliation {rec.reconciliation_number} | Invoice {rec.invoice_id} | "
        f"PO {rec.po_id or 'none'} | Vendor {rec.vendor_id or 'none'} | "
        f"Status {rec.status} | Review {rec.review_status} | Score {rec.match_score} | "
        f"Discrepancies: {discs or 'none'}"
    )


async def collect_index_candidates(
    session: AsyncSession,
    settings: Settings,
    source_types: Optional[List[str]] = None,
    source_ids: Optional[List[str]] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> List[IndexCandidate]:
    types = set(source_types or SUPPORTED_SOURCE_TYPES)
    model = settings.SIE_EMBEDDING_MODEL
    candidates: List[IndexCandidate] = []

    if "vendor" in types:
        v_stmt = select(VendorORM)
        if workspace_id is not None:
            v_stmt = v_stmt.where(VendorORM.workspace_id == workspace_id)
        for v in (await session.scalars(v_stmt)).all():
            txt = _build_vendor_text(v)
            candidates.append(
                IndexCandidate(
                    source_type="vendor",
                    source_id=v.vendor_id,
                    vendor_id=v.vendor_id,
                    document_text=txt,
                    content_hash=_compute_hash(txt, model),
                    metadata={"name": v.name, "gstin": v.gstin, "is_active": v.is_active},
                    is_demo_data=v.is_demo_data,
                    data_origin=v.data_origin,
                    workspace_id=getattr(v, "workspace_id", None) or workspace_id,
                )
            )

    if "invoice" in types:
        i_stmt = select(InvoiceORM)
        if workspace_id is not None:
            i_stmt = i_stmt.where(InvoiceORM.workspace_id == workspace_id)
        for inv in (await session.scalars(i_stmt)).all():
            txt = _build_invoice_text(inv)
            candidates.append(
                IndexCandidate(
                    source_type="invoice",
                    source_id=inv.invoice_id,
                    vendor_id=inv.vendor_id,
                    document_text=txt,
                    content_hash=_compute_hash(txt, model),
                    metadata={
                        "invoice_number": inv.invoice_number,
                        "document_type": inv.document_type,
                        "status": inv.status,
                    },
                    is_demo_data=inv.is_demo_data,
                    data_origin=inv.data_origin,
                    workspace_id=getattr(inv, "workspace_id", None) or workspace_id,
                )
            )

    if "purchase_order" in types:
        p_stmt = select(PurchaseOrderORM)
        if workspace_id is not None:
            p_stmt = p_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
        for po in (await session.scalars(p_stmt)).all():
            txt = _build_po_text(po)
            candidates.append(
                IndexCandidate(
                    source_type="purchase_order",
                    source_id=po.po_id or po.po_number,
                    vendor_id=po.vendor_id,
                    document_text=txt,
                    content_hash=_compute_hash(txt, model),
                    metadata={"po_number": po.po_number, "status": po.status},
                    is_demo_data=po.is_demo_data,
                    data_origin=po.data_origin,
                    workspace_id=getattr(po, "workspace_id", None) or workspace_id,
                )
            )

    if "goods_receipt" in types:
        g_stmt = select(GoodsReceiptORM)
        if workspace_id is not None:
            g_stmt = g_stmt.where(GoodsReceiptORM.workspace_id == workspace_id)
        grns = (await session.scalars(g_stmt)).all()
        for grn in grns:
            g_items = list(
                (
                    await session.scalars(
                        select(GoodsReceiptItemORM).where(GoodsReceiptItemORM.grn_id == grn.grn_id)
                    )
                ).all()
            )
            txt = _build_grn_text(grn, g_items)
            candidates.append(
                IndexCandidate(
                    source_type="goods_receipt",
                    source_id=grn.grn_id,
                    vendor_id=grn.vendor_id,
                    document_text=txt,
                    content_hash=_compute_hash(txt, model),
                    metadata={"grn_number": grn.grn_number, "po_id": grn.po_id, "status": grn.status},
                    is_demo_data=grn.is_demo_data,
                    data_origin=grn.data_origin,
                    workspace_id=getattr(grn, "workspace_id", None) or workspace_id,
                )
            )

    if "reconciliation" in types:
        r_stmt = select(ReconciliationORM)
        if workspace_id is not None:
            r_stmt = r_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        for rec in (await session.scalars(r_stmt)).all():
            txt = _build_reconciliation_text(rec)
            candidates.append(
                IndexCandidate(
                    source_type="reconciliation",
                    source_id=rec.reconciliation_id,
                    vendor_id=rec.vendor_id,
                    document_text=txt,
                    content_hash=_compute_hash(txt, model),
                    metadata={
                        "reconciliation_number": rec.reconciliation_number,
                        "invoice_id": rec.invoice_id,
                        "status": rec.status,
                    },
                    is_demo_data=rec.is_demo_data,
                    data_origin=rec.data_origin,
                    workspace_id=getattr(rec, "workspace_id", None) or workspace_id,
                )
            )

    if source_ids:
        allowed_ids = {sid.strip() for sid in source_ids if sid and sid.strip()}
        candidates = [c for c in candidates if c.source_id in allowed_ids]

    return candidates


async def index_documents(
    session: AsyncSession,
    settings: Settings,
    source_types: Optional[List[str]] = None,
    source_ids: Optional[List[str]] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Index changed or new documents into Supabase pgvector via SIE embeddings."""
    candidates = await collect_index_candidates(
        session,
        settings,
        source_types=source_types,
        source_ids=source_ids,
        workspace_id=workspace_id,
    )
    if not candidates:
        return {
            "status": "completed",
            "total_candidates": 0,
            "indexed": 0,
            "skipped_unchanged": 0,
            "failed": 0,
            "errors": [],
        }

    # Check existing hashes to skip unchanged documents
    ex_stmt = select(DocumentEmbeddingORM).where(
        DocumentEmbeddingORM.embedding_model == settings.SIE_EMBEDDING_MODEL
    )
    if workspace_id is not None:
        ex_stmt = ex_stmt.where(DocumentEmbeddingORM.workspace_id == workspace_id)
    existing_rows = (await session.scalars(ex_stmt)).all()
    existing_map = {(r.source_type, r.source_id): r for r in existing_rows}

    to_index: List[IndexCandidate] = []
    skipped = 0
    for c in candidates:
        existing = existing_map.get((c.source_type, c.source_id))
        if existing is not None and existing.content_hash == c.content_hash:
            skipped += 1
        else:
            to_index.append(c)

    indexed = 0
    failed = 0
    errors: List[str] = []

    if not to_index:
        return {
            "status": "completed",
            "total_candidates": len(candidates),
            "indexed": 0,
            "skipped_unchanged": skipped,
            "failed": 0,
            "errors": [],
        }

    # Batch-encode through SIE in chunks of 16; isolate individual failures if a batch fails
    batch_size = 16
    now = datetime.now(timezone.utc)
    for start in range(0, len(to_index), batch_size):
        chunk = to_index[start : start + batch_size]
        try:
            vectors = await encode_texts([c.document_text for c in chunk], settings, is_query=False)
        except SIEUnavailableError as exc:
            return {
                "status": "unavailable",
                "total_candidates": len(candidates),
                "indexed": indexed,
                "skipped_unchanged": skipped,
                "failed": len(to_index) - indexed,
                "errors": [str(exc)],
            }
        except SIERequestError as exc:
            # Retry items individually so one bad item does not lose the whole batch
            vectors = []
            for c in chunk:
                try:
                    vec = (await encode_texts([c.document_text], settings, is_query=False))[0]
                    vectors.append(vec)
                except Exception as item_exc:
                    vectors.append(None)
                    failed += 1
                    errors.append(f"{c.source_type}:{c.source_id} -> {type(item_exc).__name__}")
            if not any(v is not None for v in vectors):
                continue

        for c, vec in zip(chunk, vectors):
            if vec is None:
                continue
            existing = existing_map.get((c.source_type, c.source_id))
            if existing is not None:
                existing.document_text = c.document_text
                existing.embedding = vec
                existing.content_hash = c.content_hash
                existing.vendor_id = c.vendor_id
                existing.metadata_json = c.metadata
                existing.updated_at = now
            else:
                session.add(
                    DocumentEmbeddingORM(
                        embedding_id=f"EMB-{uuid.uuid4().hex[:10].upper()}",
                        workspace_id=c.workspace_id or workspace_id,
                        source_type=c.source_type,
                        source_id=c.source_id,
                        vendor_id=c.vendor_id,
                        document_text=c.document_text,
                        embedding=vec,
                        embedding_model=settings.SIE_EMBEDDING_MODEL,
                        content_hash=c.content_hash,
                        metadata_json=c.metadata,
                        is_demo_data=c.is_demo_data,
                        data_origin=c.data_origin,
                        created_at=now,
                        updated_at=now,
                    )
                )
            indexed += 1

    await session.commit()
    return {
        "status": "completed_with_errors" if failed else "completed",
        "total_candidates": len(candidates),
        "indexed": indexed,
        "skipped_unchanged": skipped,
        "failed": failed,
        "errors": errors,
    }
