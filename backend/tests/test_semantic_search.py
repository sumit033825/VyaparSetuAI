from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import DocumentEmbeddingORM, VendorORM
from app.main import app
from app.services.indexing_service import index_documents
from app.services.semantic_search_service import semantic_search
from app.services.sie_service import SIEUnavailableError, check_sie_status, encode_texts


def _unit_vec(val=0.1, dim=1024):
    return [val] * dim


@pytest.mark.asyncio
async def test_sie_unconfigured_and_timeout_handling():
    unconfigured = Settings(SIE_ENABLED=False, SIE_BASE_URL="")
    st = await check_sie_status(unconfigured)
    assert st["status"] == "unavailable"
    assert st["configured"] is False

    serverless_no_key = Settings(
        SIE_ENABLED=True, SIE_BASE_URL="https://api.superlinked.com", SIE_API_KEY=None
    )
    st2 = await check_sie_status(serverless_no_key)
    assert st2["status"] == "unavailable"

    with pytest.raises(SIEUnavailableError):
        await encode_texts(["hello"], unconfigured)


@pytest.mark.asyncio
async def test_sie_encode_timeout_raises_unavailable():
    settings = Settings(SIE_ENABLED=True, SIE_BASE_URL="http://localhost:8080", SIE_TIMEOUT_SECONDS=1.0)
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.encode = AsyncMock(side_effect=httpx.ReadTimeout("timeout"))

    with patch("app.services.sie_service._build_client", return_value=mock_client):
        with pytest.raises(SIEUnavailableError):
            await encode_texts(["test query"], settings)


@pytest.mark.asyncio
async def test_indexing_persists_skips_unchanged_and_reindexes_on_change():
    now = datetime.now(timezone.utc)
    vendor = VendorORM(
        vendor_id="VND-S1",
        name="Bharat Precision",
        gstin="27AABCU9603R1ZN",
        state_code="27",
        is_active=True,
        category="Manufacturing",
        payment_terms_days=30,
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    settings = Settings(
        SIE_ENABLED=True,
        SIE_BASE_URL="http://localhost:8080",
        SIE_EMBEDDING_MODEL="BAAI/bge-m3",
        SIE_EMBEDDING_DIM=1024,
    )

    added = []
    session = MagicMock()
    # First run: only vendor exists, no existing embeddings
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: [vendor]),  # vendors
            MagicMock(all=lambda: []),        # invoices
            MagicMock(all=lambda: []),        # pos
            MagicMock(all=lambda: []),        # grns
            MagicMock(all=lambda: []),        # reconciliations
            MagicMock(all=lambda: []),        # existing embeddings
        ]
    )
    session.add = MagicMock(side_effect=lambda obj: added.append(obj))
    session.commit = AsyncMock()

    with patch("app.services.indexing_service.encode_texts", new=AsyncMock(return_value=[_unit_vec()])):
        res1 = await index_documents(session, settings)

    assert res1["status"] == "completed"
    assert res1["indexed"] == 1
    assert res1["skipped_unchanged"] == 0
    assert len(added) == 1
    created_emb: DocumentEmbeddingORM = added[0]

    # Second run with same vendor -> skipped unchanged
    session2 = MagicMock()
    session2.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: [vendor]),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: [created_emb]),
        ]
    )
    session2.commit = AsyncMock()
    with patch("app.services.indexing_service.encode_texts", new=AsyncMock()) as enc_mock:
        res2 = await index_documents(session2, settings)
        enc_mock.assert_not_awaited()
    assert res2["indexed"] == 0
    assert res2["skipped_unchanged"] == 1

    # Third run after vendor name change -> re-indexed
    vendor.name = "Bharat Precision Updated"
    session3 = MagicMock()
    session3.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=lambda: [vendor]),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: []),
            MagicMock(all=lambda: [created_emb]),
        ]
    )
    session3.commit = AsyncMock()
    with patch("app.services.indexing_service.encode_texts", new=AsyncMock(return_value=[_unit_vec(0.2)])):
        res3 = await index_documents(session3, settings)
    assert res3["indexed"] == 1
    assert res3["skipped_unchanged"] == 0


@pytest.mark.asyncio
async def test_semantic_search_retrieval_rerank_and_fallback():
    settings = Settings(
        SIE_ENABLED=True,
        SIE_BASE_URL="http://localhost:8080",
        SIE_EMBEDDING_MODEL="BAAI/bge-m3",
        SIE_EMBEDDING_DIM=1024,
    )
    emb1 = DocumentEmbeddingORM(
        embedding_id="EMB-1",
        source_type="invoice",
        source_id="INV-1",
        vendor_id="VND-1",
        document_text="Invoice INV-1 with GST mismatch",
        embedding=_unit_vec(),
        embedding_model="BAAI/bge-m3",
        content_hash="h1",
        metadata_json={"status": "needs_review"},
        is_demo_data=False,
    )
    emb2 = DocumentEmbeddingORM(
        embedding_id="EMB-2",
        source_type="reconciliation",
        source_id="REC-1",
        vendor_id="VND-1",
        document_text="Reconciliation REC-1 tax mismatch",
        embedding=_unit_vec(),
        embedding_model="BAAI/bge-m3",
        content_hash="h2",
        metadata_json={"status": "MISMATCHED"},
        is_demo_data=False,
    )

    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(all=lambda: [(emb1, 0.2), (emb2, 0.3)]))

    with patch("app.services.semantic_search_service.encode_texts", new=AsyncMock(return_value=[_unit_vec()])), patch(
        "app.services.semantic_search_service.rerank_candidates",
        new=AsyncMock(return_value=[(1, 0.95), (0, 0.72)]),
    ):
        res = await semantic_search("GST mismatch", session, settings, rerank=True)

    assert res["status"] == "ok"
    assert res["reranked"] is True
    assert res["results"][0]["source_id"] == "REC-1"
    assert res["results"][0]["relevance_score"] == 0.95
    assert "embedding" not in res["results"][0]

    # Reranker failure falls back safely to vector order
    with patch("app.services.semantic_search_service.encode_texts", new=AsyncMock(return_value=[_unit_vec()])), patch(
        "app.services.semantic_search_service.rerank_candidates",
        new=AsyncMock(side_effect=SIEUnavailableError("down")),
    ):
        res_fb = await semantic_search("GST mismatch", session, settings, rerank=True)
    assert res_fb["status"] == "ok"
    assert res_fb["reranked"] is False
    assert res_fb["rerank_status"] == "failed_fallback_to_vector"
    assert res_fb["results"][0]["source_id"] == "INV-1"


@pytest.mark.asyncio
async def test_semantic_search_api_validation_and_unavailable_no_fabrication():
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[1, 0])
    session.add = MagicMock()
    session.commit = AsyncMock()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            # Invalid short query -> 422
            bad_q = await client.post("/api/v1/semantic-search/query", json={"query": "a"})
            assert bad_q.status_code == 422

            # Invalid limit > 25 -> 422
            bad_lim = await client.post(
                "/api/v1/semantic-search/query", json={"query": "GST mismatch", "limit": 100}
            )
            assert bad_lim.status_code == 422

            # SIE unavailable -> returns status=unavailable with empty results (never fabricated)
            with patch(
                "app.services.semantic_search_service.encode_texts",
                new=AsyncMock(side_effect=SIEUnavailableError("SIE offline")),
            ):
                unavail = await client.post(
                    "/api/v1/semantic-search/query", json={"query": "GST mismatch"}
                )
            assert unavail.status_code == 200
            payload = unavail.json()
            assert payload["status"] == "unavailable"
            assert payload["results"] == []
            assert "SIE_API_KEY" not in str(payload)
    finally:
        app.dependency_overrides.clear()
