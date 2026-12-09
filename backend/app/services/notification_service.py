import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    ApprovalRequestORM,
    AuditLogORM,
    InvoiceORM,
    NotificationORM,
    NotificationPreferenceORM,
    ReconciliationORM,
)
from app.services.financial_intelligence_service import get_payables_summary
from app.services.privacy_service import mask_sensitive_text
from app.services.vendor_risk_service import get_vendor_risk_summary

SUPPORTED_NOTIFICATION_CATEGORIES = (
    "upcoming_due_date",
    "overdue_invoice",
    "reconciliation_mismatch",
    "pending_approval",
    "duplicate_invoice",
    "vendor_risk_change",
    "high_value_payment",
)
SUPPORTED_SEVERITIES = ("critical", "warning", "info")
Q2 = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Q2, rounding=ROUND_HALF_UP)


def _serialize_preference(pref: Optional[NotificationPreferenceORM], settings: Settings) -> Dict[str, Any]:
    if pref is None:
        return {
            "preference_key": "default",
            "due_soon_days": int(settings.DUE_SOON_DAYS_DEFAULT),
            "high_value_threshold_inr": str(_q2(Decimal(str(settings.HIGH_VALUE_PAYMENT_THRESHOLD_INR)))),
            "vendor_concentration_pct": str(_q2(Decimal(str(settings.VENDOR_CONCENTRATION_PCT_DEFAULT)))),
            "enabled_categories": list(SUPPORTED_NOTIFICATION_CATEGORIES),
            "updated_by": None,
            "is_default": True,
        }
    enabled = pref.enabled_categories if pref.enabled_categories else list(SUPPORTED_NOTIFICATION_CATEGORIES)
    return {
        "preference_key": pref.preference_key,
        "due_soon_days": int(pref.due_soon_days),
        "high_value_threshold_inr": str(_q2(Decimal(str(pref.high_value_threshold_inr)))),
        "vendor_concentration_pct": str(_q2(Decimal(str(pref.vendor_concentration_pct)))),
        "enabled_categories": list(enabled),
        "updated_by": pref.updated_by,
        "is_default": False,
        "updated_at": pref.updated_at.isoformat() if pref.updated_at else None,
    }


def _serialize_notification(n: NotificationORM) -> Dict[str, Any]:
    return {
        "notification_id": n.notification_id,
        "dedup_key": n.dedup_key,
        "category": n.category,
        "severity": n.severity,
        "title": n.title,
        "message": n.message,
        "related_record_type": n.related_record_type,
        "related_record_id": n.related_record_id,
        "is_read": n.is_read,
        "read_at": n.read_at.isoformat() if n.read_at else None,
        "is_dismissed": n.is_dismissed,
        "dismissed_at": n.dismissed_at.isoformat() if n.dismissed_at else None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


async def get_notification_preferences(
    session: AsyncSession,
    settings: Settings,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    stmt = select(NotificationPreferenceORM).where(NotificationPreferenceORM.preference_key == "default")
    if workspace_id is not None:
        stmt = stmt.where(NotificationPreferenceORM.workspace_id == workspace_id)
    pref = await session.scalar(stmt)
    return _serialize_preference(pref, settings)


async def update_notification_preferences(
    session: AsyncSession,
    settings: Settings,
    due_soon_days: int,
    high_value_threshold_inr: Decimal,
    vendor_concentration_pct: Decimal,
    enabled_categories: List[str],
    updated_by: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    invalid_cats = [c for c in enabled_categories if c not in SUPPORTED_NOTIFICATION_CATEGORIES]
    if invalid_cats:
        raise ValueError(f"Unsupported notification categories: {invalid_cats}")
    if due_soon_days < 1 or due_soon_days > 365:
        raise ValueError("due_soon_days must be between 1 and 365.")
    hv = _q2(Decimal(str(high_value_threshold_inr)))
    if hv <= Decimal("0.00"):
        raise ValueError("high_value_threshold_inr must be greater than 0.")
    vc = _q2(Decimal(str(vendor_concentration_pct)))
    if vc <= Decimal("0.00") or vc > Decimal("100.00"):
        raise ValueError("vendor_concentration_pct must be between 0.01 and 100.00.")

    now = datetime.now(timezone.utc)
    p_stmt = select(NotificationPreferenceORM).where(NotificationPreferenceORM.preference_key == "default")
    if workspace_id is not None:
        p_stmt = p_stmt.where(NotificationPreferenceORM.workspace_id == workspace_id)
    pref = await session.scalar(p_stmt)
    if pref is None:
        pref = NotificationPreferenceORM(
            workspace_id=workspace_id,
            preference_key="default",
            due_soon_days=due_soon_days,
            high_value_threshold_inr=hv,
            vendor_concentration_pct=vc,
            enabled_categories=list(enabled_categories),
            updated_by=updated_by.strip(),
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
        session.add(pref)
    else:
        pref.due_soon_days = due_soon_days
        pref.high_value_threshold_inr = hv
        pref.vendor_concentration_pct = vc
        pref.enabled_categories = list(enabled_categories)
        pref.updated_by = updated_by.strip()
        pref.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=workspace_id,
            actor=updated_by.strip(),
            action="notification_preferences_updated",
            target_type="notification_preference",
            target_id="default",
            decision="updated",
            details={
                "due_soon_days": due_soon_days,
                "high_value_threshold_inr": str(hv),
                "vendor_concentration_pct": str(vc),
                "enabled_categories": list(enabled_categories),
                "identity_trust": "demo_client_supplied_unauthenticated",
            },
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return _serialize_preference(pref, settings)


async def sync_notifications(
    session: AsyncSession,
    settings: Settings,
    as_of_date: Optional[date] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Generate grounded notifications with dedup_key deduplication and auto-resolve closed issues."""
    ref_date = as_of_date or date.today()
    prefs = await get_notification_preferences(session, settings, workspace_id=workspace_id)
    enabled = set(prefs["enabled_categories"])
    due_soon_days = int(prefs["due_soon_days"])
    hv_threshold = _q2(Decimal(prefs["high_value_threshold_inr"]))

    payables = await get_payables_summary(session, settings, as_of_date=ref_date, workspace_id=workspace_id)
    vendor_risk = await get_vendor_risk_summary(session, settings, as_of_date=ref_date, workspace_id=workspace_id)
    approvals_stmt = select(ApprovalRequestORM).where(ApprovalRequestORM.status == "pending")
    reconciliations_stmt = select(ReconciliationORM).where(
        ReconciliationORM.status.in_(["mismatch", "partial_match"]),
        ReconciliationORM.review_status == "pending",
    )
    invoices_stmt = select(InvoiceORM)
    if workspace_id is not None:
        approvals_stmt = approvals_stmt.where(ApprovalRequestORM.workspace_id == workspace_id)
        reconciliations_stmt = reconciliations_stmt.where(ReconciliationORM.workspace_id == workspace_id)
        invoices_stmt = invoices_stmt.where(InvoiceORM.workspace_id == workspace_id)

    approvals = (await session.scalars(approvals_stmt)).all()
    reconciliations = (await session.scalars(reconciliations_stmt)).all()
    invoices = (await session.scalars(invoices_stmt)).all()

    candidates: Dict[str, Dict[str, Any]] = {}

    def _add(
        dedup_key: str,
        category: str,
        severity: str,
        title: str,
        message: str,
        rel_type: str,
        rel_id: str,
    ) -> None:
        if category not in enabled:
            return
        candidates[dedup_key] = {
            "dedup_key": dedup_key,
            "category": category,
            "severity": severity,
            "title": mask_sensitive_text(title)[:255],
            "message": mask_sensitive_text(message),
            "related_record_type": rel_type,
            "related_record_id": rel_id,
        }

    for row in payables["items"]:
        out_amt = Decimal(row["outstanding_amount"])
        if out_amt <= Decimal("0.00"):
            continue
        days_over = row["days_overdue"]
        if days_over is not None and days_over > 0:
            _add(
                dedup_key=f"OVERDUE::{row['invoice_id']}",
                category="overdue_invoice",
                severity="critical",
                title=f"Overdue Invoice: {row['invoice_number']}",
                message=(
                    f"Invoice {row['invoice_number']} ({row['vendor_name']}) is {days_over} day(s) "
                    f"overdue with INR {row['outstanding_amount']} outstanding."
                ),
                rel_type="invoice",
                rel_id=row["invoice_id"],
            )
        elif days_over is not None and -due_soon_days <= days_over <= 0:
            _add(
                dedup_key=f"DUE_SOON::{row['invoice_id']}::{row['effective_due_date']}",
                category="upcoming_due_date",
                severity="warning",
                title=f"Upcoming Due Date: {row['invoice_number']}",
                message=(
                    f"Invoice {row['invoice_number']} ({row['vendor_name']}) is due on "
                    f"{row['effective_due_date']} (INR {row['outstanding_amount']} outstanding)."
                ),
                rel_type="invoice",
                rel_id=row["invoice_id"],
            )

        if out_amt >= hv_threshold:
            _add(
                dedup_key=f"HIGH_VALUE::{row['invoice_id']}::{hv_threshold}",
                category="high_value_payment",
                severity="warning",
                title=f"High-Value Payable: {row['invoice_number']}",
                message=(
                    f"Invoice {row['invoice_number']} has INR {row['outstanding_amount']} outstanding, "
                    f"exceeding threshold INR {hv_threshold}."
                ),
                rel_type="invoice",
                rel_id=row["invoice_id"],
            )

    for rec in reconciliations:
        _add(
            dedup_key=f"RECON_MISMATCH::{rec.reconciliation_id}::{rec.status}",
            category="reconciliation_mismatch",
            severity="critical" if rec.status == "mismatch" else "warning",
            title=f"Reconciliation {rec.status}: {rec.reconciliation_number}",
            message=(
                f"3-way reconciliation {rec.reconciliation_number} for invoice {rec.invoice_id} "
                f"requires review (match score {rec.match_score})."
            ),
            rel_type="reconciliation",
            rel_id=rec.reconciliation_id,
        )

    for apr in approvals:
        _add(
            dedup_key=f"PENDING_APPROVAL::{apr.approval_id}",
            category="pending_approval",
            severity="warning",
            title=f"Pending Human Approval: {apr.approval_id}",
            message=f"Approval request {apr.approval_id} ({apr.action_type}) for invoice {apr.invoice_id} is pending.",
            rel_type="approval_request",
            rel_id=apr.approval_id,
        )

    for inv in invoices:
        if inv.duplicate_of_invoice_id is not None:
            _add(
                dedup_key=f"DUPLICATE_INVOICE::{inv.invoice_id}",
                category="duplicate_invoice",
                severity="warning",
                title=f"Duplicate Invoice Detected: {inv.invoice_number or inv.invoice_id}",
                message=(
                    f"Invoice {inv.invoice_id} is flagged as a duplicate of {inv.duplicate_of_invoice_id}."
                ),
                rel_type="invoice",
                rel_id=inv.invoice_id,
            )

    for vr in vendor_risk["items"]:
        if vr["risk_band"] == "elevated":
            _add(
                dedup_key=f"VENDOR_RISK::{vr['vendor_id']}::{vr['risk_band']}",
                category="vendor_risk_change",
                severity="critical",
                title=f"Elevated Vendor Risk: {vr['vendor_name']}",
                message=vr["risk_prediction_summary"],
                rel_type="vendor",
                rel_id=vr["vendor_id"],
            )

    existing_stmt = select(NotificationORM)
    if workspace_id is not None:
        existing_stmt = existing_stmt.where(NotificationORM.workspace_id == workspace_id)
    existing_rows = (await session.scalars(existing_stmt)).all()
    existing_by_key = {n.dedup_key: n for n in existing_rows}

    now = datetime.now(timezone.utc)
    created_count = 0
    resolved_count = 0

    for key, cand in candidates.items():
        ex = existing_by_key.get(key)
        if ex is None:
            try:
                async with session.begin_nested():
                    session.add(
                        NotificationORM(
                            notification_id=f"NTF-{uuid.uuid4().hex[:10].upper()}",
                            workspace_id=workspace_id,
                            dedup_key=cand["dedup_key"],
                            category=cand["category"],
                            severity=cand["severity"],
                            title=cand["title"],
                            message=cand["message"],
                            related_record_type=cand["related_record_type"],
                            related_record_id=cand["related_record_id"],
                            is_read=False,
                            is_dismissed=False,
                            is_demo_data=False,
                            data_origin="operational",
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    await session.flush()
                created_count += 1
            except IntegrityError:
                # Concurrent worker already inserted this dedup_key; safe to ignore
                pass
        elif not ex.is_dismissed:
            if ex.message != cand["message"] or ex.severity != cand["severity"] or ex.title != cand["title"]:
                ex.title = cand["title"]
                ex.message = cand["message"]
                ex.severity = cand["severity"]
                ex.updated_at = now

    # Auto-dismiss active notifications whose underlying source condition is now resolved (preserve history)
    for ex in existing_rows:
        if not ex.is_dismissed and ex.dedup_key not in candidates:
            ex.is_dismissed = True
            ex.dismissed_at = now
            ex.updated_at = now
            session.add(
                AuditLogORM(
                    audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
                    workspace_id=ex.workspace_id or workspace_id,
                    actor="system_sync",
                    action="notification_system_resolved",
                    target_type="notification",
                    target_id=ex.notification_id,
                    decision="system_resolved",
                    details={"dedup_key": ex.dedup_key, "auto_executed": True},
                    is_demo_data=ex.is_demo_data,
                    data_origin=ex.data_origin,
                    created_at=now,
                    updated_at=now,
                )
            )
            resolved_count += 1

    await session.commit()
    return {"created": created_count, "auto_resolved": resolved_count}


async def list_notifications(
    session: AsyncSession,
    settings: Settings,
    unread_only: bool = False,
    include_dismissed: bool = False,
    severity: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 50,
    sync: bool = False,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    if sync:
        await sync_notifications(session, settings, workspace_id=workspace_id)

    stmt = select(NotificationORM).order_by(NotificationORM.created_at.desc()).limit(limit)
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    if not include_dismissed:
        stmt = stmt.where(NotificationORM.is_dismissed.is_(False))
    if unread_only:
        stmt = stmt.where(NotificationORM.is_read.is_(False))
    if severity:
        stmt = stmt.where(NotificationORM.severity == severity)
    if category:
        stmt = stmt.where(NotificationORM.category == category)

    rows = (await session.scalars(stmt)).all()
    unread_stmt = (
        select(func.count())
        .select_from(NotificationORM)
        .where(NotificationORM.is_dismissed.is_(False), NotificationORM.is_read.is_(False))
    )
    if workspace_id is not None:
        unread_stmt = unread_stmt.where(NotificationORM.workspace_id == workspace_id)
    unread_count = int(await session.scalar(unread_stmt) or 0)

    # Distinguish system_resolved vs user_dismissed via AuditLogORM without modifying schema
    resolution_map: Dict[str, str] = {}
    if rows:
        ntf_ids = [r.notification_id for r in rows if r.is_dismissed]
        if ntf_ids:
            logs = (
                await session.scalars(
                    select(AuditLogORM)
                    .where(
                        AuditLogORM.target_type == "notification",
                        AuditLogORM.target_id.in_(ntf_ids),
                        AuditLogORM.action.in_(["notification_system_resolved", "notification_dismissed"]),
                    )
                    .order_by(AuditLogORM.created_at.desc())
                )
            ).all()
            for lg in logs:
                resolution_map.setdefault(lg.target_id, lg.decision or "user_dismissed")

    items = []
    for r in rows:
        ser = _serialize_notification(r)
        if r.is_dismissed:
            ser["lifecycle_state"] = resolution_map.get(r.notification_id, "user_dismissed")
        else:
            ser["lifecycle_state"] = "active"
        items.append(ser)

    return {
        "items": items,
        "count": len(items),
        "unread_count": unread_count,
    }


async def get_unread_count(
    session: AsyncSession,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, int]:
    stmt = (
        select(func.count())
        .select_from(NotificationORM)
        .where(NotificationORM.is_dismissed.is_(False), NotificationORM.is_read.is_(False))
    )
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    cnt = int(await session.scalar(stmt) or 0)
    return {"unread_count": cnt}


async def get_notification_detail(
    session: AsyncSession,
    notification_id: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    stmt = select(NotificationORM).where(NotificationORM.notification_id == notification_id)
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    row = await session.scalar(stmt)
    if row is None:
        raise LookupError(f"Notification '{notification_id}' not found.")
    return _serialize_notification(row)


async def set_notification_read(
    session: AsyncSession,
    notification_id: str,
    is_read: bool,
    actor: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    stmt = select(NotificationORM).where(NotificationORM.notification_id == notification_id)
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    row = await session.scalar(stmt)
    if row is None:
        raise LookupError(f"Notification '{notification_id}' not found.")

    now = datetime.now(timezone.utc)
    row.is_read = is_read
    row.read_at = now if is_read else None
    row.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=row.workspace_id or workspace_id,
            actor=actor.strip(),
            action="notification_read" if is_read else "notification_unread",
            target_type="notification",
            target_id=row.notification_id,
            decision="read" if is_read else "unread",
            details={"identity_trust": "demo_client_supplied_unauthenticated"},
            is_demo_data=row.is_demo_data,
            data_origin=row.data_origin,
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return _serialize_notification(row)


async def dismiss_notification(
    session: AsyncSession,
    notification_id: str,
    actor: str,
    notes: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    stmt = select(NotificationORM).where(NotificationORM.notification_id == notification_id)
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    row = await session.scalar(stmt)
    if row is None:
        raise LookupError(f"Notification '{notification_id}' not found.")

    now = datetime.now(timezone.utc)
    row.is_dismissed = True
    row.dismissed_at = now
    row.is_read = True
    row.read_at = row.read_at or now
    row.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=row.workspace_id or workspace_id,
            actor=actor.strip(),
            action="notification_dismissed",
            target_type="notification",
            target_id=row.notification_id,
            decision="dismissed",
            details={
                "dedup_key": row.dedup_key,
                "notes": mask_sensitive_text(notes) if notes else None,
                "identity_trust": "demo_client_supplied_unauthenticated",
            },
            is_demo_data=row.is_demo_data,
            data_origin=row.data_origin,
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return _serialize_notification(row)


async def mark_all_notifications_read(
    session: AsyncSession,
    actor: str,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    stmt = select(NotificationORM).where(
        NotificationORM.is_dismissed.is_(False),
        NotificationORM.is_read.is_(False),
    )
    if workspace_id is not None:
        stmt = stmt.where(NotificationORM.workspace_id == workspace_id)
    rows = (await session.scalars(stmt)).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.is_read = True
        row.read_at = now
        row.updated_at = now

    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            workspace_id=workspace_id,
            actor=actor.strip(),
            action="notifications_mark_all_read",
            target_type="notification",
            target_id="all_unread",
            decision="read",
            details={
                "marked_count": len(rows),
                "identity_trust": "demo_client_supplied_unauthenticated",
            },
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return {"marked_read_count": len(rows)}
