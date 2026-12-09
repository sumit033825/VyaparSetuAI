from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import InvoiceORM, PurchaseOrderItemORM, PurchaseOrderORM, VendorORM
from app.models.common import InvoiceStatus
from app.models.invoice import Invoice, InvoiceLineItem
from app.models.purchase_order import POLineItem, PurchaseOrder
from app.models.vendor import Vendor


def build_demo_vendors() -> List[Dict[str, Any]]:
    vendors = [
        Vendor(
            vendor_id="VND-DEMO-001",
            name="Bharat Precision Components Pvt Ltd",
            gstin="27AABCU9603R1ZM",
            state_code="27",
            email="billing@bharatprecision.example.in",
            category="Manufacturing",
            risk_score=12.0,
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
        Vendor(
            vendor_id="VND-DEMO-002",
            name="Narmada Packaging Solutions LLP",
            gstin="24AAEFN4821K1Z8",
            state_code="24",
            email="accounts@narmadapack.example.in",
            category="Packaging",
            risk_score=28.5,
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
        Vendor(
            vendor_id="VND-DEMO-003",
            name="Kaveri Cloud & IT Infra Services",
            gstin="29AAACK7712M1Z3",
            state_code="29",
            email="finance@kaveriinfra.example.in",
            category="IT Services",
            risk_score=8.0,
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
    ]
    return [v.model_dump(mode="json") for v in vendors]


def build_demo_purchase_orders() -> List[Dict[str, Any]]:
    pos = [
        PurchaseOrder(
            po_number="PO-2026-1001",
            vendor_id="VND-DEMO-001",
            vendor_name="Bharat Precision Components Pvt Ltd",
            vendor_gstin="27AABCU9603R1ZM",
            buyer_state_code="27",
            issue_date=date(2026, 11, 10),
            line_items=[
                POLineItem(
                    sku="CMP-884",
                    description="CNC Machined Steel Flange 40mm",
                    hsn_sac="7307",
                    quantity=100,
                    unit_price=450.0,
                    gst_rate=18.0,
                )
            ],
            subtotal=45000.0,
            tax_amount=8100.0,
            total_amount=53100.0,
            status="open",
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
        PurchaseOrder(
            po_number="PO-2026-1002",
            vendor_id="VND-DEMO-002",
            vendor_name="Narmada Packaging Solutions LLP",
            vendor_gstin="24AAEFN4821K1Z8",
            buyer_state_code="27",
            issue_date=date(2026, 11, 14),
            line_items=[
                POLineItem(
                    sku="PKG-210",
                    description="Corrugated Export Cartons (5-Ply)",
                    hsn_sac="4819",
                    quantity=500,
                    unit_price=60.0,
                    gst_rate=18.0,
                )
            ],
            subtotal=30000.0,
            tax_amount=5400.0,
            total_amount=35400.0,
            status="open",
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
    ]
    return [p.model_dump(mode="json") for p in pos]


def build_demo_invoices() -> List[Dict[str, Any]]:
    invoices = [
        Invoice(
            invoice_id="INV-DEMO-001",
            invoice_number="BPC/26-27/0412",
            vendor_id="VND-DEMO-001",
            vendor_name="Bharat Precision Components Pvt Ltd",
            vendor_gstin="27AABCU9603R1ZM",
            buyer_gstin="27AAACV1234F1Z5",
            po_number="PO-2026-1001",
            invoice_date=date(2026, 11, 18),
            due_date=date(2026, 12, 18),
            line_items=[
                InvoiceLineItem(
                    description="CNC Machined Steel Flange 40mm",
                    hsn_sac="7307",
                    quantity=100,
                    unit_price=450.0,
                    taxable_value=45000.0,
                    gst_rate=18.0,
                    cgst_amount=4050.0,
                    sgst_amount=4050.0,
                    igst_amount=0.0,
                )
            ],
            subtotal=45000.0,
            cgst_total=4050.0,
            sgst_total=4050.0,
            igst_total=0.0,
            total_amount=53100.0,
            status=InvoiceStatus.VALIDATED,
            discrepancy_flags=[],
            extraction_mode="synthetic_demo",
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
        Invoice(
            invoice_id="INV-DEMO-002",
            invoice_number="NPS/26-27/0198",
            vendor_id="VND-DEMO-002",
            vendor_name="Narmada Packaging Solutions LLP",
            vendor_gstin="24AAEFN4821K1Z8",
            buyer_gstin="27AAACV1234F1Z5",
            po_number="PO-2026-1002",
            invoice_date=date(2026, 11, 20),
            due_date=date(2026, 12, 20),
            line_items=[
                InvoiceLineItem(
                    description="Corrugated Export Cartons (5-Ply)",
                    hsn_sac="4819",
                    quantity=500,
                    unit_price=68.0,
                    taxable_value=34000.0,
                    gst_rate=18.0,
                    cgst_amount=0.0,
                    sgst_amount=0.0,
                    igst_amount=6120.0,
                )
            ],
            subtotal=34000.0,
            cgst_total=0.0,
            sgst_total=0.0,
            igst_total=6120.0,
            total_amount=40120.0,
            status=InvoiceStatus.FLAGGED,
            discrepancy_flags=["po_unit_price_variance"],
            extraction_mode="synthetic_demo",
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
        Invoice(
            invoice_id="INV-DEMO-003",
            invoice_number="KIS/26-27/0089",
            vendor_id="VND-DEMO-003",
            vendor_name="Kaveri Cloud & IT Infra Services",
            vendor_gstin="29AAACK7712M1Z3",
            buyer_gstin="27AAACV1234F1Z5",
            po_number=None,
            invoice_date=date(2026, 11, 25),
            due_date=date(2026, 12, 25),
            line_items=[
                InvoiceLineItem(
                    description="Managed Backup & Server Monitoring (Nov 2026)",
                    hsn_sac="998313",
                    quantity=1,
                    unit_price=18000.0,
                    taxable_value=18000.0,
                    gst_rate=18.0,
                    cgst_amount=0.0,
                    sgst_amount=0.0,
                    igst_amount=3240.0,
                )
            ],
            subtotal=18000.0,
            cgst_total=0.0,
            sgst_total=0.0,
            igst_total=3240.0,
            total_amount=21240.0,
            status=InvoiceStatus.PENDING_APPROVAL,
            discrepancy_flags=["missing_purchase_order"],
            extraction_mode="synthetic_demo",
            is_demo_data=True,
            data_origin="synthetic_demo",
        ),
    ]
    return [inv.model_dump(mode="json") for inv in invoices]


async def seed_demo_data_if_empty(
    session: AsyncSession,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, int]:
    """Insert synthetic demo records only when workspace tables are empty."""
    inserted = {"vendors": 0, "purchase_orders": 0, "invoices": 0}

    vendor_stmt = select(func.count()).select_from(VendorORM)
    if workspace_id is not None:
        vendor_stmt = vendor_stmt.where(VendorORM.workspace_id == workspace_id)
    vendor_count = await session.scalar(vendor_stmt)
    if (vendor_count or 0) == 0:
        for row in build_demo_vendors():
            session.add(
                VendorORM(
                    vendor_id=row["vendor_id"],
                    workspace_id=workspace_id,
                    name=row["name"],
                    gstin=row["gstin"],
                    state_code=row["state_code"],
                    email=row["email"],
                    category=row["category"],
                    gst_live_verification_status=row["gst_live_verification_status"],
                    risk_score=Decimal(str(row["risk_score"])),
                    is_demo_data=True,
                    data_origin="synthetic_demo",
                )
            )
            inserted["vendors"] += 1
        await session.flush()

    po_stmt = select(func.count()).select_from(PurchaseOrderORM)
    if workspace_id is not None:
        po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
    po_count = await session.scalar(po_stmt)
    if (po_count or 0) == 0:
        for row in build_demo_purchase_orders():
            session.add(
                PurchaseOrderORM(
                    po_id=row["po_number"],
                    workspace_id=workspace_id,
                    po_number=row["po_number"],
                    vendor_id=row["vendor_id"],
                    vendor_name=row["vendor_name"],
                    vendor_gstin=row["vendor_gstin"],
                    buyer_state_code=row["buyer_state_code"],
                    issue_date=date.fromisoformat(row["issue_date"]),
                    currency=row["currency"],
                    line_items=row["line_items"],
                    subtotal=Decimal(str(row["subtotal"])),
                    taxable_amount=Decimal(str(row["subtotal"])),
                    tax_amount=Decimal(str(row["tax_amount"])),
                    total_amount=Decimal(str(row["total_amount"])),
                    remaining_balance=Decimal(str(row["total_amount"])),
                    status=row["status"],
                    is_demo_data=True,
                    data_origin="synthetic_demo",
                )
            )
            for li in row["line_items"]:
                qty = Decimal(str(li.get("quantity", 1)))
                price = Decimal(str(li.get("unit_price", 0)))
                rate = Decimal(str(li.get("gst_rate", 18)))
                tax = (qty * price * rate / Decimal("100")).quantize(Decimal("0.01"))
                session.add(
                    PurchaseOrderItemORM(
                        po_id=row["po_number"],
                        workspace_id=workspace_id,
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
                        received_quantity=Decimal("0"),
                        invoiced_quantity=Decimal("0"),
                        is_demo_data=True,
                        data_origin="synthetic_demo",
                    )
                )
            inserted["purchase_orders"] += 1
        await session.flush()

    inv_stmt = select(func.count()).select_from(InvoiceORM)
    if workspace_id is not None:
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
    inv_count = await session.scalar(inv_stmt)
    if (inv_count or 0) == 0:
        for row in build_demo_invoices():
            session.add(
                InvoiceORM(
                    invoice_id=row["invoice_id"],
                    workspace_id=workspace_id,
                    invoice_number=row["invoice_number"],
                    vendor_id=row["vendor_id"],
                    vendor_name=row["vendor_name"],
                    vendor_gstin=row["vendor_gstin"],
                    buyer_gstin=row["buyer_gstin"],
                    po_number=row["po_number"],
                    invoice_date=date.fromisoformat(row["invoice_date"]),
                    due_date=date.fromisoformat(row["due_date"]) if row["due_date"] else None,
                    currency=row["currency"],
                    line_items=row["line_items"],
                    subtotal=Decimal(str(row["subtotal"])),
                    cgst_total=Decimal(str(row["cgst_total"])),
                    sgst_total=Decimal(str(row["sgst_total"])),
                    igst_total=Decimal(str(row["igst_total"])),
                    total_amount=Decimal(str(row["total_amount"])),
                    status=row["status"],
                    discrepancy_flags=row["discrepancy_flags"],
                    extraction_mode=row["extraction_mode"],
                    is_demo_data=True,
                    data_origin="synthetic_demo",
                )
            )
            inserted["invoices"] += 1

    await session.commit()
    return inserted
