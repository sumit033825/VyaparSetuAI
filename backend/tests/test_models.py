from datetime import date

import pytest
from pydantic import ValidationError

from app.models.common import ApprovalActionType, ApprovalStatus, InvoiceStatus
from app.models.governance import ApprovalRequest
from app.models.invoice import Invoice, InvoiceLineItem
from app.models.vendor import Vendor
from app.seed.seed_data import build_demo_invoices, build_demo_purchase_orders, build_demo_vendors


def test_vendor_requires_15_char_gstin():
    with pytest.raises(ValidationError):
        Vendor(
            vendor_id="V1",
            name="Test Vendor",
            gstin="SHORTGSTIN",
            state_code="27",
        )


def test_demo_seed_builders_mark_synthetic_demo_origin():
    vendors = build_demo_vendors()
    pos = build_demo_purchase_orders()
    invoices = build_demo_invoices()

    assert len(vendors) == 3
    assert len(pos) == 2
    assert len(invoices) == 3
    assert all(v["is_demo_data"] is True and v["data_origin"] == "synthetic_demo" for v in vendors)
    assert all(p["is_demo_data"] is True and p["data_origin"] == "synthetic_demo" for p in pos)
    assert all(i["is_demo_data"] is True and i["data_origin"] == "synthetic_demo" for i in invoices)


def test_invoice_and_approval_defaults():
    inv = Invoice(
        invoice_id="INV-1",
        invoice_number="INV/001",
        vendor_name="Acme SME",
        invoice_date=date(2026, 12, 1),
        line_items=[
            InvoiceLineItem(
                description="Widget",
                quantity=2,
                unit_price=100.0,
                taxable_value=200.0,
                gst_rate=18.0,
                cgst_amount=18.0,
                sgst_amount=18.0,
            )
        ],
        subtotal=200.0,
        cgst_total=18.0,
        sgst_total=18.0,
        total_amount=236.0,
    )
    assert inv.status == InvoiceStatus.UPLOADED
    assert inv.is_demo_data is False

    req = ApprovalRequest(
        approval_id="APR-1",
        invoice_id="INV-1",
        action_type=ApprovalActionType.SEND_CLARIFICATION_EMAIL,
    )
    assert req.status == ApprovalStatus.PENDING
