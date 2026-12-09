import csv
import io
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

import fitz
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    ApprovalRequestORM,
    AuditLogORM,
    InvoiceORM,
    PaymentRecordORM,
    ReconciliationORM,
    VendorORM,
)
from app.services.financial_intelligence_service import (
    get_financial_dashboard,
    get_invoice_ageing,
)
from app.services.privacy_service import mask_sensitive_text
from app.services.vendor_risk_service import get_vendor_risk_summary

ReportType = Literal[
    "reconciliation",
    "invoice_processing",
    "vendor",
    "financial",
    "approval",
    "audit_trail",
]


def _in_date_range(
    dt: Optional[datetime | date],
    start_date: Optional[date],
    end_date: Optional[date],
) -> bool:
    if dt is None:
        return start_date is None and end_date is None
    d = dt.date() if isinstance(dt, datetime) else dt
    if start_date and d < start_date:
        return False
    if end_date and d > end_date:
        return False
    return True


def _safe_csv_cell(val: Any) -> str:
    s = "" if val is None else str(val)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


async def generate_report(
    session: AsyncSession,
    settings: Settings,
    report_type: ReportType,
    workspace_id: uuid.UUID,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    vendor_id: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute workspace-scoped report summary and rows from real database records."""
    generated_at = datetime.now(timezone.utc).isoformat()
    filters = {
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "vendor_id": vendor_id or None,
        "status": status_filter or None,
    }

    if report_type == "reconciliation":
        stmt = (
            select(ReconciliationORM)
            .where(ReconciliationORM.workspace_id == workspace_id)
            .order_by(ReconciliationORM.created_at.desc())
        )
        if vendor_id:
            stmt = stmt.where(ReconciliationORM.vendor_id == vendor_id)
        if status_filter:
            stmt = stmt.where(ReconciliationORM.status == status_filter)
        rows = [
            r
            for r in (await session.scalars(stmt)).all()
            if _in_date_range(r.created_at, start_date, end_date)
        ]
        matched = sum(1 for r in rows if (r.status or "").lower() == "matched")
        unmatched = sum(
            1
            for r in rows
            if (r.status or "").lower() in ("mismatch", "mismatched", "missing_po", "missing_grn")
        )
        partial = sum(1 for r in rows if (r.status or "").lower() == "partial_match")
        total_discrepancies = sum(len(r.discrepancy_summary or []) for r in rows)
        return {
            "report_type": report_type,
            "title": "Reconciliation Report",
            "generated_at": generated_at,
            "filters": filters,
            "summary": {
                "total_reconciliations": len(rows),
                "matched_invoices": matched,
                "unmatched_invoices": unmatched,
                "partial_matches": partial,
                "total_discrepancies": total_discrepancies,
            },
            "columns": [
                {"key": "reconciliation_number", "label": "Reconciliation #"},
                {"key": "invoice_id", "label": "Invoice ID"},
                {"key": "po_id", "label": "PO ID"},
                {"key": "vendor_id", "label": "Vendor ID"},
                {"key": "status", "label": "Match Status"},
                {"key": "review_status", "label": "Review Status"},
                {"key": "match_score", "label": "Match Score"},
                {"key": "discrepancy_count", "label": "Discrepancies"},
                {"key": "exception_summary", "label": "Exception Summary"},
            ],
            "rows": [
                {
                    "reconciliation_number": r.reconciliation_number,
                    "invoice_id": r.invoice_id,
                    "po_id": r.po_id or "—",
                    "vendor_id": r.vendor_id or "—",
                    "status": r.status,
                    "review_status": r.review_status,
                    "match_score": float(r.match_score or 0),
                    "discrepancy_count": len(r.discrepancy_summary or []),
                    "exception_summary": "; ".join(
                        str(d.get("explanation") or d.get("field") or d)
                        for d in (r.discrepancy_summary or [])[:3]
                    )
                    or "None",
                }
                for r in rows
            ],
        }

    if report_type == "invoice_processing":
        stmt = (
            select(InvoiceORM)
            .where(InvoiceORM.workspace_id == workspace_id)
            .order_by(InvoiceORM.created_at.desc())
        )
        if vendor_id:
            stmt = stmt.where(InvoiceORM.vendor_id == vendor_id)
        if status_filter:
            stmt = stmt.where(InvoiceORM.status == status_filter)
        rows = [
            inv
            for inv in (await session.scalars(stmt)).all()
            if _in_date_range(inv.invoice_date or inv.created_at, start_date, end_date)
        ]
        processed = sum(1 for r in rows if r.status in ("validated", "approved"))
        pending_review = sum(
            1 for r in rows if r.status in ("needs_review", "pending_approval", "flagged")
        )
        failed = sum(
            1
            for r in rows
            if r.status == "rejected" or (r.processing_status or "").lower() == "failed"
        )
        duplicates = sum(1 for r in rows if r.duplicate_of_invoice_id is not None)
        return {
            "report_type": report_type,
            "title": "Invoice Processing Report",
            "generated_at": generated_at,
            "filters": filters,
            "summary": {
                "total_invoices": len(rows),
                "processed_invoices": processed,
                "pending_review": pending_review,
                "failed_or_rejected": failed,
                "duplicate_invoices": duplicates,
            },
            "columns": [
                {"key": "invoice_id", "label": "Invoice ID"},
                {"key": "invoice_number", "label": "Invoice #"},
                {"key": "vendor_name", "label": "Vendor"},
                {"key": "invoice_date", "label": "Invoice Date"},
                {"key": "total_amount", "label": "Total (INR)"},
                {"key": "status", "label": "Status"},
                {"key": "processing_status", "label": "OCR / Processing"},
                {"key": "duplicate_of_invoice_id", "label": "Duplicate Of"},
            ],
            "rows": [
                {
                    "invoice_id": r.invoice_id,
                    "invoice_number": r.invoice_number or "—",
                    "vendor_name": r.vendor_name or "—",
                    "invoice_date": r.invoice_date.isoformat() if r.invoice_date else "—",
                    "total_amount": float(r.total_amount or 0),
                    "status": r.status,
                    "processing_status": r.processing_status,
                    "duplicate_of_invoice_id": r.duplicate_of_invoice_id or "—",
                }
                for r in rows
            ],
        }

    if report_type == "vendor":
        vr = await get_vendor_risk_summary(
            session,
            settings,
            risk_band_filter=status_filter if status_filter in ("low", "moderate", "elevated", "insufficient_data") else None,
            workspace_id=workspace_id,
        )
        inv_rows = (
            await session.scalars(select(InvoiceORM).where(InvoiceORM.workspace_id == workspace_id))
        ).all()
        inv_rows = [
            inv for inv in inv_rows if _in_date_range(inv.invoice_date or inv.created_at, start_date, end_date)
        ]
        pay_rows = (
            await session.scalars(
                select(PaymentRecordORM).where(
                    PaymentRecordORM.workspace_id == workspace_id,
                    PaymentRecordORM.status == "recorded",
                )
            )
        ).all()
        paid_by_inv: Dict[str, Decimal] = {}
        for p in pay_rows:
            paid_by_inv[p.invoice_id] = paid_by_inv.get(p.invoice_id, Decimal("0.00")) + Decimal(
                str(p.amount_paid or 0)
            )

        inv_counts: Dict[str, int] = {}
        disc_counts: Dict[str, int] = {}
        outstanding_by_v: Dict[str, Decimal] = {}
        for inv in inv_rows:
            if not inv.vendor_id:
                continue
            inv_counts[inv.vendor_id] = inv_counts.get(inv.vendor_id, 0) + 1
            if inv.discrepancy_flags or inv.status in ("flagged", "needs_review"):
                disc_counts[inv.vendor_id] = disc_counts.get(inv.vendor_id, 0) + 1
            if inv.status != "cancelled" and inv.duplicate_of_invoice_id is None:
                rem = max(
                    Decimal("0.00"),
                    Decimal(str(inv.total_amount or 0)) - max(Decimal("0.00"), paid_by_inv.get(inv.invoice_id, Decimal("0.00"))),
                )
                outstanding_by_v[inv.vendor_id] = outstanding_by_v.get(inv.vendor_id, Decimal("0.00")) + rem

        items = [it for it in vr["items"] if not vendor_id or it["vendor_id"] == vendor_id]
        total_outstanding = sum((outstanding_by_v.get(it["vendor_id"], Decimal("0.00")) for it in items), Decimal("0.00"))
        elevated_count = sum(1 for it in items if it["risk_band"] == "elevated")
        return {
            "report_type": report_type,
            "title": "Vendor Intelligence Report",
            "generated_at": generated_at,
            "filters": filters,
            "summary": {
                "total_vendors": len(items),
                "elevated_risk_vendors": elevated_count,
                "total_discrepancy_invoices": sum(disc_counts.get(it["vendor_id"], 0) for it in items),
                "total_outstanding_inr": str(total_outstanding.quantize(Decimal("0.01"))),
            },
            "columns": [
                {"key": "vendor_id", "label": "Vendor ID"},
                {"key": "vendor_name", "label": "Vendor Name"},
                {"key": "invoice_count", "label": "Invoices"},
                {"key": "discrepancy_count", "label": "Discrepancies"},
                {"key": "outstanding_amount_inr", "label": "Outstanding (INR)"},
                {"key": "risk_band", "label": "Risk Band"},
                {"key": "risk_score", "label": "Risk Score"},
            ],
            "rows": [
                {
                    "vendor_id": it["vendor_id"],
                    "vendor_name": it["vendor_name"],
                    "invoice_count": inv_counts.get(it["vendor_id"], 0),
                    "discrepancy_count": disc_counts.get(it["vendor_id"], 0),
                    "outstanding_amount_inr": str(
                        outstanding_by_v.get(it["vendor_id"], Decimal("0.00")).quantize(Decimal("0.01"))
                    ),
                    "risk_band": it["risk_band"],
                    "risk_score": it.get("risk_score"),
                }
                for it in items
            ],
        }

    if report_type == "financial":
        dash = await get_financial_dashboard(
            session, settings, vendor_id=vendor_id, workspace_id=workspace_id
        )
        ageing = await get_invoice_ageing(
            session, settings, vendor_id=vendor_id, workspace_id=workspace_id
        )
        kpis = dash.get("kpis", {})
        return {
            "report_type": report_type,
            "title": "Financial & Payables Report",
            "generated_at": generated_at,
            "filters": filters,
            "summary": {
                "total_billed_inr": kpis.get("total_billed_inr", "0.00"),
                "verified_paid_inr": kpis.get("total_verified_paid_inr", "0.00"),
                "outstanding_payables_inr": kpis.get("total_outstanding_payables_inr", "0.00"),
                "overdue_amount_inr": kpis.get("overdue_invoice_amount_inr", "0.00"),
            },
            "columns": [
                {"key": "bucket", "label": "Ageing Bucket"},
                {"key": "count", "label": "Open Invoices"},
                {"key": "outstanding_amount_inr", "label": "Outstanding (INR)"},
            ],
            "rows": ageing.get("buckets", []),
            "open_payables": ageing.get("items", []),
        }

    if report_type == "approval":
        stmt = (
            select(ApprovalRequestORM)
            .where(ApprovalRequestORM.workspace_id == workspace_id)
            .order_by(ApprovalRequestORM.created_at.desc())
        )
        if status_filter:
            stmt = stmt.where(ApprovalRequestORM.status == status_filter)
        rows = [
            a
            for a in (await session.scalars(stmt)).all()
            if _in_date_range(a.created_at, start_date, end_date)
        ]
        if vendor_id:
            v_invs = set(
                (
                    await session.scalars(
                        select(InvoiceORM.invoice_id).where(
                            InvoiceORM.workspace_id == workspace_id,
                            InvoiceORM.vendor_id == vendor_id,
                        )
                    )
                ).all()
            )
            rows = [a for a in rows if a.invoice_id in v_invs]
        pending = sum(1 for r in rows if r.status == "pending")
        approved = sum(1 for r in rows if r.status == "approved")
        rejected = sum(1 for r in rows if r.status == "rejected")
        return {
            "report_type": report_type,
            "title": "Human-in-the-Loop Approval Report",
            "generated_at": generated_at,
            "filters": filters,
            "summary": {
                "total_requests": len(rows),
                "pending_approvals": pending,
                "approved_items": approved,
                "rejected_items": rejected,
            },
            "columns": [
                {"key": "approval_id", "label": "Approval ID"},
                {"key": "invoice_id", "label": "Invoice ID"},
                {"key": "action_type", "label": "Action Type"},
                {"key": "status", "label": "Decision"},
                {"key": "requested_by", "label": "Requested By"},
                {"key": "reviewed_by", "label": "Reviewed By"},
                {"key": "reviewed_at", "label": "Reviewed At"},
            ],
            "rows": [
                {
                    "approval_id": r.approval_id,
                    "invoice_id": r.invoice_id,
                    "action_type": r.action_type,
                    "status": r.status,
                    "requested_by": r.requested_by,
                    "reviewed_by": r.reviewed_by or "—",
                    "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else "—",
                }
                for r in rows
            ],
        }

    # audit_trail
    stmt = (
        select(AuditLogORM)
        .where(AuditLogORM.workspace_id == workspace_id)
        .order_by(AuditLogORM.created_at.desc())
        .limit(500)
    )
    if status_filter:
        stmt = stmt.where(AuditLogORM.decision == status_filter)
    rows = [
        lg
        for lg in (await session.scalars(stmt)).all()
        if _in_date_range(lg.created_at, start_date, end_date)
    ]
    return {
        "report_type": "audit_trail",
        "title": "Workspace Audit Trail Report",
        "generated_at": generated_at,
        "filters": filters,
        "summary": {
            "total_events": len(rows),
            "unique_actors": len({r.actor for r in rows}),
        },
        "columns": [
            {"key": "audit_id", "label": "Audit ID"},
            {"key": "actor", "label": "Actor"},
            {"key": "action", "label": "Action"},
            {"key": "entity", "label": "Entity"},
            {"key": "decision", "label": "Decision"},
            {"key": "timestamp", "label": "Timestamp (UTC)"},
            {"key": "details_summary", "label": "Details"},
        ],
        "rows": [
            {
                "audit_id": r.audit_id,
                "actor": mask_sensitive_text(r.actor),
                "action": r.action,
                "entity": f"{r.target_type}:{r.target_id}",
                "decision": r.decision or "—",
                "timestamp": r.created_at.isoformat() if r.created_at else "—",
                "details_summary": mask_sensitive_text(str(r.details or {}))[:160],
            }
            for r in rows
        ],
    }


def export_report_csv(report: Dict[str, Any]) -> bytes:
    """Serialize report rows to CSV with formula-injection neutralization."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    cols = report.get("columns", [])
    writer.writerow([c["label"] for c in cols])
    for row in report.get("rows", []):
        writer.writerow([_safe_csv_cell(row.get(c["key"])) for c in cols])
    return buf.getvalue().encode("utf-8")


def export_report_pdf(report: Dict[str, Any], workspace_label: str = "") -> bytes:
    """Render a clean multi-page PDF report using PyMuPDF (fitz)."""
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)  # A4 landscape
    y = 40

    def _line(text_val: str, size: int = 10, bold: bool = False) -> None:
        nonlocal page, y
        if y > 555:
            page = doc.new_page(width=842, height=595)
            y = 40
        fontname = "helv"
        page.insert_text((36, y), text_val[:140], fontsize=size, fontname=fontname)
        y += size + 6

    _line(f"VyaparSetu AI — {report.get('title', 'Report')}", size=16, bold=True)
    _line(f"Workspace: {workspace_label or 'Active Workspace'}   |   Generated: {report.get('generated_at', '')}", size=9)
    y += 6

    summary = report.get("summary", {})
    if summary:
        summary_str = "   |   ".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in summary.items())
        _line(summary_str, size=10, bold=True)
        y += 8

    cols = report.get("columns", [])
    header = " | ".join(c["label"] for c in cols)
    _line(header, size=9, bold=True)
    _line("-" * 120, size=8)

    rows = report.get("rows", [])
    if not rows:
        _line("No matching records found for the selected filters.", size=10)
    else:
        for row in rows:
            line_text = " | ".join(str(row.get(c["key"], "—"))[:26] for c in cols)
            _line(line_text, size=8)

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes
