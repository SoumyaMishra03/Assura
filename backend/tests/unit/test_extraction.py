"""Extraction: native PDF text, scanned-PDF OCR fallback, DOCX, images, errors."""

from __future__ import annotations

import io

import pytest
from app.component1.policies.extraction import (
    DocumentExtractor,
    OcrResult,
    normalize_text,
)
from app.shared.core.config import Settings
from app.shared.core.errors import ExtractionError, OcrUnavailableError

from tests.conftest import JPG_BYTES, make_docx, make_pdf_with_pages


class FakeOcr:
    def __init__(
        self,
        text: str = "OCR extracted policy wording with enough characters.",
        confidence: float | None = 0.92,
    ):
        self.text = text
        self.confidence = confidence
        self.calls = 0

    def recognize(self, image_bytes: bytes) -> OcrResult:
        self.calls += 1
        assert image_bytes, "renderer must supply image bytes"
        return OcrResult(text=self.text, confidence=self.confidence)


class FakeRenderer:
    def __init__(self):
        self.calls: list[int] = []

    def render_png(self, data: bytes, page_index: int, dpi: int) -> bytes:
        self.calls.append(page_index)
        return b"\x89PNG\r\n\x1a\nfakepage"


def _extractor(
    settings: Settings, ocr: FakeOcr | None = None, renderer: FakeRenderer | None = None
):
    ocr = ocr or FakeOcr()
    renderer = renderer or FakeRenderer()
    return DocumentExtractor(settings, ocr=ocr, renderer=renderer), ocr, renderer


def test_native_pdf_text_is_extracted_without_ocr(settings):
    pdf = make_pdf_with_pages(
        [
            "Policy Number: DEMO-POL-001 Accidental injury during an eligible "
            "delivery shift may be covered."
        ]
    )
    extractor, ocr, renderer = _extractor(settings)
    result = extractor.extract(pdf, "pdf")
    assert result.page_count == 1
    page = result.pages[0]
    assert page.method == "native_pdf"
    assert "Accidental injury" in page.text
    assert page.confidence is None
    assert ocr.calls == 0
    assert renderer.calls == []


def test_scanned_pdf_pages_fall_back_to_ocr_only_when_needed(settings):
    pdf = make_pdf_with_pages(
        [
            None,
            "Digital page text with sufficient characters for native extraction.",
        ]
    )
    extractor, ocr, renderer = _extractor(settings)
    result = extractor.extract(pdf, "pdf")
    assert [page.method for page in result.pages] == ["ocr", "native_pdf"]
    assert result.ocr_pages == 1
    assert renderer.calls == [0]
    assert ocr.calls == 1
    assert result.pages[0].confidence == 0.92


def test_low_confidence_ocr_document_is_rejected(settings):
    pdf = make_pdf_with_pages([None])
    ocr = FakeOcr(text="illegible blurry text", confidence=0.2)
    extractor, _, _ = _extractor(settings, ocr=ocr)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(pdf, "pdf")
    assert exc_info.value.code == "low_quality_scan"


def test_empty_scanned_pdf_reports_no_extractable_text(settings):
    pdf = make_pdf_with_pages([None])
    ocr = FakeOcr(text="", confidence=None)
    extractor, _, _ = _extractor(settings, ocr=ocr)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(pdf, "pdf")
    assert exc_info.value.code == "no_extractable_text"


def test_ocr_unavailable_propagates(settings):
    class BrokenOcr:
        def recognize(self, image_bytes: bytes) -> OcrResult:
            raise OcrUnavailableError("OCR engine is not installed or not on PATH.")

    extractor = DocumentExtractor(settings, ocr=BrokenOcr(), renderer=FakeRenderer())
    with pytest.raises(OcrUnavailableError):
        extractor.extract(b"\x89PNG\r\n\x1a\n" + b"x" * 10, "png")


def test_encrypted_pdf_is_reported(settings):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret-password")
    buffer = io.BytesIO()
    writer.write(buffer)
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(buffer.getvalue(), "pdf")
    assert exc_info.value.code == "encrypted_document"


def test_malformed_pdf_is_reported(settings):
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(b"%PDF-1.4\nthis is not really a pdf", "pdf")
    assert exc_info.value.code == "malformed_document"


def test_pdf_page_limit_is_enforced(settings):
    settings = settings.model_copy(update={"max_document_pages": 1})
    pdf = make_pdf_with_pages(["Page one with enough text for native extraction.", None])
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(pdf, "pdf")
    assert exc_info.value.code == "too_many_pages"


def test_docx_paragraphs_tables_and_logical_page_breaks(settings):
    data = make_docx(
        [
            "Policy Number: DEMO-POL-777",
            "Coverage applies during eligible delivery shifts.",
            "Excludes intentional injury and intoxication.",
        ],
        table_rows=[["Benefit", "Limit"], ["Accident", "INR 200000"]],
        page_breaks_after={1},
    )
    extractor, ocr, _ = _extractor(settings)
    result = extractor.extract(data, "docx")
    assert result.detected_format == "docx"
    assert result.page_count == 2
    assert [page.method for page in result.pages] == ["docx_parser", "docx_parser"]
    assert "Policy Number: DEMO-POL-777" in result.pages[0].text
    assert "Coverage applies" in result.pages[0].text
    assert "Excludes intentional injury" in result.pages[1].text
    assert "Benefit | Limit" in result.pages[1].text
    assert "INR 200000" in result.pages[1].text
    assert ocr.calls == 0


def test_image_upload_uses_ocr_and_records_confidence(settings):
    extractor, ocr, _ = _extractor(settings)
    result = extractor.extract(JPG_BYTES, "jpg")
    assert result.page_count == 1
    assert result.pages[0].method == "ocr"
    assert result.pages[0].confidence == 0.92
    assert "policy wording" in result.pages[0].text
    assert ocr.calls == 1


def test_normalize_text_collapses_excess_blank_lines():
    assert normalize_text("  a  \r\n b  \r\n\r\n\r\n c ") == "a\nb\n\nc"
