"""Upload filename, extension, declared MIME, and file-signature validation."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import PurePath, PureWindowsPath

from app.core.errors import FileTooLargeError, UnsupportedFileTypeError

SUPPORTED_EXTENSIONS = {"pdf", "docx", "jpg", "jpeg", "png"}

# detected format -> (canonical mime type, allowed extensions)
FORMAT_INFO: dict[str, tuple[str, set[str]]] = {
    "pdf": ("application/pdf", {"pdf"}),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        {"docx"},
    ),
    "jpg": ("image/jpeg", {"jpg", "jpeg"}),
    "png": ("image/png", {"png"}),
}

ALLOWED_DECLARED_MIMES: dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    "jpg": {"image/jpeg", "image/jpg"},
    "png": {"image/png"},
}


@dataclass(frozen=True)
class ValidatedFile:
    detected_format: str
    mime_type: str
    extension: str


def clean_filename(filename: str | None) -> str:
    """Return only the final filename component (never a client path)."""

    raw = (filename or "").strip()
    if not raw:
        return "document"
    # Handle both POSIX and Windows separators from browser clients.
    name = PureWindowsPath(raw).name
    name = PurePath(name).name
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip()
    name = name.lstrip(".") or "document"
    return name[:255]


def clean_document_name(document_name: str | None, fallback: str) -> str:
    candidate = (document_name or "").strip()
    if not candidate:
        candidate = fallback
    candidate = " ".join(candidate.split())
    return candidate[:200] or fallback


def detect_format(data: bytes) -> str | None:
    """Detect supported formats from content signatures (never from filename)."""

    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except (zipfile.BadZipFile, OSError):
            return None
        if "[Content_Types].xml" in names and any(name.startswith("word/") for name in names):
            return "docx"
    return None


def validate_upload(
    *,
    filename: str | None,
    declared_mime: str | None,
    data: bytes,
    max_bytes: int,
) -> ValidatedFile:
    if not data:
        raise UnsupportedFileTypeError("Uploaded file is empty.", code="empty_file")
    if len(data) > max_bytes:
        raise FileTooLargeError(
            "Uploaded file exceeds the configured size limit.",
            details={"max_bytes": max_bytes},
        )

    cleaned = clean_filename(filename)
    extension = cleaned.rsplit(".", 1)[1].lower() if "." in cleaned else ""
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileTypeError(
            "Unsupported file extension. Allowed formats: PDF, DOCX, JPG/JPEG, PNG."
        )

    detected = detect_format(data)
    if detected is None:
        raise UnsupportedFileTypeError(
            "File content does not match a supported format.",
            code="file_signature_mismatch",
        )

    canonical_mime, allowed_extensions = FORMAT_INFO[detected]
    if extension not in allowed_extensions:
        raise UnsupportedFileTypeError(
            "File extension does not match the detected file content.",
            code="extension_signature_mismatch",
        )

    mime = (declared_mime or "").split(";", 1)[0].strip().lower()
    if mime not in ALLOWED_DECLARED_MIMES[detected]:
        raise UnsupportedFileTypeError(
            "Declared MIME type does not match the detected file content.",
            code="mime_signature_mismatch",
        )

    return ValidatedFile(detected_format=detected, mime_type=canonical_mime, extension=extension)
