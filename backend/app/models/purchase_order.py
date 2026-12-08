from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.common import DemoMetadataMixin


class POLineItem(BaseModel):
    sku: Optional[str] = None
    description: str = Field(..., min_length=1)
    hsn_sac: Optional[str] = None
    quantity: float = Field(..., gt=0)
    unit: str = "PCS"
    unit_price: float = Field(..., ge=0)
    discount: float = Field(default=0.0, ge=0)
    gst_rate: float = Field(default=18.0, ge=0, le=28)
    tax_amount: float = Field(default=0.0, ge=0)
    line_total: float = Field(default=0.0, ge=0)
    received_quantity: float = Field(default=0.0, ge=0)
    invoiced_quantity: float = Field(default=0.0, ge=0)


class POCreateRequest(BaseModel):
    po_number: str = Field(..., min_length=2, max_length=64)
    vendor_id: str = Field(..., min_length=2)
    issue_date: date
    expected_delivery_date: Optional[date] = None
    buyer_state_code: str = Field(default="27", min_length=2, max_length=2)
    currency: str = "INR"
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    notes: Optional[str] = None
    line_items: List[POLineItem] = Field(..., min_length=1)


class POUpdateRequest(BaseModel):
    expected_delivery_date: Optional[date] = None
    buyer_state_code: Optional[str] = Field(default=None, min_length=2, max_length=2)
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    notes: Optional[str] = None
    line_items: Optional[List[POLineItem]] = Field(default=None, min_length=1)


class POActionRequest(BaseModel):
    actor: str = "demo_user"
    notes: Optional[str] = None


class PurchaseOrder(DemoMetadataMixin):
    po_id: Optional[str] = None
    po_number: str = Field(..., min_length=2)
    vendor_id: str
    vendor_name: str
    vendor_gstin: str = Field(..., min_length=15, max_length=15)
    buyer_state_code: str = Field(default="27", min_length=2, max_length=2)
    issue_date: date
    expected_delivery_date: Optional[date] = None
    currency: str = "INR"
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    line_items: List[POLineItem] = Field(default_factory=list)
    subtotal: float = Field(..., ge=0)
    discount_total: float = Field(default=0.0, ge=0)
    taxable_amount: float = Field(default=0.0, ge=0)
    cgst_total: float = Field(default=0.0, ge=0)
    sgst_total: float = Field(default=0.0, ge=0)
    igst_total: float = Field(default=0.0, ge=0)
    tax_amount: float = Field(..., ge=0)
    total_amount: float = Field(..., ge=0)
    notes: Optional[str] = None
    attachment_filename: Optional[str] = None
    status: str = "DRAFT"
    status_history: List[Dict[str, Any]] = Field(default_factory=list)
    invoiced_amount: float = Field(default=0.0, ge=0)
    remaining_balance: Optional[float] = None
    received_quantity_total: float = Field(default=0.0, ge=0)
    po_items: List[Dict[str, Any]] = Field(default_factory=list)
