import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import DocumentEmbeddingORM
from app.services.sie_service import (
    SIERequestError,
    SIEUnavailableError,
    encode_texts,
    rerank_candidates,
)


async def semantic_search(
    query: str,
    session: AsyncSession,
    settings: Settings,
    source_types: Optional[List[str]] = None,
    vendor_id: Optional[str] = None,
    limit: int = 10,
    rerank: bool = True,
    workspace_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """
    1. Encode query via SIE.
    2. Retrieve top candidates from Supabase pgvector using cosine similarity.
    3. Optionally rerank via SIE cross-encoder.
    Never fabricates results or scores when SIE is unavailable.
    """
    try:
        query_vec = (await encode_texts([query], settings, is_query=True))[0]
    except (SIEUnavailableError, SIERequestError) as exc:
        return {
            "status": "unavailable",
            "retrieval_method": "sie_pgvector",
            "reranked": False,
            "rerank_status": "skipped_sie_unavailable",
            "reason": str(exc),
            "results": [],
            "count": 0,
        }

    candidate_limit = min(50, max(limit * 3, limit))
    distance_expr = DocumentEmbeddingORM.embedding.cosine_distance(query_vec).label("distance")

    stmt = select(DocumentEmbeddingORM, distance_expr).where(
        DocumentEmbeddingORM.embedding_model == settings.SIE_EMBEDDING_MODEL
    )
    if workspace_id is not None:
        stmt = stmt.where(DocumentEmbeddingORM.workspace_id == workspace_id)
    if source_types:
        stmt = stmt.where(DocumentEmbeddingORM.source_type.in_(source_types))
    if vendor_id:
        stmt = stmt.where(DocumentEmbeddingORM.vendor_id == vendor_id)

    stmt = stmt.order_by(distance_expr.asc()).limit(candidate_limit)
    rows = (await session.execute(stmt)).all()

    if not rows:
        return {
            "status": "ok",
            "retrieval_method": "sie_pgvector",
            "reranked": False,
            "rerank_status": "no_candidates",
            "reason": None,
            "results": [],
            "count": 0,
        }

    candidates = []
    for emb_row, dist in rows:
        similarity = round(max(0.0, 1.0 - float(dist)), 4)
        candidates.append(
            {
                "source_type": emb_row.source_type,
                "source_id": emb_row.source_id,
                "vendor_id": emb_row.vendor_id,
                "snippet": emb_row.document_text,
                "similarity_score": similarity,
                "relevance_score": similarity,
                "metadata": emb_row.metadata_json or {},
                "is_demo_data": emb_row.is_demo_data,
            }
        )

    reranked = False
    rerank_status = "disabled"
    if rerank and len(candidates) > 1:
        try:
            ranked_pairs = await rerank_candidates(
                query=query,
                documents=[c["snippet"] for c in candidates],
                settings=settings,
            )
            if ranked_pairs:
                reordered = []
                for idx, r_score in ranked_pairs[:limit]:
                    item = dict(candidates[idx])
                    item["relevance_score"] = round(r_score, 4)
                    reordered.append(item)
                candidates = reordered
                reranked = True
                rerank_status = "reranked"
            else:
                candidates = candidates[:limit]
                rerank_status = "empty_rerank_response"
        except (SIEUnavailableError, SIERequestError):
            candidates = candidates[:limit]
            rerank_status = "failed_fallback_to_vector"
    else:
        candidates = candidates[:limit]
        if rerank and len(candidates) == 1:
            rerank_status = "single_candidate_skipped"

    return {
        "status": "ok",
        "retrieval_method": "sie_pgvector",
        "reranked": reranked,
        "rerank_status": rerank_status,
        "reason": None,
        "results": candidates,
        "count": len(candidates),
    }
