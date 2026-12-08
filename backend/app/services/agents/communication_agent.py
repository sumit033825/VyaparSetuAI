import json
from typing import List, Optional

from pydantic import BaseModel

from app.core.config import Settings
from app.services.agents.schemas import (
    CommunicationDraft,
    DiscrepancyAnalysis,
    EvidenceBundle,
    RecommendedAction,
)
from app.services.llm_client import LLMRequestError, LLMUnavailableError, generate_structured_json
from app.services.privacy_service import mask_sensitive_text


class _LLMDraftPayload(BaseModel):
    subject: str
    body: str


def _deterministic_draft(
    bundle: EvidenceBundle,
    analysis: DiscrepancyAnalysis,
) -> CommunicationDraft:
    inv_ref = bundle.invoice_number or bundle.invoice_id
    vendor_label = bundle.vendor_name or "Vendor Partner"
    subject = mask_sensitive_text(f"Clarification Required: Invoice {inv_ref} — VyaparSetu AI Review")

    bullet_lines = [
        f"- {f.fact}" for f in analysis.confirmed_facts[:4]
    ] or ["- Invoice requires verification against Purchase Order / Goods Receipt records."]
    hyp_lines = [f"- {h.hypothesis}" for h in analysis.hypotheses[:2]]

    body_parts = [
        f"Dear {vendor_label},",
        "",
        f"During our invoice verification for {inv_ref}, our accounts payable team noted the following items requiring clarification:",
        "",
        *bullet_lines,
    ]
    if hyp_lines:
        body_parts.extend(["", "Items to confirm:", *hyp_lines])
    body_parts.extend(
        [
            "",
            "Please share the supporting Purchase Order reference, revised invoice, or clarification at your earliest convenience.",
            "",
            "Regards,",
            "Accounts Payable Team (Drafted via VyaparSetu AI — Pending Human Approval)",
        ]
    )
    return CommunicationDraft(
        draft_type="vendor_clarification",
        subject=subject,
        body=mask_sensitive_text("\n".join(body_parts)),
        recipient_hint=bundle.vendor_name,
        requires_approval=True,
    )


async def draft_vendor_communication(
    bundle: EvidenceBundle,
    analysis: DiscrepancyAnalysis,
    actions: List[RecommendedAction],
    settings: Settings,
) -> Optional[CommunicationDraft]:
    """Draft a vendor clarification email (never sends automatically)."""
    if not actions:
        return None

    fallback = _deterministic_draft(bundle, analysis)
    system_prompt = (
        "Draft a concise, polite vendor clarification email for an accounts payable team. "
        "Cite ONLY the confirmed facts and invoice/PO references provided. Never invent amounts or dates. "
        "Respond with JSON keys: subject, body."
    )
    user_payload = {
        "invoice_number": bundle.invoice_number or bundle.invoice_id,
        "vendor_name": bundle.vendor_name,
        "confirmed_facts": [f.fact for f in analysis.confirmed_facts[:5]],
        "root_cause_summary": analysis.root_cause_summary,
        "recommended_actions": [a.title for a in actions],
    }

    try:
        llm_out = await generate_structured_json(
            system_prompt=system_prompt,
            user_prompt=json.dumps(user_payload),
            response_model=_LLMDraftPayload,
            settings=settings,
        )
        return CommunicationDraft(
            draft_type="vendor_clarification",
            subject=mask_sensitive_text(llm_out.subject)[:255],
            body=mask_sensitive_text(llm_out.body),
            recipient_hint=bundle.vendor_name,
            requires_approval=True,
        )
    except (LLMUnavailableError, LLMRequestError):
        return fallback
