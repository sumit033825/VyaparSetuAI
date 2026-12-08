from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import Settings
from app.models.common import InvoiceStatus
from app.services.extraction_service import parse_invoice_text
from app.services.validation_service import validate_extracted_invoice, validate_gstin


def test_gstin_validation_valid_and_invalid():
    ok, err = validate_gstin("27AABCU9603R1ZN")
    assert ok is True
    assert err is None

    ok_bad_fmt, err_fmt = validate_gstin("INVALID123")
    assert ok_bad_fmt is False
    assert "Invalid GSTIN format" in err_fmt

    # Valid format, invalid checksum digit (Z != A)
    ok_bad_chk, err_chk = validate_gstin("27AABCU9603R1ZA")
    assert ok_bad_chk is False
    assert "checksum mismatch" in err_chk


def test_parse_invoice_text_extracts_fields_without_inventing_missing():
    sample_text = """
    TAX INVOICE
    Vendor Name: Bharat Precision Components Pvt Ltd
    GSTIN: 27AABCU9603R1ZN
    Buyer Name: VyaparSetu Demo Buyer
    Buyer GSTIN: 27AAACV1234F1ZP
    Invoice No: BPC/26-27/0555
    PO No: PO-2026-1001
    Invoice Date: 2026-12-01
    Due Date: 2026-12-31
    Place of Supply: Maharashtra (27)
    1. CNC Steel Flange 7307 10 450.00 4500.00
    Subtotal: 4500.00
    CGST: 405.00
    SGST: 405.00
    Total GST: 810.00
    Grand Total: 5310.00
    """
    extracted = parse_invoice_text(sample_text)
    assert extracted.vendor_name == "Bharat Precision Components Pvt Ltd"
    assert extracted.vendor_gstin == "27AABCU9603R1ZN"
    assert extracted.buyer_name == "VyaparSetu Demo Buyer"
    assert extracted.buyer_gstin == "27AAACV1234F1ZP"
    assert extracted.invoice_number == "BPC/26-27/0555"
    assert extracted.po_number == "PO-2026-1001"
    assert extracted.invoice_date == date(2026, 12, 1)
    assert extracted.due_date == date(2026, 12, 31)
    assert extracted.place_of_supply == "Maharashtra (27)"
    assert extracted.subtotal == 4500.0
    assert extracted.cgst_total == 405.0
    assert extracted.sgst_total == 405.0
    assert extracted.total_gst == 810.0
    assert extracted.total_amount == 5310.0
    assert extracted.extraction_confidence == 1.0
    assert len(extracted.line_items) == 1
    assert extracted.line_items[0]["hsn_sac"] == "7307"


def test_parse_invoice_text_missing_fields_stay_none():
    extracted = parse_invoice_text("Partial text without numbers or GSTIN")
    assert extracted.vendor_gstin is None
    assert extracted.invoice_number is None
    assert extracted.invoice_date is None
    assert extracted.subtotal is None
    assert extracted.total_amount is None
    assert extracted.extraction_confidence < 0.5
    assert len(extracted.warnings) > 0


@pytest.mark.asyncio
async def test_validation_detects_math_mismatch_and_duplicates():
    extracted = parse_invoice_text(
        """
        Vendor Name: Test Supplier
        GSTIN: 27AABCU9603R1ZN
        Invoice No: INV-9001
        Invoice Date: 2026-12-01
        Subtotal: 1000.00
        CGST: 90.00
        SGST: 90.00
        Total GST: 180.00
        Grand Total: 1500.00
        """
    )

    fake_session = MagicMock()
    # First scalar: duplicate (vendor_gstin + invoice_number) found -> INV-EXISTING-1
    fake_session.scalar = AsyncMock(side_effect=["INV-EXISTING-1"])
    settings = Settings(GST_ROUNDING_TOLERANCE=2.0)

    res = await validate_extracted_invoice(
        extracted=extracted,
        file_hash_sha256="abc123",
        current_invoice_id="INV-NEW-1",
        session=fake_session,
        settings=settings,
        ocr_success=True,
    )
    assert res.status == InvoiceStatus.NEEDS_REVIEW
    assert res.is_duplicate is True
    assert res.duplicate_invoice_id == "INV-EXISTING-1"
    assert "grand_total_mismatch" in res.discrepancy_flags
    assert "duplicate_invoice_detected" in res.discrepancy_flags


@pytest.mark.asyncio
async def test_regression_sample_gst_invoice_layout_and_buyer_gstin_flag():
    sample_gst_invoice = """
    TAX INVOICE
    Supplier Name: Shree Ganesh Office Supplies
    GSTIN: 27AABCU9603R1ZN
    Buyer Name: VyaparSetu SME Demo Corp
    Buyer GSTIN: 27AAACS1234A1Z1
    Invoice No: SGOS/2026-27/0042
    Invoice Date: 08-Dec-2026
    Place of Supply: Maharashtra (27)

    Description | HSN | Qty | Unit Price | Taxable Amount
    1 Ergonomic Office Chair 9401 1 2,500.00 2,500.00
    2 Wireless Keyboard Combo 8471 2 650.00 1,300.00

    Taxable Amount: ₹3,800.00
    CGST (9%): ₹342.00
    SGST (9%): ₹342.00
    Total GST: ₹684.00
    Grand Total: ₹4,484.00
    """
    extracted = parse_invoice_text(sample_gst_invoice)
    assert extracted.invoice_number == "SGOS/2026-27/0042"
    assert extracted.invoice_date == date(2026, 12, 8)
    assert extracted.subtotal == 3800.0
    assert extracted.cgst_total == 342.0
    assert extracted.sgst_total == 342.0
    assert extracted.igst_total == 0.0
    assert extracted.total_gst == 684.0
    assert extracted.total_amount == 4484.0
    assert extracted.extraction_confidence == 1.0

    # Fictional invalid buyer GSTIN must still be flagged by checksum validation
    fake_session = MagicMock()
    fake_session.scalar = AsyncMock(return_value=None)
    res = await validate_extracted_invoice(
        extracted=extracted,
        file_hash_sha256="samplehash",
        current_invoice_id="INV-SAMPLE-1",
        session=fake_session,
        settings=Settings(GST_ROUNDING_TOLERANCE=2.0),
        ocr_success=True,
    )
    assert "buyer_gstin_invalid" in res.discrepancy_flags
    assert res.status == InvoiceStatus.NEEDS_REVIEW


def test_multiline_and_alternate_date_formats_extraction():
    multiline_invoice = """
    Kaveri Cloud Services
    GSTIN: 29AAACK7712M1Z3
    Invoice Number: KCS/2026/119
    Invoice Date: 08/12/2026
    Due Date: 23-12-2026
    Taxable Value
    INR 10,000.00
    IGST @ 18%
    1,800.00
    Amount Payable: ₹11,800.00
    """
    extracted = parse_invoice_text(multiline_invoice)
    assert extracted.invoice_date == date(2026, 12, 8)
    assert extracted.due_date == date(2026, 12, 23)
    assert extracted.subtotal == 10000.0
    assert extracted.igst_total == 1800.0
    assert extracted.total_gst == 1800.0
    assert extracted.total_amount == 11800.0


def test_missing_critical_fields_cap_confidence():
    partial = parse_invoice_text(
        """
        Vendor Name: Partial Vendor
        GSTIN: 27AABCU9603R1ZN
        Invoice No: PART-01
        Invoice Date: 08-Dec-2026
        """
    )
    assert partial.subtotal is None
    assert partial.total_amount is None
    assert partial.extraction_confidence <= 0.65
    assert len(partial.warnings) > 0


def test_actual_sample_pdf_pymupdf_text_with_glyph_prefix():
    actual_sample_text = (
        "TAX INVOICE\n"
        "SYNTHETIC DEMO DOCUMENT — NOT A REAL TAX INVOICE\n"
        "SHREE GANESH OFFICE SUPPLIES\n"
        "Demo Business Address, Indore, Madhya Pradesh -\n452001\n"
        "GSTIN: 27AAPFU0939F1ZV\n"
        "Email: billing@example.test\n"
        "Invoice Details\n"
        "Invoice No: SGOS/2026-27/0042\n"
        "Invoice Date: 08-Dec-2026\n"
        "Due Date: 22-Dec-2026\n"
        "Place of Supply: Madhya Pradesh (23)\n"
        "Bill To\n"
        "ABC Retail Store (Demo Buyer)\n"
        "Indore, Madhya Pradesh - 452001\n"
        "GSTIN: 23AAACR5055K1Z5\n"
        "Tax Summary\nAmount\n"
        "Taxable Amount\nI3,800.00\n"
        "CGST @ 9%\nI342.00\n"
        "SGST @ 9%\nI342.00\n"
        "Total GST\nI684.00\n"
        "Grand Total\nI4,484.00\n"
    )
    extracted = parse_invoice_text(actual_sample_text)
    assert extracted.vendor_name == "SHREE GANESH OFFICE SUPPLIES"
    assert extracted.vendor_gstin == "27AAPFU0939F1ZV"
    assert extracted.buyer_gstin == "23AAACR5055K1Z5"
    assert extracted.invoice_number == "SGOS/2026-27/0042"
    assert extracted.invoice_date == date(2026, 12, 8)
    assert extracted.due_date == date(2026, 12, 22)
    assert extracted.subtotal == 3800.0
    assert extracted.cgst_total == 342.0
    assert extracted.sgst_total == 342.0
    assert extracted.total_gst == 684.0
    assert extracted.total_amount == 4484.0
    assert extracted.extraction_confidence == 1.0


def test_sanitized_flipkart_invoice_layout():
    sanitized_flipkart = (
        "E. & O.E.\n"
        "page 1 of 1\n"
        "Bill To\n"
        "Demo Customer\n"
        "Indore 452001 Madhya Pradesh\n"
        "Order ID:\nOD334295778344957100\n"
        "01-05-2025\nOrder Date:\n"
        "06-05-2025\nInvoice Date:\n"
        "Invoice Number # FAJFVN2600005072\n"
        "Tax Invoice\n"
        "Sold By:\nTAMS Overseas LLP ,\n"
        "GSTIN - 06AAHFT7456J2ZO\n"
        "Total\n2\n27494.00\n-6040.00\n27117.80\n4881.20\n21454.00\n"
        "Grand Total\n₹ 21454.00\n"
    )
    extracted = parse_invoice_text(sanitized_flipkart)
    assert extracted.vendor_name == "TAMS Overseas LLP"
    assert extracted.vendor_gstin == "06AAHFT7456J2ZO"
    assert extracted.invoice_number == "FAJFVN2600005072"
    assert extracted.invoice_date == date(2025, 5, 6)
    assert extracted.subtotal == 27117.80
    assert extracted.igst_total == 4881.20
    assert extracted.total_gst == 4881.20
    assert extracted.total_amount == 21454.0
    assert extracted.extraction_confidence == 1.0
