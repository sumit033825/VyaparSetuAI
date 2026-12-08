import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
ALLOWED_CONTENT_TYPES = {
    ".pdf": {"application/pdf", "application/x-pdf"},
    ".png": {"image/png"},
    ".jpg": {"image/jpeg", "image/pjpeg"},
    ".jpeg": {"image/jpeg", "image/pjpeg"},
}


@dataclass
class StoredUpload:
    source_filename: str
    stored_filename: str
    stored_path: Path
    content_type: str
    file_size_bytes: int
    sha256_hash: str


def sanitize_filename(filename: Optional[str]) -> str:
    """Strip path components and unsafe characters from user-provided filename."""
    if not filename:
        return "invoice"
    base = Path(filename).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return cleaned[:180] or "invoice"


def detect_magic_type(content: bytes) -> Optional[str]:
    """Detect actual file type from magic bytes rather than trusting extension."""
    if content.startswith(b"%PDF-"):
        return ".pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    return None


async def validate_and_store_upload(file: UploadFile, settings: Settings) -> StoredUpload:
    """Validate file type, magic bytes, size, and store safely inside UPLOAD_DIR."""
    safe_name = sanitize_filename(file.filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext or 'none'}'. Allowed: PDF, PNG, JPG, JPEG.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum upload limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    magic_ext = detect_magic_type(content)
    if magic_ext is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match a valid PDF, PNG, or JPEG signature.",
        )
    if (ext == ".pdf" and magic_ext != ".pdf") or (ext in {".jpg", ".jpeg"} and magic_ext != ".jpg") or (
        ext == ".png" and magic_ext != ".png"
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File extension does not match actual file signature.",
        )

    upload_dir = settings.resolve_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)

    stored_filename = f"{uuid.uuid4().hex}{ext}"
    stored_path = (upload_dir / stored_filename).resolve()
    if stored_path.parent != upload_dir:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid storage path detected.",
        )

    stored_path.write_bytes(content)
    sha256_hash = hashlib.sha256(content).hexdigest()
    content_type = file.content_type or (
        "application/pdf" if ext == ".pdf" else "image/png" if ext == ".png" else "image/jpeg"
    )

    return StoredUpload(
        source_filename=safe_name,
        stored_filename=stored_filename,
        stored_path=stored_path,
        content_type=content_type,
        file_size_bytes=len(content),
        sha256_hash=sha256_hash,
    )
