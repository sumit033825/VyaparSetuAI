from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.common import DemoMetadataMixin


class ReconciliationStatus(str, Enum):
    MATCHED = "MATCHED"
    MISMATCHED = "MISMATCHED"
    PARTIALLY_MATCHED = "PARTIALLY_MATCHED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    MISSING_PO = "MISSING_PO"
    MISSING_GRN = "MISSING_GRN"


class ReviewStatus(str, Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"


class DiscrepancyItem(BaseModel):
    field: str
    expected: Any = None
    actual: Any = None
    source_document: str
    explanation: str


class ReconciliationRunRequest(BaseModel):
    invoice_id: str = Field(..., min_length=2)
    po_id: Optional[str] = None
    actor: str = "demo_user"


class ReconciliationReviewRequest(BaseModel):
    reviewed_by: str = Field(default="human_reviewer", min_length=1)
    notes: Optional[str] = None


class ReconciliationLineItemResponse(BaseModel):
    id: str
    reconciliation_id: str
    po_item_id: Optional[str] = None
    description: str
    hsn_sac: Optional[str] = None
    ordered_quantity: Optional[float] = None
    received_quantity: Optional[float] = None
    invoiced_quantity: Optional[float] = None
    po_unit_price: Optional[float] = None
    invoice_unit_price: Optional[float] = None
    po_taxable_amount: Optional[float] = None
    invoice_taxable_amount: Optional[float] = None
    status: str
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)


class ReconciliationResponse(DemoMetadataMixin):
    reconciliation_id: str
    reconciliation_number: str
    invoice_id: str
    po_id: Optional[str] = None
    vendor_id: Optional[str] = None
    grn_ids: List[str] = Field(default_factory=list)
    status: ReconciliationStatus
    review_status: ReviewStatus = ReviewStatus.PENDING
    match_score: float = Field(default=0.0, ge=0.0, le=100.0)
    discrepancy_summary: List[DiscrepancyItem] = Field(default_factory=list)
    evidence_snapshot: Dict[str, Any] = Field(default_factory=dict)
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_notes: Optional[str] = None
    line_items: List[ReconciliationLineItemResponse] = Field(default_factory=list)
