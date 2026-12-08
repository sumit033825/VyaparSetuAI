from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List

from fastapi import HTTPException, status

from app.models.common import POStatus
from app.models.purchase_order import POLineItem

TWO_DP = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(TWO_DP, rounding=ROUND_HALF_UP)


@dataclass
class ComputedPOTotals:
    computed_items: List[Dict[str, Any]]
    subtotal: Decimal
    discount_total: Decimal
    taxable_amount: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_amount: Decimal
    total_amount: Decimal


def calculate_po_totals(
    line_items: List[POLineItem],
    vendor_state_code: str,
    buyer_state_code: str,
) -> ComputedPOTotals:
    """Compute exact Decimal line-item and PO-level GST totals (CGST+SGST vs IGST)."""
    if not line_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Purchase order must contain at least one line item.",
        )

    is_intra_state = (vendor_state_code or "").strip() == (buyer_state_code or "").strip()

    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    taxable_amount = Decimal("0.00")
    cgst_total = Decimal("0.00")
    sgst_total = Decimal("0.00")
    igst_total = Decimal("0.00")
    computed_items: List[Dict[str, Any]] = []

    for item in line_items:
        qty = Decimal(str(item.quantity))
        price = Decimal(str(item.unit_price))
        disc = Decimal(str(item.discount or 0.0))
        rate = Decimal(str(item.gst_rate or 0.0))

        gross = _q(qty * price)
        if disc > gross:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Line item '{item.description}' discount cannot exceed gross amount.",
            )
        line_taxable = _q(gross - disc)
        line_tax = _q(line_taxable * rate / Decimal("100"))
        line_total = _q(line_taxable + line_tax)

        if is_intra_state:
            half_tax = _q(line_tax / Decimal("2"))
            other_half = _q(line_tax - half_tax)
            cgst_total += half_tax
            sgst_total += other_half
        else:
            igst_total += line_tax

        subtotal += gross
        discount_total += disc
        taxable_amount += line_taxable

        computed_items.append(
            {
                "sku": item.sku,
                "description": item.description,
                "hsn_sac": item.hsn_sac,
                "quantity": float(qty),
                "unit": item.unit,
                "unit_price": float(_q(price)),
                "discount": float(_q(disc)),
                "gst_rate": float(_q(rate)),
                "tax_amount": float(line_tax),
                "line_total": float(line_total),
                "received_quantity": float(item.received_quantity or 0.0),
                "invoiced_quantity": float(item.invoiced_quantity or 0.0),
            }
        )

    tax_amount = _q(cgst_total + sgst_total + igst_total)
    total_amount = _q(taxable_amount + tax_amount)

    return ComputedPOTotals(
        computed_items=computed_items,
        subtotal=_q(subtotal),
        discount_total=_q(discount_total),
        taxable_amount=_q(taxable_amount),
        cgst_total=_q(cgst_total),
        sgst_total=_q(sgst_total),
        igst_total=_q(igst_total),
        tax_amount=tax_amount,
        total_amount=total_amount,
    )


def build_status_history_entry(
    from_status: str | None,
    to_status: str,
    actor: str,
    notes: str | None = None,
) -> Dict[str, Any]:
    return {
        "from_status": from_status,
        "to_status": to_status,
        "actor": actor,
        "notes": notes,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def validate_po_transition(current_status: str, target_status: POStatus) -> None:
    """Enforce strict PO workflow transitions."""
    if current_status == POStatus.CANCELLED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cancelled purchase orders cannot be modified or transitioned.",
        )

    allowed = {
        POStatus.DRAFT.value: {POStatus.PENDING_APPROVAL, POStatus.CANCELLED},
        POStatus.PENDING_APPROVAL.value: {POStatus.APPROVED, POStatus.CANCELLED},
        POStatus.APPROVED.value: {POStatus.SENT_TO_VENDOR, POStatus.CANCELLED},
        POStatus.SENT_TO_VENDOR.value: {POStatus.PARTIALLY_RECEIVED, POStatus.COMPLETED, POStatus.CANCELLED},
        POStatus.PARTIALLY_RECEIVED.value: {POStatus.COMPLETED},
    }

    valid_targets = allowed.get(current_status, set())
    if target_status not in valid_targets:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid PO status transition: '{current_status}' -> '{target_status.value}'.",
        )
