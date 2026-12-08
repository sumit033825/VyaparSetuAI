import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.models.common import DocumentType

GSTIN_PATTERN = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})\b")
DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%d/%b/%Y",
    "%d/%B/%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%d %b %Y",
    "%d %B %Y",
)

TABLE_HEADER_HINTS = ("description", "hsn", "qty", "quantity", "unit price", "rate", "taxable")
NON_VENDOR_HEADER_HINTS = (
    "tax invoice",
    "synthetic demo",
    "e. & o.e.",
    "page ",
    "*keep this invoice",
    "credit note",
    "debit note",
)

# Matches ₹, INR, Rs., or PDF font glyph 'I' immediately preceding a digit (e.g. "I3,800.00")
CURRENCY_PREFIX_RE = r"(?:INR|Rs\.?|₹|I(?=\d))"


@dataclass
class ExtractedInvoiceData:
    document_type: DocumentType = DocumentType.TAX_INVOICE
    vendor_name: Optional[str] = None
    vendor_gstin: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    original_invoice_number: Optional[str] = None
    order_id: Optional[str] = None
    po_number: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    place_of_supply: Optional[str] = None
    source_page_numbers: List[int] = field(default_factory=list)
    currency: str = "INR"
    line_items: List[Dict[str, Any]] = field(default_factory=list)
    subtotal: Optional[float] = None
    cgst_total: float = 0.0
    sgst_total: float = 0.0
    igst_total: float = 0.0
    total_gst: Optional[float] = None
    discounts_total: float = 0.0
    shipping_adjustment: float = 0.0
    exchange_adjustment: float = 0.0
    other_charges: float = 0.0
    total_amount: Optional[float] = None
    extraction_confidence: float = 0.0
    warnings: List[str] = field(default_factory=list)


def _parse_amount(raw: Optional[str], allow_negative: bool = False) -> Optional[float]:
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace("₹", "").replace("INR", "").replace("Rs.", "").strip()
    if cleaned.startswith("I") and len(cleaned) > 1 and cleaned[1].isdigit():
        cleaned = cleaned[1:]
    try:
        val = float(cleaned)
        if not allow_negative and val < 0:
            return None
        return round(val, 2)
    except ValueError:
        return None


def _parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    candidate = re.sub(r"\s+", " ", raw.strip())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _extract_labeled_value(text: str, patterns: List[str], allow_next_line: bool = False) -> Optional[str]:
    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            val = match.group(1).strip(" \t\r\n,:")
            if val:
                return val
    if allow_next_line:
        lines = [l.strip() for l in text.splitlines()]
        for idx, line in enumerate(lines[:-1]):
            for pat in patterns:
                label_only = pat.split(r"\s*[:\-]")[0]
                if re.fullmatch(rf"{label_only}\s*[:\-#]*", line, flags=re.IGNORECASE):
                    nxt = lines[idx + 1].strip(" \t\r\n,:")
                    if nxt:
                        return nxt
    return None


def _extract_date_by_labels(text: str, label_patterns: List[str]) -> Optional[date]:
    """Extract date on same line, next line, or immediately preceding line (2-column PDFs)."""
    date_token = (
        r"([0-9]{1,4}[\-\/\.][0-9A-Za-z]{1,9}[\-\/\.][0-9]{2,4}"
        r"|[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4})"
    )
    for label in label_patterns:
        same_line = re.search(rf"(?:{label})\s*[:\-]?\s*{date_token}", text, flags=re.IGNORECASE)
        if same_line:
            parsed = _parse_date(same_line.group(1))
            if parsed:
                return parsed

    lines = [l.strip() for l in text.splitlines()]
    for idx, line in enumerate(lines):
        for label in label_patterns:
            if re.fullmatch(rf"(?:{label})\s*[:\-]?", line, flags=re.IGNORECASE):
                for neighbor_idx in (idx + 1, idx - 1):
                    if 0 <= neighbor_idx < len(lines):
                        m = re.fullmatch(date_token, lines[neighbor_idx])
                        if m:
                            parsed = _parse_date(m.group(1))
                            if parsed:
                                return parsed
    return None


def _extract_amount_by_labels(
    text: str, labels: List[str], allow_negative: bool = False
) -> Optional[float]:
    """Extract monetary totals from same-line, 2-line, or 3-line summary label-value pairs."""
    lines = text.splitlines()
    candidates: List[tuple[int, float]] = []
    sign_re = r"-?" if allow_negative else ""

    for label in labels:
        same_line_re = re.compile(
            rf"(?:^|\b)(?:{label})(?:\s*(?:\(|@)?\s*\d+(?:\.\d+)?\s*%\)?)?"
            rf"(?:\s*\((?:INR|Rs\.?|₹)\))?"
            rf"\s*[:\-]?\s*(?:({CURRENCY_PREFIX_RE})\s*)?({sign_re}[0-9,]+\.?[0-9]{{0,2}})(?!\s*%)\b",
            flags=re.IGNORECASE,
        )
        label_only_re = re.compile(
            rf"^\s*(?:{label})(?:\s*(?:\(|@)?\s*\d+(?:\.\d+)?\s*%\)?)?(?:\s*\((?:INR|Rs\.?|₹)\))?\s*[:\-]?\s*$",
            flags=re.IGNORECASE,
        )
        next_line_amount_re = re.compile(
            rf"^\s*(?:({CURRENCY_PREFIX_RE})\s*)?({sign_re}[0-9,]+\.?[0-9]{{0,2}})(?!\s*%)\s*$",
            flags=re.IGNORECASE,
        )
        currency_only_re = re.compile(r"^\s*(?:INR|Rs\.?|₹)\s*$", flags=re.IGNORECASE)

        for idx, line in enumerate(lines):
            lower_line = line.lower()
            if sum(1 for hint in TABLE_HEADER_HINTS if hint in lower_line) >= 2:
                continue

            for match in same_line_re.finditer(line):
                currency_tok, num_str = match.group(1), match.group(2)
                parsed = _parse_amount(num_str, allow_negative=allow_negative)
                if parsed is None:
                    continue
                score = 1 + (2 if currency_tok else 0) + (1 if "." in num_str else 0) + (1 if "," in num_str else 0)
                candidates.append((score, parsed))

            if label_only_re.match(line):
                if idx + 1 < len(lines):
                    nxt = next_line_amount_re.match(lines[idx + 1])
                    if nxt:
                        currency_tok, num_str = nxt.group(1), nxt.group(2)
                        parsed = _parse_amount(num_str, allow_negative=allow_negative)
                        if parsed is not None:
                            score = 2 + (2 if currency_tok else 0) + (1 if "." in num_str else 0)
                            candidates.append((score, parsed))
                    elif currency_only_re.match(lines[idx + 1]) and idx + 2 < len(lines):
                        nxt2 = next_line_amount_re.match(lines[idx + 2])
                        if nxt2:
                            parsed = _parse_amount(nxt2.group(2), allow_negative=allow_negative)
                            if parsed is not None:
                                candidates.append((4 + (1 if "." in nxt2.group(2) else 0), parsed))

    if not candidates:
        return None

    best_score = max(c[0] for c in candidates)
    best_matches = [val for sc, val in candidates if sc == best_score]
    return best_matches[-1]


def _extract_flipkart_adjustments_and_totals(
    text: str,
) -> tuple[Optional[float], Optional[float], Optional[float], float, float]:
    """
    Extract (taxable_value, igst_amount, grand_total, exchange_adjustment, shipping_adjustment)
    from Flipkart multi-line summary blocks and Product Exchange / Shipping rows.
    """
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    taxable: Optional[float] = None
    igst: Optional[float] = None
    total: Optional[float] = None
    exchange_adj = 0.0
    shipping_adj = 0.0

    # 1. Total block: 6-col (qty, gross, discount, taxable, igst, total) or 5-col (qty, gross, discount, taxable, total)
    for idx in range(len(lines) - 1, -1, -1):
        if lines[idx].lower() == "total":
            if idx + 6 < len(lines):
                vals6 = lines[idx + 1 : idx + 7]
                if re.fullmatch(r"\d+", vals6[0]) and all(
                    re.fullmatch(r"-?[0-9,]+\.\d{2}", v) for v in vals6[1:]
                ):
                    taxable = _parse_amount(vals6[3])
                    igst = _parse_amount(vals6[4])
                    total = _parse_amount(vals6[5], allow_negative=True)
                    break
            if idx + 5 < len(lines):
                vals5 = lines[idx + 1 : idx + 6]
                if re.fullmatch(r"\d+", vals5[0]) and all(
                    re.fullmatch(r"-?[0-9,]+\.\d{2}", v) for v in vals5[1:]
                ):
                    taxable = _parse_amount(vals5[3])
                    igst = 0.0
                    total = _parse_amount(vals5[4], allow_negative=True)
                    break

    # 2. Product Exchange row -> last numeric column before next section is exchange total
    for idx, line in enumerate(lines):
        if line.lower().startswith("product exchange"):
            # Look ahead up to 12 lines for the 5-6 numeric values of that row
            nums = []
            for j in range(idx + 1, min(idx + 14, len(lines))):
                if lines[j].lower() in ("total", "grand total"):
                    break
                if re.fullmatch(r"-?[0-9,]+\.\d{2}", lines[j]):
                    nums.append(_parse_amount(lines[j], allow_negative=True))
            if nums:
                # Last numeric in the Product Exchange row is its signed Total (e.g. -10545.00 or 10545.00)
                if nums[-1] is not None:
                    exchange_adj += nums[-1]

        if line.lower().startswith("shipping and handling charges"):
            nums = []
            for j in range(idx + 1, min(idx + 10, len(lines))):
                if lines[j].lower() in ("total", "grand total", "product exchange"):
                    break
                if re.fullmatch(r"-?[0-9,]+\.\d{2}", lines[j]):
                    nums.append(_parse_amount(lines[j], allow_negative=True))
            if nums and nums[-1] is not None:
                shipping_adj += nums[-1]

    return taxable, igst, total, round(exchange_adj, 2), round(shipping_adj, 2)


def _extract_line_items(text: str) -> List[Dict[str, Any]]:
    """Extract deterministic tabular line items when structured rows are present."""
    items: List[Dict[str, Any]] = []
    row_pattern = re.compile(
        rf"^\s*(?:\d+[\.\)]\s*)?([A-Za-z][A-Za-z0-9\s\-\/\(\)]{{2,60}}?)\s+"
        rf"(?:HSN[:\s]*)?(\d{{4,8}})\s+"
        rf"(\d+(?:\.\d+)?)\s+"
        rf"(?:{CURRENCY_PREFIX_RE}\s*)?([0-9,]+\.\d{{2}})\s+"
        rf"(?:{CURRENCY_PREFIX_RE}\s*)?([0-9,]+\.\d{{2}})\s*$",
        flags=re.MULTILINE,
    )
    for match in row_pattern.finditer(text):
        desc, hsn, qty_s, rate_s, amount_s = match.groups()
        qty = _parse_amount(qty_s)
        rate = _parse_amount(rate_s)
        taxable = _parse_amount(amount_s)
        if qty and qty > 0 and rate is not None and taxable is not None:
            items.append(
                {
                    "description": desc.strip(),
                    "hsn_sac": hsn.strip(),
                    "quantity": qty,
                    "unit_price": rate,
                    "taxable_value": taxable,
                    "gst_rate": None,
                    "cgst_amount": 0.0,
                    "sgst_amount": 0.0,
                    "igst_amount": 0.0,
                }
            )
    return items


def parse_invoice_text(
    text: str,
    document_type_hint: Optional[DocumentType] = None,
    source_page_numbers: Optional[List[int]] = None,
) -> ExtractedInvoiceData:
    """Deterministically extract structured fields for a single isolated document."""
    doc_type = document_type_hint or DocumentType.TAX_INVOICE
    pages = list(source_page_numbers or [])

    if not text or not text.strip():
        return ExtractedInvoiceData(
            document_type=doc_type,
            source_page_numbers=pages,
            extraction_confidence=0.0,
            warnings=["Empty document text; no fields could be extracted."],
        )

    warnings: List[str] = []
    gstins = GSTIN_PATTERN.findall(text.upper())
    unique_gstins = list(dict.fromkeys(gstins))

    vendor_gstin = unique_gstins[0] if len(unique_gstins) >= 1 else None
    buyer_gstin = unique_gstins[1] if len(unique_gstins) >= 2 else None

    vendor_name = _extract_labeled_value(
        text,
        [
            r"(?:Sold\s*By|Vendor\s*Name|Supplier\s*Name|Seller\s*Name|Billed\s*From|From)\s*[:\-]\s*([^\n\r]+)",
        ],
        allow_next_line=True,
    )
    if not vendor_name:
        for line in text.splitlines()[:8]:
            stripped = line.strip()
            lower = stripped.lower()
            if (
                len(stripped) >= 4
                and not any(hint in lower for hint in NON_VENDOR_HEADER_HINTS)
                and not GSTIN_PATTERN.search(stripped.upper())
            ):
                vendor_name = stripped[:200]
                break

    buyer_name = _extract_labeled_value(
        text,
        [
            r"(?:Buyer\s*Name|Billed\s*To|Bill\s*To|Customer\s*Name)\s*[:\-]\s*([^\n\r]+)",
        ],
        allow_next_line=True,
    )

    # Extract own document number (ignoring "Original Invoice Number:")
    if doc_type == DocumentType.CREDIT_NOTE:
        doc_num_patterns = [
            r"Credit\s*Note\s*(?:No\.?|Number)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)",
        ]
    elif doc_type == DocumentType.DEBIT_NOTE:
        doc_num_patterns = [
            r"Debit\s*Note\s*(?:No\.?|Number)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)",
        ]
    else:
        doc_num_patterns = [
            r"(?<!Original\s)(?:Tax\s*)?(?:Invoice\s*(?:No\.?|Number)|Inv\.?\s*No\.?)\s*(?:[:\-#]+|\s+#\s*)\s*([A-Za-z0-9\/\-\_]+)",
        ]

    invoice_number = _extract_labeled_value(text, doc_num_patterns, allow_next_line=True)
    original_invoice_number = _extract_labeled_value(
        text,
        [r"Original\s*Invoice\s*(?:No\.?|Number)\s*[:\-]\s*([A-Za-z0-9\/\-\_]+)"],
        allow_next_line=True,
    )
    order_id = _extract_labeled_value(
        text,
        [r"Order\s*ID\s*[:\-]\s*([A-Za-z0-9\/\-\_]+)"],
        allow_next_line=True,
    )
    po_number = _extract_labeled_value(
        text,
        [r"(?:PO\s*(?:No\.?|Number)|Purchase\s*Order)\s*[:\-]?\s*([A-Za-z0-9\/\-\_]+)"],
    )

    invoice_date = _extract_date_by_labels(
        text, [r"Invoice\s*Date", r"Date\s*of\s*Issue", r"Dated"]
    )
    due_date = _extract_date_by_labels(text, [r"Due\s*Date", r"Payment\s*Due"])

    place_of_supply = _extract_labeled_value(
        text,
        [r"Place\s*of\s*Supply\s*[:\-]\s*([^\n\r]+)"],
    )

    subtotal = _extract_amount_by_labels(
        text,
        [r"Total\s*Taxable\s*(?:Value|Amount)", r"Taxable\s*(?:Value|Amount)", r"Sub\s*Total", r"Subtotal"],
    )
    cgst_total = _extract_amount_by_labels(text, [r"CGST"]) or 0.0
    sgst_total = _extract_amount_by_labels(text, [r"SGST"]) or 0.0
    igst_total = _extract_amount_by_labels(text, [r"IGST"]) or 0.0
    total_gst = _extract_amount_by_labels(text, [r"Total\s*GST", r"Total\s*Tax"])
    discounts_total = _extract_amount_by_labels(text, [r"Discount(?:s)?"]) or 0.0
    shipping_adjustment = _extract_amount_by_labels(
        text, [r"Shipping\s*(?:Adjustment|Charges?)"], allow_negative=True
    ) or 0.0
    exchange_adjustment = _extract_amount_by_labels(
        text, [r"Exchange\s*Adjustment"], allow_negative=True
    ) or 0.0
    other_charges = _extract_amount_by_labels(
        text, [r"Other\s*Charges?"], allow_negative=True
    ) or 0.0

    total_amount = _extract_amount_by_labels(
        text,
        [r"Grand\s*Total", r"Total\s*Invoice\s*Amount", r"Invoice\s*Total", r"Amount\s*Payable", r"Total\s*Amount"],
    )

    fk_taxable, fk_igst, fk_total, fk_exchange, fk_shipping = _extract_flipkart_adjustments_and_totals(text)
    if fk_taxable is not None:
        subtotal = fk_taxable
    if fk_igst is not None:
        igst_total = fk_igst
    if total_amount is None and fk_total is not None:
        total_amount = fk_total
    if exchange_adjustment == 0.0 and fk_exchange != 0.0:
        exchange_adjustment = fk_exchange
    if shipping_adjustment == 0.0 and fk_shipping != 0.0:
        shipping_adjustment = fk_shipping

    if total_gst is None and (cgst_total > 0 or sgst_total > 0 or igst_total > 0):
        total_gst = round(cgst_total + sgst_total + igst_total, 2)

    line_items = _extract_line_items(text)

    currency = "INR"
    if "USD" in text.upper() and "INR" not in text.upper() and "₹" not in text:
        currency = "USD"

    core_fields = [
        vendor_name,
        vendor_gstin,
        invoice_number,
        invoice_date,
        subtotal,
        total_amount,
    ]
    present_count = sum(1 for f in core_fields if f is not None)
    confidence = round(present_count / len(core_fields), 3)
    if present_count < len(core_fields):
        confidence = min(confidence, 0.65)
        missing = [
            name
            for name, val in zip(
                ["vendor_name", "vendor_gstin", "invoice_number", "invoice_date", "subtotal", "total_amount"],
                core_fields,
            )
            if val is None
        ]
        warnings.append(f"Incomplete extraction; missing fields: {', '.join(missing)}.")

    return ExtractedInvoiceData(
        document_type=doc_type,
        vendor_name=vendor_name,
        vendor_gstin=vendor_gstin,
        buyer_name=buyer_name,
        buyer_gstin=buyer_gstin,
        invoice_number=invoice_number,
        original_invoice_number=original_invoice_number,
        order_id=order_id,
        po_number=po_number,
        invoice_date=invoice_date,
        due_date=due_date,
        place_of_supply=place_of_supply,
        source_page_numbers=pages,
        currency=currency,
        line_items=line_items,
        subtotal=subtotal,
        cgst_total=cgst_total,
        sgst_total=sgst_total,
        igst_total=igst_total,
        total_gst=total_gst,
        discounts_total=discounts_total,
        shipping_adjustment=shipping_adjustment,
        exchange_adjustment=exchange_adjustment,
        other_charges=other_charges,
        total_amount=total_amount,
        extraction_confidence=confidence,
        warnings=warnings,
    )
