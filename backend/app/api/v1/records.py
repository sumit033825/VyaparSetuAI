import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import AuditLogORM, DocumentBatchORM, InvoiceORM, PurchaseOrderORM, VendorORM
from app.models.common import DocumentType, InvoiceStatus
from app.models.invoice import DocumentBatch, Invoice
from app.services.document_splitter import DocumentSegment, split_pages_into_documents
from app.services.extraction_service import parse_invoice_text
from app.services.ocr_service import extract_document_pages
from app.services.upload_service import validate_and_store_upload
from app.services.validation_service import validate_extracted_invoice

router = APIRouter(tags=["records"])


class ConfirmReviewRequest(BaseModel):
    reviewed_by: str = "human_reviewer"
    notes: Optional[str] = None


def _to_decimal(val: Optional[float]) -> Optional[Decimal]:
    return Decimal(str(round(val, 2))) if val is not None else None


async def _process_segment(
    segment: DocumentSegment,
    invoice_id: str,
    batch_id: Optional[str],
    file_hash_sha256: str,
    session: AsyncSession,
    workspace_id: uuid.UUID,
):
    settings = get_settings()
    extracted = parse_invoice_text(
        segment.combined_text,
        document_type_hint=segment.document_type,
        source_page_numbers=segment.page_numbers,
    )

    combined_warnings = list(dict.fromkeys(segment.warnings + extracted.warnings))
    if segment.boundary_uncertain:
        combined_warnings.append("Document boundaries could not be reliably identified.")
    extracted.warnings = combined_warnings

    validation = await validate_extracted_invoice(
        extracted=extracted,
        file_hash_sha256=file_hash_sha256,
        current_invoice_id=invoice_id,
        session=session,
        settings=settings,
        ocr_success=segment.ocr_success,
        current_batch_id=batch_id,
        workspace_id=workspace_id,
    )

    matched_vendor_id = None
    if extracted.vendor_gstin:
        matched_vendor_id = await session.scalar(
            select(VendorORM.vendor_id).where(
                VendorORM.workspace_id == workspace_id,
                VendorORM.gstin == extracted.vendor_gstin.upper(),
            )
        )

    matched_po_number = None
    if extracted.po_number:
        matched_po_number = await session.scalar(
            select(PurchaseOrderORM.po_number).where(
                PurchaseOrderORM.workspace_id == workspace_id,
                PurchaseOrderORM.po_number == extracted.po_number,
            )
        )

    return extracted, validation, matched_vendor_id, matched_po_number


def _apply_extracted_to_orm(
    row: InvoiceORM,
    extracted,
    validation,
    matched_vendor_id: Optional[str],
    matched_po_number: Optional[str],
    extraction_mode: str,
    ocr_success: bool,
) -> None:
    row.document_type = extracted.document_type.value
    row.invoice_number = extracted.invoice_number
    row.original_invoice_number = extracted.original_invoice_number
    row.order_id = extracted.order_id
    row.vendor_id = matched_vendor_id
    row.vendor_name = extracted.vendor_name
    row.vendor_gstin = extracted.vendor_gstin
    row.buyer_name = extracted.buyer_name
    row.buyer_gstin = extracted.buyer_gstin
    row.po_number = matched_po_number
    row.invoice_date = extracted.invoice_date
    row.due_date = extracted.due_date
    row.place_of_supply = extracted.place_of_supply
    row.source_page_numbers = extracted.source_page_numbers
    row.currency = extracted.currency
    row.line_items = extracted.line_items
    row.subtotal = _to_decimal(extracted.subtotal)
    row.cgst_total = _to_decimal(extracted.cgst_total) or Decimal("0.00")
    row.sgst_total = _to_decimal(extracted.sgst_total) or Decimal("0.00")
    row.igst_total = _to_decimal(extracted.igst_total) or Decimal("0.00")
    row.total_gst = _to_decimal(extracted.total_gst)
    row.discounts_total = _to_decimal(extracted.discounts_total) or Decimal("0.00")
    row.shipping_adjustment = _to_decimal(extracted.shipping_adjustment) or Decimal("0.00")
    row.exchange_adjustment = _to_decimal(extracted.exchange_adjustment) or Decimal("0.00")
    row.other_charges = _to_decimal(extracted.other_charges) or Decimal("0.00")
    row.total_amount = _to_decimal(extracted.total_amount)
    row.reconciled_total = _to_decimal(validation.reconciled_total)
    row.status = validation.status.value
    row.processing_status = "completed" if ocr_success else "completed_with_warnings"
    row.extraction_confidence = Decimal(str(extracted.extraction_confidence))
    row.validation_warnings = validation.warnings
    row.discrepancy_flags = validation.discrepancy_flags
    row.duplicate_of_invoice_id = validation.duplicate_invoice_id
    row.extraction_mode = extraction_mode


@router.get("/invoices")
async def list_invoices(
    status_filter: str | None = Query(default=None, alias="status"),
    batch_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(InvoiceORM)
        .where(InvoiceORM.workspace_id == ctx.workspace_id)
        .order_by(InvoiceORM.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(InvoiceORM.status == status_filter)
    if batch_id:
        stmt = stmt.where(InvoiceORM.batch_id == batch_id)
    rows = (await session.scalars(stmt.limit(limit))).all()
    items = [Invoice.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]
    return {"items": items, "count": len(items)}


@router.post("/invoices/upload", status_code=status.HTTP_201_CREATED)
async def upload_invoice(
    file: UploadFile = File(...),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Upload a PDF/PNG/JPG file, detect 1..N independent financial documents page-by-page,
    extract & reconcile each document independently, and persist parent batch + child documents.
    """
    settings = get_settings()
    stored = await validate_and_store_upload(file, settings)

    # Level 1: File-level SHA-256 duplicate check (checks both batches and legacy single invoices)
    existing_batch = await session.scalar(
        select(DocumentBatchORM).where(
            DocumentBatchORM.workspace_id == ctx.workspace_id,
            DocumentBatchORM.file_hash_sha256 == stored.sha256_hash,
        )
    )
    existing_invoice = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.file_hash_sha256 == stored.sha256_hash,
        )
    )
    if existing_batch is not None or existing_invoice is not None:
        stored.stored_path.unlink(missing_ok=True)
        target_id = existing_invoice.invoice_id if existing_invoice else existing_batch.batch_id
        session.add(
            AuditLogORM(
                audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
                workspace_id=ctx.workspace_id,
                actor=ctx.user.email,
                action="duplicate_upload_blocked",
                target_type="invoice" if existing_invoice else "document_batch",
                target_id=target_id,
                decision="rejected_duplicate",
                details={
                    "source_filename": stored.source_filename,
                    "file_hash_sha256": stored.sha256_hash,
                },
                is_demo_data=False,
                data_origin="operational",
            )
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "duplicate_invoice_file",
                "message": f"Identical file already uploaded (ID: '{target_id}').",
                "existing_batch_id": existing_batch.batch_id if existing_batch else None,
                "existing_invoice_id": existing_invoice.invoice_id if existing_invoice else None,
                "existing_invoice_number": existing_invoice.invoice_number if existing_invoice else None,
                "existing_status": existing_invoice.status if existing_invoice else None,
            },
        )

    batch_id = f"BAT-{uuid.uuid4().hex[:10].upper()}"
    uploaded_at = datetime.now(timezone.utc)

    ocr_result = extract_document_pages(stored.stored_path, settings)
    segments = split_pages_into_documents(ocr_result.pages)
    if not segments:
        segments = [
            DocumentSegment(
                document_type=DocumentType.UNKNOWN,
                page_numbers=[],
                combined_text=ocr_result.text,
                extraction_mode=ocr_result.extraction_mode,
                warnings=list(ocr_result.warnings),
                ocr_success=ocr_result.success,
                boundary_uncertain=True,
            )
        ]

    batch_orm = DocumentBatchORM(
        batch_id=batch_id,
        workspace_id=ctx.workspace_id,
        source_filename=stored.source_filename,
        stored_filename=stored.stored_filename,
        file_content_type=stored.content_type,
        file_size_bytes=stored.file_size_bytes,
        file_hash_sha256=stored.sha256_hash,
        total_pages=ocr_result.page_count,
        detected_document_count=len(segments),
        successful_count=0,
        needs_review_count=0,
        processing_status="completed" if ocr_result.success else "completed_with_warnings",
        warnings=ocr_result.warnings,
        uploaded_at=uploaded_at,
        created_at=uploaded_at,
        updated_at=uploaded_at,
        is_demo_data=False,
        data_origin="operational",
    )
    session.add(batch_orm)

    created_docs: List[InvoiceORM] = []
    successful_count = 0
    needs_review_count = 0

    for seg in segments:
        invoice_id = f"INV-{uuid.uuid4().hex[:10].upper()}"
        extracted, validation, matched_vendor_id, matched_po_number = await _process_segment(
            segment=seg,
            invoice_id=invoice_id,
            batch_id=batch_id,
            file_hash_sha256=stored.sha256_hash,
            session=session,
            workspace_id=ctx.workspace_id,
        )
        if validation.status == InvoiceStatus.VALIDATED:
            successful_count += 1
        else:
            needs_review_count += 1

        doc_orm = InvoiceORM(
            invoice_id=invoice_id,
            workspace_id=ctx.workspace_id,
            batch_id=batch_id,
            source_filename=stored.source_filename,
            stored_filename=stored.stored_filename,
            file_content_type=stored.content_type,
            file_size_bytes=stored.file_size_bytes,
            uploaded_at=uploaded_at,
            created_at=uploaded_at,
            updated_at=uploaded_at,
            file_hash_sha256=stored.sha256_hash,
            is_demo_data=False,
            data_origin="operational",
        )
        _apply_extracted_to_orm(
            row=doc_orm,
            extracted=extracted,
            validation=validation,
            matched_vendor_id=matched_vendor_id,
            matched_po_number=matched_po_number,
            extraction_mode=seg.extraction_mode,
            ocr_success=seg.ocr_success,
        )
        session.add(doc_orm)
        created_docs.append(doc_orm)

    batch_orm.successful_count = successful_count
    batch_orm.needs_review_count = needs_review_count

    await session.commit()

    serialized_docs = [
        Invoice.model_validate(d, from_attributes=True).model_dump(mode="json") for d in created_docs
    ]
    primary = dict(serialized_docs[0])
    primary["batch"] = DocumentBatch.model_validate(batch_orm, from_attributes=True).model_dump(
        mode="json"
    )
    primary["documents"] = serialized_docs
    primary["detected_document_count"] = len(serialized_docs)
    return primary


@router.get("/document-batches")
async def list_document_batches(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    rows = (
        await session.scalars(
            select(DocumentBatchORM)
            .where(DocumentBatchORM.workspace_id == ctx.workspace_id)
            .order_by(DocumentBatchORM.created_at.desc())
            .limit(limit)
        )
    ).all()
    items = [
        DocumentBatch.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows
    ]
    return {"items": items, "count": len(items)}


@router.get("/document-batches/{batch_id}/documents")
async def list_batch_documents(
    batch_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    batch = await session.scalar(
        select(DocumentBatchORM).where(
            DocumentBatchORM.workspace_id == ctx.workspace_id,
            DocumentBatchORM.batch_id == batch_id,
        )
    )
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document batch '{batch_id}' not found",
        )
    rows = (
        await session.scalars(
            select(InvoiceORM)
            .where(
                InvoiceORM.workspace_id == ctx.workspace_id,
                InvoiceORM.batch_id == batch_id,
            )
            .order_by(InvoiceORM.created_at.asc())
        )
    ).all()
    items = [Invoice.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]
    return {
        "batch": DocumentBatch.model_validate(batch, from_attributes=True).model_dump(mode="json"),
        "items": items,
        "count": len(items),
    }


@router.get("/document-batches/{batch_id}/file")
async def get_batch_source_file(
    batch_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    batch = await session.scalar(
        select(DocumentBatchORM).where(
            DocumentBatchORM.workspace_id == ctx.workspace_id,
            DocumentBatchORM.batch_id == batch_id,
        )
    )
    if batch is None or not batch.stored_filename:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source file not found.")

    settings = get_settings()
    upload_dir = settings.resolve_upload_dir()
    file_path = (upload_dir / batch.stored_filename).resolve()
    if file_path.parent != upload_dir or not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file missing.")

    return FileResponse(
        path=str(file_path),
        media_type=batch.file_content_type or "application/octet-stream",
        filename=batch.source_filename,
    )


@router.post("/document-batches/{batch_id}/reprocess")
async def reprocess_batch(
    batch_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Idempotently reprocess a complete document batch without creating duplicate records."""
    batch = await session.scalar(
        select(DocumentBatchORM).where(
            DocumentBatchORM.workspace_id == ctx.workspace_id,
            DocumentBatchORM.batch_id == batch_id,
        )
    )
    if batch is None or not batch.stored_filename:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document batch '{batch_id}' not found",
        )

    settings = get_settings()
    upload_dir = settings.resolve_upload_dir()
    file_path = (upload_dir / batch.stored_filename).resolve()
    if file_path.parent != upload_dir or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored source file not found on server.",
        )

    ocr_result = extract_document_pages(file_path, settings)
    segments = split_pages_into_documents(ocr_result.pages)
    existing_docs = list(
        (
            await session.scalars(
                select(InvoiceORM)
                .where(
                    InvoiceORM.workspace_id == ctx.workspace_id,
                    InvoiceORM.batch_id == batch_id,
                )
                .order_by(InvoiceORM.created_at.asc())
            )
        ).all()
    )

    successful_count = 0
    needs_review_count = 0
    updated_docs: List[InvoiceORM] = []

    for idx, seg in enumerate(segments):
        if idx < len(existing_docs):
            doc_orm = existing_docs[idx]
        else:
            doc_orm = InvoiceORM(
                invoice_id=f"INV-{uuid.uuid4().hex[:10].upper()}",
                workspace_id=ctx.workspace_id,
                batch_id=batch_id,
                source_filename=batch.source_filename,
                stored_filename=batch.stored_filename,
                file_content_type=batch.file_content_type,
                file_size_bytes=batch.file_size_bytes,
                uploaded_at=batch.uploaded_at,
                file_hash_sha256=batch.file_hash_sha256,
                is_demo_data=False,
                data_origin="operational",
            )
            session.add(doc_orm)

        extracted, validation, matched_vendor_id, matched_po_number = await _process_segment(
            segment=seg,
            invoice_id=doc_orm.invoice_id,
            batch_id=batch_id,
            file_hash_sha256=batch.file_hash_sha256,
            session=session,
            workspace_id=ctx.workspace_id,
        )
        _apply_extracted_to_orm(
            row=doc_orm,
            extracted=extracted,
            validation=validation,
            matched_vendor_id=matched_vendor_id,
            matched_po_number=matched_po_number,
            extraction_mode=seg.extraction_mode,
            ocr_success=seg.ocr_success,
        )
        if validation.status == InvoiceStatus.VALIDATED:
            successful_count += 1
        else:
            needs_review_count += 1
        updated_docs.append(doc_orm)

    batch.total_pages = ocr_result.page_count
    batch.detected_document_count = len(segments)
    batch.successful_count = successful_count
    batch.needs_review_count = needs_review_count
    batch.processing_status = "completed" if ocr_result.success else "completed_with_warnings"
    batch.warnings = ocr_result.warnings

    await session.commit()

    return {
        "batch": DocumentBatch.model_validate(batch, from_attributes=True).model_dump(mode="json"),
        "documents": [
            Invoice.model_validate(d, from_attributes=True).model_dump(mode="json")
            for d in updated_docs
        ],
    }


async def _reprocess_single_document(
    invoice_id: str,
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> dict:
    row = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == workspace_id,
            InvoiceORM.invoice_id == invoice_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{invoice_id}' not found",
        )
    if not row.stored_filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document has no stored source file to reprocess.",
        )

    settings = get_settings()
    upload_dir = settings.resolve_upload_dir()
    file_path = (upload_dir / row.stored_filename).resolve()
    if file_path.parent != upload_dir or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored source file not found on server.",
        )

    ocr_result = extract_document_pages(file_path, settings)
    target_pages = set(row.source_page_numbers or [])
    if target_pages and ocr_result.pages:
        selected_pages = [p for p in ocr_result.pages if p.page_number in target_pages]
        segments = split_pages_into_documents(selected_pages)
        seg = segments[0] if segments else DocumentSegment(
            document_type=row.document_type,
            page_numbers=sorted(target_pages),
            combined_text="\n\n".join(p.text for p in selected_pages if p.text),
            extraction_mode=ocr_result.extraction_mode,
            ocr_success=any(p.success for p in selected_pages),
        )
    else:
        segments = split_pages_into_documents(ocr_result.pages)
        seg = segments[0] if segments else DocumentSegment(
            document_type=row.document_type,
            page_numbers=[],
            combined_text=ocr_result.text,
            extraction_mode=ocr_result.extraction_mode,
            warnings=list(ocr_result.warnings),
            ocr_success=ocr_result.success,
        )

    extracted, validation, matched_vendor_id, matched_po_number = await _process_segment(
        segment=seg,
        invoice_id=row.invoice_id,
        batch_id=row.batch_id,
        file_hash_sha256=row.file_hash_sha256 or "",
        session=session,
        workspace_id=workspace_id,
    )
    _apply_extracted_to_orm(
        row=row,
        extracted=extracted,
        validation=validation,
        matched_vendor_id=matched_vendor_id,
        matched_po_number=matched_po_number,
        extraction_mode=seg.extraction_mode,
        ocr_success=seg.ocr_success,
    )

    await session.commit()
    return Invoice.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.get("/invoices/{invoice_id}")
@router.get("/documents/{invoice_id}")
async def get_invoice_detail(
    invoice_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == invoice_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invoice '{invoice_id}' not found",
        )
    return Invoice.model_validate(row, from_attributes=True).model_dump(mode="json")


@router.get("/invoices/{invoice_id}/status")
async def get_invoice_status(
    invoice_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    row = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == invoice_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invoice '{invoice_id}' not found",
        )
    return {
        "invoice_id": row.invoice_id,
        "batch_id": row.batch_id,
        "document_type": row.document_type,
        "status": row.status,
        "processing_status": row.processing_status,
        "extraction_mode": row.extraction_mode,
        "extraction_confidence": float(row.extraction_confidence)
        if row.extraction_confidence is not None
        else None,
        "validation_warnings": row.validation_warnings or [],
        "discrepancy_flags": row.discrepancy_flags or [],
        "duplicate_of_invoice_id": row.duplicate_of_invoice_id,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.post("/invoices/{invoice_id}/reprocess")
@router.post("/documents/{invoice_id}/reprocess")
async def reprocess_invoice(
    invoice_id: str,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    return await _reprocess_single_document(invoice_id, session, ctx.workspace_id)


@router.post("/documents/{invoice_id}/confirm")
async def confirm_document_review(
    invoice_id: str,
    body: ConfirmReviewRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    """Human review confirmation action with immutable audit log."""
    row = await session.scalar(
        select(InvoiceORM).where(
            InvoiceORM.workspace_id == ctx.workspace_id,
            InvoiceORM.invoice_id == invoice_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{invoice_id}' not found",
        )

    previous_status = row.status
    row.status = InvoiceStatus.VALIDATED.value
    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=ctx.workspace_id,
            actor=body.reviewed_by,
            action="human_review_confirmed",
            target_type="invoice",
            target_id=row.invoice_id,
            decision="confirmed",
            details={
                "previous_status": previous_status,
                "new_status": row.status,
                "notes": body.notes,
            },
            is_demo_data=row.is_demo_data,
            data_origin=row.data_origin,
        )
    )
    await session.commit()
    return Invoice.model_validate(row, from_attributes=True).model_dump(mode="json")
