from datetime import date
from unittest.mock import AsyncMock, MagicMock

import fitz
import httpx
import pytest

from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.db.models import DocumentBatchORM, InvoiceORM
from app.main import app
from app.models.common import DocumentType, InvoiceStatus
from app.services.document_splitter import split_pages_into_documents
from app.services.extraction_service import parse_invoice_text
from app.services.ocr_service import PageText
from app.services.privacy_service import mask_sensitive_text
from app.services.validation_service import compute_signed_reconciled_total, validate_extracted_invoice


def _make_multipage_pdf(page_texts: list[str]) -> bytes:
    doc = fitz.open()
    for txt in page_texts:
        page = doc.new_page()
        page.insert_text((50, 50), txt)
    data = doc.tobytes()
    doc.close()
    return data


def test_seven_page_mixed_document_splitting_and_isolation():
    pages = [
        PageText(
            page_number=1,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Invoice Number # FAT5MY2600005040\nTax Invoice\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹ 69.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=2,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Invoice Number # SAADF92600003051\nTax Invoice\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹ 199.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=3,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Invoice Number # SAADF92600001943\nTax Invoice\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹ 199.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=4,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Original Invoice Number:\nFAJFVN2600005072\n"
                "Credit Note Number # PP6MOH2600011931\nCredit Note\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹ 10,450.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=5,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Original Invoice Number:\nSAADF92600003051\n"
                "Credit Note Number # SAADGC2600001529\nCredit Note\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹ 199.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=6,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Original Invoice Number:\nFAJFVN2600005072\n"
                "Debit Note Number # DD8G6Y2600012639\nDebit Note\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\nGrand Total\n₹\n10545.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=7,
            text=(
                "Order ID: OD334295778344957100\n06-05-2025\nInvoice Date:\n"
                "Invoice Number # FAJFVN2600005072\nTax Invoice\nSold By:\nTAMS Overseas LLP\n"
                "GSTIN - 06AAHFT7456J2ZO\n"
                "Product Exchange\n1\n-4545.00\n-6000.00\n0.00\n0.00\n-10545.00\n"
                "Total\n2\n27494.00\n-6040.00\n27117.80\n4881.20\n21454.00\n"
                "Grand Total\n₹ 21454.00\n"
            ),
            extraction_mode="pymupdf_digital_pdf",
        ),
    ]

    segments = split_pages_into_documents(pages)
    assert len(segments) == 7

    expected = [
        (DocumentType.TAX_INVOICE, "FAT5MY2600005040", 69.0, [1]),
        (DocumentType.TAX_INVOICE, "SAADF92600003051", 199.0, [2]),
        (DocumentType.TAX_INVOICE, "SAADF92600001943", 199.0, [3]),
        (DocumentType.CREDIT_NOTE, "PP6MOH2600011931", 10450.0, [4]),
        (DocumentType.CREDIT_NOTE, "SAADGC2600001529", 199.0, [5]),
        (DocumentType.DEBIT_NOTE, "DD8G6Y2600012639", 10545.0, [6]),
        (DocumentType.TAX_INVOICE, "FAJFVN2600005072", 21454.0, [7]),
    ]

    for seg, (exp_type, exp_num, exp_total, exp_pages) in zip(segments, expected):
        ext = parse_invoice_text(
            seg.combined_text,
            document_type_hint=seg.document_type,
            source_page_numbers=seg.page_numbers,
        )
        assert ext.document_type == exp_type
        assert ext.invoice_number == exp_num
        assert ext.total_amount == exp_total
        assert ext.source_page_numbers == exp_pages


def test_multipage_document_continuation_grouping():
    pages = [
        PageText(
            page_number=1,
            text="Tax Invoice\nInvoice No: MULTI/2026/001\nVendor Name: Acme Corp\npage 1 of 2\n",
            extraction_mode="pymupdf_digital_pdf",
        ),
        PageText(
            page_number=2,
            text="page 2 of 2\nSubtotal: 1000.00\nIGST: 180.00\nGrand Total: 1180.00\n",
            extraction_mode="pymupdf_digital_pdf",
        ),
    ]
    segments = split_pages_into_documents(pages)
    assert len(segments) == 1
    assert segments[0].page_numbers == [1, 2]
    ext = parse_invoice_text(
        segments[0].combined_text,
        document_type_hint=segments[0].document_type,
        source_page_numbers=segments[0].page_numbers,
    )
    assert ext.invoice_number == "MULTI/2026/001"
    assert ext.subtotal == 1000.0
    assert ext.total_amount == 1180.0


@pytest.mark.asyncio
async def test_signed_reconciliation_with_exchange_adjustment():
    text = (
        "Tax Invoice\n"
        "Invoice Number # FAJFVN2600005072\n"
        "06-05-2025\nInvoice Date:\n"
        "Sold By:\nTAMS Overseas LLP\n"
        "GSTIN - 27AABCU9603R1ZN\n"
        "Product Exchange\n1\n-4545.00\n-6000.00\n0.00\n0.00\n-10545.00\n"
        "Total\n2\n27494.00\n-6040.00\n27117.80\n4881.20\n21454.00\n"
        "Grand Total\n₹ 21454.00\n"
    )
    ext = parse_invoice_text(text, document_type_hint=DocumentType.TAX_INVOICE, source_page_numbers=[7])
    assert ext.subtotal == 27117.80
    assert ext.igst_total == 4881.20
    assert ext.exchange_adjustment == -10545.00
    assert ext.shipping_adjustment == 0.0
    assert ext.total_amount == 21454.00

    reconciled = compute_signed_reconciled_total(ext)
    assert reconciled == 21454.00

    fake_session = MagicMock()
    fake_session.scalar = AsyncMock(return_value=None)
    res = await validate_extracted_invoice(
        extracted=ext,
        file_hash_sha256="hash",
        current_invoice_id="INV-1",
        session=fake_session,
        settings=Settings(GST_ROUNDING_TOLERANCE=2.0),
        ocr_success=True,
    )
    assert res.reconciled_total == 21454.00
    assert res.status == InvoiceStatus.VALIDATED
    assert "grand_total_mismatch" not in res.discrepancy_flags


def test_privacy_masking_masks_phone_imei_pan_email():
    raw = (
        "Customer Phone: +91-9876543210\n"
        "IMEI/Serial No: 866751074978959\n"
        "PAN: AJEPA2477N\n"
        "Email: customer@example.com\n"
    )
    masked = mask_sensitive_text(raw)
    assert "9876543210" not in masked
    assert "866751074978959" not in masked
    assert "AJEPA2477N" not in masked
    assert "customer@example.com" not in masked
    assert "******3210" in masked
    assert "***8959" in masked
    assert "AJ***77N" in masked


@pytest.mark.asyncio
async def test_multi_document_upload_creates_batch_and_children(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    pdf_bytes = _make_multipage_pdf(
        [
            "Tax Invoice\nVendor Name: Acme\nGSTIN: 27AABCU9603R1ZN\nInvoice No: INV-10\nInvoice Date: 2026-12-01\nSubtotal: 100.00\nIGST: 18.00\nGrand Total: 118.00\n",
            "Credit Note\nVendor Name: Acme\nGSTIN: 27AABCU9603R1ZN\nCredit Note No: CN-10\nOriginal Invoice No: INV-10\nInvoice Date: 2026-12-02\nSubtotal: 50.00\nIGST: 9.00\nGrand Total: 59.00\n",
        ]
    )

    added = []
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("bundle.pdf", pdf_bytes, "application/pdf")},
            )
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()

    assert resp.status_code == 201
    data = resp.json()
    assert data["detected_document_count"] == 2
    assert len(data["documents"]) == 2
    assert data["documents"][0]["document_type"] == "TAX_INVOICE"
    assert data["documents"][1]["document_type"] == "CREDIT_NOTE"
    assert data["documents"][1]["original_invoice_number"] == "INV-10"
    assert sum(1 for x in added if isinstance(x, DocumentBatchORM)) == 1
    assert sum(1 for x in added if isinstance(x, InvoiceORM)) == 2
