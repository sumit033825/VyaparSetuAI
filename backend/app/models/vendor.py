import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.models.common import DemoMetadataMixin
from app.services.validation_service import validate_gstin

PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_REGEX = re.compile(r"^\+?[0-9][0-9\-\s]{6,14}[0-9]$")


def _validate_optional_pan(val: Optional[str]) -> Optional[str]:
    if val is None or not val.strip():
        return None
    cleaned = val.strip().upper()
    if not PAN_REGEX.match(cleaned):
        raise ValueError("Invalid PAN format (expected 5 letters, 4 digits, 1 letter, e.g. ABCDE1234F).")
    return cleaned


def _validate_optional_email(val: Optional[str]) -> Optional[str]:
    if val is None or not val.strip():
        return None
    cleaned = val.strip()
    if not EMAIL_REGEX.match(cleaned):
        raise ValueError("Invalid email address format.")
    return cleaned


def _validate_optional_phone(val: Optional[str]) -> Optional[str]:
    if val is None or not val.strip():
        return None
    cleaned = val.strip()
    if not PHONE_REGEX.match(cleaned):
        raise ValueError("Invalid phone number format.")
    return cleaned


class VendorCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    gstin: str = Field(..., min_length=15, max_length=15)
    state_code: Optional[str] = Field(default=None, min_length=2, max_length=2)
    email: Optional[str] = None
    phone: Optional[str] = None
    pan: Optional[str] = None
    address: Optional[str] = None
    category: str = Field(default="General", min_length=2, max_length=100)
    payment_terms_days: int = Field(default=30, ge=0, le=365)

    @field_validator("gstin")
    @classmethod
    def check_gstin(cls, v: str) -> str:
        code = v.strip().upper()
        ok, err = validate_gstin(code)
        if not ok:
            raise ValueError(err or "Invalid GSTIN.")
        return code

    @field_validator("pan")
    @classmethod
    def check_pan(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_pan(v)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_email(v)

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_phone(v)


class VendorUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    gstin: Optional[str] = Field(default=None, min_length=15, max_length=15)
    email: Optional[str] = None
    phone: Optional[str] = None
    pan: Optional[str] = None
    address: Optional[str] = None
    category: Optional[str] = Field(default=None, min_length=2, max_length=100)
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=365)

    @field_validator("gstin")
    @classmethod
    def check_gstin(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        code = v.strip().upper()
        ok, err = validate_gstin(code)
        if not ok:
            raise ValueError(err or "Invalid GSTIN.")
        return code

    @field_validator("pan")
    @classmethod
    def check_pan(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_pan(v)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_email(v)

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_optional_phone(v)


class VendorPerformanceStats(BaseModel):
    total_purchase_orders: int = 0
    total_po_value_inr: float = 0.0
    total_invoices: int = 0
    total_invoiced_value_inr: float = 0.0
    flagged_or_review_invoices: int = 0
    validated_invoices: int = 0


class Vendor(DemoMetadataMixin):
    vendor_id: str = Field(..., min_length=2)
    name: str = Field(..., min_length=2)
    gstin: str = Field(..., min_length=15, max_length=15)
    state_code: str = Field(..., min_length=2, max_length=2)
    email: Optional[str] = None
    phone: Optional[str] = None
    pan: Optional[str] = None
    address: Optional[str] = None
    payment_terms_days: int = 30
    is_active: bool = True
    category: str = "General"
    gst_live_verification_status: str = "unavailable"
    risk_score: float = Field(default=0.0, ge=0.0, le=100.0)


class VendorDetailResponse(Vendor):
    stats: VendorPerformanceStats = Field(default_factory=VendorPerformanceStats)
