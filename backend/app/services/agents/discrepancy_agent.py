import json
from typing import List

from pydantic import BaseModel, Field

from app.core.config import Settings
from app.services.agents.schemas import (
    ConfirmedFact,
    DiscrepancyAnalysis,
    EvidenceBundle,
    Hypothesis,
)
from app.services.llm_client import LLMRequestError, LLMUnavailableError, generate_structured_json
from app.services.privacy_service import mask_sensitive_text


class _LLMAnalysisPayload(BaseModel):
    confirmed_facts: List[ConfirmedFact] = Field(default_factory=list)
    hypotheses: List[Hypothesis] = Field(default_factory=list)
    root_cause_summary: str


def _deterministic_analysis(bundle: EvidenceBundle) -> DiscrepancyAnalysis:
    confirmed_facts: List[ConfirmedFact] = []
    hypotheses: List[Hypothesis] = []

    inv_ev = next((it for it in bundle.items if it.source_type == "invoice" and it.origin == "structured_db"), None)
    rec_ev = next((it for it in bundle.items if it.source_type == "reconciliation" and it.origin == "structured_db"), None)
    po_ev = next((it for it in bundle.items if it.source_type == "purchase_order" and it.origin == "structured_db"), None)
    grn_evs = [it for it in bundle.items if it.source_type == "goods_receipt" and it.origin == "structured_db"]
    vnd_ev = next((it for it in bundle.items if it.source_type == "vendor" and it.origin == "structured_db"), None)

    if inv_ev is not None:
        confirmed_facts.append(
            ConfirmedFact(
                fact=inv_ev.summary,
                evidence_id=inv_ev.evidence_id,
                source_type=inv_ev.source_type,
                source_id=inv_ev.source_id,
            )
        )

    if rec_ev is not None:
        confirmed_facts.append(
            ConfirmedFact(
                fact=rec_ev.summary,
                evidence_id=rec_ev.evidence_id,
                source_type=rec_ev.source_type,
                source_id=rec_ev.source_id,
            )
        )

    if po_ev is None:
        if inv_ev is not None:
            confirmed_facts.append(
                ConfirmedFact(
                    fact=f"No linked Purchase Order record was found for invoice {bundle.invoice_number or bundle.invoice_id}.",
                    evidence_id=inv_ev.evidence_id,
                    source_type=inv_ev.source_type,
                    source_id=inv_ev.source_id,
                )
            )
            hypotheses.append(
                Hypothesis(
                    hypothesis="Invoice may be a non-PO expense, or the PO number on the invoice is missing/unmatched in VyaparSetu.",
                    supporting_evidence_ids=[inv_ev.evidence_id],
                    rationale="Structured DB lookup by po_number and reconciliation po_id returned no PurchaseOrderORM record.",
                )
            )
    else:
        confirmed_facts.append(
            ConfirmedFact(
                fact=po_ev.summary,
                evidence_id=po_ev.evidence_id,
                source_type=po_ev.source_type,
                source_id=po_ev.source_id,
            )
        )
        if not grn_evs:
            hypotheses.append(
                Hypothesis(
                    hypothesis="Goods Receipt Note (GRN) has not yet been recorded against the linked Purchase Order.",
                    supporting_evidence_ids=[po_ev.evidence_id],
                    rationale="Purchase Order exists in DB, but zero GoodsReceiptORM records were found for it.",
                )
            )

    if vnd_ev is None and inv_ev is not None:
        hypotheses.append(
            Hypothesis(
                hypothesis="Vendor master record is not yet linked to this invoice (vendor_id is null or GSTIN not onboarded).",
                supporting_evidence_ids=[inv_ev.evidence_id],
                rationale="No matching VendorORM record was found by vendor_id or vendor_gstin.",
            )
        )
    elif vnd_ev is not None:
        confirmed_facts.append(
            ConfirmedFact(
                fact=vnd_ev.summary,
                evidence_id=vnd_ev.evidence_id,
                source_type=vnd_ev.source_type,
                source_id=vnd_ev.source_id,
            )
        )

    anchor_ev = rec_ev or inv_ev
    for disc in bundle.discrepancies:
        expl = mask_sensitive_text(str(disc.get("explanation") or disc.get("field") or "Discrepancy detected"))
        if anchor_ev is not None:
            confirmed_facts.append(
                ConfirmedFact(
                    fact=f"Detected discrepancy ({disc.get('field', 'general')}): {expl}",
                    evidence_id=anchor_ev.evidence_id,
                    source_type=anchor_ev.source_type,
                    source_id=anchor_ev.source_id,
                )
            )

    if not bundle.discrepancies and po_ev is not None and bundle.reconciliation_status == "matched":
        summary = "Structured 3-way evidence aligns with no unresolved discrepancies."
    elif bundle.discrepancies:
        summary = (
            f"Identified {len(bundle.discrepancies)} discrepancy item(s) across invoice "
            f"{bundle.invoice_number or bundle.invoice_id}; deterministic evidence grounding applied."
        )
    else:
        summary = (
            f"Invoice {bundle.invoice_number or bundle.invoice_id} has incomplete 3-way linkage "
            f"(reconciliation status: {bundle.reconciliation_status}); human review recommended."
        )

    return DiscrepancyAnalysis(
        confirmed_facts=confirmed_facts,
        hypotheses=hypotheses,
        root_cause_summary=mask_sensitive_text(summary),
        analysis_mode="deterministic_fallback",
    )


async def analyze_discrepancies(
    bundle: EvidenceBundle,
    settings: Settings,
) -> DiscrepancyAnalysis:
    """Analyze discrepancies using LLM when configured, with strict grounding and deterministic fallback."""
    fallback = _deterministic_analysis(bundle)

    system_prompt = (
        "You are a financial audit discrepancy analyst for VyaparSetu AI. "
        "Analyze ONLY the provided masked evidence items and discrepancies. "
        "Strictly separate confirmed_facts (each MUST cite an exact evidence_id from the input) "
        "from hypotheses (possible root causes). Never invent amounts, GSTINs, POs, GRNs, or IDs. "
        "Respond with JSON matching keys: confirmed_facts, hypotheses, root_cause_summary."
    )
    user_payload = {
        "invoice_id": bundle.invoice_id,
        "invoice_number": bundle.invoice_number,
        "reconciliation_status": bundle.reconciliation_status,
        "discrepancies": bundle.discrepancies,
        "evidence_items": [
            {
                "evidence_id": it.evidence_id,
                "source_type": it.source_type,
                "source_id": it.source_id,
                "origin": it.origin,
                "summary": it.summary,
            }
            for it in bundle.items
        ],
    }

    try:
        llm_out = await generate_structured_json(
            system_prompt=system_prompt,
            user_prompt=json.dumps(user_payload),
            response_model=_LLMAnalysisPayload,
            settings=settings,
        )
    except (LLMUnavailableError, LLMRequestError):
        return fallback

    # Reject any ungrounded citations
    grounded_facts = [
        ConfirmedFact(
            fact=mask_sensitive_text(f.fact),
            evidence_id=f.evidence_id,
            source_type=f.source_type,
            source_id=f.source_id,
        )
        for f in llm_out.confirmed_facts
        if f.evidence_id in bundle.valid_evidence_ids
    ]
    if not grounded_facts:
        grounded_facts = fallback.confirmed_facts

    grounded_hypotheses = [
        Hypothesis(
            hypothesis=mask_sensitive_text(h.hypothesis),
            supporting_evidence_ids=[eid for eid in h.supporting_evidence_ids if eid in bundle.valid_evidence_ids],
            rationale=mask_sensitive_text(h.rationale),
        )
        for h in llm_out.hypotheses
    ]

    return DiscrepancyAnalysis(
        confirmed_facts=grounded_facts,
        hypotheses=grounded_hypotheses,
        root_cause_summary=mask_sensitive_text(llm_out.root_cause_summary),
        analysis_mode="llm",
    )
