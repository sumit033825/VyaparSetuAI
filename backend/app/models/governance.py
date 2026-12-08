from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.common import ApprovalActionType, ApprovalStatus, DemoMetadataMixin


class InvestigationEvidence(BaseModel):
    source_type: str
    source_id: str
    summary: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class InvestigationReport(DemoMetadataMixin):
    investigation_id: str
    invoice_id: str
    findings: List[str] = Field(default_factory=list)
    evidence: List[InvestigationEvidence] = Field(default_factory=list)
    recommended_action: Optional[ApprovalActionType] = None
    agent_mode: str = "not_run"


class ApprovalRequest(DemoMetadataMixin):
    approval_id: str
    invoice_id: str
    action_type: ApprovalActionType
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_by: str = "system"
    reviewed_by: Optional[str] = None
    decision_notes: Optional[str] = None
    email_subject: Optional[str] = None
    email_body: Optional[str] = None


class AuditLog(DemoMetadataMixin):
    audit_id: str
    actor: str
    action: str
    target_type: str
    target_id: str
    decision: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)
