"""PostgreSQL end-to-end integration test (skipped unless a disposable DB URL is set).

Run with a disposable database only, for example::

    ASSURA_TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/assura_test \
        python -m pytest -m integration

The test resets the ``public`` schema of the database named in
``ASSURA_TEST_DATABASE_URL`` and applies the Alembic migrations from scratch.
Never point it at a database containing data you care about.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from app.component1.policies.intake import PROCESS_DOCUMENT_JOB
from app.component2.readiness import PROCESS_CLAIM_ASSESSMENT_JOB
from app.shared.core.config import Settings, get_settings
from app.shared.core.errors import ExtractionError
from app.shared.factory import create_app
from app.shared.jobs.worker import JobWorker
from app.shared.providers.fakes import FakeOpenRouterClient, FakeVoiceProvider
from app.shared.storage.base import LocalFileStorage
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import (
    PDF_BYTES,
    RIDER_1,
    RIDER_2,
    StubExtractor,
    classification_for_pages,
    default_summary_response,
    seed_products,
    seed_rider,
)

pytestmark = pytest.mark.integration

DATABASE_URL = os.environ.get("ASSURA_TEST_DATABASE_URL")
backend_root = Path(__file__).resolve().parents[2]


def _require_url() -> str:
    if not DATABASE_URL:
        pytest.skip("ASSURA_TEST_DATABASE_URL is not set")
    if "sqlite" in DATABASE_URL:
        pytest.skip("PostgreSQL integration test requires a PostgreSQL URL")
    return DATABASE_URL


def _processor_job_worker(app, session_factory, settings) -> JobWorker:
    return JobWorker(
        queue=app.state.job_queue,
        session_factory=session_factory,
        handlers={
            PROCESS_DOCUMENT_JOB: app.state.policy_processing_service.job_handler(),
            PROCESS_CLAIM_ASSESSMENT_JOB: app.state.claim_assessment_processor.job_handler(),
        },
        settings=settings,
    )


def test_component1_and_shared_end_to_end_on_postgres(tmp_path: Path) -> None:
    url = _require_url()
    engine = create_engine(url, future=True, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    previous_database_url = os.environ.get("ASSURA_DATABASE_URL")
    os.environ["ASSURA_DATABASE_URL"] = url
    get_settings.cache_clear()
    try:
        command.upgrade(config, "head")
    finally:
        if previous_database_url is None:
            os.environ.pop("ASSURA_DATABASE_URL", None)
        else:
            os.environ["ASSURA_DATABASE_URL"] = previous_database_url
        get_settings.cache_clear()

    engine = create_engine(url, future=True)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False, future=True
    )
    with session_factory() as session:
        seed_rider(session)
        seed_rider(session, rider_id=RIDER_2, full_name="Meera Das", phone="+91-90000-00002")
        seed_products(session)

    storage_root = tmp_path / "storage"
    storage = LocalFileStorage(storage_root)
    extractor = StubExtractor()

    def claim_match_response(payload: dict) -> dict:
        assessments = []
        for policy in payload["policies"]:
            coverage = next(
                (
                    clause["clause_id"]
                    for clause in policy["clauses"]
                    if clause["category"] == "coverage"
                ),
                None,
            )
            assessments.append(
                {
                    "policy_id": policy["policy_id"],
                    "outcome": "potential_match" if coverage else "uncertain",
                    "rationale": "The sample coverage wording may be relevant; verify conditions.",
                    "supporting_clause_ids": [coverage] if coverage else [],
                    "weakening_clause_ids": [],
                    "required_evidence": [],
                }
            )
        return {"assessments": assessments}

    fake_openrouter = FakeOpenRouterClient(
        responses={
            "policy_page_classification": classification_for_pages(),
            "policy_summary": default_summary_response(),
            "claim_intake": {
                "incident_type": "accident",
                "incident_summary": "Rider slipped during a delivery shift.",
                "incident_at": None,
                "incident_location": None,
                "latitude": None,
                "longitude": None,
                "estimated_income_loss_inr": None,
                "injury_or_damage": ["wrist injury reported"],
                "involved_parties": [],
                "work_context": "delivery shift",
                "evidence_available": [],
                "missing_details": [],
                "follow_up_questions": [],
            },
            "claim_policy_matching": claim_match_response,
            "claim_readiness_synthesis": {
                "report_text": (
                    "Review the cited sample policy wording and missing evidence. "
                    "This is not a coverage decision."
                )
            },
        }
    )
    fake_voice = FakeVoiceProvider()
    settings = Settings(
        environment="test",
        database_url=url,
        storage_root=storage_root,
        openrouter_api_key=None,
        sarvam_api_key=None,
        jobs_enabled=False,
        min_native_text_chars=10,
    )
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=storage,
        extractor=extractor,
        openrouter=fake_openrouter,
        voice_provider=fake_voice,
        inline_jobs=False,
        run_worker=False,
    )
    headers = {"X-Rider-Id": str(RIDER_1)}
    other_headers = {"X-Rider-Id": str(RIDER_2)}

    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        # Shared health routes.
        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json()["status"] == "ok"
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {
            "status": "ok",
            "components": {"database": "ok", "storage": "ok"},
        }

        # Upload persisted document bytes and a durable queued job in Postgres.
        uploaded = client.post(
            "/api/v1/policies/documents",
            headers=headers,
            data={"rider_id": str(RIDER_1), "document_name": "Main policy"},
            files={"file": ("policy.pdf", PDF_BYTES, "application/pdf")},
        )
        assert uploaded.status_code == 202
        body = uploaded.json()
        assert body["status"] == "uploaded"
        assert body["duplicate"] is False
        document_id = body["document_id"]
        stored_files = list(storage_root.rglob("*.pdf"))
        assert len(stored_files) == 1
        assert stored_files[0].read_bytes() == PDF_BYTES

        duplicate = client.post(
            "/api/v1/policies/documents",
            headers=headers,
            data={"rider_id": str(RIDER_1)},
            files={"file": ("again.pdf", PDF_BYTES, "application/pdf")},
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["duplicate"] is True
        assert duplicate.json()["document_id"] == document_id

        worker = _processor_job_worker(app, session_factory, settings)
        assert worker.run_once() is True
        assert worker.run_once() is False

        status_response = client.get(f"/api/v1/policies/documents/{document_id}", headers=headers)
        assert status_response.status_code == 200
        status = status_response.json()
        assert status["status"] == "classified"
        assert status["page_count"] == 2
        assert status["extraction_methods"] == ["native_pdf"]
        assert status["processing_error"] is None
        assert status["processing_attempts"] == 1
        policy_id = status["policy_id"]
        assert policy_id is not None

        # Policy detail, nine-category status, verbatim clause provenance, summary.
        detail_response = client.get(f"/api/v1/policies/{policy_id}", headers=headers)
        assert detail_response.status_code == 200, detail_response.text
        detail = detail_response.json()
        assert detail["policy_number"] == "DEMO-POL-001"
        assert detail["status"] == "active"
        assert len(detail["category_status"]) == 9
        status_by_category = {row["category"]: row for row in detail["category_status"]}
        assert status_by_category["coverage"]["found_in_documents"] is True
        assert status_by_category["coverage_limits"]["found_in_documents"] is False
        assert (
            status_by_category["coverage_limits"]["status_note"]
            == "Not found in provided documents"
        )
        assert len(detail["clauses"]) == 3
        coverage_clause = next(
            clause for clause in detail["clauses"] if clause["category"] == "coverage"
        )
        assert coverage_clause["original_text"] == (
            "Accidental injury during an eligible delivery shift may be covered up "
            "to the schedule limit."
        )
        assert coverage_clause["source"]["document_id"] == document_id
        assert coverage_clause["source"]["document_name"] == "Main policy"
        assert coverage_clause["source"]["page_number"] == 1
        assert coverage_clause["source"]["extraction_method"] == "native_pdf"
        assert detail["summary"]["model_provider"] == "openrouter"
        assert len(detail["documents"]) == 1

        # List + pagination metadata.
        listing = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers=headers)
        assert listing.status_code == 200
        listing_body = listing.json()
        assert listing_body["total"] == 1
        assert listing_body["items"][0]["policy_id"] == policy_id
        assert listing_body["items"][0]["clause_count"] == 3
        assert listing_body["items"][0]["categories_found"] == 3

        # Behaviour profile and deterministic persisted recommendations.
        missing_behavior = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)
        assert missing_behavior.status_code == 404
        assert missing_behavior.json()["error"]["code"] == "behavior_profile_not_found"

        behavior_payload = {
            "observation_days": 30,
            "average_shift_hours": 8.25,
            "night_shift_pct": 35,
            "rainy_shift_pct": 42,
            "high_risk_area_shift_pct": 18,
            "monthly_bandh_exposure": 1,
            "profile_source": "rider_reported",
        }
        saved_behavior = client.put(
            f"/api/v1/riders/{RIDER_1}/behavior", headers=headers, json=behavior_payload
        )
        assert saved_behavior.status_code == 200
        assert saved_behavior.json()["profile_source"] == "rider_reported"
        fetched_behavior = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)
        assert fetched_behavior.status_code == 200
        assert fetched_behavior.json()["average_shift_hours"] == 8.25

        recommendations = client.post("/api/v1/recommendations", headers=headers, json={"limit": 3})
        assert recommendations.status_code == 201, recommendations.text
        run = recommendations.json()
        assert run["inputs_source"] == "rider_reported"
        assert [item["rank"] for item in run["items"]] == [1, 2, 3]
        scores = [item["suitability_score"] for item in run["items"]]
        assert scores == sorted(scores, reverse=True)
        assert all(
            item["claim_rate_evidence"]["basis"] == "synthetic_demo" for item in run["items"]
        )
        assert any("not verified insurer" in caveat.lower() for caveat in run["caveats"])

        stored_run = client.get(f"/api/v1/recommendations/{run['run_id']}", headers=headers)
        assert stored_run.status_code == 200
        assert [item["product_id"] for item in stored_run.json()["items"]] == [
            item["product_id"] for item in run["items"]
        ]
        assert (
            client.get(
                f"/api/v1/recommendations/{run['run_id']}", headers=other_headers
            ).status_code
            == 404
        )

        # Failed document -> retry -> classified, joining the same policy.
        extractor.error = ExtractionError("Could not read the PDF document.")
        retry_source = PDF_BYTES + b"\n% retry document"
        second_upload = client.post(
            "/api/v1/policies/documents",
            headers=headers,
            data={"rider_id": str(RIDER_1), "document_name": "Retry document"},
            files={"file": ("second.pdf", retry_source, "application/pdf")},
        )
        assert second_upload.status_code == 202
        second_id = second_upload.json()["document_id"]
        assert worker.run_once() is True
        failed_status = client.get(
            f"/api/v1/policies/documents/{second_id}", headers=headers
        ).json()
        assert failed_status["status"] == "failed"
        assert failed_status["processing_error"] == "Could not read the PDF document."

        extractor.error = None
        retried = client.post(f"/api/v1/policies/documents/{second_id}/retry", headers=headers)
        assert retried.status_code == 202
        assert retried.json()["status"] == "uploaded"
        assert worker.run_once() is True
        retried_status = client.get(
            f"/api/v1/policies/documents/{second_id}", headers=headers
        ).json()
        assert retried_status["status"] == "classified"
        assert retried_status["policy_id"] == policy_id
        already_classified = client.post(
            f"/api/v1/policies/documents/{second_id}/retry", headers=headers
        )
        assert already_classified.status_code == 409
        assert already_classified.json()["error"]["code"] == "document_already_classified"

        combined_detail = client.get(f"/api/v1/policies/{policy_id}", headers=headers).json()
        assert len(combined_detail["documents"]) == 2
        assert len(combined_detail["clauses"]) == 6
        combined_listing = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers=headers).json()
        assert combined_listing["total"] == 1
        assert combined_listing["items"][0]["document_count"] == 2
        assert combined_listing["items"][0]["clause_count"] == 6

        # Rider-confirmed policy corrections and date conflict handling.
        corrected = client.patch(
            f"/api/v1/policies/{policy_id}",
            headers=headers,
            json={
                "policy_name": "Rider Accident Basic - reviewed",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
            },
        )
        assert corrected.status_code == 200
        assert corrected.json()["policy_name"] == "Rider Accident Basic - reviewed"
        invalid_dates = client.patch(
            f"/api/v1/policies/{policy_id}",
            headers=headers,
            json={"end_date": "2025-01-01"},
        )
        assert invalid_dates.status_code == 409
        assert invalid_dates.json()["error"]["code"] == "invalid_policy_dates"
        unchanged = client.get(f"/api/v1/policies/{policy_id}", headers=headers).json()
        assert unchanged["start_date"] == "2026-01-01"
        assert unchanged["end_date"] == "2026-12-31"
        assert unchanged["policy_name"] == "Rider Accident Basic - reviewed"

        # Shared voice routes via the injected fake provider.
        transcription = client.post(
            "/api/v1/voice/transcriptions",
            headers=headers,
            data={"language": "hi-IN"},
            files={"file": ("note.wav", b"RIFFaudio", "audio/wav")},
        )
        assert transcription.status_code == 200
        assert transcription.json()["text"] == "Demo transcript"
        assert transcription.json()["provider"] == "sarvam"
        assert fake_voice.transcribe_calls == [(9, "hi-IN")]

        synthesis = client.post(
            "/api/v1/voice/syntheses",
            headers=headers,
            json={"text": "Hello rider", "language_code": "en-IN", "speaker": "anushka"},
        )
        assert synthesis.status_code == 200
        assert synthesis.content == b"RIFFfakewav"
        assert synthesis.headers["content-type"].startswith("audio/wav")
        assert fake_voice.synthesize_calls == [("Hello rider", "en-IN", "anushka")]

        # Component 2 uses rider-owned policies, persists a versioned report,
        # and logs only to Assura (there is no insurer submission endpoint).
        claim_intake = client.post(
            "/api/v1/claims/intake",
            headers={**headers, "Idempotency-Key": "pg-claim-1"},
            json={
                "description": "I slipped during a delivery shift and injured my wrist.",
                "source_channel": "text",
            },
        )
        assert claim_intake.status_code == 201, claim_intake.text
        claim_id = claim_intake.json()["claim_id"]
        queued_assessment = client.post(
            f"/api/v1/claims/{claim_id}/assess",
            headers=headers,
        )
        assert queued_assessment.status_code == 202
        assert queued_assessment.json()["assessment_status"] == "pending"
        assessment_job_id = queued_assessment.json()["job_id"]
        assert worker.run_once() is True
        readiness = client.get(
            f"/api/v1/claims/{claim_id}/readiness",
            headers=headers,
        )
        assert readiness.status_code == 200
        assert readiness.json()["assessment_status"] == "succeeded"
        assert readiness.json()["report"]["version"] == 1
        assert readiness.json()["report"]["assessments"][0]["citations"]
        logged_claim = client.post(f"/api/v1/claims/{claim_id}/log", headers=headers)
        assert logged_claim.status_code == 200
        assert logged_claim.json()["status"] == "logged"
        assert logged_claim.json()["report_version"] == 1

        # Validation and rider-scoping guardrails through the real stack.
        bad_upload = client.post(
            "/api/v1/policies/documents",
            headers=headers,
            data={"rider_id": str(RIDER_1)},
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert bad_upload.status_code == 422
        assert bad_upload.json()["error"]["code"] == "unsupported_file_type"
        assert client.get(f"/api/v1/policies/{policy_id}", headers=other_headers).status_code == 404
        mismatch = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers=other_headers)
        assert mismatch.status_code == 403
        assert mismatch.json()["error"]["code"] == "rider_scope_mismatch"
        missing_header = client.get(f"/api/v1/policies/{policy_id}")
        assert missing_header.status_code == 400
        assert missing_header.json()["error"]["code"] == "rider_id_required"
        empty_audio = client.post(
            "/api/v1/voice/transcriptions",
            headers=headers,
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
        assert empty_audio.status_code == 422
        assert empty_audio.json()["error"]["code"] == "empty_file"

    # PostgreSQL-only check constraint: storage_key must not be a Drive path.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO policy_documents "
                "(id, rider_id, document_name, original_filename, detected_format, "
                "mime_type, storage_key, document_status, processing_attempts) "
                "VALUES (gen_random_uuid(), :rider_id, 'x', 'x.pdf', 'pdf', "
                "'application/pdf', 'C:/Users/evil/x.pdf', 'uploaded', 0)"
            ),
            {"rider_id": RIDER_1},
        )

    with Session(engine) as session:
        succeeded = session.execute(
            text("SELECT count(*) FROM background_jobs WHERE status = 'succeeded'")
        ).scalar_one()
        failed = session.execute(
            text("SELECT count(*) FROM background_jobs WHERE status = 'failed'")
        ).scalar_one()
        assert succeeded == 3
        assert failed == 1
        claim_table = session.execute(text("SELECT to_regclass('public.claims')")).scalar_one()
        assert claim_table == "claims"
        source_job_id = session.execute(
            text("SELECT source_job_id FROM claim_readiness_reports WHERE claim_id = :claim_id"),
            {"claim_id": claim_id},
        ).scalar_one()
        assert str(source_job_id) == assessment_job_id
    engine.dispose()
