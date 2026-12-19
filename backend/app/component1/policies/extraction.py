"""Page-by-page document text extraction with OCR fallback.

Design notes:
- Digital PDF pages are extracted natively first. Pages without usable text are
  rendered and sent to the OCR engine only.
- DOCX has no reliable physical page numbers. Explicit page breaks
  (``w:type="page"`` / ``w:lastRenderedPageBreak``) start a new logical page;
  otherwise the whole document is logical page 1. Tables are appended to the
  current logical page as ``cell | cell | cell`` rows. This convention is
  documented in ``backend/README.md`` rather than inventing physical pages.
- Images are OCR'd as a single page.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from typing import Protocol

from app.shared.core.config import Settings
from app.shared.core.errors import ExtractionError, OcrUnavailableError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float | None = None


class OcrEngine(Protocol):
    def recognize(self, image_bytes: bytes) -> OcrResult: ...


class PdfPageRenderer(Protocol):
    def render_png(self, data: bytes, page_index: int, dpi: int) -> bytes: ...


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str
    method: str
    confidence: float | None = None


@dataclass(frozen=True)
class ExtractionResult:
    detected_format: str
    pages: list[ExtractedPage] = field(default_factory=list)
    ocr_pages: int = 0

    @property
    def page_count(self) -> int:
        return len(self.pages)


def normalize_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in value.split("\n")]
    value = "\n".join(lines)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def alnum_count(value: str) -> int:
    return sum(1 for ch in value if ch.isalnum())


def is_usable_text(text: str, confidence: float | None, settings: Settings) -> bool:
    """A page is usable when it has enough text and OCR confidence is adequate."""

    if alnum_count(text) < settings.min_native_text_chars:
        return False
    return not (confidence is not None and confidence < settings.ocr_min_confidence)


class TesseractOcrEngine:
    """OCR via local Tesseract. Requires the ``tesseract`` binary."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def recognize(self, image_bytes: bytes) -> OcrResult:
        try:
            import pytesseract
            from PIL import Image
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise OcrUnavailableError("OCR dependencies are not installed.") from exc

        if self._settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = self._settings.tesseract_cmd

        try:
            image = Image.open(io.BytesIO(image_bytes))
            image.load()
            data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrUnavailableError("OCR engine is not installed or not on PATH.") from exc
        except Exception as exc:
            raise OcrUnavailableError("OCR engine could not process the image.") from exc

        lines: dict[tuple[int, int, int], list[str]] = {}
        confidences: list[float] = []
        for index, word in enumerate(data.get("text", [])):
            cleaned = (word or "").strip()
            if not cleaned:
                continue
            raw_conf = data.get("conf", [])[index]
            try:
                conf = float(raw_conf)
            except (TypeError, ValueError):
                conf = -1.0
            if conf >= 0:
                confidences.append(conf / 100.0)
            key = (
                int(data.get("block_num", [0])[index] or 0),
                int(data.get("par_num", [0])[index] or 0),
                int(data.get("line_num", [0])[index] or 0),
            )
            lines.setdefault(key, []).append(cleaned)

        text = "\n".join(" ".join(lines[key]) for key in sorted(lines))
        confidence = round(sum(confidences) / len(confidences), 3) if confidences else None
        return OcrResult(text=normalize_text(text), confidence=confidence)


class PdfiumRenderer:
    """Render PDF pages to PNG using pypdfium2 (no external binaries)."""

    def render_png(self, data: bytes, page_index: int, dpi: int) -> bytes:
        try:
            import pypdfium2 as pdfium
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ExtractionError(
                "PDF page rendering is not available.", code="pdf_render_unavailable"
            ) from exc

        try:
            document = pdfium.PdfDocument(data)
            try:
                page = document[page_index]
                try:
                    bitmap = page.render(scale=dpi / 72)
                    image = bitmap.to_pil()
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    return buffer.getvalue()
                finally:
                    page.close()
            finally:
                document.close()
        except Exception as exc:
            raise ExtractionError(
                "Could not render a PDF page for OCR.", code="pdf_render_failed"
            ) from exc


class DocumentExtractor:
    def __init__(
        self,
        settings: Settings,
        *,
        ocr: OcrEngine,
        renderer: PdfPageRenderer,
    ) -> None:
        self._settings = settings
        self._ocr = ocr
        self._renderer = renderer

    def extract(self, data: bytes, detected_format: str) -> ExtractionResult:
        if detected_format == "pdf":
            result = self._extract_pdf(data)
        elif detected_format == "docx":
            result = self._extract_docx(data)
        elif detected_format in {"jpg", "jpeg", "png"}:
            result = self._extract_image(data, detected_format)
        else:
            raise ExtractionError(
                "Unsupported document format for extraction.",
                code="unsupported_document_format",
            )

        self._validate_result(result)
        return result

    # ------------------------------------------------------------------ PDF
    def _extract_pdf(self, data: bytes) -> ExtractionResult:
        try:
            import pypdf
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ExtractionError(
                "PDF extraction is not available.", code="pdf_extraction_unavailable"
            ) from exc

        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ExtractionError(
                "Could not read the PDF document.", code="malformed_document"
            ) from exc

        if reader.is_encrypted:
            try:
                unlocked = reader.decrypt("")
            except Exception as exc:
                raise ExtractionError(
                    "The PDF document is encrypted and cannot be read.",
                    code="encrypted_document",
                ) from exc
            if not unlocked:
                raise ExtractionError(
                    "The PDF document is encrypted and cannot be read.",
                    code="encrypted_document",
                )

        try:
            page_count = len(reader.pages)
        except Exception as exc:
            raise ExtractionError(
                "Could not read the PDF document.", code="malformed_document"
            ) from exc
        if page_count == 0:
            raise ExtractionError("The PDF document has no pages.", code="empty_document")
        if page_count > self._settings.max_document_pages:
            raise ExtractionError(
                "Document exceeds the configured page limit.",
                code="too_many_pages",
                details={"max_pages": self._settings.max_document_pages},
            )

        pages: list[ExtractedPage] = []
        ocr_pages = 0
        for index in range(page_count):
            page_number = index + 1
            try:
                raw_text = reader.pages[index].extract_text() or ""
            except Exception:
                raw_text = ""
            text = normalize_text(raw_text)
            confidence: float | None = None

            if not is_usable_text(text, None, self._settings):
                image = self._renderer.render_png(data, index, self._settings.pdf_render_dpi)
                ocr_result = self._ocr.recognize(image)
                text = normalize_text(ocr_result.text)
                confidence = ocr_result.confidence
                method = "ocr"
                ocr_pages += 1
            else:
                method = "native_pdf"

            pages.append(
                ExtractedPage(
                    page_number=page_number,
                    text=text[: self._settings.max_page_chars],
                    method=method,
                    confidence=confidence,
                )
            )

        return ExtractionResult(detected_format="pdf", pages=pages, ocr_pages=ocr_pages)

    # ----------------------------------------------------------------- DOCX
    def _extract_docx(self, data: bytes) -> ExtractionResult:
        try:
            import docx
            from docx.table import Table
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ExtractionError(
                "DOCX extraction is not available.", code="docx_extraction_unavailable"
            ) from exc

        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise ExtractionError(
                "Could not read the DOCX document.", code="malformed_document"
            ) from exc

        # Logical pages separated by explicit page breaks.
        page_texts: list[list[str]] = [[]]

        def _add_text(value: str) -> None:
            cleaned = value.strip()
            if cleaned:
                page_texts[-1].append(cleaned)

        def _start_new_page() -> None:
            if page_texts[-1]:
                page_texts.append([])

        def _consume_paragraph(paragraph: object) -> None:
            # Walk text and break elements in document order so a page break
            # at the end of a paragraph keeps the paragraph on the old page.
            buffer: list[str] = []

            def flush() -> None:
                if buffer:
                    _add_text("".join(buffer))
                    buffer.clear()

            for node in paragraph._p.iter():  # type: ignore[attr-defined]
                tag = node.tag.split("}")[-1] if isinstance(node.tag, str) else ""
                if tag == "t" and node.text:
                    buffer.append(node.text)
                elif tag == "tab":
                    buffer.append("\t")
                elif (
                    tag == "br"
                    and (
                        node.get("type") == "page"
                        or node.get("type", "") == "page"
                        or any(
                            key.endswith("}type") and value == "page"
                            for key, value in node.attrib.items()
                        )
                    )
                ) or tag == "lastRenderedPageBreak":
                    flush()
                    _start_new_page()
            flush()

        def _consume(block: object) -> None:
            if isinstance(block, Table):
                for row in block.rows:
                    cells = [" ".join(cell.text.split()) for cell in row.cells]
                    if any(cells):
                        _add_text(" | ".join(cells))
                return
            _consume_paragraph(block)

        # Walk body children in document order so tables keep their position.
        body = document.element.body
        for child in body.iterchildren():
            tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
            if tag == "p":
                from docx.text.paragraph import Paragraph

                _consume(Paragraph(child, document))
            elif tag == "tbl":
                _consume(Table(child, document))

        # Drop trailing empty logical pages created by a break at the very end.
        while len(page_texts) > 1 and not page_texts[-1]:
            page_texts.pop()

        if len(page_texts) > self._settings.max_document_pages:
            raise ExtractionError(
                "Document exceeds the configured page limit.",
                code="too_many_pages",
                details={"max_pages": self._settings.max_document_pages},
            )

        pages = [
            ExtractedPage(
                page_number=index + 1,
                text=normalize_text("\n".join(lines))[: self._settings.max_page_chars],
                method="docx_parser",
                confidence=None,
            )
            for index, lines in enumerate(page_texts)
        ]
        return ExtractionResult(detected_format="docx", pages=pages, ocr_pages=0)

    # ---------------------------------------------------------------- Image
    def _extract_image(self, data: bytes, detected_format: str) -> ExtractionResult:
        ocr_result = self._ocr.recognize(data)
        page = ExtractedPage(
            page_number=1,
            text=normalize_text(ocr_result.text)[: self._settings.max_page_chars],
            method="ocr",
            confidence=ocr_result.confidence,
        )
        return ExtractionResult(detected_format=detected_format, pages=[page], ocr_pages=1)

    # ------------------------------------------------------------ Validation
    def _validate_result(self, result: ExtractionResult) -> None:
        if result.page_count > self._settings.max_document_pages:
            raise ExtractionError(
                "Document exceeds the configured page limit.",
                code="too_many_pages",
                details={"max_pages": self._settings.max_document_pages},
            )
        if result.page_count == 0:
            raise ExtractionError("The document has no readable pages.", code="empty_document")

        usable_pages = [
            page
            for page in result.pages
            if is_usable_text(page.text, page.confidence, self._settings)
        ]
        if not usable_pages:
            ocr_only = all(page.method == "ocr" for page in result.pages)
            has_ocr_text = any(page.text for page in result.pages)
            if ocr_only and has_ocr_text:
                raise ExtractionError(
                    "OCR text quality was too low to process this document.",
                    code="low_quality_scan",
                )
            raise ExtractionError(
                "No usable text could be extracted from the document.",
                code="no_extractable_text",
            )
