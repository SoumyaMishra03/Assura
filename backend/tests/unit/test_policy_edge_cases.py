"""Component 1 policy API and pipeline edge-case tests (fake adapters, no external services)."""

from __future__ import annotations

import hashlib
from uuid import UUID, uuid4

import pytest
from app.component1.policies.extraction import ExtractedPage, ExtractionResult
from app.component1.policies.intake import PolicyIntakeService
from app.component1.policies.models import (
    InsuranceProduct,
    PolicyDocument,
    RiderPolicy,
)
from app.component1.policies.repository import PolicyRepository
from app.shared.core.errors import StorageError
from app.shared.factory import create_app
from app.shared.jobs.base import PermanentJobError
from app.shared.providers.fakes import FakeStructuredLLMClient, FakeVoiceProvider
from fastapi.testclient import TestClient

from tests.conftest import (
    PDF_BYTES,
    RIDER_1,
    RIDER_2,
    MemoryStorage,
    StubExtractor,
    classification_for_pages,
    default_summary_response,
    seed_products,
    seed_rider,
)


def _upload(
    client,
    *,
    rider_id=RIDER_1,
    header=None,
    content=PDF_BYTES,
    filename="policy.pdf",
    mime="application/pdf",
    extra_data=None,
):
    data = {"rider_id": str(rider_id)}
    if extra_data:
        data.update(extra_data)
    headers = {"X-Rider-Id": str(header or rider_id)}
    return client.post(
        "/api/v1/policies/documents",
        headers=headers,
        data=data,
        files={"file": (filename, content, mime)},
    )


def _build_app(
    settings,
    session_factory,
    storage,
    extractor,
    *,
    llm_client=None,
):
    llm_client = llm_client or FakeStructuredLLMClient(
        responses={
            "policy_page_classification": classification_for_pages(),
            "policy_summary": default_summary_response(),
        }
    )
    return create_app(
        settings,
        session_factory=session_factory,
        storage=storage,
        extractor=extractor,
        llm_client=llm_client,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )


def test_upload_missing_multipart_fields_returns_validation_envelope(client):
    no_file = client.post(
        "/api/v1/policies/documents",
        headers={"X-Rider-Id": str(RIDER_1)},
        data={"rider_id": str(RIDER_1)},
    )
    assert no_file.status_code == 422
    assert no_file.json()["error"]["code"] == "validation_error"

    no_rider = client.post(
        "/api/v1/policies/documents",
        headers={"X-Rider-Id": str(RIDER_1)},
        files={"file": ("policy.pdf", PDF_BYTES, "application/pdf")},
    )
    assert no_rider.status_code == 422
    assert no_rider.json()["error"]["code"] == "validation_error"


def test_upload_rejects_empty_fake_docx_and_oversized_files(client):
    empty = _upload(client, content=b"")
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_file"

    fake_docx = _upload(
        client,
        filename="policy.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content=b"PK\x03\x04not-a-real-zip",
    )
    assert fake_docx.status_code == 422
    assert fake_docx.json()["error"]["code"] == "file_signature_mismatch"

    oversized_content = PDF_BYTES + b"x" * (2 * 1024 * 1024)
    oversized = _upload(client, content=oversized_content)
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "file_too_large"


def test_upload_unknown_rider_and_foreign_policy_scope(client):
    unknown = uuid4()
    missing = _upload(client, rider_id=unknown, header=unknown)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "rider_not_found"

    other = _upload(client, rider_id=RIDER_2, header=RIDER_2)
    assert other.status_code == 202
    foreign_policy_id = other.json()["policy_id"]

    scoped = _upload(
        client,
        extra_data={"policy_id": str(foreign_policy_id)},
    )
    assert scoped.status_code == 404
    assert scoped.json()["error"]["code"] == "policy_not_found"


def test_upload_attaches_to_explicit_policy_and_documents_accumulate(client):
    first = _upload(client).json()
    second_content = PDF_BYTES + b"\n% second document"
    second = _upload(
        client,
        content=second_content,
        extra_data={"policy_id": first["policy_id"], "document_name": "Second document"},
    )
    assert second.status_code == 202
    second_body = second.json()
    assert second_body["policy_id"] == first["policy_id"]
    assert second_body["document_id"] != first["document_id"]
    assert second_body["status"] == "classified"

    detail = client.get(
        f"/api/v1/policies/{first['policy_id']}",
        headers={"X-Rider-Id": str(RIDER_1)},
    ).json()
    assert len(detail["documents"]) == 2
    assert len(detail["clauses"]) == 6
    assert all(doc["status"] == "classified" for doc in detail["documents"])
    status = {row["category"]: row for row in detail["category_status"]}
    assert status["coverage"]["clause_count"] == 2
    assert status["claim_conditions"]["clause_count"] == 2

    listing = client.get(
        f"/api/v1/riders/{RIDER_1}/policies", headers={"X-Rider-Id": str(RIDER_1)}
    ).json()
    assert listing["total"] == 1
    assert listing["items"][0]["document_count"] == 2
    assert listing["items"][0]["clause_count"] == 6


def test_upload_groups_documents_by_policy_identity_without_explicit_policy_id(client):
    first = _upload(client, content=PDF_BYTES).json()
    second = _upload(client, content=PDF_BYTES + b"\n% second").json()
    assert second["policy_id"] == first["policy_id"]

    listing = client.get(
        f"/api/v1/riders/{RIDER_1}/policies", headers={"X-Rider-Id": str(RIDER_1)}
    ).json()
    assert listing["total"] == 1
    assert listing["items"][0]["document_count"] == 2


def test_upload_sanitises_filename_and_document_name(client):
    uploaded = _upload(
        client,
        filename=r"C:\Users\evil\notes\..\policy.pdf",
        mime="application/pdf; charset=binary",
        extra_data={"document_name": "  My   Policy \n Name  ", "rider_name": "Ignored"},
    )
    assert uploaded.status_code == 202
    document_id = uploaded.json()["document_id"]
    status = client.get(
        f"/api/v1/policies/documents/{document_id}",
        headers={"X-Rider-Id": str(RIDER_1)},
    ).json()
    assert status["document_name"] == "My Policy Name"
    assert status["original_filename"] == "policy.pdf"


def test_retry_scope_missing_document_and_processing_conflict(client, session):
    uploaded = _upload(client).json()
    document_id = uploaded["document_id"]

    other_rider = client.post(
        f"/api/v1/policies/documents/{document_id}/retry",
        headers={"X-Rider-Id": str(RIDER_2)},
    )
    assert other_rider.status_code == 404
    assert other_rider.json()["error"]["code"] == "document_not_found"

    missing = client.post(
        f"/api/v1/policies/documents/{uuid4()}/retry",
        headers={"X-Rider-Id": str(RIDER_1)},
    )
    assert missing.status_code == 404

    document = session.get(PolicyDocument, UUID(document_id))
    assert document is not None
    document.document_status = "extracting"
    session.commit()

    processing = client.post(
        f"/api/v1/policies/documents/{document_id}/retry",
        headers={"X-Rider-Id": str(RIDER_1)},
    )
    assert processing.status_code == 409
    assert processing.json()["error"]["code"] == "document_processing"


def test_unidentified_document_creates_pending_policy_and_can_be_corrected(
    settings, session_factory, memory_storage, session
):
    seed_rider(session)
    seed_products(session)
    page_text = (
        "This document describes general delivery rider protection wording "
        "with no labelled identity fields on the page."
    )
    extractor = StubExtractor(
        result=ExtractionResult(
            detected_format="pdf",
            pages=[ExtractedPage(page_number=1, text=page_text, method="native_pdf")],
        )
    )
    fake = FakeStructuredLLMClient(
        responses={
            "policy_page_classification": {
                "clauses": [
                    {
                        "category": "coverage",
                        "original_text": "general delivery rider protection wording",
                        "simplified_explanation": "General delivery rider protection wording.",
                    }
                ]
            },
            "policy_summary": default_summary_response(),
        }
    )
    app = _build_app(settings, session_factory, memory_storage, extractor, llm_client=fake)
    headers = {"X-Rider-Id": str(RIDER_1)}
    with TestClient(app) as client:
        uploaded = _upload(client)
        assert uploaded.status_code == 202
        body = uploaded.json()
        assert body["status"] == "classified"
        policy_id = body["policy_id"]

        detail = client.get(f"/api/v1/policies/{policy_id}", headers=headers).json()
        assert detail["policy_number"].startswith("PENDING-")
        assert detail["insurer_name"] == "Unknown Insurer"
        assert detail["policy_name"] == "Uploaded Policy - Classification Pending"
        assert detail["policyholder_name"] == "Arjun Kumar"
        assert detail["status"] == "pending_review"
        status_map = {row["category"]: row for row in detail["category_status"]}
        assert status_map["coverage"]["found_in_documents"] is True
        assert status_map["exclusions"]["found_in_documents"] is False
        assert status_map["exclusions"]["status_note"] == "Not found in provided documents"

        corrected = client.patch(
            f"/api/v1/policies/{policy_id}",
            headers=headers,
            json={
                "policy_number": "corrected-001",
                "insurer_name": "Correct Insurer",
                "policy_name": "Correct Plan",
                "status": "active",
            },
        )
        assert corrected.status_code == 200
        assert corrected.json()["policy_number"] == "CORRECTED-001"
        assert corrected.json()["status"] == "active"


def test_invalid_extraction_method_marks_document_failed(
    settings, session_factory, memory_storage, session
):
    seed_rider(session)
    seed_products(session)
    extractor = StubExtractor(
        result=ExtractionResult(
            detected_format="pdf",
            pages=[
                ExtractedPage(
                    page_number=1,
                    text="Enough page text for processing but method is unknown.",
                    method="mystery_scanner",
                )
            ],
        )
    )
    app = _build_app(settings, session_factory, memory_storage, extractor)
    with TestClient(app) as client:
        body = _upload(client).json()
        assert body["status"] == "failed"
        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        ).json()
        assert status["processing_error"] == "Unsupported extraction method reported."
        assert status["policy_id"] is None


def test_unexpected_extractor_error_is_sanitised_and_captured(
    settings, session_factory, memory_storage, session
):
    seed_rider(session)
    seed_products(session)
    extractor = StubExtractor(error=RuntimeError("SECRET-INTERNAL-TOKEN"))
    app = _build_app(settings, session_factory, memory_storage, extractor)
    with TestClient(app) as client:
        response = _upload(client)
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "failed"
        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        )
        assert status.json()["processing_error"] == "Unexpected processing error."
        assert "SECRET-INTERNAL-TOKEN" not in status.text
        assert app.state.job_queue.failures == [("process_policy_document", "RuntimeError")]


def test_low_confidence_page_is_skipped_during_classification(
    settings, session_factory, memory_storage, session
):
    seed_rider(session)
    seed_products(session)
    clause_text = (
        "Accidental injury during an eligible delivery shift may be covered up "
        "to the schedule limit."
    )
    valid_page = (
        "Policy Number: SKIP-001\n"
        "Insurer: Demo Insurer\n"
        "Policy Name: Rider Accident Basic\n"
        f"{clause_text}"
    )
    extractor = StubExtractor(
        result=ExtractionResult(
            detected_format="pdf",
            pages=[
                ExtractedPage(
                    page_number=1,
                    text="Low confidence OCR page that should not be classified.",
                    method="ocr",
                    confidence=0.2,
                ),
                ExtractedPage(page_number=2, text=valid_page, method="native_pdf"),
            ],
        )
    )
    fake = FakeStructuredLLMClient(
        responses={
            "policy_page_classification": {
                "clauses": [
                    {
                        "category": "coverage",
                        "original_text": clause_text,
                        "simplified_explanation": "Accident cover may apply on eligible shifts.",
                    }
                ]
            },
            "policy_summary": default_summary_response(),
        }
    )
    app = _build_app(settings, session_factory, memory_storage, extractor, llm_client=fake)
    headers = {"X-Rider-Id": str(RIDER_1)}
    with TestClient(app) as client:
        body = _upload(client).json()
        assert body["status"] == "classified"

        classification_payloads = [
            payload for task, payload in fake.calls if task == "policy_page_classification"
        ]
        assert [payload["page_number"] for payload in classification_payloads] == [2]

        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}", headers=headers
        ).json()
        assert status["page_count"] == 2
        assert status["extraction_methods"] == ["native_pdf", "ocr"]

        detail = client.get(f"/api/v1/policies/{body['policy_id']}", headers=headers).json()
        assert len(detail["clauses"]) == 1
        assert detail["clauses"][0]["source"]["page_number"] == 2
        assert detail["clauses"][0]["source"]["extraction_method"] == "native_pdf"


def test_processing_is_idempotent_for_classified_and_missing_documents(client, app):
    uploaded = _upload(client).json()
    document_id = UUID(uploaded["document_id"])
    service = app.state.policy_processing_service

    service.process_document(document_id)
    status = client.get(
        f"/api/v1/policies/documents/{document_id}",
        headers={"X-Rider-Id": str(RIDER_1)},
    ).json()
    assert status["processing_attempts"] == 1
    assert status["status"] == "classified"

    with pytest.raises(PermanentJobError) as exc_info:
        service.process_document(uuid4())
    assert str(exc_info.value) == "document_not_found"

    handler = service.job_handler()
    with pytest.raises(PermanentJobError):
        handler({"document_id": str(uuid4())})


def test_list_policies_pagination_validation_and_empty_list(client, session):
    headers = {"X-Rider-Id": str(RIDER_1)}
    empty = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["total"] == 0
    assert empty.json()["items"] == []

    session.add_all(
        [
            RiderPolicy(
                rider_id=RIDER_1,
                policy_number="LIST-001",
                insurer_name="Demo Insurer",
                policy_name="Policy One",
                policyholder_name="Arjun Kumar",
                status="active",
            ),
            RiderPolicy(
                rider_id=RIDER_1,
                policy_number="LIST-002",
                insurer_name="Demo Insurer",
                policy_name="Policy Two",
                policyholder_name="Arjun Kumar",
                status="pending_review",
            ),
        ]
    )
    session.commit()

    first_page = client.get(
        f"/api/v1/riders/{RIDER_1}/policies?limit=1&offset=0", headers=headers
    ).json()
    assert first_page["total"] == 2
    assert first_page["limit"] == 1
    assert first_page["offset"] == 0
    assert len(first_page["items"]) == 1
    assert len(first_page["items"][0]["category_coverage"]) == 9
    assert first_page["items"][0]["categories_found"] == 0

    second_page = client.get(
        f"/api/v1/riders/{RIDER_1}/policies?limit=1&offset=1", headers=headers
    ).json()
    assert len(second_page["items"]) == 1
    assert second_page["items"][0]["policy_id"] != first_page["items"][0]["policy_id"]

    beyond = client.get(
        f"/api/v1/riders/{RIDER_1}/policies?limit=1&offset=10", headers=headers
    ).json()
    assert beyond["total"] == 2
    assert beyond["items"] == []

    for query in ("limit=0", "limit=101", "offset=-1"):
        invalid = client.get(f"/api/v1/riders/{RIDER_1}/policies?{query}", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


def test_policy_identity_patch_conflicts_noops_and_rollback(client, session):
    uploaded = _upload(client).json()
    policy_id = uploaded["policy_id"]
    headers = {"X-Rider-Id": str(RIDER_1)}

    session.add(
        RiderPolicy(
            rider_id=RIDER_1,
            policy_number="OTHER-1",
            insurer_name="Demo Insurer",
            policy_name="Other Policy",
            policyholder_name="Arjun Kumar",
            status="active",
        )
    )
    session.commit()

    duplicate = client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=headers,
        json={"policy_number": " other-1 "},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "policy_number_conflict"

    spaced = client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=headers,
        json={"policy_number": "INVALID NUMBER"},
    )
    assert spaced.status_code == 422
    assert "INVALID NUMBER" not in spaced.text

    unknown = client.patch(f"/api/v1/policies/{policy_id}", headers=headers, json={"nope": "value"})
    assert unknown.status_code == 422

    valid_dates = client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=headers,
        json={"start_date": "2026-01-01", "end_date": "2026-01-01"},
    )
    assert valid_dates.status_code == 200
    assert valid_dates.json()["start_date"] == "2026-01-01"

    bad_dates = client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=headers,
        json={"start_date": "2026-02-01", "end_date": "2026-01-01"},
    )
    assert bad_dates.status_code == 409
    assert bad_dates.json()["error"]["code"] == "invalid_policy_dates"

    unchanged = client.get(f"/api/v1/policies/{policy_id}", headers=headers).json()
    assert unchanged["start_date"] == "2026-01-01"
    assert unchanged["end_date"] == "2026-01-01"

    null_clear = client.patch(
        f"/api/v1/policies/{policy_id}", headers=headers, json={"start_date": None}
    )
    assert null_clear.status_code == 200
    assert null_clear.json()["start_date"] is None
    assert null_clear.json()["end_date"] == "2026-01-01"


def test_behavior_profile_defaults_boundaries_and_unknown_rider(client):
    headers = {"X-Rider-Id": str(RIDER_1)}
    payload = {
        "observation_days": 3650,
        "average_shift_hours": 24,
        "night_shift_pct": 100,
        "rainy_shift_pct": 0,
        "high_risk_area_shift_pct": 100,
        "monthly_bandh_exposure": 31,
    }
    saved = client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers, json=payload)
    assert saved.status_code == 200
    body = saved.json()
    assert body["profile_source"] == "rider_reported"
    assert body["night_shift_pct"] == 100.0
    assert body["updated_at"]

    updated = client.put(
        f"/api/v1/riders/{RIDER_1}/behavior",
        headers=headers,
        json={**payload, "night_shift_pct": 5, "profile_source": "partner_platform"},
    )
    assert updated.status_code == 200
    assert updated.json()["night_shift_pct"] == 5.0
    assert updated.json()["profile_source"] == "partner_platform"

    for key, value in (
        ("average_shift_hours", 24.1),
        ("observation_days", 3651),
        ("monthly_bandh_exposure", 32),
        ("rainy_shift_pct", -1),
    ):
        invalid = client.put(
            f"/api/v1/riders/{RIDER_1}/behavior",
            headers=headers,
            json={**payload, key: value},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"

    unknown = uuid4()
    missing = client.get(f"/api/v1/riders/{unknown}/behavior", headers={"X-Rider-Id": str(unknown)})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "rider_not_found"


def test_intake_storage_and_queue_failures_clean_up(settings, session):
    seed_rider(session)
    queue_calls: list[str] = []

    class RecordingQueue:
        def enqueue(self, session, job_type, payload, *, max_attempts=None):
            queue_calls.append(job_type)
            return uuid4()

        def drain(self) -> None:
            return None

    class FailingSaveStorage(MemoryStorage):
        def save(self, key, data, *, overwrite=False):
            raise StorageError("disk full", code="storage_write_failed")

    failing_storage = FailingSaveStorage()
    intake = PolicyIntakeService(settings=settings, storage=failing_storage, queue=RecordingQueue())
    with pytest.raises(StorageError):
        intake.upload(
            session,
            rider_id=RIDER_1,
            filename="policy.pdf",
            declared_mime="application/pdf",
            data=PDF_BYTES,
            document_name=None,
        )
    assert queue_calls == []
    assert session.query(PolicyDocument).count() == 0

    class FailingQueue:
        def enqueue(self, session, job_type, payload, *, max_attempts=None):
            raise RuntimeError("queue down")

        def drain(self) -> None:
            return None

    storage = MemoryStorage()
    intake = PolicyIntakeService(settings=settings, storage=storage, queue=FailingQueue())
    with pytest.raises(RuntimeError):
        intake.upload(
            session,
            rider_id=RIDER_1,
            filename="policy.pdf",
            declared_mime="application/pdf",
            data=PDF_BYTES,
            document_name=None,
        )
    assert storage.files == {}
    assert session.query(PolicyDocument).count() == 0


def test_intake_handles_duplicate_race_integrity_error(settings, session, monkeypatch):
    seed_rider(session)
    existing = PolicyDocument(
        rider_id=RIDER_1,
        document_name="Existing policy",
        original_filename="policy.pdf",
        detected_format="pdf",
        mime_type="application/pdf",
        storage_key="policies/existing.pdf",
        document_status="classified",
        content_sha256=hashlib.sha256(PDF_BYTES).hexdigest(),
        processing_attempts=1,
    )
    session.add(existing)
    session.commit()
    existing_id = existing.id

    real_find = PolicyRepository.find_document_by_content
    calls = {"count": 0}

    def fake_find(self, rider_id, content_sha256):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_find(self, rider_id, content_sha256)

    monkeypatch.setattr(PolicyRepository, "find_document_by_content", fake_find)

    class RecordingQueue:
        def __init__(self) -> None:
            self.enqueue_calls = 0
            self.drain_calls = 0

        def enqueue(self, session, job_type, payload, *, max_attempts=None):
            self.enqueue_calls += 1
            return uuid4()

        def drain(self) -> None:
            self.drain_calls += 1

    queue = RecordingQueue()
    storage = MemoryStorage()
    intake = PolicyIntakeService(settings=settings, storage=storage, queue=queue)
    result = intake.upload(
        session,
        rider_id=RIDER_1,
        filename="policy.pdf",
        declared_mime="application/pdf",
        data=PDF_BYTES,
        document_name=None,
    )
    assert result.duplicate is True
    assert result.document.id == existing_id
    assert calls["count"] == 2
    assert storage.files == {}
    assert queue.enqueue_calls == 1
    assert queue.drain_calls == 0


def test_unrelated_product_model_exists_and_products_not_required_for_upload(
    settings, session_factory, memory_storage, session
):
    # Upload must work even when the catalogue is empty (no product dependency).
    seed_rider(session)
    assert session.query(InsuranceProduct).count() == 0
    app = _build_app(settings, session_factory, memory_storage, StubExtractor())
    with TestClient(app) as client:
        response = _upload(client)
        assert response.status_code == 202
        assert response.json()["status"] == "classified"
