import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.db.models import (
    GoodsReceiptItemORM,
    GoodsReceiptORM,
    InvoiceORM,
    PurchaseOrderItemORM,
    PurchaseOrderORM,
    VendorORM,
)
from app.models.reconciliation import ReconciliationStatus


@dataclass
class LineComparisonResult:
    po_item_id: Optional[Any]
    description: str
    hsn_sac: Optional[str]
    ordered_quantity: Optional[Decimal]
    received_quantity: Optional[Decimal]
    invoiced_quantity: Optional[Decimal]
    po_unit_price: Optional[Decimal]
    invoice_unit_price: Optional[Decimal]
    po_taxable_amount: Optional[Decimal]
    invoice_taxable_amount: Optional[Decimal]
    status: str
    discrepancies: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ThreeWayMatchOutput:
    status: ReconciliationStatus
    match_score: Decimal
    po_id: Optional[str]
    vendor_id: Optional[str]
    grn_ids: List[str]
    discrepancies: List[Dict[str, Any]]
    evidence_snapshot: Dict[str, Any]
    line_comparisons: List[LineComparisonResult]


def _tokens(text: Optional[str]) -> set[str]:
    if not text:
        return set()
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _find_best_po_item(
    inv_item: Dict[str, Any], po_items: List[PurchaseOrderItemORM]
) -> Optional[PurchaseOrderItemORM]:
    inv_hsn = (inv_item.get("hsn_sac") or "").strip()
    inv_tokens = _tokens(inv_item.get("description"))

    best_item: Optional[PurchaseOrderItemORM] = None
    best_score = 0.0

    for po_item in po_items:
        score = 0.0
        if inv_hsn and po_item.hsn_sac and inv_hsn == po_item.hsn_sac.strip():
            score += 2.0
        po_tokens = _tokens(po_item.description)
        if inv_tokens and po_tokens:
            overlap = len(inv_tokens & po_tokens) / max(1, len(inv_tokens | po_tokens))
            score += overlap * 3.0
        if score > best_score:
            best_score = score
            best_item = po_item

    if best_item is not None and best_score >= 0.4:
        return best_item
    if len(po_items) == 1 and len(inv_tokens) > 0:
        # Only match 1:1 if there is a single PO item and no conflicting HSN
        only = po_items[0]
        if not (inv_hsn and only.hsn_sac and inv_hsn != only.hsn_sac.strip()):
            return only
    return None


def run_three_way_reconciliation(
    invoice: InvoiceORM,
    po: Optional[PurchaseOrderORM],
    po_items: List[PurchaseOrderItemORM],
    grns: List[GoodsReceiptORM],
    grn_items: List[GoodsReceiptItemORM],
    vendor: Optional[VendorORM],
    settings: Settings,
) -> ThreeWayMatchOutput:
    """
    Deterministic, evidence-based 3-Way Matching: PO <-> GRN <-> Invoice.
    Never invents missing values; hard failures always prevent MATCHED status.
    """
    discrepancies: List[Dict[str, Any]] = []
    line_comparisons: List[LineComparisonResult] = []
    tol = Decimal(str(settings.GST_ROUNDING_TOLERANCE))

    # Deduplicate GRNs by grn_id to prevent double-counting
    unique_grns = {g.grn_id: g for g in grns if g.status != "CANCELLED"}
    grn_ids = sorted(unique_grns.keys())

    # Sum received quantities per po_item_id across distinct GRNs (deduped by grn_item.id)
    received_by_po_item: Dict[str, Decimal] = {}
    seen_grn_item_ids = set()
    for gi in grn_items:
        if gi.grn_id not in unique_grns or gi.id in seen_grn_item_ids:
            continue
        seen_grn_item_ids.add(gi.id)
        key = str(gi.po_item_id)
        received_by_po_item[key] = received_by_po_item.get(key, Decimal("0.000")) + Decimal(
            str(gi.received_quantity or 0)
        )

    evidence_snapshot: Dict[str, Any] = {
        "invoice": {
            "invoice_id": invoice.invoice_id,
            "invoice_number": invoice.invoice_number,
            "vendor_id": invoice.vendor_id,
            "vendor_gstin": invoice.vendor_gstin,
            "po_number": invoice.po_number,
            "subtotal": float(invoice.subtotal) if invoice.subtotal is not None else None,
            "cgst_total": float(invoice.cgst_total or 0),
            "sgst_total": float(invoice.sgst_total or 0),
            "igst_total": float(invoice.igst_total or 0),
            "total_amount": float(invoice.total_amount) if invoice.total_amount is not None else None,
        },
        "purchase_order": {
            "po_id": po.po_id if po else None,
            "po_number": po.po_number if po else None,
            "vendor_id": po.vendor_id if po else None,
            "vendor_gstin": po.vendor_gstin if po else None,
            "status": po.status if po else None,
            "taxable_amount": float(po.taxable_amount or po.subtotal) if po else None,
            "cgst_total": float(po.cgst_total or 0) if po else None,
            "sgst_total": float(po.sgst_total or 0) if po else None,
            "igst_total": float(po.igst_total or 0) if po else None,
            "total_amount": float(po.total_amount) if po else None,
        },
        "goods_receipts": {
            "grn_ids": grn_ids,
            "grn_count": len(grn_ids),
            "total_received_quantity": float(sum(received_by_po_item.values(), Decimal("0.000"))),
        },
    }

    # 1. Missing PO check
    if po is None:
        discrepancies.append(
            {
                "field": "po_number",
                "expected": "Approved Purchase Order",
                "actual": invoice.po_number,
                "source_document": "invoice",
                "explanation": "No matching Purchase Order found for this invoice.",
            }
        )
        return ThreeWayMatchOutput(
            status=ReconciliationStatus.MISSING_PO,
            match_score=Decimal("0.00"),
            po_id=None,
            vendor_id=invoice.vendor_id,
            grn_ids=[],
            discrepancies=discrepancies,
            evidence_snapshot=evidence_snapshot,
            line_comparisons=[],
        )

    po_key = po.po_id or po.po_number
    hard_failure = False
    missing_evidence = False
    is_partial = False

    # 2. Vendor & GSTIN matching
    if invoice.vendor_id and invoice.vendor_id != po.vendor_id:
        hard_failure = True
        discrepancies.append(
            {
                "field": "vendor_id",
                "expected": po.vendor_id,
                "actual": invoice.vendor_id,
                "source_document": "invoice vs purchase_order",
                "explanation": f"Invoice vendor '{invoice.vendor_id}' does not match PO vendor '{po.vendor_id}'.",
            }
        )

    inv_gstin = (invoice.vendor_gstin or "").strip().upper()
    po_gstin = (po.vendor_gstin or "").strip().upper()
    if not inv_gstin:
        missing_evidence = True
        discrepancies.append(
            {
                "field": "vendor_gstin",
                "expected": po_gstin,
                "actual": None,
                "source_document": "invoice",
                "explanation": "Invoice vendor GSTIN is missing; cannot verify vendor identity.",
            }
        )
    elif inv_gstin != po_gstin:
        hard_failure = True
        discrepancies.append(
            {
                "field": "vendor_gstin",
                "expected": po_gstin,
                "actual": inv_gstin,
                "source_document": "invoice vs purchase_order",
                "explanation": f"Invoice GSTIN '{inv_gstin}' differs from PO GSTIN '{po_gstin}'.",
            }
        )

    # 3. Missing GRN check (hard requirement for 3-way match)
    if not grn_ids:
        discrepancies.append(
            {
                "field": "goods_receipts",
                "expected": f"At least one GRN for PO {po.po_number}",
                "actual": "0 GRNs",
                "source_document": "goods_receipts",
                "explanation": f"No Goods Receipt Note (GRN) recorded for PO '{po.po_number}'.",
            }
        )
        return ThreeWayMatchOutput(
            status=ReconciliationStatus.MISSING_GRN,
            match_score=Decimal("35.00") if not hard_failure else Decimal("15.00"),
            po_id=po_key,
            vendor_id=po.vendor_id,
            grn_ids=[],
            discrepancies=discrepancies,
            evidence_snapshot=evidence_snapshot,
            line_comparisons=[],
        )

    # 4. Line-item 3-way matching
    inv_items = list(invoice.line_items or [])
    if inv_items and po_items:
        for inv_item in inv_items:
            desc = inv_item.get("description") or "Unnamed Item"
            hsn = inv_item.get("hsn_sac")
            inv_qty = Decimal(str(inv_item.get("quantity"))) if inv_item.get("quantity") is not None else None
            inv_price = Decimal(str(inv_item.get("unit_price"))) if inv_item.get("unit_price") is not None else None
            inv_taxable = (
                Decimal(str(inv_item.get("taxable_value")))
                if inv_item.get("taxable_value") is not None
                else None
            )

            matched_po_item = _find_best_po_item(inv_item, po_items)
            if matched_po_item is None:
                hard_failure = True
                line_disc = [
                    {
                        "field": "line_item",
                        "expected": "Matching PO line item",
                        "actual": desc,
                        "source_document": "invoice vs purchase_order_items",
                        "explanation": f"Invoice line item '{desc}' could not be matched to PO '{po.po_number}'.",
                    }
                ]
                discrepancies.extend(line_disc)
                line_comparisons.append(
                    LineComparisonResult(
                        po_item_id=None,
                        description=desc,
                        hsn_sac=hsn,
                        ordered_quantity=None,
                        received_quantity=None,
                        invoiced_quantity=inv_qty,
                        po_unit_price=None,
                        invoice_unit_price=inv_price,
                        po_taxable_amount=None,
                        invoice_taxable_amount=inv_taxable,
                        status="UNMATCHED",
                        discrepancies=line_disc,
                    )
                )
                continue

            ordered_qty = Decimal(str(matched_po_item.quantity))
            received_qty = received_by_po_item.get(str(matched_po_item.id), Decimal("0.000"))
            po_price = Decimal(str(matched_po_item.unit_price))
            po_line_taxable = (ordered_qty * po_price - Decimal(str(matched_po_item.discount or 0))).quantize(
                Decimal("0.01")
            )

            line_disc: List[Dict[str, Any]] = []
            if inv_qty is None:
                missing_evidence = True
                line_disc.append(
                    {
                        "field": "invoiced_quantity",
                        "expected": float(received_qty),
                        "actual": None,
                        "source_document": "invoice",
                        "explanation": f"Missing invoiced quantity for '{desc}'.",
                    }
                )
            else:
                if inv_qty > received_qty:
                    hard_failure = True
                    line_disc.append(
                        {
                            "field": "quantity_vs_grn",
                            "expected": f"<= {float(received_qty)} (GRN received)",
                            "actual": float(inv_qty),
                            "source_document": "invoice vs goods_receipt_items",
                            "explanation": (
                                f"Invoiced quantity ({inv_qty}) exceeds GRN received quantity "
                                f"({received_qty}) for '{desc}'."
                            ),
                        }
                    )
                elif inv_qty < ordered_qty or received_qty < ordered_qty:
                    is_partial = True

            if inv_price is not None and abs(inv_price - po_price) > Decimal("0.01"):
                hard_failure = True
                line_disc.append(
                    {
                        "field": "unit_price",
                        "expected": float(po_price),
                        "actual": float(inv_price),
                        "source_document": "invoice vs purchase_order_items",
                        "explanation": (
                            f"Unit price mismatch for '{desc}': PO ₹{po_price} vs Invoice ₹{inv_price}."
                        ),
                    }
                )

            discrepancies.extend(line_disc)
            line_status = "MISMATCHED" if line_disc else ("PARTIAL" if is_partial else "MATCHED")
            line_comparisons.append(
                LineComparisonResult(
                    po_item_id=matched_po_item.id,
                    description=desc,
                    hsn_sac=hsn or matched_po_item.hsn_sac,
                    ordered_quantity=ordered_qty,
                    received_quantity=received_qty,
                    invoiced_quantity=inv_qty,
                    po_unit_price=po_price,
                    invoice_unit_price=inv_price,
                    po_taxable_amount=po_line_taxable,
                    invoice_taxable_amount=inv_taxable,
                    status=line_status,
                    discrepancies=line_disc,
                )
            )
    elif not inv_items:
        # Header-only invoice: check GRN received qty vs PO ordered qty
        total_ordered = sum((Decimal(str(it.quantity)) for it in po_items), Decimal("0.000"))
        total_received = sum(received_by_po_item.values(), Decimal("0.000"))
        if total_received < total_ordered:
            is_partial = True

    # 5. Financial & GST verification
    if invoice.subtotal is None or invoice.total_amount is None:
        missing_evidence = True
        discrepancies.append(
            {
                "field": "financial_totals",
                "expected": float(po.total_amount),
                "actual": float(invoice.total_amount) if invoice.total_amount is not None else None,
                "source_document": "invoice",
                "explanation": "Invoice subtotal or grand total is missing; human review required.",
            }
        )
    else:
        po_taxable = Decimal(str(po.taxable_amount or po.subtotal))
        po_total = Decimal(str(po.total_amount))
        inv_sub = Decimal(str(invoice.subtotal))
        inv_total = Decimal(str(invoice.total_amount))

        if not is_partial:
            # Full invoice comparison against PO totals
            if abs(inv_sub - po_taxable) > tol:
                hard_failure = True
                discrepancies.append(
                    {
                        "field": "subtotal",
                        "expected": float(po_taxable),
                        "actual": float(inv_sub),
                        "source_document": "invoice vs purchase_order",
                        "explanation": f"Taxable subtotal mismatch: PO ₹{po_taxable} vs Invoice ₹{inv_sub}.",
                    }
                )
            if abs(inv_total - po_total) > tol:
                hard_failure = True
                discrepancies.append(
                    {
                        "field": "total_amount",
                        "expected": float(po_total),
                        "actual": float(inv_total),
                        "source_document": "invoice vs purchase_order",
                        "explanation": f"Grand total mismatch: PO ₹{po_total} vs Invoice ₹{inv_total}.",
                    }
                )

            # GST component comparison (CGST, SGST, IGST) when PO has explicit split
            po_tax_sum = Decimal(str(po.cgst_total or 0)) + Decimal(str(po.sgst_total or 0)) + Decimal(
                str(po.igst_total or 0)
            )
            if po_tax_sum > Decimal("0.00"):
                for gst_field in ("cgst_total", "sgst_total", "igst_total"):
                    po_val = Decimal(str(getattr(po, gst_field) or 0))
                    inv_val = Decimal(str(getattr(invoice, gst_field) or 0))
                    if abs(inv_val - po_val) > tol:
                        hard_failure = True
                        discrepancies.append(
                            {
                                "field": gst_field,
                                "expected": float(po_val),
                                "actual": float(inv_val),
                                "source_document": "invoice vs purchase_order",
                                "explanation": f"GST mismatch on {gst_field}: PO ₹{po_val} vs Invoice ₹{inv_val}.",
                            }
                        )
        else:
            # Partial invoice: verify invoice total does not exceed PO remaining balance / total
            if inv_total > po_total + tol:
                hard_failure = True
                discrepancies.append(
                    {
                        "field": "total_amount",
                        "expected": f"<= {float(po_total)}",
                        "actual": float(inv_total),
                        "source_document": "invoice vs purchase_order",
                        "explanation": f"Partial invoice total ₹{inv_total} exceeds PO total ₹{po_total}.",
                    }
                )

    # 6. Status & Match Score (score never overrides hard failures)
    if hard_failure:
        final_status = ReconciliationStatus.MISMATCHED
    elif missing_evidence:
        final_status = ReconciliationStatus.NEEDS_REVIEW
    elif is_partial:
        final_status = ReconciliationStatus.PARTIALLY_MATCHED
    else:
        final_status = ReconciliationStatus.MATCHED

    # Deterministic score calculation
    score = Decimal("100.00")
    if hard_failure:
        score -= Decimal(str(min(70, len(discrepancies) * 20)))
    if missing_evidence:
        score -= Decimal("25.00")
    if is_partial and not hard_failure:
        score = min(score, Decimal("90.00"))
    score = max(Decimal("0.00"), score.quantize(Decimal("0.01")))

    return ThreeWayMatchOutput(
        status=final_status,
        match_score=score,
        po_id=po_key,
        vendor_id=po.vendor_id,
        grn_ids=grn_ids,
        discrepancies=discrepancies,
        evidence_snapshot=evidence_snapshot,
        line_comparisons=line_comparisons,
    )
