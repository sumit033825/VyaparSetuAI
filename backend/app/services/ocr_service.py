import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import fitz  # PyMuPDF
import pytesseract
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings

MIN_DIGITAL_PDF_TEXT_CHARS = 40


@dataclass
class PageText:
    page_number: int
    text: str
    extraction_mode: str
    warnings: List[str] = field(default_factory=list)
    success: bool = True


@dataclass
class OCRResult:
    text: str
    extraction_mode: str
    page_count: int = 0
    warnings: List[str] = field(default_factory=list)
    success: bool = True
    pages: List[PageText] = field(default_factory=list)


def _configure_ocr_binaries(settings: Settings) -> None:
    if settings.TESSERACT_CMD and settings.TESSERACT_CMD.strip():
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD.strip()
    if settings.POPPLER_PATH and settings.POPPLER_PATH.strip():
        poppler_dir = settings.POPPLER_PATH.strip()
        current_path = os.environ.get("PATH", "")
        if poppler_dir not in current_path:
            os.environ["PATH"] = f"{poppler_dir}{os.pathsep}{current_path}"


def _ocr_pil_image(image: Image.Image) -> str:
    return pytesseract.image_to_string(image, lang="eng") or ""


def extract_document_pages(file_path: Path, settings: Settings) -> OCRResult:
    """
    Extract text page-by-page once (PyMuPDF for digital PDFs, Tesseract OCR for scanned PDFs/images).
    Avoids repeated parsing and preserves original 1-based page numbers.
    """
    _configure_ocr_binaries(settings)
    ext = file_path.suffix.lower()

    if ext == ".pdf":
        return _extract_pages_from_pdf(file_path)
    if ext in {".png", ".jpg", ".jpeg"}:
        res = _extract_from_image(file_path)
        res.pages = [
            PageText(
                page_number=1,
                text=res.text,
                extraction_mode=res.extraction_mode,
                warnings=list(res.warnings),
                success=res.success,
            )
        ]
        return res

    return OCRResult(
        text="",
        extraction_mode="unsupported",
        warnings=[f"Unsupported file extension for OCR: {ext}"],
        success=False,
        pages=[],
    )


def extract_document_text(file_path: Path, settings: Settings) -> OCRResult:
    """Backward-compatible wrapper returning combined text and per-page results."""
    return extract_document_pages(file_path, settings)


def _extract_pages_from_pdf(file_path: Path) -> OCRResult:
    warnings: List[str] = []
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        return OCRResult(
            text="",
            extraction_mode="pdf_corrupted",
            warnings=[f"Failed to open PDF document: {type(exc).__name__}"],
            success=False,
            pages=[],
        )

    try:
        page_count = len(doc)
        if page_count == 0:
            return OCRResult(
                text="",
                extraction_mode="pdf_empty",
                page_count=0,
                warnings=["PDF contains zero pages."],
                success=False,
                pages=[],
            )

        pages: List[PageText] = []
        used_ocr = False
        used_digital = False
        ocr_unavailable = False

        for idx, page in enumerate(doc):
            page_num = idx + 1
            raw_text = (page.get_text("text") or "").strip()
            if len(raw_text) >= MIN_DIGITAL_PDF_TEXT_CHARS:
                used_digital = True
                pages.append(
                    PageText(
                        page_number=page_num,
                        text=raw_text,
                        extraction_mode="pymupdf_digital_pdf",
                        success=True,
                    )
                )
                continue

            # Scanned or low-text page: rasterize via PyMuPDF and run Tesseract OCR
            try:
                pix = page.get_pixmap(dpi=200)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_text = _ocr_pil_image(img).strip()
                if ocr_text:
                    used_ocr = True
                    pages.append(
                        PageText(
                            page_number=page_num,
                            text=ocr_text,
                            extraction_mode="tesseract_scanned_pdf",
                            success=True,
                        )
                    )
                else:
                    msg = f"No readable text extracted on page {page_num}."
                    warnings.append(msg)
                    pages.append(
                        PageText(
                            page_number=page_num,
                            text=raw_text,
                            extraction_mode="tesseract_scanned_pdf",
                            warnings=[msg],
                            success=False,
                        )
                    )
            except pytesseract.TesseractNotFoundError:
                ocr_unavailable = True
                msg = (
                    f"Scanned page {page_num} detected, but Tesseract OCR binary was not found. "
                    "Install Tesseract or configure TESSERACT_CMD."
                )
                warnings.append(msg)
                pages.append(
                    PageText(
                        page_number=page_num,
                        text=raw_text,
                        extraction_mode="ocr_unavailable",
                        warnings=[msg],
                        success=False,
                    )
                )
            except Exception as exc:
                msg = f"OCR failed on PDF page {page_num}: {type(exc).__name__}"
                warnings.append(msg)
                pages.append(
                    PageText(
                        page_number=page_num,
                        text=raw_text,
                        extraction_mode="tesseract_scanned_pdf",
                        warnings=[msg],
                        success=False,
                    )
                )

        if used_digital and used_ocr:
            overall_mode = "hybrid_pdf_ocr"
        elif used_digital:
            overall_mode = "pymupdf_digital_pdf"
        elif ocr_unavailable:
            overall_mode = "ocr_unavailable"
        else:
            overall_mode = "tesseract_scanned_pdf"

        combined_text = "\n\n".join(p.text for p in pages if p.text).strip()
        overall_success = any(p.success for p in pages)
        return OCRResult(
            text=combined_text,
            extraction_mode=overall_mode,
            page_count=page_count,
            warnings=warnings,
            success=overall_success,
            pages=pages,
        )
    finally:
        doc.close()


def _extract_from_image(file_path: Path) -> OCRResult:
    try:
        with Image.open(str(file_path)) as img:
            text = _ocr_pil_image(img).strip()
    except UnidentifiedImageError:
        return OCRResult(
            text="",
            extraction_mode="image_corrupted",
            warnings=["Image file is corrupted or unreadable."],
            success=False,
        )
    except pytesseract.TesseractNotFoundError:
        return OCRResult(
            text="",
            extraction_mode="ocr_unavailable",
            warnings=[
                "Tesseract OCR binary was not found. Install Tesseract or configure TESSERACT_CMD."
            ],
            success=False,
        )
    except Exception as exc:
        return OCRResult(
            text="",
            extraction_mode="image_ocr_failed",
            warnings=[f"Image OCR failed: {type(exc).__name__}"],
            success=False,
        )

    if not text:
        return OCRResult(
            text="",
            extraction_mode="tesseract_image_ocr",
            page_count=1,
            warnings=["No readable text detected in uploaded image."],
            success=False,
        )

    return OCRResult(
        text=text,
        extraction_mode="tesseract_image_ocr",
        page_count=1,
        warnings=[],
        success=True,
    )
