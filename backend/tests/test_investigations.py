from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import ApprovalRequestORM, InvoiceORM
from app.main import app
from app.services.agents.discrepancy_agent import _LLMAnalysisPayload, analyze_discrepancies
from app.services.agents.orchestrator import run_investigation
from app.services.agents.recommendation_agent import build_recommendations
from app.services.agents.schemas import ConfirmedFact, EvidenceBundle, EvidenceItem, Hypothesis
from app.services.llm_client import LLMUnavailableError, generate_structured_json, get_llm_status


@pytest.mark.asyncio
async def test_llm_never_called_when_api_key_empty_and_status_sanitized():
    settings = Settings(LLM_ENABLED=True, LLM_PROVIDER="openai", LLM_MODEL="gpt-4o-mini", LLM_API_KEY="")
    st = get_llm_status(settings)
    assert st["configured"] is False
    assert st["api_key_configured"] is False
    assert st["mode"] == "deterministic_fallback"

    with patch("app.services.llm_client.httpx.AsyncClient") as mock_http:
        with pytest.raises(LLMUnavailableError):
            await generate_structured_json("sys", "user", _LLMAnalysisPayload, settings)
        mock_http.assert_not_called()

    secret_settings = Settings(
        LLM_ENABLED=True,
        LLM_PROVIDER="openai",
        LLM_MODEL="gpt-4o-mini",
        LLM_API_KEY="sk-test-secret-do-not-leak",
    )
    st2 = get_llm_status(secret_settings)
    assert st2["api_key_configured"] is True
    assert "sk-test-secret-do-not-leak" not in str(st2)


@pytest.mark.asyncio
async def test_evidence_grounding_rejects_ungrounded_citations_and_separates_hypotheses():
    bundle = EvidenceBundle(
        invoice_id="INV-1",
        invoice_number="INV-2026-01",
        reconciliation_status="mismatch",
        discrepancies=[{"field": "total_amount", "explanation": "Invoice 1200 vs PO 1000"}],
        items=[
            EvidenceItem(
                evidence_id="EV-INV-INV-1",
                source_type="invoice",
                source_id="INV-1",
                origin="structured_db",
                summary="Invoice INV-2026-01 total 1200",
            )
        ],
        valid_evidence_ids={"EV-INV-INV-1"},
    )
    settings = Settings(LLM_ENABLED=True, LLM_PROVIDER="openai", LLM_MODEL="gpt-4o-mini", LLM_API_KEY="sk-fake")

    mocked_llm = _LLMAnalysisPayload(
        confirmed_facts=[
            ConfirmedFact(
                fact="Verified invoice total is 1200",
                evidence_id="EV-INV-INV-1",
                source_type="invoice",
                source_id="INV-1",
            ),
            ConfirmedFact(
                fact="Fabricated PO claim",
                evidence_id="EV-PO-FABRICATED",
                source_type="purchase_order",
                source_id="PO-FAKE",
            ),
        ],
        hypotheses=[
            Hypothesis(
                hypothesis="Possible freight surcharge added by vendor (contact ******3210)",
                supporting_evidence_ids=["EV-INV-INV-1", "EV-FAKE-99"],
                rationale="Total differs by 200.",
            )
        ],
        root_cause_summary="Invoice total exceeds PO by 200; contact vendor@example.com.",
    )

    with patch("app.services.agents.discrepancy_agent.generate_structured_json", AsyncMock(return_value=mocked_llm)):
        analysis = await analyze_discrepancies(bundle, settings)

    assert analysis.analysis_mode == "llm"
    assert len(analysis.confirmed_facts) == 1
    assert analysis.confirmed_facts[0].evidence_id == "EV-INV-INV-1"
    assert analysis.hypotheses[0].supporting_evidence_ids == ["EV-INV-INV-1"]
    assert "vendor@example.com" not in analysis.root_cause_summary
    assert "***@example.com" in analysis.root_cause_summary


def test_deterministic_confidence_scoring_explanation():
    bundle = EvidenceBundle(
        invoice_id="INV-2",
        invoice_number="INV-2026-02",
        reconciliation_status="not_reconciled",
        discrepancies=[{"field": "po_number", "explanation": "Missing PO"}],
        items=[
            EvidenceItem(
                evidence_id="EV-INV-INV-2",
                source_type="invoice",
                source_id="INV-2",
                origin="structured_db",
                summary="Invoice INV-2026-02",
            )
        ],
        valid_evidence_ids={"EV-INV-INV-2"},
    )
    from app.services.agents.discrepancy_agent import _deterministic_analysis

    analysis = _deterministic_analysis(bundle)
    actions, confidence, needs_draft = build_recommendations(bundle, analysis)
    assert confidence.level in {"low", "medium"}
    assert 0.0 <= confidence.score <= 1.0
    assert "1/5 structured evidence sources present" in confidence.explanation
    assert needs_draft is True
    assert all(a.requires_human_approval for a in actions)


@pytest.mark.asyncio
async def test_orchestrator_deterministic_fallback_and_deduplication():
    now = datetime.now(timezone.utc)
    inv = InvoiceORM(
        invoice_id="INV-T1",
        invoice_number="SGOS/TEST/001",
        vendor_name="SHREE GANESH OFFICE SUPPLIES",
        total_amount=Decimal("4484.00"),
        status="needs_review",
        discrepancy_flags=["Missing PO"],
        validation_warnings=[],
        line_items=[],
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )

    bundle = EvidenceBundle(
        invoice_id=inv.invoice_id,
        invoice_number=inv.invoice_number,
        vendor_name=inv.vendor_name,
        reconciliation_status="not_reconciled",
        discrepancies=[{"field": "invoice_validation", "explanation": "Missing PO"}],
        items=[
            EvidenceItem(
                evidence_id="EV-INV-INV-T1",
                source_type="invoice",
                source_id="INV-T1",
                origin="structured_db",
                summary="Invoice SGOS/TEST/001 Total 4484.00",
            )
        ],
        valid_evidence_ids={"EV-INV-INV-T1"},
        sie_status="unavailable",
    )

    added_objects = []
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.add = MagicMock(side_effect=lambda obj: added_objects.append(obj))
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    settings = Settings(LLM_ENABLED=True, LLM_PROVIDER="openai", LLM_MODEL="gpt-4o-mini", LLM_API_KEY="")

    with patch("app.services.agents.orchestrator.gather_evidence", AsyncMock(return_value=bundle)):
        res1 = await run_investigation(session, settings, invoice_id="INV-T1")

    assert res1["deduplicated"] is False
    assert res1["agent_mode"] == "deterministic_fallback"
    assert res1["status"] == "degraded_deterministic"
    assert res1["human_approval_status"] == "pending"
    assert res1["draft_communication"]["email_subject"] is not None

    saved_report = added_objects[0]
    saved_approval = added_objects[1]
    session.scalar = AsyncMock(side_effect=[saved_report, saved_approval])

    with patch("app.services.agents.orchestrator.gather_evidence", AsyncMock(return_value=bundle)):
        res2 = await run_investigation(session, settings, invoice_id="INV-T1")

    assert res2["deduplicated"] is True
    assert res2["investigation_id"] == res1["investigation_id"]


@pytest.mark.asyncio
async def test_approval_decision_records_audit_without_auto_sending():
    now = datetime.now(timezone.utc)
    approval = ApprovalRequestORM(
        approval_id="APR-TEST001",
        invoice_id="INV-T1",
        investigation_id="INVG-TEST001",
        action_type="request_vendor_clarification",
        status="pending",
        requested_by="system",
        email_subject="Clarification Required",
        email_body="Please confirm PO",
        is_demo_data=False,
        data_origin="operational",
        created_at=now,
        updated_at=now,
    )
    added = []
    session = MagicMock()
    session.scalar = AsyncMock(return_value=approval)
    session.add = MagicMock(side_effect=lambda o: added.append(o))
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/approvals/APR-TEST001/decision",
                json={
                    "decision": "approved",
                    "reviewed_by": "qa_reviewer",
                    "decision_notes": "Verified manually, contact 9876543210",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "approved"
        assert data["reviewed_by"] == "qa_reviewer"
        assert "9876543210" not in (data["decision_notes"] or "")
        assert "No email was auto-sent" in data["governance_note"]
        assert len(added) == 1
        assert added[0].details["auto_email_sent"] is False
        assert added[0].details["auto_payment_executed"] is False
    finally:
        app.dependency_overrides.clear()
