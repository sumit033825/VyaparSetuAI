import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext, get_current_workspace
from app.core.config import ROOT_ENV_PATH, get_settings
from app.core.database import get_db_session
from app.db.models import AuditLogORM, DocumentEmbeddingORM
from app.services.indexing_service import SUPPORTED_SOURCE_TYPES, index_documents
from app.services.semantic_search_service import semantic_search
from app.services.sie_service import check_sie_status

router = APIRouter(prefix="/semantic-search", tags=["semantic_search"])


class IndexRequest(BaseModel):
    source_types: Optional[List[str]] = None
    source_ids: Optional[List[str]] = None

    @field_validator("source_types")
    @classmethod
    def validate_types(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        invalid = [t for t in v if t not in SUPPORTED_SOURCE_TYPES]
        if invalid:
            raise ValueError(f"Unsupported source_types: {invalid}")
        return v


class SemanticQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    source_types: Optional[List[str]] = None
    vendor_id: Optional[str] = Field(default=None, max_length=64)
    limit: int = Field(default=10, ge=1, le=25)
    rerank: bool = True

    @field_validator("query")
    @classmethod
    def clean_query(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Query must contain at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("source_types")
    @classmethod
    def validate_types(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        invalid = [t for t in v if t not in SUPPORTED_SOURCE_TYPES]
        if invalid:
            raise ValueError(f"Unsupported source_types: {invalid}")
        return v


def _write_search_audit(
    session: AsyncSession,
    action: str,
    target_id: str,
    decision: str,
    details: dict,
) -> None:
    now = datetime.now(timezone.utc)
    session.add(
        AuditLogORM(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor="demo_user",
            action=action,
            target_type="semantic_search",
            target_id=target_id,
            decision=decision,
            details=details,
            is_demo_data=False,
            data_origin="operational",
            created_at=now,
            updated_at=now,
        )
    )


@router.get("/status")
async def get_semantic_search_status(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    sie_status = await check_sie_status(settings)
    pgvector_enabled = bool(
        await session.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
    )
    total_indexed = int(
        await session.scalar(
            select(func.count())
            .select_from(DocumentEmbeddingORM)
            .where(DocumentEmbeddingORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    return {
        "sie": sie_status,
        "env_file": str(ROOT_ENV_PATH),
        "pgvector_enabled": pgvector_enabled,
        "embedding_dim": settings.SIE_EMBEDDING_DIM,
        "total_indexed_documents": total_indexed,
    }


@router.get("/index-stats")
async def get_index_stats(
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    total = int(
        await session.scalar(
            select(func.count())
            .select_from(DocumentEmbeddingORM)
            .where(DocumentEmbeddingORM.workspace_id == ctx.workspace_id)
        )
        or 0
    )
    stmt = (
        select(
            DocumentEmbeddingORM.source_type,
            func.count().label("count"),
        )
        .where(DocumentEmbeddingORM.workspace_id == ctx.workspace_id)
        .group_by(DocumentEmbeddingORM.source_type)
    )
    rows = (await session.execute(stmt)).all()
    by_source_type = {st: int(cnt or 0) for st, cnt in rows}
    return {
        "total_indexed": total,
        "by_source_type": by_source_type,
        "supported_source_types": list(SUPPORTED_SOURCE_TYPES),
    }


@router.post("/index")
async def run_semantic_indexing(
    payload: IndexRequest = IndexRequest(),
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    result = await index_documents(
        session=session,
        settings=settings,
        source_types=payload.source_types,
        source_ids=payload.source_ids,
        workspace_id=ctx.workspace_id,
    )
    _write_search_audit(
        session,
        action="semantic_index_run",
        target_id="document_embeddings",
        decision=result["status"],
        details={
            "indexed": result["indexed"],
            "skipped_unchanged": result["skipped_unchanged"],
            "failed": result["failed"],
        },
    )
    await session.commit()
    return result


@router.post("/query")
async def run_semantic_query(
    payload: SemanticQueryRequest,
    ctx: WorkspaceContext = Depends(get_current_workspace),
    session: AsyncSession = Depends(get_db_session),
):
    settings = get_settings()
    result = await semantic_search(
        query=payload.query,
        session=session,
        settings=settings,
        source_types=payload.source_types,
        vendor_id=payload.vendor_id,
        limit=payload.limit,
        rerank=payload.rerank,
        workspace_id=ctx.workspace_id,
    )
    _write_search_audit(
        session,
        action="semantic_search_query",
        target_id="pgvector",
        decision=result["status"],
        details={
            "query_length": len(payload.query),
            "source_types": payload.source_types,
            "vendor_id": payload.vendor_id,
            "reranked": result["reranked"],
            "result_count": result["count"],
        },
    )
    await session.commit()
    return result
