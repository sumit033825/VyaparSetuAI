import re

PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\-\s]{8,14}\d)(?!\d)")
IMEI_SERIAL_RE = re.compile(
    r"((?:IMEI|Serial\s*No\.?|S/N)\s*[:\-]?\s*\]?\s*)([A-Za-z0-9]{8,20})",
    flags=re.IGNORECASE,
)
PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def mask_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) < 7:
        return value
    return f"******{digits[-4:]}"


def mask_sensitive_text(text: str) -> str:
    """Mask phone numbers, IMEI/serial numbers, PAN, and emails before any logging."""
    if not text:
        return ""
    masked = IMEI_SERIAL_RE.sub(lambda m: f"{m.group(1)}***{m.group(2)[-4:]}", text)
    masked = PAN_RE.sub(lambda m: f"{m.group(1)[:2]}***{m.group(1)[-3:]}", masked)
    masked = EMAIL_RE.sub(lambda m: f"***@{m.group(2)}", masked)
    masked = PHONE_RE.sub(lambda m: mask_phone(m.group(1)), masked)
    return masked


def safe_error_summary(exc: Exception) -> str:
    """Return an exception type summary without leaking raw invoice contents or credentials."""
    return f"{type(exc).__name__}"
