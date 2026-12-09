import re
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import InvoiceORM
from app.models.common import InvoiceStatus
from app.services.extraction_service import ExtractedInvoiceData

GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
VALID_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}


@dataclass
class ValidationResult:
    status: InvoiceStatus
    warnings: List[str] = field(default_factory=list)
    discrepancy_flags: List[str] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_invoice_id: Optional[str] = None
    reconciled_total: Optional[float] = None


def validate_gstin(gstin: Optional[str]) -> tuple[bool, Optional[str]]:
    """Validate Indian GSTIN format, state code, and mod-36 check digit."""
    if not gstin:
        return False, "Vendor GSTIN is missing."

    code = gstin.strip().upper()
    if not GSTIN_REGEX.match(code):
        return False, f"Invalid GSTIN format: '{code}'."

    if code[:2] not in VALID_STATE_CODES:
        return False, f"Invalid GSTIN state code: '{code[:2]}'."

    factor = 1
    total = 0
    for ch in code[:14]:
        val = GSTIN_CHARSET.index(ch)
        prod = val * factor
        total += (prod // 36) + (prod % 36)
        factor = 2 if factor == 1 else 1

    check_digit = GSTIN_CHARSET[(36 - (total % 36)) % 36]
    if code[14] != check_digit:
        return False, f"GSTIN checksum mismatch for '{code}'."

    return True, None


def compute_signed_reconciled_total(extracted: ExtractedInvoiceData) -> Optional[float]:
    """
    Calculate signed financial total:
    Taxable Subtotal + GST + Shipping Adjustment + Exchange Adjustment + Other Charges - Discounts.
    Returns None if subtotal is missing.
    """
    if extracted.subtotal is None:
        return None

    tax_sum = round(extracted.cgst_total + extracted.sgst_total + extracted.igst_total, 2)
    effective_gst = extracted.total_gst if extracted.total_gst is not None else tax_sum

    reconciled = (
        extracted.subtotal
        + effective_gst
        + extracted.shipping_adjustment
        + extracted.exchange_adjustment
        + extracted.other_charges
        - extracted.discounts_total
    )
    return round(reconciled, 2)


async def validate_extracted_invoice(
    extracted: ExtractedInvoiceData,
    file_hash_sha256: Optional[str],
    current_invoice_id: Optional[str],
    session: AsyncSession,
    settings: Settings,
    ocr_success: bool = True,
    current_batch_id: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> ValidationResult:
    """Validate GSTIN, dates, signed GST/grand totals, and document-level duplicates."""
    warnings = list(extracted.warnings)
    flags: List[str] = []
    is_duplicate = False
    duplicate_invoice_id: Optional[str] = None

    if not ocr_success:
        flags.append("ocr_failed_or_incomplete")

    # 1. GSTIN validation
    gstin_ok, gstin_err = validate_gstin(extracted.vendor_gstin)
    if not gstin_ok and gstin_err:
        warnings.append(gstin_err)
        flags.append("gstin_invalid_or_missing")

    if extracted.buyer_gstin:
        buyer_ok, buyer_err = validate_gstin(extracted.buyer_gstin)
        if not buyer_ok and buyer_err:
            warnings.append(f"Buyer GSTIN check: {buyer_err}")
            flags.append("buyer_gstin_invalid")

    # 2. Date validation
    if extracted.invoice_date is None:
        warnings.append("Invoice date could not be extracted.")
        flags.append("missing_invoice_date")
    else:
        if extracted.invoice_date > date.today():
            warnings.append("Invoice date is in the future.")
            flags.append("future_invoice_date")
        if extracted.due_date and extracted.due_date < extracted.invoice_date:
            warnings.append("Due date precedes invoice date.")
            flags.append("invalid_due_date")

    # 3. Signed tax & grand total reconciliation
    tol = settings.GST_ROUNDING_TOLERANCE
    tax_sum = round(extracted.cgst_total + extracted.sgst_total + extracted.igst_total, 2)
    if extracted.total_gst is not None and abs(extracted.total_gst - tax_sum) > tol:
        warnings.append(
            f"Tax total mismatch: declared total GST ({extracted.total_gst}) "
            f"differs from CGST+SGST+IGST ({tax_sum})."
        )
        flags.append("tax_total_mismatch")

    reconciled_total = compute_signed_reconciled_total(extracted)
    if reconciled_total is not None and extracted.total_amount is not None:
        if abs(extracted.total_amount - reconciled_total) > tol:
            warnings.append(
                f"Signed reconciliation mismatch: calculated {reconciled_total} "
                f"but extracted grand total is {extracted.total_amount}."
            )
            flags.append("grand_total_mismatch")

    # 4. Document-level duplicate detection: (document_type + vendor_gstin + invoice_number)
    # Credit notes and debit notes stay distinct from their original tax invoices.
    if extracted.vendor_gstin and extracted.invoice_number:
        stmt = select(InvoiceORM.invoice_id).where(
            InvoiceORM.document_type == extracted.document_type.value,
            InvoiceORM.vendor_gstin == extracted.vendor_gstin.upper(),
            InvoiceORM.invoice_number == extracted.invoice_number,
        )
        if workspace_id is not None:
            stmt = stmt.where(InvoiceORM.workspace_id == workspace_id)
        if current_invoice_id:
            stmt = stmt.where(InvoiceORM.invoice_id != current_invoice_id)
        if current_batch_id:
            stmt = stmt.where(
                (InvoiceORM.batch_id.is_(None)) | (InvoiceORM.batch_id != current_batch_id)
            )
        existing_id = await session.scalar(stmt)
        if existing_id:
            is_duplicate = True
            duplicate_invoice_id = existing_id
            warnings.append(
                f"Possible duplicate {extracted.document_type.value}: matches '{existing_id}' "
                f"for GSTIN {extracted.vendor_gstin} and number {extracted.invoice_number}."
            )
            flags.append("duplicate_invoice_detected")

    needs_review = (
        not ocr_success
        or extracted.extraction_confidence < 0.70
        or len(warnings) > 0
        or is_duplicate
    )
    final_status = InvoiceStatus.NEEDS_REVIEW if needs_review else InvoiceStatus.VALIDATED

    return ValidationResult(
        status=final_status,
        warnings=list(dict.fromkeys(warnings)),
        discrepancy_flags=list(dict.fromkeys(flags)),
        is_duplicate=is_duplicate,
        duplicate_invoice_id=duplicate_invoice_id,
        reconciled_total=reconciled_total,
    )
