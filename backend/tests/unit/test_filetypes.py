"""Upload validation: extension, declared MIME, and file signature checks."""

from __future__ import annotations

import pytest
from app.component1.policies.filetypes import (
    clean_document_name,
    clean_filename,
    detect_format,
    validate_upload,
)
from app.shared.core.errors import FileTooLargeError, UnsupportedFileTypeError

from tests.conftest import JPG_BYTES, PDF_BYTES, PNG_BYTES, make_docx, make_zip_bytes


def test_pdf_png_jpg_are_detected_from_signature():
    assert detect_format(PDF_BYTES) == "pdf"
    assert detect_format(PNG_BYTES) == "png"
    assert detect_format(JPG_BYTES) == "jpg"


def test_docx_requires_word_content():
    docx_bytes = make_docx(["Policy Number: TEST-1"])
    assert detect_format(docx_bytes) == "docx"
    plain_zip = make_zip_bytes({"readme.txt": b"not a docx"})
    assert detect_format(plain_zip) is None


def test_valid_uploads_are_accepted():
    pdf = validate_upload(
        filename="policy.pdf",
        declared_mime="application/pdf",
        data=PDF_BYTES,
        max_bytes=1024,
    )
    assert pdf.detected_format == "pdf"
    assert pdf.extension == "pdf"

    jpeg = validate_upload(
        filename="scan.JPEG",
        declared_mime="image/jpeg",
        data=JPG_BYTES,
        max_bytes=1024,
    )
    assert jpeg.detected_format == "jpg"
    assert jpeg.mime_type == "image/jpeg"

    docx = validate_upload(
        filename="booklet.docx",
        declared_mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        data=make_docx(["hello"]),
        max_bytes=1024 * 1024,
    )
    assert docx.detected_format == "docx"


@pytest.mark.parametrize(
    ("filename", "mime", "data", "code"),
    [
        ("policy.txt", "text/plain", b"hello", "unsupported_file_type"),
        ("policy.pdf", "application/pdf", PNG_BYTES, "extension_signature_mismatch"),
        ("policy.pdf", "image/png", PDF_BYTES, "mime_signature_mismatch"),
        ("policy.pdf", "application/octet-stream", PDF_BYTES, "mime_signature_mismatch"),
        ("policy.pdf", "application/pdf", b"not a pdf at all", "file_signature_mismatch"),
    ],
)
def test_mismatches_and_unsupported_types_are_rejected(filename, mime, data, code):
    with pytest.raises(UnsupportedFileTypeError) as exc_info:
        validate_upload(filename=filename, declared_mime=mime, data=data, max_bytes=1024)
    assert exc_info.value.code == code


def test_empty_and_oversized_files_are_rejected():
    with pytest.raises(UnsupportedFileTypeError) as exc_info:
        validate_upload(filename="a.pdf", declared_mime="application/pdf", data=b"", max_bytes=10)
    assert exc_info.value.code == "empty_file"

    with pytest.raises(FileTooLargeError):
        validate_upload(
            filename="a.pdf",
            declared_mime="application/pdf",
            data=PDF_BYTES,
            max_bytes=5,
        )


def test_filename_cleaning_never_keeps_client_paths():
    assert clean_filename(r"C:\Users\evil\policy.pdf") == "policy.pdf"
    assert clean_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert clean_filename("foo<bar>?.pdf") == "foobar.pdf"
    assert clean_filename("") == "document"
    assert clean_filename(None) == "document"
    assert clean_filename("...") == "document"
    assert clean_document_name("  My   Policy \n Name ", "fallback") == "My Policy Name"
    assert clean_document_name("", "fallback.pdf") == "fallback.pdf"
    long_name = "x" * 400
    assert len(clean_document_name(long_name, "fallback")) == 200


def test_docx_zip_requires_word_content_and_malformed_zip_is_not_docx():
    content_types_only = make_zip_bytes({"[Content_Types].xml": b"<Types/>"})
    word_only = make_zip_bytes({"word/document.xml": b"<w:document/>"})
    assert detect_format(content_types_only) is None
    assert detect_format(word_only) is None
    assert detect_format(b"PK\x03\x04broken-zip-bytes") is None


@pytest.mark.parametrize(
    ("mime", "data", "filename", "code"),
    [
        ("application/pdf; charset=binary", PDF_BYTES, "policy.PDF", None),
        ("image/jpg", JPG_BYTES, "scan.jpg", None),
        ("APPLICATION/PDF", PDF_BYTES, "policy.pdf", None),
        ("", PDF_BYTES, "policy.pdf", "mime_signature_mismatch"),
        (None, PDF_BYTES, "policy.pdf", "mime_signature_mismatch"),
        (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            b"PK\x03\x04broken",
            "booklet.docx",
            "file_signature_mismatch",
        ),
        ("application/pdf", PDF_BYTES, "no-extension", "unsupported_file_type"),
    ],
)
def test_mime_parameters_case_and_missing_values_are_handled(mime, data, filename, code):
    if code is None:
        validated = validate_upload(
            filename=filename, declared_mime=mime, data=data, max_bytes=1024 * 1024
        )
        assert validated.detected_format in {"pdf", "jpg"}
    else:
        with pytest.raises(UnsupportedFileTypeError) as exc_info:
            validate_upload(filename=filename, declared_mime=mime, data=data, max_bytes=1024 * 1024)
        assert exc_info.value.code == code


def test_upload_at_exact_size_limit_is_accepted():
    exact_limit = len(PDF_BYTES)
    validated = validate_upload(
        filename="policy.pdf",
        declared_mime="application/pdf",
        data=PDF_BYTES,
        max_bytes=exact_limit,
    )
    assert validated.detected_format == "pdf"
