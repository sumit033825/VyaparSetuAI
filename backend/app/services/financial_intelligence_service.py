import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    ApprovalRequestORM,
    AuditLogORM,
    InvoiceORM,
    NotificationPreferenceORM,
    PaymentRecordORM,
    PurchaseOrderORM,
    ReconciliationORM,
    VendorORM,
)

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Q2, rounding=ROUND_HALF_UP)


def _to_str(val: Decimal) -> str:
    return str(_q2(val))


async def get_effective_thresholds(
    session: AsyncSession,
    settings: Settings,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Load configurable thresholds from NotificationPreferenceORM or Settings defaults."""
    stmt = select(NotificationPreferenceORM).where(
        NotificationPreferenceORM.preference_key == "default"
    )
    if workspace_id is not None:
        stmt = stmt.where(NotificationPreferenceORM.workspace_id == workspace_id)
    pref = await session.scalar(stmt)
    if pref is not None:
        return {
            "high_value_threshold_inr": _q2(Decimal(str(pref.high_value_threshold_inr))),
            "due_soon_days": int(pref.due_soon_days),
            "vendor_concentration_pct": _q2(Decimal(str(pref.vendor_concentration_pct))),
        }
    return {
        "high_value_threshold_inr": _q2(Decimal(str(settings.HIGH_VALUE_PAYMENT_THRESHOLD_INR))),
        "due_soon_days": int(settings.DUE_SOON_DAYS_DEFAULT),
        "vendor_concentration_pct": _q2(Decimal(str(settings.VENDOR_CONCENTRATION_PCT_DEFAULT))),
    }


def compute_due_date_info(
    inv: InvoiceORM,
    vendor: Optional[VendorORM],
    as_of_date: date,
) -> Dict[str, Any]:
    """Compute actual vs calculated due date and ageing bucket."""
    actual_due_date = inv.due_date
    calculated_due_date: Optional[date] = None
    due_date_source = "undated"

    if actual_due_date is not None:
        effective_due_date = actual_due_date
        due_date_source = "actual"
    elif inv.invoice_date is not None:
        if vendor is not None and vendor.payment_terms_days is not None:
            terms = int(vendor.payment_terms_days)
            due_date_source = "calculated_from_vendor_terms"
        else:
            terms = 30
            due_date_source = "calculated_default_30d"
        calculated_due_date = inv.invoice_date + timedelta(days=terms)
        effective_due_date = calculated_due_date
    else:
        effective_due_date = None

    days_overdue: Optional[int] = None
    if effective_due_date is None:
        ageing_bucket = "undated"
    else:
        delta = (as_of_date - effective_due_date).days
        days_overdue = delta
        if delta <= 0:
            ageing_bucket = "current"
        elif delta <= 30:
            ageing_bucket = "1_30_days"
        elif delta <= 60:
            ageing_bucket = "31_60_days"
        elif delta <= 90:
            ageing_bucket = "61_90_days"
        else:
            ageing_bucket = "over_90_days"

    return {
        "actual_due_date": actual_due_date,
        "calculated_due_date": calculated_due_date,
        "effective_due_date": effective_due_date,
        "due_date_source": due_date_source,
        "is_due_date_calculated": due_date_source.startswith("calculated"),
        "days_overdue": days_overdue,
        "ageing_bucket": ageing_bucket,
    }


def _aggregate_payments_by_invoice(
    payments: List[PaymentRecordORM],
) -> Dict[str, Dict[str, Any]]:
    """Aggregate recorded payment, reversal, and adjustment entries using Decimal."""
    by_inv: Dict[str, Dict[str, Any]] = {}
    for p in payments:
        if p.status != "recorded":
            continue
        bucket = by_inv.setdefault(
            p.invoice_id,
            {
                "net_paid": ZERO,
                "gross_paid": ZERO,
                "reversed_total": ZERO,
                "adjustment_total": ZERO,
                "entry_count": 0,
                "references": [],
            },
        )
        amt = _q2(Decimal(str(p.amount_paid)))
        bucket["net_paid"] = _q2(bucket["net_paid"] + amt)
        bucket["entry_count"] += 1
        if p.entry_type == "payment":
            bucket["gross_paid"] = _q2(bucket["gross_paid"] + amt)
        elif p.entry_type == "reversal":
            bucket["reversed_total"] = _q2(bucket["reversed_total"] + amt)
        elif p.entry_type == "adjustment":
            bucket["adjustment_total"] = _q2(bucket["adjustment_total"] + amt)
        if p.payment_reference:
            bucket["references"].append(p.payment_reference)
    return by_inv


async def _load_financial_context(
    session: AsyncSession,
    vendor_id: Optional[str] = None,
    include_demo: bool = True,
    workspace_id: Optional[uuid.UUID] = None,
) -> Tuple[
    List[InvoiceORM],
    Dict[str, VendorORM],
    List[PaymentRecordORM],
    Dict[str, ReconciliationORM],
    Dict[str, List[ApprovalRequestORM]],
]:
    inv_stmt = select(InvoiceORM)
    if workspace_id is not None:
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
    if vendor_id:
        inv_stmt = inv_stmt.where(InvoiceORM.vendor_id == vendor_id)
    if not include_demo:
        inv_stmt = inv_stmt.where(InvoiceORM.is_demo_data.is_(False))
    invoices = (await session.scalars(inv_stmt)).all()

    vendor_stmt = select(VendorORM)
    pay_stmt = select(PaymentRecordORM)
    rec_stmt = select(ReconciliationORM).order_by(ReconciliationORM.created_at.desc())
    app_stmt = select(ApprovalRequestORM)
    if workspace_id is not None:
        vendor_stmt = vendor_stmt.where(VendorORM.workspace_id == workspace_id)
        pay_stmt = pay_stmt.where(PaymentRecordORM.workspace_id == workspace_id)
        rec_stmt = rec_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        app_stmt = app_stmt.where(ApprovalRequestORM.workspace_id == workspace_id)

    vendors = (await session.scalars(vendor_stmt)).all()
    vendor_map = {v.vendor_id: v for v in vendors}

    payments = (await session.scalars(pay_stmt)).all()
    reconciliations = (await session.scalars(rec_stmt)).all()
    rec_map: Dict[str, ReconciliationORM] = {}
    for r in reconciliations:
        rec_map.setdefault(r.invoice_id, r)

    approvals = (await session.scalars(app_stmt)).all()
    app_map: Dict[str, List[ApprovalRequestORM]] = defaultdict(list)
    for a in approvals:
        app_map[a.invoice_id].append(a)

    return invoices, vendor_map, payments, rec_map, app_map


def _build_invoice_payable_rows(
    invoices: List[InvoiceORM],
    vendor_map: Dict[str, VendorORM],
    payments: List[PaymentRecordORM],
    rec_map: Dict[str, ReconciliationORM],
    app_map: Dict[str, List[ApprovalRequestORM]],
    as_of_date: date,
    high_value_threshold: Decimal,
) -> List[Dict[str, Any]]:
    pay_agg = _aggregate_payments_by_invoice(payments)

    # Detect duplicate-invoice risk across invoice_number + vendor + total_amount
    sig_counts: Dict[Tuple[str, str, str], int] = defaultdict(int)
    for inv in invoices:
        if inv.invoice_number and inv.total_amount is not None:
            v_key = inv.vendor_id or (inv.vendor_name or "").strip().lower()
            sig_counts[(v_key, inv.invoice_number.strip().lower(), str(_q2(inv.total_amount)))] += 1

    rows: List[Dict[str, Any]] = []
    for inv in invoices:
        if inv.status == "cancelled" or inv.duplicate_of_invoice_id is not None:
            continue

        total_amt = _q2(Decimal(str(inv.total_amount or ZERO)))
        ledger = pay_agg.get(inv.invoice_id, {})
        net_paid = _q2(max(ZERO, ledger.get("net_paid", ZERO)))
        outstanding = _q2(max(ZERO, total_amt - net_paid))

        if total_amt > ZERO and net_paid >= total_amt:
            pay_status = "paid"
        elif net_paid > ZERO:
            pay_status = "partially_paid"
        else:
            pay_status = "unpaid"

        vendor = vendor_map.get(inv.vendor_id) if inv.vendor_id else None
        due_info = compute_due_date_info(inv, vendor, as_of_date)
        rec = rec_map.get(inv.invoice_id)
        pending_approvals = [a for a in app_map.get(inv.invoice_id, []) if a.status == "pending"]

        v_key = inv.vendor_id or (inv.vendor_name or "").strip().lower()
        sig = (v_key, (inv.invoice_number or "").strip().lower(), str(total_amt))
        dup_risk = bool(inv.duplicate_of_invoice_id) or (
            bool(inv.invoice_number) and sig_counts.get(sig, 0) > 1
        )

        rows.append(
            {
                "invoice_id": inv.invoice_id,
                "invoice_number": inv.invoice_number or inv.invoice_id,
                "vendor_id": inv.vendor_id,
                "vendor_name": (vendor.name if vendor else inv.vendor_name) or "Unlinked Vendor",
                "invoice_status": inv.status,
                "reconciliation_status": rec.status if rec else "not_reconciled",
                "has_pending_approval": len(pending_approvals) > 0,
                "has_discrepancy": bool(inv.discrepancy_flags) or (
                    rec is not None and rec.status in ("mismatch", "partial_match")
                ),
                "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                "actual_due_date": (
                    due_info["actual_due_date"].isoformat() if due_info["actual_due_date"] else None
                ),
                "calculated_due_date": (
                    due_info["calculated_due_date"].isoformat()
                    if due_info["calculated_due_date"]
                    else None
                ),
                "effective_due_date": (
                    due_info["effective_due_date"].isoformat() if due_info["effective_due_date"] else None
                ),
                "due_date_source": due_info["due_date_source"],
                "is_due_date_calculated": due_info["is_due_date_calculated"],
                "days_overdue": due_info["days_overdue"],
                "ageing_bucket": due_info["ageing_bucket"],
                "total_amount": _to_str(total_amt),
                "paid_amount": _to_str(net_paid),
                "outstanding_amount": _to_str(outstanding),
                "payment_status": pay_status,
                "payment_entries_count": ledger.get("entry_count", 0),
                "is_high_value": outstanding >= high_value_threshold,
                "duplicate_payment_risk": dup_risk,
                "is_demo_data": inv.is_demo_data,
                "_outstanding_dec": outstanding,
                "_paid_dec": net_paid,
                "_total_dec": total_amt,
                "_effective_due_date": due_info["effective_due_date"],
            }
        )
    return rows


async def get_financial_dashboard(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    vendor_id: Optional[str] = None,
    include_demo: bool = True,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    invoices, vendor_map, payments, rec_map, app_map = await _load_financial_context(
        session, vendor_id=vendor_id, include_demo=include_demo, workspace_id=workspace_id
    )
    rows = _build_invoice_payable_rows(
        invoices, vendor_map, payments, rec_map, app_map, ref_date, thresholds["high_value_threshold_inr"]
    )

    total_billed = sum((r["_total_dec"] for r in rows), ZERO)
    total_paid = sum((r["_paid_dec"] for r in rows), ZERO)
    total_outstanding = sum((r["_outstanding_dec"] for r in rows), ZERO)
    overdue_amount = sum(
        (r["_outstanding_dec"] for r in rows if (r["days_overdue"] or 0) > 0 and r["_outstanding_dec"] > ZERO),
        ZERO,
    )
    due_soon_cutoff = ref_date + timedelta(days=thresholds["due_soon_days"])
    upcoming_amount = sum(
        (
            r["_outstanding_dec"]
            for r in rows
            if r["_effective_due_date"] is not None
            and ref_date <= r["_effective_due_date"] <= due_soon_cutoff
            and r["_outstanding_dec"] > ZERO
        ),
        ZERO,
    )

    vendor_agg: Dict[str, Dict[str, Any]] = {}
    monthly_agg: Dict[str, Dict[str, Any]] = {}
    ageing_agg: Dict[str, Dict[str, Any]] = {
        k: {"bucket": k, "count": 0, "outstanding_amount": ZERO}
        for k in ("current", "1_30_days", "31_60_days", "61_90_days", "over_90_days", "undated")
    }

    paid_count = 0
    partial_count = 0
    unpaid_count = 0

    for r in rows:
        if r["payment_status"] == "paid":
            paid_count += 1
        elif r["payment_status"] == "partially_paid":
            partial_count += 1
        else:
            unpaid_count += 1

        v_key = r["vendor_id"] or r["vendor_name"]
        vb = vendor_agg.setdefault(
            v_key,
            {
                "vendor_id": r["vendor_id"],
                "vendor_name": r["vendor_name"],
                "invoice_count": 0,
                "outstanding_amount": ZERO,
                "overdue_amount": ZERO,
            },
        )
        vb["invoice_count"] += 1
        vb["outstanding_amount"] = _q2(vb["outstanding_amount"] + r["_outstanding_dec"])
        if (r["days_overdue"] or 0) > 0:
            vb["overdue_amount"] = _q2(vb["overdue_amount"] + r["_outstanding_dec"])

        month_dt = r["_effective_due_date"] or (
            date.fromisoformat(r["invoice_date"]) if r["invoice_date"] else ref_date
        )
        m_key = f"{month_dt.year:04d}-{month_dt.month:02d}"
        mb = monthly_agg.setdefault(
            m_key, {"month": m_key, "total_billed": ZERO, "outstanding_amount": ZERO}
        )
        mb["total_billed"] = _q2(mb["total_billed"] + r["_total_dec"])
        mb["outstanding_amount"] = _q2(mb["outstanding_amount"] + r["_outstanding_dec"])

        if r["_outstanding_dec"] > ZERO:
            ab = ageing_agg[r["ageing_bucket"]]
            ab["count"] += 1
            ab["outstanding_amount"] = _q2(ab["outstanding_amount"] + r["_outstanding_dec"])

    has_verified_payments = any(p.status == "recorded" for p in payments)
    return {
        "as_of_date": ref_date.isoformat(),
        "kpis": {
            "total_billed_inr": _to_str(total_billed),
            "total_outstanding_payables_inr": _to_str(total_outstanding),
            "overdue_invoice_amount_inr": _to_str(overdue_amount),
            "upcoming_payments_inr": _to_str(upcoming_amount),
            "total_verified_paid_inr": _to_str(total_paid),
            "invoice_count": len(rows),
        },
        "paid_vs_unpaid": {
            "has_verified_payments": has_verified_payments,
            "payment_tracking_mode": (
                "verified_payment_ledger" if has_verified_payments else "no_verified_payments_recorded"
            ),
            "paid_count": paid_count,
            "partially_paid_count": partial_count,
            "unpaid_count": unpaid_count,
            "paid_amount_inr": _to_str(total_paid),
            "unpaid_amount_inr": _to_str(total_outstanding),
        },
        "vendor_balances": [
            {
                **v,
                "outstanding_amount": _to_str(v["outstanding_amount"]),
                "overdue_amount": _to_str(v["overdue_amount"]),
            }
            for v in sorted(vendor_agg.values(), key=lambda x: x["outstanding_amount"], reverse=True)
        ],
        "monthly_trends": [
            {
                "month": m["month"],
                "total_billed": _to_str(m["total_billed"]),
                "outstanding_amount": _to_str(m["outstanding_amount"]),
            }
            for m in sorted(monthly_agg.values(), key=lambda x: x["month"])
        ],
        "ageing_summary": [
            {
                "bucket": b["bucket"],
                "count": b["count"],
                "outstanding_amount": _to_str(b["outstanding_amount"]),
            }
            for b in ageing_agg.values()
        ],
        "thresholds": {
            "high_value_threshold_inr": _to_str(thresholds["high_value_threshold_inr"]),
            "due_soon_days": thresholds["due_soon_days"],
        },
        "limitations": {
            "bank_balance_available": False,
            "note": (
                "Approved or reconciled invoices are never assumed paid. Only verified entries in "
                "payment_records reduce outstanding payables."
            ),
        },
    }


def _strip_internal_fields(row: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


async def get_payables_summary(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    vendor_id: Optional[str] = None,
    overdue_only: bool = False,
    payment_status: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    invoices, vendor_map, payments, rec_map, app_map = await _load_financial_context(
        session, vendor_id=vendor_id, workspace_id=workspace_id
    )
    rows = _build_invoice_payable_rows(
        invoices, vendor_map, payments, rec_map, app_map, ref_date, thresholds["high_value_threshold_inr"]
    )
    filtered = []
    for r in rows:
        if overdue_only and not ((r["days_overdue"] or 0) > 0 and r["_outstanding_dec"] > ZERO):
            continue
        if payment_status and r["payment_status"] != payment_status:
            continue
        filtered.append(r)

    return {
        "as_of_date": ref_date.isoformat(),
        "count": len(filtered),
        "totals": {
            "total_amount_inr": _to_str(sum((r["_total_dec"] for r in filtered), ZERO)),
            "paid_amount_inr": _to_str(sum((r["_paid_dec"] for r in filtered), ZERO)),
            "outstanding_amount_inr": _to_str(sum((r["_outstanding_dec"] for r in filtered), ZERO)),
        },
        "items": [_strip_internal_fields(r) for r in filtered],
    }


async def get_invoice_ageing(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    vendor_id: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    invoices, vendor_map, payments, rec_map, app_map = await _load_financial_context(
        session, vendor_id=vendor_id, workspace_id=workspace_id
    )
    rows = _build_invoice_payable_rows(
        invoices, vendor_map, payments, rec_map, app_map, ref_date, thresholds["high_value_threshold_inr"]
    )
    open_rows = [r for r in rows if r["_outstanding_dec"] > ZERO]

    buckets = {
        k: {"bucket": k, "count": 0, "outstanding_amount": ZERO}
        for k in ("current", "1_30_days", "31_60_days", "61_90_days", "over_90_days", "undated")
    }
    for r in open_rows:
        b = buckets[r["ageing_bucket"]]
        b["count"] += 1
        b["outstanding_amount"] = _q2(b["outstanding_amount"] + r["_outstanding_dec"])

    return {
        "as_of_date": ref_date.isoformat(),
        "buckets": [
            {
                "bucket": b["bucket"],
                "count": b["count"],
                "outstanding_amount_inr": _to_str(b["outstanding_amount"]),
            }
            for b in buckets.values()
        ],
        "items": [_strip_internal_fields(r) for r in open_rows],
    }


async def get_payment_planner(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    horizon_days: int = 30,
    vendor_id: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    invoices, vendor_map, payments, rec_map, app_map = await _load_financial_context(
        session, vendor_id=vendor_id, workspace_id=workspace_id
    )
    rows = _build_invoice_payable_rows(
        invoices, vendor_map, payments, rec_map, app_map, ref_date, thresholds["high_value_threshold_inr"]
    )
    open_rows = [r for r in rows if r["_outstanding_dec"] > ZERO]
    horizon_cutoff = ref_date + timedelta(days=horizon_days)

    recommendations = []
    duplicate_risks = []
    for r in open_rows:
        overdue = (r["days_overdue"] or 0) > 0
        due_within_horizon = (
            r["_effective_due_date"] is not None and ref_date <= r["_effective_due_date"] <= horizon_cutoff
        )
        if r["duplicate_payment_risk"]:
            duplicate_risks.append(
                {
                    "invoice_id": r["invoice_id"],
                    "invoice_number": r["invoice_number"],
                    "vendor_name": r["vendor_name"],
                    "outstanding_amount_inr": r["outstanding_amount"],
                    "reason": "Potential duplicate invoice number/amount detected.",
                }
            )

        if r["has_discrepancy"] or r["has_pending_approval"] or r["duplicate_payment_risk"]:
            priority = "hold_review_required"
            reason = "Resolve open discrepancy, pending approval, or duplicate risk before payment."
        elif overdue:
            priority = "critical"
            reason = f"Overdue by {r['days_overdue']} day(s)."
        elif due_within_horizon:
            priority = "scheduled"
            reason = f"Due within {horizon_days} days ({r['effective_due_date']})."
        else:
            priority = "deferred"
            reason = "Not yet due within planning horizon."

        recommendations.append(
            {
                **_strip_internal_fields(r),
                "priority": priority,
                "recommendation_reason": reason,
            }
        )

    order_map = {"critical": 0, "hold_review_required": 1, "scheduled": 2, "deferred": 3}
    recommendations.sort(key=lambda x: (order_map.get(x["priority"], 9), -(x["days_overdue"] or 0)))

    return {
        "as_of_date": ref_date.isoformat(),
        "horizon_days": horizon_days,
        "high_value_threshold_inr": _to_str(thresholds["high_value_threshold_inr"]),
        "recommendations": recommendations,
        "duplicate_payment_risks": duplicate_risks,
        "governance": {
            "auto_payment_execution": False,
            "approved_means_paid": False,
        },
    }


async def get_cash_flow_insights(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    weeks: int = 8,
    months: int = 3,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    ref_date = as_of_date or date.today()
    thresholds = await get_effective_thresholds(session, settings, workspace_id=workspace_id)
    invoices, vendor_map, payments, rec_map, app_map = await _load_financial_context(
        session, workspace_id=workspace_id
    )
    rows = _build_invoice_payable_rows(
        invoices, vendor_map, payments, rec_map, app_map, ref_date, thresholds["high_value_threshold_inr"]
    )
    open_rows = [r for r in rows if r["_outstanding_dec"] > ZERO]

    confirmed_liabilities = ZERO
    expected_invoice_liabilities = ZERO
    vendor_totals: Dict[str, Dict[str, Any]] = {}
    high_value_alerts: List[Dict[str, Any]] = []

    weekly_buckets: Dict[str, Decimal] = {}
    for w in range(weeks):
        w_start = ref_date + timedelta(days=w * 7)
        weekly_buckets[w_start.isoformat()] = ZERO

    monthly_buckets: Dict[str, Decimal] = {}
    for r in open_rows:
        amt = r["_outstanding_dec"]
        is_confirmed = r["invoice_status"] == "approved" or r["reconciliation_status"] == "matched"
        if is_confirmed:
            confirmed_liabilities = _q2(confirmed_liabilities + amt)
        else:
            expected_invoice_liabilities = _q2(expected_invoice_liabilities + amt)

        v_key = r["vendor_id"] or r["vendor_name"]
        vb = vendor_totals.setdefault(
            v_key, {"vendor_id": r["vendor_id"], "vendor_name": r["vendor_name"], "amount": ZERO}
        )
        vb["amount"] = _q2(vb["amount"] + amt)

        if r["is_high_value"]:
            high_value_alerts.append(
                {
                    "invoice_id": r["invoice_id"],
                    "invoice_number": r["invoice_number"],
                    "vendor_name": r["vendor_name"],
                    "outstanding_amount_inr": r["outstanding_amount"],
                    "effective_due_date": r["effective_due_date"],
                }
            )

        due_dt = r["_effective_due_date"] or ref_date
        if due_dt < ref_date:
            w_key = ref_date.isoformat()
            weekly_buckets[w_key] = _q2(weekly_buckets[w_key] + amt)
        else:
            w_idx = (due_dt - ref_date).days // 7
            if 0 <= w_idx < weeks:
                w_key = (ref_date + timedelta(days=w_idx * 7)).isoformat()
                weekly_buckets[w_key] = _q2(weekly_buckets[w_key] + amt)

        m_key = f"{due_dt.year:04d}-{due_dt.month:02d}"
        monthly_buckets[m_key] = _q2(monthly_buckets.get(m_key, ZERO) + amt)

    # Include open approved POs not yet invoiced as expected liabilities
    invoiced_by_po: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    for inv in invoices:
        if inv.po_number and inv.status != "cancelled" and inv.duplicate_of_invoice_id is None:
            invoiced_by_po[inv.po_number] = _q2(
                invoiced_by_po[inv.po_number] + Decimal(str(inv.total_amount or ZERO))
            )

    po_stmt = select(PurchaseOrderORM)
    if workspace_id is not None:
        po_stmt = po_stmt.where(PurchaseOrderORM.workspace_id == workspace_id)
    open_pos = (await session.scalars(po_stmt)).all()
    unbilled_po_liabilities = ZERO
    for po in open_pos:
        if po.status in ("approved", "partially_received", "open"):
            rem = _q2(max(ZERO, Decimal(str(po.total_amount)) - invoiced_by_po[po.po_number]))
            unbilled_po_liabilities = _q2(unbilled_po_liabilities + rem)

    total_expected = _q2(expected_invoice_liabilities + unbilled_po_liabilities)
    estimated_cash_req = _q2(confirmed_liabilities + total_expected)

    concentration_threshold = thresholds["vendor_concentration_pct"]
    total_open_inv = _q2(confirmed_liabilities + expected_invoice_liabilities)
    vendor_concentration = []
    for vb in sorted(vendor_totals.values(), key=lambda x: x["amount"], reverse=True):
        pct = _q2((vb["amount"] / total_open_inv) * Decimal("100")) if total_open_inv > ZERO else ZERO
        vendor_concentration.append(
            {
                "vendor_id": vb["vendor_id"],
                "vendor_name": vb["vendor_name"],
                "outstanding_amount_inr": _to_str(vb["amount"]),
                "share_pct": _to_str(pct),
                "exceeds_threshold": pct >= concentration_threshold,
            }
        )

    return {
        "as_of_date": ref_date.isoformat(),
        "bank_balance_available": False,
        "available_cash_balance_inr": None,
        "confirmed_liabilities_inr": _to_str(confirmed_liabilities),
        "expected_liabilities_inr": _to_str(total_expected),
        "estimated_cash_requirements_inr": _to_str(estimated_cash_req),
        "weekly_schedule": [
            {"week_starting": k, "expected_outflow_inr": _to_str(v)}
            for k, v in weekly_buckets.items()
        ],
        "monthly_schedule": [
            {"month": k, "expected_outflow_inr": _to_str(v)}
            for k, v in sorted(monthly_buckets.items())[:months]
        ],
        "vendor_concentration": vendor_concentration,
        "high_value_alerts": high_value_alerts,
        "thresholds": {
            "high_value_threshold_inr": _to_str(thresholds["high_value_threshold_inr"]),
            "vendor_concentration_pct": _to_str(concentration_threshold),
        },
        "limitations": {
            "bank_balance_available": False,
            "note": "Bank balance and revenue feeds are not connected; only payable liabilities are modeled.",
        },
    }


async def record_payment_entry(
    session: AsyncSession,
    invoice_id: str,
    entry_type: str,
    amount_paid: Decimal,
    payment_date: date,
    recorded_by: str,
    payment_reference: Optional[str] = None,
    payment_method: Optional[str] = None,
    related_payment_id: Optional[str] = None,
    notes: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Record a verified payment, reversal, or adjustment entry without deleting history."""
    inv_stmt = select(InvoiceORM).where(InvoiceORM.invoice_id == invoice_id)
    if workspace_id is not None:
        inv_stmt = inv_stmt.where(InvoiceORM.workspace_id == workspace_id)
    inv = await session.scalar(inv_stmt)
    if inv is None:
        raise LookupError(f"Invoice '{invoice_id}' not found.")

    amt = _q2(Decimal(str(amount_paid)))
    if amt == ZERO:
        raise ValueError("amount_paid must be non-zero.")

    if entry_type == "payment" and amt <= ZERO:
        raise ValueError("Payment entry amount_paid must be greater than 0.")
    if entry_type == "adjustment":
        if not (notes and notes.strip()) or not (payment_reference and payment_reference.strip()):
            raise ValueError(
                "Adjustment entry requires both a reason (notes) and an audit reference (payment_reference)."
            )

    orig: Optional[PaymentRecordORM] = None
    if entry_type == "reversal":
        if amt >= ZERO:
            raise ValueError("Reversal entry amount_paid must be negative.")
        if not related_payment_id:
            raise ValueError("Reversal entry requires related_payment_id.")
        orig_stmt = select(PaymentRecordORM).where(
            PaymentRecordORM.payment_id == related_payment_id,
            PaymentRecordORM.invoice_id == invoice_id,
        )
        if workspace_id is not None:
            orig_stmt = orig_stmt.where(PaymentRecordORM.workspace_id == workspace_id)
        orig = await session.scalar(orig_stmt)
        if orig is None:
            raise LookupError(f"Related payment '{related_payment_id}' not found for invoice '{invoice_id}'.")
        if orig.entry_type != "payment" or orig.status != "recorded":
            raise ValueError("Reversal must reference a recorded payment entry.")

    pay_stmt = select(PaymentRecordORM).where(
        PaymentRecordORM.invoice_id == invoice_id,
        PaymentRecordORM.status == "recorded",
    )
    if workspace_id is not None:
        pay_stmt = pay_stmt.where(PaymentRecordORM.workspace_id == workspace_id)
    existing_payments = (await session.scalars(pay_stmt)).all()

    if entry_type == "reversal" and orig is not None:
        orig_amt = _q2(Decimal(str(orig.amount_paid)))
        prior_reversals = sum(
            (
                _q2(Decimal(str(p.amount_paid)))
                for p in existing_payments
                if p.entry_type == "reversal" and p.related_payment_id == related_payment_id
            ),
            ZERO,
        )
        remaining_unreversed = _q2(orig_amt + prior_reversals)
        if remaining_unreversed <= ZERO:
            raise ValueError(f"Payment '{related_payment_id}' has already been fully reversed.")
        if abs(amt) > remaining_unreversed:
            raise ValueError(
                f"Reversal exceeds remaining unreversed amount ({_to_str(remaining_unreversed)}) for '{related_payment_id}'."
            )

    if entry_type == "payment" and payment_reference and payment_reference.strip():
        ref_clean = payment_reference.strip()
        dup = next(
            (p for p in existing_payments if p.entry_type == "payment" and p.payment_reference == ref_clean),
            None,
        )
        if dup is not None:
            raise FileExistsError(
                f"Duplicate payment_reference '{ref_clean}' already recorded as '{dup.payment_id}'."
            )

    current_net = sum((_q2(Decimal(str(p.amount_paid))) for p in existing_payments), ZERO)
    new_net = _q2(current_net + amt)
    inv_total = _q2(Decimal(str(inv.total_amount or ZERO)))

    if new_net < ZERO:
        raise ValueError("Reversal/adjustment cannot reduce net paid amount below 0.00.")
    if entry_type == "payment" and inv_total > ZERO and new_net > inv_total:
        raise ValueError(
            f"Payment exceeds remaining invoice balance (total={_to_str(inv_total)}, current_paid={_to_str(current_net)})."
        )

    now = datetime.now(timezone.utc)
    pay_id = f"PAY-{uuid.uuid4().hex[:10].upper()}"
    rec = PaymentRecordORM(
        payment_id=pay_id,
        workspace_id=inv.workspace_id,
        invoice_id=inv.invoice_id,
        vendor_id=inv.vendor_id,
        entry_type=entry_type,
        related_payment_id=related_payment_id,
        amount_paid=amt,
        payment_date=payment_date,
        payment_reference=payment_reference.strip() if payment_reference else None,
        payment_method=payment_method.strip() if payment_method else None,
        recorded_by=recorded_by.strip(),
        status="recorded",
        notes=notes,
        is_demo_data=inv.is_demo_data,
        data_origin=inv.data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(rec)

    audit = AuditLogORM(
        audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
        workspace_id=inv.workspace_id,
        actor=recorded_by.strip(),
        action=f"payment_{entry_type}_recorded",
        target_type="payment_record",
        target_id=pay_id,
        decision="recorded",
        details={
            "invoice_id": inv.invoice_id,
            "entry_type": entry_type,
            "amount_paid": _to_str(amt),
            "new_net_paid": _to_str(new_net),
            "related_payment_id": related_payment_id,
            "auto_payment_executed": False,
        },
        is_demo_data=inv.is_demo_data,
        data_origin=inv.data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(audit)
    await session.commit()

    remaining = _q2(max(ZERO, inv_total - new_net))
    return {
        "payment_id": rec.payment_id,
        "invoice_id": rec.invoice_id,
        "entry_type": rec.entry_type,
        "amount_paid_inr": _to_str(amt),
        "net_paid_inr": _to_str(new_net),
        "remaining_balance_inr": _to_str(remaining),
        "payment_date": rec.payment_date.isoformat(),
        "audit_id": audit.audit_id,
        "governance_note": "Manual payment ledger entry recorded. No external payment was initiated.",
    }
