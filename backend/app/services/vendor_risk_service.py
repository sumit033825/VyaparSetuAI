from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    GoodsReceiptORM,
    InvestigationReportORM,
    InvoiceORM,
    PaymentRecordORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)
from app.services.financial_intelligence_service import _aggregate_payments_by_invoice, get_effective_thresholds
from app.services.privacy_service import mask_sensitive_text

ZERO = Decimal("0.00")
HUNDRED = Decimal("100.00")
Q2 = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Q2, rounding=ROUND_HALF_UP)


def _evaluate_single_vendor(
    vendor: VendorORM,
    v_invoices: List[InvoiceORM],
    v_recs: List[ReconciliationORM],
    v_grns: List[GoodsReceiptORM],
    v_pos: List[PurchaseOrderORM],
    v_investigations: List[InvestigationReportORM],
    pay_agg: Dict[str, Dict[str, Any]],
    total_portfolio_outstanding: Decimal,
    as_of_date: date,
    concentration_threshold_pct: Decimal,
) -> Dict[str, Any]:
    inv_count = len(v_invoices)
    rec_count = len(v_recs)
    grn_count = len(v_grns)
    evidence_gate_met = inv_count >= 3 or (rec_count + grn_count) >= 2

    # Confirmed historical metrics
    discrepancy_inv_ids = [
        inv.invoice_id
        for inv in v_invoices
        if bool(inv.discrepancy_flags) or inv.status in ("flagged", "needs_review")
    ]
    duplicate_inv_ids = [
        inv.invoice_id for inv in v_invoices if inv.duplicate_of_invoice_id is not None
    ]
    mismatch_rec_ids = [
        r.reconciliation_id for r in v_recs if r.status in ("mismatch", "partial_match")
    ]
    partial_grn_ids = [g.grn_id for g in v_grns if g.status == "partial"]

    # Delivery timing check: only compute delayed GRNs if PO has a reliable expected_delivery_date attribute
    po_expected_map = {
        (po.po_id or po.po_number): getattr(po, "expected_delivery_date", None) for po in v_pos
    }
    delayed_grn_ids: List[str] = []
    timing_evidence_available = False
    for g in v_grns:
        exp_dt = po_expected_map.get(g.po_id)
        if exp_dt is not None and g.receipt_date is not None:
            timing_evidence_available = True
            if g.receipt_date > exp_dt:
                delayed_grn_ids.append(g.grn_id)

    vendor_outstanding = ZERO
    for inv in v_invoices:
        if inv.status == "cancelled" or inv.duplicate_of_invoice_id is not None:
            continue
        tot = _q2(Decimal(str(inv.total_amount or ZERO)))
        paid = _q2(max(ZERO, pay_agg.get(inv.invoice_id, {}).get("net_paid", ZERO)))
        vendor_outstanding = _q2(vendor_outstanding + max(ZERO, tot - paid))

    exposure_pct = (
        _q2((vendor_outstanding / total_portfolio_outstanding) * HUNDRED)
        if total_portfolio_outstanding > ZERO
        else ZERO
    )

    confirmed_facts = [
        {
            "metric": "invoice_count",
            "value": inv_count,
            "evidence_ids": [inv.invoice_id for inv in v_invoices[:10]],
        },
        {
            "metric": "discrepancy_invoices",
            "value": len(discrepancy_inv_ids),
            "evidence_ids": discrepancy_inv_ids[:10],
        },
        {
            "metric": "reconciliation_mismatches",
            "value": len(mismatch_rec_ids),
            "total_reconciliations": rec_count,
            "evidence_ids": mismatch_rec_ids[:10],
        },
        {
            "metric": "partial_grns",
            "value": len(partial_grn_ids),
            "total_grns": grn_count,
            "evidence_ids": partial_grn_ids[:10],
        },
        {
            "metric": "duplicate_invoices",
            "value": len(duplicate_inv_ids),
            "evidence_ids": duplicate_inv_ids[:10],
        },
        {
            "metric": "outstanding_payable_inr",
            "value": str(vendor_outstanding),
            "portfolio_share_pct": str(exposure_pct),
            "evidence_ids": [inv.invoice_id for inv in v_invoices if inv.duplicate_of_invoice_id is None][:10],
        },
        {
            "metric": "historical_investigations",
            "value": len(v_investigations),
            "evidence_ids": [ig.investigation_id for ig in v_investigations[:10]],
        },
    ]

    if not evidence_gate_met:
        return {
            "vendor_id": vendor.vendor_id,
            "vendor_name": vendor.name,
            "gstin": vendor.gstin,
            "is_active": vendor.is_active,
            "evidence_gate_met": False,
            "risk_band": "insufficient_data",
            "risk_score": None,
            "confidence": "low",
            "delivery_timing_evidence": "available" if timing_evidence_available else "unavailable_no_expected_delivery_date",
            "confirmed_historical_facts": confirmed_facts,
            "risk_factors": [],
            "risk_prediction_summary": (
                f"Insufficient historical evidence ({inv_count} invoice(s), {rec_count} reconciliation(s), "
                f"{grn_count} GRN(s)). Requires >= 3 invoices OR >= 2 reconciliations/GRNs."
            ),
            "evidence_references": sorted(
                {
                    *[inv.invoice_id for inv in v_invoices],
                    *[r.reconciliation_id for r in v_recs],
                    *[g.grn_id for g in v_grns],
                }
            ),
        }

    # Transparent weighted scoring (0-100) using Decimal
    mismatch_rate = Decimal(len(mismatch_rec_ids)) / Decimal(rec_count) if rec_count > 0 else ZERO
    discrepancy_rate = Decimal(len(discrepancy_inv_ids)) / Decimal(inv_count) if inv_count > 0 else ZERO
    grn_issue_count = len(set(partial_grn_ids) | set(delayed_grn_ids))
    grn_issue_rate = Decimal(grn_issue_count) / Decimal(grn_count) if grn_count > 0 else ZERO
    dup_rate = Decimal(len(duplicate_inv_ids)) / Decimal(inv_count) if inv_count > 0 else ZERO
    exposure_rate = min(Decimal("1.00"), exposure_pct / HUNDRED)

    w_mismatch = _q2(mismatch_rate * Decimal("30.00"))
    w_discrepancy = _q2(discrepancy_rate * Decimal("25.00"))
    w_grn = _q2(grn_issue_rate * Decimal("20.00"))
    w_dup = _q2(dup_rate * Decimal("15.00"))
    w_exposure = _q2(exposure_rate * Decimal("10.00"))

    total_score = _q2(min(HUNDRED, w_mismatch + w_discrepancy + w_grn + w_dup + w_exposure))

    if total_score >= Decimal("55.00"):
        risk_band = "elevated"
    elif total_score >= Decimal("25.00"):
        risk_band = "moderate"
    else:
        risk_band = "low"

    confidence = "high" if (inv_count >= 5 or rec_count >= 3) else "medium"

    risk_factors = [
        {
            "factor": "reconciliation_mismatch_frequency",
            "weight_pct": 30,
            "observed_count": len(mismatch_rec_ids),
            "denominator": rec_count,
            "weighted_points": str(w_mismatch),
            "evidence_ids": mismatch_rec_ids,
        },
        {
            "factor": "invoice_discrepancy_frequency",
            "weight_pct": 25,
            "observed_count": len(discrepancy_inv_ids),
            "denominator": inv_count,
            "weighted_points": str(w_discrepancy),
            "evidence_ids": discrepancy_inv_ids,
        },
        {
            "factor": "partial_or_delayed_goods_receipts",
            "weight_pct": 20,
            "observed_count": grn_issue_count,
            "denominator": grn_count,
            "weighted_points": str(w_grn),
            "evidence_ids": sorted(set(partial_grn_ids) | set(delayed_grn_ids)),
            "note": (
                "Partial receipts only; expected_delivery_date not tracked on PurchaseOrderORM."
                if not timing_evidence_available
                else "Includes partial and delayed receipts."
            ),
        },
        {
            "factor": "duplicate_invoice_frequency",
            "weight_pct": 15,
            "observed_count": len(duplicate_inv_ids),
            "denominator": inv_count,
            "weighted_points": str(w_dup),
            "evidence_ids": duplicate_inv_ids,
        },
        {
            "factor": "outstanding_payable_exposure",
            "weight_pct": 10,
            "observed_pct": str(exposure_pct),
            "exceeds_concentration_threshold": exposure_pct >= concentration_threshold_pct,
            "weighted_points": str(w_exposure),
            "evidence_ids": [inv.invoice_id for inv in v_invoices if inv.duplicate_of_invoice_id is None],
        },
    ]

    prediction_summary = mask_sensitive_text(
        f"Vendor {vendor.name} has an operational risk band of '{risk_band}' (score {total_score}/100, "
        f"confidence {confidence}) based on {inv_count} invoice(s), {rec_count} reconciliation(s), "
        f"and {grn_count} GRN(s). This operational indicator does not imply fraud."
    )

    return {
        "vendor_id": vendor.vendor_id,
        "vendor_name": vendor.name,
        "gstin": vendor.gstin,
        "is_active": vendor.is_active,
        "evidence_gate_met": True,
        "risk_band": risk_band,
        "risk_score": str(total_score),
        "confidence": confidence,
        "delivery_timing_evidence": "available" if timing_evidence_available else "unavailable_no_expected_delivery_date",
        "confirmed_historical_facts": confirmed_facts,
        "risk_factors": risk_factors,
        "risk_prediction_summary": prediction_summary,
        "evidence_references": sorted(
            {
                *[inv.invoice_id for inv in v_invoices],
                *[r.reconciliation_id for r in v_recs],
                *[g.grn_id for g in v_grns],
                *[ig.investigation_id for ig in v_investigations],
            }
        ),
    }


async def get_vendor_risk_summary(
    session: AsyncSession,
    settings: Settings,
    risk_band_filter: Optional[str] = None,
    as_of_date: Optional[date] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    v_stmt = select(VendorORM).order_by(VendorORM.name)
    inv_stmt = select(InvoiceORM)
    rec_stmt = select(ReconciliationORM)
    grn_stmt = select(GoodsReceiptORM)
    po_stmt = select(PurchaseOrderORM)
    pay_stmt = select(PaymentRecordORM)
    invg_stmt = select(InvestigationReportORM)
    if workspace_id is not None:
        v_stmt = v_stmt.where(VendorORM.workspace_id == workspace_id)
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
        rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        grn_stmt = grn_stmt.where(GoodsReceiptORM.workspace_id == workspace_id)
        po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
        pay_stmt = pay_stmt.where(PaymentRecordORM.workspace_id == workspace_id)
        invg_stmt = invg_stmt.where(InvestigationReportORM.workspace_id == workspace_id)

    vendors = (await session.scalars(v_stmt)).all()
    invoices = (await session.scalars(inv_stmt)).all()
    recs = (await session.scalars(rec_stmt)).all()
    grns = (await session.scalars(grn_stmt)).all()
    pos = (await session.scalars(po_stmt)).all()
    payments = (await session.scalars(pay_stmt)).all()
    investigations = (await session.scalars(invg_stmt)).all()

    pay_agg = _aggregate_payments_by_invoice(payments)

    inv_by_vendor: Dict[str, List[InvoiceORM]] = defaultdict(list)
    inv_to_vendor: Dict[str, str] = {}
    total_portfolio_outstanding = ZERO

    for inv in invoices:
        if inv.vendor_id:
            inv_by_vendor[inv.vendor_id].append(inv)
            inv_to_vendor[inv.invoice_id] = inv.vendor_id
        if inv.status != "cancelled" and inv.duplicate_of_invoice_id is None:
            tot = _q2(Decimal(str(inv.total_amount or ZERO)))
            paid = _q2(max(ZERO, pay_agg.get(inv.invoice_id, {}).get("net_paid", ZERO)))
            total_portfolio_outstanding = _q2(total_portfolio_outstanding + max(ZERO, tot - paid))

    rec_by_vendor: Dict[str, List[ReconciliationORM]] = defaultdict(list)
    for r in recs:
        vid = r.vendor_id or inv_to_vendor.get(r.invoice_id)
        if vid:
            rec_by_vendor[vid].append(r)

    grn_by_vendor: Dict[str, List[GoodsReceiptORM]] = defaultdict(list)
    for g in grns:
        if g.vendor_id:
            grn_by_vendor[g.vendor_id].append(g)

    po_by_vendor: Dict[str, List[PurchaseOrderORM]] = defaultdict(list)
    for po in pos:
        if po.vendor_id:
            po_by_vendor[po.vendor_id].append(po)

    invg_by_vendor: Dict[str, List[InvestigationReportORM]] = defaultdict(list)
    for ig in investigations:
        vid = inv_to_vendor.get(ig.invoice_id)
        if vid:
            invg_by_vendor[vid].append(ig)

    items = []
    for v in vendors:
        item = _evaluate_single_vendor(
            vendor=v,
            v_invoices=inv_by_vendor[v.vendor_id],
            v_recs=rec_by_vendor[v.vendor_id],
            v_grns=grn_by_vendor[v.vendor_id],
            v_pos=po_by_vendor[v.vendor_id],
            v_investigations=invg_by_vendor[v.vendor_id],
            pay_agg=pay_agg,
            total_portfolio_outstanding=total_portfolio_outstanding,
            as_of_date=ref_date,
            concentration_threshold_pct=thresholds["vendor_concentration_pct"],
        )
        if risk_band_filter and item["risk_band"] != risk_band_filter:
            continue
        items.append(item)

    return {
        "as_of_date": ref_date.isoformat(),
        "count": len(items),
        "evidence_gate_rule": ">= 3 invoices OR >= 2 reconciliations/GRNs",
        "items": items,
    }


async def get_vendor_risk_detail(
    session: AsyncSession,
    settings: Settings,
    vendor_id: str,
    as_of_date: Optional[date] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    summary = await get_vendor_risk_summary(
        session, settings, as_of_date=as_of_date, workspace_id=workspace_id
    )
    match = next((it for it in summary["items"] if it["vendor_id"] == vendor_id), None)
    if match is None:
        raise LookupError(f"Vendor '{vendor_id}' not found.")
    return match


async def get_vendor_risk_history(
    session: AsyncSession,
    vendor_id: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    v_stmt = select(VendorORM).where(VendorORM.vendor_id == vendor_id)
    if workspace_id is not None:
        v_stmt = v_stmt.where(VendorORM.workspace_id == workspace_id)
    vendor = await session.scalar(v_stmt)
    if vendor is None:
        raise LookupError(f"Vendor '{vendor_id}' not found.")

    inv_stmt = (
        select(InvoiceORM)
        .where(InvoiceORM.vendor_id == vendor_id)
        .order_by(InvoiceORM.created_at.desc())
    )
    rec_stmt = (
        select(ReconciliationORM)
        .where(ReconciliationORM.vendor_id == vendor_id)
        .order_by(ReconciliationORM.created_at.desc())
    )
    grn_stmt = (
        select(GoodsReceiptORM)
        .where(GoodsReceiptORM.vendor_id == vendor_id)
        .order_by(GoodsReceiptORM.created_at.desc())
    )
    if workspace_id is not None:
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
        rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        grn_stmt = grn_stmt.where(GoodsReceiptORM.workspace_id == workspace_id)

    invoices = (await session.scalars(inv_stmt)).all()
    inv_ids = [i.invoice_id for i in invoices]

    recs = (await session.scalars(rec_stmt)).all()
    grns = (await session.scalars(grn_stmt)).all()
    if inv_ids:
        invg_stmt = (
            select(InvestigationReportORM)
            .where(InvestigationReportORM.invoice_id.in_(inv_ids))
            .order_by(InvestigationReportORM.created_at.desc())
        )
        if workspace_id is not None:
            invg_stmt = invg_stmt.where(InvestigationReportORM.workspace_id == workspace_id)
        investigations = (await session.scalars(invg_stmt)).all()
    else:
        investigations = []

    events: List[Dict[str, Any]] = []
    for ig in investigations:
        events.append(
            {
                "event_type": "investigation",
                "record_id": ig.investigation_id,
                "invoice_id": ig.invoice_id,
                "status": ig.status,
                "confidence_level": ig.confidence_level,
                "summary": mask_sensitive_text((ig.root_cause_analysis or {}).get("summary", "")),
                "timestamp": ig.created_at.isoformat() if ig.created_at else None,
            }
        )
    for r in recs:
        events.append(
            {
                "event_type": "reconciliation",
                "record_id": r.reconciliation_id,
                "invoice_id": r.invoice_id,
                "status": r.status,
                "match_score": float(r.match_score) if r.match_score is not None else None,
                "timestamp": r.created_at.isoformat() if r.created_at else None,
            }
        )
    for g in grns:
        events.append(
            {
                "event_type": "goods_receipt",
                "record_id": g.grn_id,
                "po_id": g.po_id,
                "status": g.status,
                "receipt_date": g.receipt_date.isoformat() if g.receipt_date else None,
                "timestamp": g.created_at.isoformat() if g.created_at else None,
            }
        )

    events.sort(key=lambda e: e.get("timestamp") or "", reverse=True)
    return {
        "vendor_id": vendor.vendor_id,
        "vendor_name": vendor.name,
        "event_count": len(events),
        "events": events,
    }
