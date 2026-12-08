from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field

from app.models.common import DemoMetadataMixin


class GRNItemCreate(BaseModel):
    po_item_id: str = Field(..., min_length=1)
    received_quantity: float = Field(..., gt=0)


class GRNCreateRequest(BaseModel):
    grn_number: Optional[str] = Field(default=None, max_length=64)
    po_id: str = Field(..., min_length=2)
    vendor_id: str = Field(..., min_length=2)
    receipt_date: date
    received_by: str = Field(default="demo_user", min_length=1, max_length=128)
    notes: Optional[str] = None
    items: List[GRNItemCreate] = Field(..., min_length=1)


class GRNItemResponse(BaseModel):
    id: str
    grn_id: str
    po_item_id: str
    description: str
    ordered_quantity: float
    received_quantity: float


class GoodsReceipt(DemoMetadataMixin):
    grn_id: str
    grn_number: str
    po_id: str
    vendor_id: str
    receipt_date: date
    received_by: str
    status: str
    notes: Optional[str] = None
    items: List[GRNItemResponse] = Field(default_factory=list)
