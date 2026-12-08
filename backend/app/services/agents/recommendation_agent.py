from typing import List, Tuple

from app.services.agents.schemas import (
    ConfidenceAssessment,
    DiscrepancyAnalysis,
    EvidenceBundle,
    RecommendedAction,
)


def build_recommendations(
    bundle: EvidenceBundle,
    analysis: DiscrepancyAnalysis,
) -> Tuple[List[RecommendedAction], ConfidenceAssessment, bool]:
    """Compute deterministic confidence and evidence-based recommendations."""
    present_types = {it.source_type for it in bundle.items if it.origin == "structured_db"}
    semantic_hits = [it for it in bundle.items if it.origin == "semantic_search"]

    completeness_components = [
        "invoice" in present_types,
        "vendor" in present_types,
        "purchase_order" in present_types,
        "goods_receipt" in present_types,
        "reconciliation" in present_types,
    ]
    completeness_ratio = sum(1 for ok in completeness_components if ok) / 5.0

    disc_count = len(bundle.discrepancies)
    consistency_score = max(0.2, 1.0 - min(0.6, disc_count * 0.15))
    semantic_bonus = 0.05 if semantic_hits else 0.0

    raw_score = round(min(1.0, (0.55 * completeness_ratio) + (0.40 * consistency_score) + semantic_bonus), 4)
    if raw_score >= 0.75 and "purchase_order" in present_types and "reconciliation" in present_types:
        level = "high"
    elif raw_score >= 0.45:
        level = "medium"
    else:
        level = "low"

    missing = [
        name
        for name, ok in zip(
            ["invoice", "vendor", "purchase_order", "goods_receipt", "reconciliation"],
            completeness_components,
        )
        if not ok
    ]
    explanation = (
        f"Confidence is {level} ({raw_score:.2f}) based on {sum(completeness_components)}/5 structured "
        f"evidence sources present"
        + (f" (missing: {', '.join(missing)})" if missing else "")
        + f", {disc_count} detected discrepancy item(s), and {len(semantic_hits)} semantic reference(s)."
    )
    confidence = ConfidenceAssessment(level=level, score=raw_score, explanation=explanation)

    evidence_ids = [f.evidence_id for f in analysis.confirmed_facts[:5]]
    actions: List[RecommendedAction] = []
    needs_draft = False

    if "purchase_order" not in present_types:
        actions.append(
            RecommendedAction(
                action_type="request_vendor_clarification",
                title="Verify PO Reference or Non-PO Approval",
                description=(
                    "No matching Purchase Order was found. Request clarification from the vendor or "
                    "confirm non-PO expense authorization before payment."
                ),
                priority="high",
                requires_human_approval=True,
                evidence_ids=evidence_ids,
            )
        )
        needs_draft = True

    if "vendor" not in present_types:
        actions.append(
            RecommendedAction(
                action_type="onboard_or_link_vendor",
                title="Link or Onboard Vendor Master Record",
                description=(
                    "Verify the vendor GSTIN and link this invoice to an active VendorORM record."
                ),
                priority="medium",
                requires_human_approval=True,
                evidence_ids=evidence_ids,
            )
        )

    if disc_count > 0:
        actions.append(
            RecommendedAction(
                action_type="request_vendor_clarification",
                title="Request Vendor Clarification / Credit Note",
                description=(
                    f"Review the {disc_count} detected discrepancy item(s) and request vendor clarification "
                    "or revised tax invoice/credit note."
                ),
                priority="high",
                requires_human_approval=True,
                evidence_ids=evidence_ids,
            )
        )
        needs_draft = True

    if "reconciliation" not in present_types and "purchase_order" in present_types:
        actions.append(
            RecommendedAction(
                action_type="run_three_way_reconciliation",
                title="Execute 3-Way Reconciliation",
                description="Run 3-way reconciliation against the linked Purchase Order and GRNs.",
                priority="medium",
                requires_human_approval=True,
                evidence_ids=evidence_ids,
            )
        )

    if not actions:
        actions.append(
            RecommendedAction(
                action_type="human_final_approval",
                title="Proceed to Human Approval Gate",
                description="Structured evidence aligns; confirm human sign-off before scheduling payment.",
                priority="low",
                requires_human_approval=True,
                evidence_ids=evidence_ids,
            )
        )

    return actions, confidence, needs_draft
