from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.models.common import DemoMetadataMixin, DocumentType, InvoiceStatus


class InvoiceLineItem(BaseModel):
    description: str
    hsn_sac: Optional[str] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    unit_price: Optional[float] = Field(default=None, ge=0)
    taxable_value: Optional[float] = Field(default=None)
    gst_rate: Optional[float] = Field(default=None, ge=0, le=28)
    cgst_amount: float = Field(default=0.0, ge=0)
    sgst_amount: float = Field(default=0.0, ge=0)
    igst_amount: float = Field(default=0.0, ge=0)


class DocumentBatch(DemoMetadataMixin):
    batch_id: str
    source_filename: str
    stored_filename: Optional[str] = None
    file_content_type: Optional[str] = None
    file_size_bytes: Optional[int] = Field(default=None, ge=0)
    file_hash_sha256: str
    total_pages: int = Field(default=1, ge=0)
    detected_document_count: int = Field(default=0, ge=0)
    successful_count: int = Field(default=0, ge=0)
    needs_review_count: int = Field(default=0, ge=0)
    processing_status: str = "completed"
    warnings: List[str] = Field(default_factory=list)
    uploaded_at: Optional[datetime] = None


class Invoice(DemoMetadataMixin):
    invoice_id: str
    batch_id: Optional[str] = None
    document_type: DocumentType = DocumentType.TAX_INVOICE
    invoice_number: Optional[str] = None
    original_invoice_number: Optional[str] = None
    order_id: Optional[str] = None
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    vendor_gstin: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_gstin: Optional[str] = None
    po_number: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    place_of_supply: Optional[str] = None
    source_page_numbers: List[int] = Field(default_factory=list)
    currency: str = "INR"
    line_items: List[InvoiceLineItem] = Field(default_factory=list)
    subtotal: Optional[float] = Field(default=None)
    cgst_total: float = Field(default=0.0, ge=0)
    sgst_total: float = Field(default=0.0, ge=0)
    igst_total: float = Field(default=0.0, ge=0)
    total_gst: Optional[float] = Field(default=None, ge=0)
    discounts_total: float = Field(default=0.0, ge=0)
    shipping_adjustment: float = Field(default=0.0)
    exchange_adjustment: float = Field(default=0.0)
    other_charges: float = Field(default=0.0)
    total_amount: Optional[float] = Field(default=None)
    reconciled_total: Optional[float] = Field(default=None)
    status: InvoiceStatus = InvoiceStatus.UPLOADED
    processing_status: str = "completed"
    extraction_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    validation_warnings: List[str] = Field(default_factory=list)
    discrepancy_flags: List[str] = Field(default_factory=list)
    duplicate_of_invoice_id: Optional[str] = None
    source_filename: Optional[str] = None
    stored_filename: Optional[str] = None
    file_content_type: Optional[str] = None
    file_size_bytes: Optional[int] = Field(default=None, ge=0)
    uploaded_at: Optional[datetime] = None
    file_hash_sha256: Optional[str] = None
    extraction_mode: Optional[str] = None
