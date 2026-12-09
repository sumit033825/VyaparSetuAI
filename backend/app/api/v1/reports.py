from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import get_settings
from app.core.database import get_db_session
from app.services.reports_service import (
    ReportType,
    export_report_csv,
    export_report_pdf,
    generate_report,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/{report_type}")
async def get_report_endpoint(
    report_type: ReportType,
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    return await generate_report(
        session=session,
        settings=settings,
        report_type=report_type,
        workspace_id=ctx.workspace_id,
        start_date=start_date,
        end_date=end_date,
        vendor_id=vendor_id,
        status_filter=status,
    )


@router.get("/{report_type}/export")
async def export_report_endpoint(
    report_type: ReportType,
    format: Literal["csv", "pdf"] = Query(default="csv"),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    vendor_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    report = await generate_report(
        session=session,
        settings=settings,
        report_type=report_type,
        workspace_id=ctx.workspace_id,
        start_date=start_date,
        end_date=end_date,
        vendor_id=vendor_id,
        status_filter=status,
    )
    ws_code = ctx.workspace.workspace_code
    if format == "pdf":
        content = export_report_pdf(report, workspace_label=f"{ctx.workspace.name} ({ws_code})")
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{ws_code}_{report_type}_report.pdf"'
            },
        )
    content = export_report_csv(report)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{ws_code}_{report_type}_report.csv"'
        },
    )
