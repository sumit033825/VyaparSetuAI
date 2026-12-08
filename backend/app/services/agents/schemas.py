from typing import Any, Dict, List, Literal, Optional, Set

from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    evidence_id: str
    source_type: str
    source_id: str
    origin: Literal["structured_db", "semantic_search"]
    summary: str
    relevance_score: Optional[float] = None
    structured_fields: Dict[str, Any] = Field(default_factory=dict)


class EvidenceBundle(BaseModel):
    invoice_id: str
    invoice_number: Optional[str] = None
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    reconciliation_id: Optional[str] = None
    reconciliation_status: Optional[str] = None
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)
    items: List[EvidenceItem] = Field(default_factory=list)
    valid_evidence_ids: Set[str] = Field(default_factory=set)
    sie_status: str = "not_checked"
    is_demo_data: bool = False
    data_origin: str = "operational"


class ConfirmedFact(BaseModel):
    fact: str
    evidence_id: str
    source_type: str
    source_id: str


class Hypothesis(BaseModel):
    hypothesis: str
    supporting_evidence_ids: List[str] = Field(default_factory=list)
    rationale: str


class DiscrepancyAnalysis(BaseModel):
    confirmed_facts: List[ConfirmedFact] = Field(default_factory=list)
    hypotheses: List[Hypothesis] = Field(default_factory=list)
    root_cause_summary: str
    analysis_mode: Literal["llm", "deterministic_fallback"]


class RecommendedAction(BaseModel):
    action_type: str
    title: str
    description: str
    priority: Literal["high", "medium", "low"]
    requires_human_approval: bool = True
    evidence_ids: List[str] = Field(default_factory=list)


class ConfidenceAssessment(BaseModel):
    level: Literal["high", "medium", "low"]
    score: float = Field(ge=0.0, le=1.0)
    explanation: str


class CommunicationDraft(BaseModel):
    draft_type: Literal["vendor_clarification", "payment_reminder"]
    subject: str
    body: str
    recipient_hint: Optional[str] = None
    requires_approval: bool = True


class AgentTraceStep(BaseModel):
    agent: str
    status: str
    duration_ms: float
    notes: Optional[str] = None
