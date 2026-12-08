from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import fitz
import httpx
import pytest

from app.core.config import get_settings
from app.core.database import get_db_session
from app.db.models import InvoiceORM
from app.main import app


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _build_mock_session(existing_rows=None):
    rows = list(existing_rows or [])
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    def _add(obj):
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)
        if getattr(obj, "updated_at", None) is None:
            obj.updated_at = datetime.now(timezone.utc)
        rows.append(obj)

    session.add = MagicMock(side_effect=_add)
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    return session, rows


@pytest.mark.asyncio
async def test_upload_rejects_invalid_file_type():
    session, _ = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 400
    assert "Unsupported file extension" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_upload_rejects_spoofed_magic_bytes():
    session, _ = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("fake.pdf", b"NOT_A_REAL_PDF_CONTENT", "application/pdf")},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 400
    assert "signature" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_upload_rejects_oversized_file(monkeypatch, tmp_path):
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    session, _ = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        oversized = b"%PDF-" + b"0" * (1024 * 1024 + 64)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("big.pdf", oversized, "application/pdf")},
            )
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()

    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_upload_corrupted_pdf_marks_needs_review_without_crashing(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    session, _ = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        corrupted_pdf = b"%PDF-1.4\n%%corrupted-binary-stream"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("corrupt.pdf", corrupted_pdf, "application/pdf")},
            )
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()

    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "needs_review"
    assert data["invoice_number"] is None
    assert data["vendor_name"] is None
    assert data["extraction_mode"] == "pdf_corrupted"
    assert "ocr_failed_or_incomplete" in data["discrepancy_flags"]


@pytest.mark.asyncio
async def test_upload_digital_pdf_extracts_validates_and_retrieves(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    pdf_bytes = _make_pdf_bytes(
        "Vendor Name: Bharat Precision Components Pvt Ltd\n"
        "GSTIN: 27AABCU9603R1ZN\n"
        "Invoice No: BPC/26-27/0777\n"
        "Invoice Date: 2026-12-02\n"
        "Subtotal: 1000.00\n"
        "CGST: 90.00\n"
        "SGST: 90.00\n"
        "Total GST: 180.00\n"
        "Grand Total: 1180.00\n"
    )

    session, rows = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            upload_resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("../../evil/invoice.pdf", pdf_bytes, "application/pdf")},
            )
            assert upload_resp.status_code == 201
            uploaded = upload_resp.json()
            assert uploaded["status"] == "validated"
            assert uploaded["invoice_number"] == "BPC/26-27/0777"
            assert uploaded["vendor_gstin"] == "27AABCU9603R1ZN"
            assert uploaded["total_amount"] == 1180.0
            assert uploaded["source_filename"] == "invoice.pdf"
            assert uploaded["extraction_mode"] == "pymupdf_digital_pdf"
            assert uploaded["data_origin"] == "operational"

            # Retrieve status endpoint (rows[0] is DocumentBatchORM, rows[1] is InvoiceORM)
            session.scalar = AsyncMock(return_value=rows[1])
            status_resp = await client.get(f"/api/v1/invoices/{uploaded['invoice_id']}/status")
            assert status_resp.status_code == 200
            assert status_resp.json()["status"] == "validated"
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_upload_png_uses_mocked_tesseract_ocr(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    # Valid minimal 1x1 PNG bytes
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color="white").save(buf, format="PNG")
    png_bytes = buf.getvalue()

    session, _ = _build_mock_session()

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        with patch(
            "app.services.ocr_service._ocr_pil_image",
            return_value=(
                "Vendor Name: Narmada Packaging LLP\n"
                "GSTIN: 24AAEFN4821K1ZB\n"
                "Invoice No: NPS-101\n"
                "Invoice Date: 2026-12-03\n"
                "Subtotal: 500.00\n"
                "IGST: 90.00\n"
                "Grand Total: 590.00\n"
            ),
        ):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test", timeout=5.0
            ) as client:
                resp = await client.post(
                    "/api/v1/invoices/upload",
                    files={"file": ("scan.png", png_bytes, "image/png")},
                )
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()

    assert resp.status_code == 201
    payload = resp.json()
    assert payload["extraction_mode"] == "tesseract_image_ocr"
    assert payload["invoice_number"] == "NPS-101"
    assert payload["status"] == "validated"


@pytest.mark.asyncio
async def test_upload_identical_sha256_returns_409_and_writes_audit_log(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    pdf_bytes = _make_pdf_bytes("Vendor Name: Acme\nInvoice No: INV-1\n")
    existing = InvoiceORM(
        invoice_id="INV-EXISTING-99",
        invoice_number="INV-1",
        vendor_name="Acme",
        status="needs_review",
        file_hash_sha256="dummy",
    )

    session, rows = _build_mock_session()
    session.scalar = AsyncMock(return_value=existing)

    async def _override():
        yield session

    app.dependency_overrides[get_db_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=5.0) as client:
            resp = await client.post(
                "/api/v1/invoices/upload",
                files={"file": ("dup.pdf", pdf_bytes, "application/pdf")},
            )
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()

    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "duplicate_invoice_file"
    assert detail["existing_invoice_id"] == "INV-EXISTING-99"
    # AuditLogORM added, no new InvoiceORM added, and temp file cleaned up
    assert len(rows) == 1
    assert rows[0].action == "duplicate_upload_blocked"
    assert list(tmp_path.iterdir()) == []
