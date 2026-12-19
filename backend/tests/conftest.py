"""Shared pytest fixtures: SQLite-backed app, fakes, and sample document builders."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import app.component1.recommendations.models
import app.component2.models
import app.shared.jobs.models
import pytest
from app.component1.policies.extraction import ExtractedPage, ExtractionResult
from app.component1.policies.models import (
    InsuranceProduct,
    PolicyDocument,
    RiderBehaviorProfile,
)
from app.shared.core.config import Settings
from app.shared.db.base import Base
from app.shared.db.models import Rider
from app.shared.providers.fakes import FakeOpenRouterClient, FakeVoiceProvider
from pydantic import BaseModel
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

RIDER_1 = UUID("10000000-0000-4000-8000-000000000001")
RIDER_2 = UUID("10000000-0000-4000-8000-000000000002")

PRODUCT_ACC = UUID("20000000-0000-4000-8000-000000000001")
PRODUCT_WX = UUID("20000000-0000-4000-8000-000000000002")
PRODUCT_VEH = UUID("20000000-0000-4000-8000-000000000003")
PRODUCT_BND = UUID("20000000-0000-4000-8000-000000000004")

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def make_docx(
    paragraphs: list[str],
    *,
    table_rows: list[list[str]] | None = None,
    page_breaks_after: set[int] | None = None,
) -> bytes:
    import docx
    from docx.enum.text import WD_BREAK

    document = docx.Document()
    for index, text in enumerate(paragraphs):
        paragraph = document.add_paragraph(text)
        if page_breaks_after and index in page_breaks_after:
            paragraph.add_run().add_break(WD_BREAK.PAGE)
    if table_rows:
        table = document.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for row_index, row in enumerate(table_rows):
            for col_index, value in enumerate(row):
                table.cell(row_index, col_index).text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pdf_with_pages(page_texts: list[str | None]) -> bytes:
    """Create a real PDF with pypdf: text streams for given pages, blank for None."""

    from pypdf import PdfWriter
    from pypdf.generic import (
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
    )

    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        if text:
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            font_ref = writer._add_object(font)
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
            )
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode())
            page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class MemoryStorage:
    """In-memory FileStorage implementation for tests."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def save(self, key: str, data: bytes, *, overwrite: bool = False) -> None:
        if key in self.files and not overwrite:
            raise AssertionError("duplicate storage key")
        self.files[key] = bytes(data)

    def read(self, key: str) -> bytes:
        if key not in self.files:
            from app.shared.core.errors import StorageError

            raise StorageError("missing", code="storage_not_found")
        return self.files[key]

    def delete(self, key: str) -> None:
        self.files.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self.files

    def healthcheck(self) -> None:
        return None


class StubExtractor:
    """Deterministic extractor used by API tests (no real parsing)."""

    def __init__(
        self, result: ExtractionResult | None = None, error: Exception | None = None
    ) -> None:
        self.result = result or ExtractionResult(
            detected_format="pdf",
            pages=[
                ExtractedPage(
                    page_number=1,
                    text=(
                        "Policy Number: DEMO-POL-001\n"
                        "Insurer: Demo General Insurance\n"
                        "Policyholder: Arjun Kumar\n"
                        "Policy Name: Rider Accident Basic\n"
                        "Accidental injury during an eligible delivery shift may be "
                        "covered up to the schedule limit."
                    ),
                    method="native_pdf",
                ),
                ExtractedPage(
                    page_number=2,
                    text=(
                        "Excludes intentional injury and incidents involving intoxication.\n"
                        "Claims should be notified within 48 hours."
                    ),
                    method="native_pdf",
                ),
            ],
        )
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def extract(self, data: bytes, detected_format: str) -> ExtractionResult:
        self.calls.append((detected_format, data.decode("latin-1")[:20]))
        if self.error:
            raise self.error
        return self.result


def classification_for_pages() -> Callable[[dict], dict]:
    def _response(payload: dict) -> dict:
        page = payload.get("page_number")
        if page == 1:
            return {
                "clauses": [
                    {
                        "category": "coverage",
                        "original_text": (
                            "Accidental injury during an eligible delivery shift may be "
                            "covered up to the schedule limit."
                        ),
                        "simplified_explanation": (
                            "The policy may cover accidental injury during an eligible shift."
                        ),
                    }
                ]
            }
        return {
            "clauses": [
                {
                    "category": "exclusions",
                    "original_text": (
                        "Excludes intentional injury and incidents involving intoxication."
                    ),
                    "simplified_explanation": (
                        "Intentional injury and incidents involving intoxication are excluded."
                    ),
                },
                {
                    "category": "claim_conditions",
                    "original_text": "Claims should be notified within 48 hours.",
                    "simplified_explanation": "Notify the insurer within 48 hours.",
                },
            ]
        }

    return _response


def default_summary_response() -> dict:
    return {
        "summary_text": (
            "The policy may cover accidental injury during an eligible delivery shift. "
            "It excludes intentional injury and intoxication. Claims should be notified "
            "within 48 hours. Several categories were not found in the provided documents."
        ),
        "important_coverage": ["Accidental injury during eligible delivery shift"],
        "important_exclusions": ["Intentional injury", "Intoxication"],
        "important_conditions": ["Notify within 48 hours"],
    }


def seed_rider(
    session: Session,
    *,
    rider_id: UUID = RIDER_1,
    full_name: str = "Arjun Kumar",
    phone: str = "+91-90000-00001",
) -> Rider:
    rider = Rider(
        id=rider_id,
        full_name=full_name,
        phone_number=phone,
        email=None,
        city="Bengaluru",
        preferred_language="en-IN",
        consent_status="granted",
        consented_at=__import__("datetime").datetime(
            2026, 11, 1, tzinfo=__import__("datetime").UTC
        ),
    )
    session.add(rider)
    session.commit()
    return rider


def seed_products(session: Session) -> list[InsuranceProduct]:
    products = [
        InsuranceProduct(
            id=PRODUCT_ACC,
            product_code="DEMO-ACC-01",
            insurer_name="Demo General Insurance",
            product_name="Rider Accident Basic",
            coverage_type="accident",
            description="Illustrative accident cover.",
            monthly_premium_inr=Decimal("149.00"),
            coverage_limit_inr=Decimal("200000.00"),
            waiting_period_days=0,
            claim_rate_pct=Decimal("82.00"),
            claim_rate_basis="synthetic_demo",
            eligible_conditions=["Active delivery work", "Identity verification"],
            exclusions=["Pre-existing illness", "Intoxication"],
            active=True,
        ),
        InsuranceProduct(
            id=PRODUCT_WX,
            product_code="DEMO-WX-01",
            insurer_name="Demo General Insurance",
            product_name="Rain-Day Income Shield",
            coverage_type="income_protection",
            description="Illustrative weather income support.",
            monthly_premium_inr=Decimal("99.00"),
            coverage_limit_inr=Decimal("1500.00"),
            waiting_period_days=7,
            claim_rate_pct=Decimal("76.00"),
            claim_rate_basis="synthetic_demo",
            eligible_conditions=["Eligible work shift recorded"],
            exclusions=["No eligible shift"],
            active=True,
        ),
        InsuranceProduct(
            id=PRODUCT_VEH,
            product_code="DEMO-VEH-01",
            insurer_name="Sample Mutual Cover",
            product_name="Two-Wheeler Assistance",
            coverage_type="vehicle_assistance",
            description="Illustrative roadside assistance.",
            monthly_premium_inr=Decimal("79.00"),
            coverage_limit_inr=Decimal("5000.00"),
            waiting_period_days=0,
            claim_rate_pct=Decimal("88.00"),
            claim_rate_basis="synthetic_demo",
            eligible_conditions=["Registered two-wheeler"],
            exclusions=["Normal wear and tear"],
            active=True,
        ),
        InsuranceProduct(
            id=PRODUCT_BND,
            product_code="DEMO-BND-01",
            insurer_name="Sample Mutual Cover",
            product_name="Shift Safety Bundle",
            coverage_type="bundle",
            description="Illustrative bundle.",
            monthly_premium_inr=Decimal("229.00"),
            coverage_limit_inr=Decimal("250000.00"),
            waiting_period_days=3,
            claim_rate_pct=Decimal("79.00"),
            claim_rate_basis="synthetic_demo",
            eligible_conditions=["Eligible active shift"],
            exclusions=["Policy-specific exclusions apply"],
            active=True,
        ),
    ]
    session.add_all(products)
    session.commit()
    return products


def seed_behavior(
    session: Session, rider_id: UUID = RIDER_1, *, source: str = "synthetic_demo"
) -> RiderBehaviorProfile:
    profile = RiderBehaviorProfile(
        rider_id=rider_id,
        observation_days=30,
        average_shift_hours=Decimal("8.25"),
        night_shift_pct=Decimal("35.00"),
        rainy_shift_pct=Decimal("42.00"),
        high_risk_area_shift_pct=Decimal("18.00"),
        monthly_bandh_exposure=1,
        profile_source=source,
    )
    session.add(profile)
    session.commit()
    return profile


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        log_level="WARNING",
        log_file_path=tmp_path / "logs" / "test.jsonl",
        storage_root=tmp_path / "storage",
        database_url="sqlite+pysqlite:///:memory:",
        openrouter_api_key=None,
        sarvam_api_key=None,
        jobs_enabled=False,
        openrouter_max_retries=0,
        min_native_text_chars=10,
        ocr_min_confidence=0.5,
        max_upload_bytes=2 * 1024 * 1024,
    )


@pytest.fixture
def engine():
    eng = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_connection, _record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@pytest.fixture
def session(session_factory) -> Session:
    with session_factory() as db:
        yield db


@pytest.fixture
def fake_openrouter() -> FakeOpenRouterClient:
    return FakeOpenRouterClient(
        responses={
            "policy_page_classification": classification_for_pages(),
            "policy_summary": default_summary_response(),
        }
    )


@pytest.fixture
def memory_storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def stub_extractor() -> StubExtractor:
    return StubExtractor()


@pytest.fixture
def app(settings, session_factory, fake_openrouter, memory_storage, stub_extractor):
    from app.shared.factory import create_app

    return create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=stub_extractor,
        openrouter=fake_openrouter,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )


@pytest.fixture
def client(app, session):
    from fastapi.testclient import TestClient

    seed_rider(session)
    seed_rider(session, rider_id=RIDER_2, full_name="Meera Das", phone="+91-90000-00002")
    seed_products(session)
    with TestClient(app) as test_client:
        yield test_client


class SimpleResponseModel(BaseModel):
    value: str


@pytest.fixture
def sample_policy_document(session) -> Callable[..., PolicyDocument]:
    def _create(
        *, rider_id: UUID = RIDER_1, storage_key: str = "policies/key.pdf"
    ) -> PolicyDocument:
        document = PolicyDocument(
            rider_id=rider_id,
            document_name="Sample policy",
            original_filename="sample.pdf",
            detected_format="pdf",
            mime_type="application/pdf",
            storage_key=storage_key,
            document_status="uploaded",
            processing_attempts=0,
        )
        session.add(document)
        session.commit()
        return document

    return _create


def make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()
