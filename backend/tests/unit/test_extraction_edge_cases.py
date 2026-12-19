"""Additional extraction/OCR edge-case tests (no Tesseract binary required)."""

from __future__ import annotations

import io

import pytest
from app.component1.policies.extraction import (
    DocumentExtractor,
    OcrResult,
    PdfiumRenderer,
    TesseractOcrEngine,
    is_usable_text,
)
from app.shared.core.config import Settings
from app.shared.core.errors import ExtractionError, OcrUnavailableError

from tests.conftest import (
    JPG_BYTES,
    PNG_BYTES,
    make_docx,
    make_pdf_with_pages,
)


class FakeOcr:
    def __init__(self, text: str = "OCR extracted policy wording with enough characters."):
        self.text = text
        self.calls = 0

    def recognize(self, image_bytes: bytes) -> OcrResult:
        self.calls += 1
        assert image_bytes
        return OcrResult(text=self.text, confidence=0.92)


class FakeRenderer:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def render_png(self, data: bytes, page_index: int, dpi: int) -> bytes:
        assert data
        self.calls.append((page_index, dpi))
        return PNG_BYTES


def _extractor(
    settings: Settings, ocr: FakeOcr | None = None, renderer: FakeRenderer | None = None
):
    ocr = ocr or FakeOcr()
    renderer = renderer or FakeRenderer()
    return DocumentExtractor(settings, ocr=ocr, renderer=renderer), ocr, renderer


def test_unsupported_format_is_rejected(settings):
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(PNG_BYTES, "gif")
    assert exc_info.value.code == "unsupported_document_format"


def test_malformed_docx_is_reported(settings):
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(b"PK\x03\x04this is not a real zip", "docx")
    assert exc_info.value.code == "malformed_document"


def test_docx_with_no_text_fails_with_no_extractable_text(settings):
    data = make_docx([""])
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(data, "docx")
    assert exc_info.value.code == "no_extractable_text"


def test_docx_logical_page_limit_is_enforced(settings):
    settings = settings.model_copy(update={"max_document_pages": 1})
    data = make_docx(["First page text", "Second page text"], page_breaks_after={0})
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(data, "docx")
    assert exc_info.value.code == "too_many_pages"


def test_image_empty_text_and_low_confidence_are_reported(settings):
    extractor, _, _ = _extractor(settings, ocr=FakeOcr(text=""))
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(JPG_BYTES, "jpg")
    assert exc_info.value.code == "no_extractable_text"

    class LowConfidenceOcr:
        def recognize(self, image_bytes: bytes) -> OcrResult:
            return OcrResult(text="blurry text with many characters", confidence=0.1)

    extractor = DocumentExtractor(settings, ocr=LowConfidenceOcr(), renderer=FakeRenderer())
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(PNG_BYTES, "png")
    assert exc_info.value.code == "low_quality_scan"


def test_page_text_is_truncated_to_max_page_chars(settings):
    settings = settings.model_copy(update={"max_page_chars": 40})
    page_text = "Coverage clause " * 20
    pdf = make_pdf_with_pages([page_text])
    extractor, _, _ = _extractor(settings)
    result = extractor.extract(pdf, "pdf")
    assert len(result.pages[0].text) == 40
    assert result.pages[0].text == page_text[:40].strip()


def test_pdf_uses_configured_dpi_when_rendering_ocr_fallback(settings):
    settings = settings.model_copy(update={"pdf_render_dpi": 144})
    pdf = make_pdf_with_pages([None])
    extractor, ocr, renderer = _extractor(settings)
    result = extractor.extract(pdf, "pdf")
    assert renderer.calls == [(0, 144)]
    assert ocr.calls == 1
    assert result.pages[0].method == "ocr"


def test_empty_pdf_document_is_reported(settings):
    from pypdf import PdfWriter

    writer = PdfWriter()
    buffer = io.BytesIO()
    writer.write(buffer)
    extractor, _, _ = _extractor(settings)
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(buffer.getvalue(), "pdf")
    assert exc_info.value.code in {"empty_document", "malformed_document"}
    if exc_info.value.code == "empty_document":
        assert "no pages" in exc_info.value.message.lower()


def test_is_usable_text_boundaries(settings):
    settings = settings.model_copy(update={"min_native_text_chars": 5, "ocr_min_confidence": 0.5})
    assert is_usable_text("abcde", None, settings) is True
    assert is_usable_text("abcd!", None, settings) is False
    assert is_usable_text("abcde", 0.5, settings) is True
    assert is_usable_text("abcde", 0.499, settings) is False
    assert is_usable_text("abcde", None, settings.model_copy(update={"ocr_min_confidence": 1.0}))


def test_pdfium_renderer_produces_png_and_wraps_errors():
    renderer = PdfiumRenderer()
    png = renderer.render_png(make_pdf_with_pages([None]), 0, 72)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ExtractionError) as exc_info:
        renderer.render_png(b"not a pdf", 0, 72)
    assert exc_info.value.code == "pdf_render_failed"


def test_tesseract_engine_parses_words_lines_and_confidence(monkeypatch, settings):
    from PIL import Image

    class FakePytesseract:
        class Output:
            DICT = "dict"

        class TesseractNotFoundError(Exception):
            pass

        @staticmethod
        def image_to_data(image, output_type):
            assert output_type == "dict"
            assert image.size == (8, 8)
            return {
                "text": ["Hello", "world", "", "Policy", "Text"],
                "conf": ["90", "80", "-1", "bad", "70"],
                "block_num": [1, 1, 1, 2, 2],
                "par_num": [1, 1, 1, 1, 1],
                "line_num": [1, 1, 1, 1, 1],
            }

    import pytesseract

    monkeypatch.setattr(pytesseract, "image_to_data", FakePytesseract.image_to_data)
    monkeypatch.setattr(pytesseract, "Output", FakePytesseract.Output)

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buffer, format="PNG")
    engine = TesseractOcrEngine(settings)
    result = engine.recognize(buffer.getvalue())
    assert result.text == "Hello world\nPolicy Text"
    assert result.confidence == pytest.approx((0.9 + 0.8 + 0.7) / 3, abs=0.001)


def test_tesseract_engine_wraps_missing_or_failing_engine(monkeypatch, settings):
    import pytesseract

    def _not_found(*_args, **_kwargs):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_data", _not_found)
    engine = TesseractOcrEngine(settings)
    with pytest.raises(OcrUnavailableError) as exc_info:
        engine.recognize(PNG_BYTES)
    assert exc_info.value.status_code == 503

    def _boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(pytesseract, "image_to_data", _boom)
    with pytest.raises(OcrUnavailableError):
        engine.recognize(PNG_BYTES)
