import re
from dataclasses import dataclass, field
from typing import List, Optional

from app.models.common import DocumentType
from app.services.ocr_service import PageText


@dataclass
class DocumentSegment:
    document_type: DocumentType
    page_numbers: List[int]
    combined_text: str
    extraction_mode: str
    warnings: List[str] = field(default_factory=list)
    ocr_success: bool = True
    detected_doc_number: Optional[str] = None
    boundary_uncertain: bool = False


_OWN_DOC_NUM_PATTERNS = (
    (DocumentType.CREDIT_NOTE, re.compile(r"Credit\s*Note\s*(?:Number|No\.?)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)", re.IGNORECASE)),
    (DocumentType.DEBIT_NOTE, re.compile(r"Debit\s*Note\s*(?:Number|No\.?)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)", re.IGNORECASE)),
    (DocumentType.TAX_INVOICE, re.compile(r"(?<!Original\s)(?:Tax\s*)?(?:Invoice\s*(?:Number|No\.?)|Inv\.?\s*No\.?)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)", re.IGNORECASE)),
)


def _detect_page_signals(text: str) -> tuple[DocumentType, Optional[str], bool]:
    """
    Detect (document_type, own_document_number, has_explicit_heading) for a single page.
    Explicitly ignores 'Original Invoice Number:' when determining a Credit/Debit Note's own number.
    """
    if not text or not text.strip():
        return DocumentType.UNKNOWN, None, False

    own_doc_num: Optional[str] = None
    matched_type: Optional[DocumentType] = None

    for dtype, pattern in _OWN_DOC_NUM_PATTERNS:
        m = pattern.search(text)
        if m:
            own_doc_num = m.group(1).strip(" \t\r\n,:")
            matched_type = dtype
            break

    has_credit_heading = bool(re.search(r"^\s*Credit\s+Note\b", text, re.IGNORECASE | re.MULTILINE))
    has_debit_heading = bool(re.search(r"^\s*Debit\s+Note\b", text, re.IGNORECASE | re.MULTILINE))
    has_invoice_heading = bool(re.search(r"^\s*Tax\s+Invoice\b", text, re.IGNORECASE | re.MULTILINE))

    if has_credit_heading:
        doc_type = DocumentType.CREDIT_NOTE
    elif has_debit_heading:
        doc_type = DocumentType.DEBIT_NOTE
    elif has_invoice_heading:
        doc_type = DocumentType.TAX_INVOICE
    elif matched_type is not None:
        doc_type = matched_type
    else:
        doc_type = DocumentType.UNKNOWN

    has_heading = has_credit_heading or has_debit_heading or has_invoice_heading or (own_doc_num is not None)
    return doc_type, own_doc_num, has_heading


def _is_continuation_page(text: str, current_doc_num: Optional[str], page_doc_num: Optional[str]) -> bool:
    if page_doc_num and current_doc_num and page_doc_num == current_doc_num:
        return True
    if re.search(r"\bpage\s+([2-9]|\d{2,})\s+of\s+\d+\b", text, re.IGNORECASE):
        return True
    if re.search(r"\bcontinued\b", text, re.IGNORECASE) and not page_doc_num:
        return True
    return False


def split_pages_into_documents(pages: List[PageText]) -> List[DocumentSegment]:
    """
    Group PDF/image pages into independent financial documents without cross-page contamination.
    - Starts a new segment when a new document number or new document heading is detected.
    - Groups continuation pages with their parent document when no conflicting doc number appears.
    - Never merges two distinct documents just because they share Vendor or Order ID.
    """
    if not pages:
        return []

    segments: List[DocumentSegment] = []

    for page in pages:
        doc_type, doc_num, has_heading = _detect_page_signals(page.text)

        if not segments:
            segments.append(
                DocumentSegment(
                    document_type=doc_type,
                    page_numbers=[page.page_number],
                    combined_text=page.text,
                    extraction_mode=page.extraction_mode,
                    warnings=list(page.warnings),
                    ocr_success=page.success,
                    detected_doc_number=doc_num,
                    boundary_uncertain=(doc_type == DocumentType.UNKNOWN and not doc_num),
                )
            )
            continue

        current = segments[-1]
        starts_new = False

        if doc_num and current.detected_doc_number and doc_num != current.detected_doc_number:
            starts_new = True
        elif doc_num and not current.detected_doc_number and has_heading:
            starts_new = True
        elif has_heading and not _is_continuation_page(page.text, current.detected_doc_number, doc_num):
            # New heading (e.g. page 1 of 1) starts a new document even if doc_num wasn't parsed
            starts_new = True

        if starts_new:
            segments.append(
                DocumentSegment(
                    document_type=doc_type,
                    page_numbers=[page.page_number],
                    combined_text=page.text,
                    extraction_mode=page.extraction_mode,
                    warnings=list(page.warnings),
                    ocr_success=page.success,
                    detected_doc_number=doc_num,
                    boundary_uncertain=(doc_type == DocumentType.UNKNOWN and not doc_num),
                )
            )
        else:
            current.page_numbers.append(page.page_number)
            if page.text:
                current.combined_text = (
                    f"{current.combined_text}\n\n{page.text}".strip()
                    if current.combined_text
                    else page.text
                )
            current.warnings.extend(page.warnings)
            current.ocr_success = current.ocr_success or page.success
            if current.document_type == DocumentType.UNKNOWN and doc_type != DocumentType.UNKNOWN:
                current.document_type = doc_type
            if not current.detected_doc_number and doc_num:
                current.detected_doc_number = doc_num

    return segments
