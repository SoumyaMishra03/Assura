"""Component 1 policy/document/behaviour API tests (fake extractor, no credentials)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from app.component1.policies.categories import CATEGORIES
from app.shared.core.errors import ExtractionError, ProviderError
from app.shared.deps import get_local_llm_client, get_text_translation_provider
from app.shared.factory import create_app
from app.shared.providers.fakes import FakeStructuredLLMClient, FakeVoiceProvider
from app.shared.providers.translation import TranslationResult

from tests.conftest import (
    PDF_BYTES,
    RIDER_1,
    RIDER_2,
    StubExtractor,
    classification_for_pages,
    default_summary_response,
)


class FakeBehaviorTranslator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self,
        text: str,
        *,
        source_language_code: str,
        target_language_code: str,
    ) -> TranslationResult:
        self.calls.append((text, source_language_code, target_language_code))
        return TranslationResult(
            translated_text="I work eight hours each day.",
            source_language_code=source_language_code,
            target_language_code=target_language_code,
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


def test_upload_processes_document_and_returns_classified_status(client):
    response = _upload(client)
    assert response.status_code == 202
    body = response.json()
    assert body["document_id"]
    assert body["policy_id"]
    assert body["status"] == "classified"
    assert body["duplicate"] is False

    status = client.get(
        f"/api/v1/policies/documents/{body['document_id']}",
        headers={"X-Rider-Id": str(RIDER_1)},
    )
    assert status.status_code == 200
    status_body = status.json()
    assert status_body["page_count"] == 2
    assert status_body["extraction_methods"] == ["native_pdf"]
    assert status_body["processing_attempts"] == 1
    assert status_body["processing_error"] is None
    assert status_body["processing_completed_at"] is not None


def test_duplicate_upload_is_idempotent(client):
    first = _upload(client)
    assert first.status_code == 202
    second = _upload(client)
    assert second.status_code == 200
    body = second.json()
    assert body["duplicate"] is True
    assert body["document_id"] == first.json()["document_id"]
    assert body["status"] == "classified"


def test_policy_detail_exposes_all_nine_categories_and_sources(client):
    upload = _upload(client).json()
    policy_id = upload["policy_id"]
    doc_id = upload["document_id"]
    detail = client.get(f"/api/v1/policies/{policy_id}", headers={"X-Rider-Id": str(RIDER_1)})
    assert detail.status_code == 200
    body = detail.json()

    assert body["policy_number"] == "DEMO-POL-001"
    assert body["insurer_name"] == "Demo General Insurance"
    assert body["policyholder_name"] == "Arjun Kumar"
    assert body["policy_name"] == "Rider Accident Basic"
    assert body["status"] == "active"

    status_by_cat = {row["category"]: row for row in body["category_status"]}
    assert list(status_by_cat) == list(CATEGORIES)
    assert status_by_cat["coverage"]["found_in_documents"] is True
    assert status_by_cat["exclusions"]["found_in_documents"] is True
    assert status_by_cat["claim_conditions"]["found_in_documents"] is True
    assert status_by_cat["coverage_limits"]["found_in_documents"] is False
    assert status_by_cat["coverage_limits"]["status_note"] == "Not found in provided documents"
    assert status_by_cat["coverage_limits"]["label"] == "Coverage limits"

    assert len(body["clauses"]) == 3
    coverage = next(c for c in body["clauses"] if c["category"] == "coverage")
    assert coverage["original_text"] == (
        "Accidental injury during an eligible delivery shift may be covered up "
        "to the schedule limit."
    )
    assert coverage["source"]["document_id"] == doc_id
    assert coverage["source"]["document_name"] == "policy.pdf"
    assert coverage["source"]["page_number"] == 1
    assert coverage["source"]["extraction_method"] == "native_pdf"

    condition = next(c for c in body["clauses"] if c["category"] == "claim_conditions")
    assert condition["source"]["page_number"] == 2

    assert body["summary"]["model_provider"] == "fake"
    assert body["summary"]["summary_text"]
    assert "not legal or insurance advice" in body["summary"]["disclaimer"].lower()
    assert "not mean" in body["disclaimer"].lower()
    assert body["disclaimer"].count("Not found in provided documents") >= 1


def test_policy_list_for_rider(client):
    upload = _upload(client).json()
    listing = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers={"X-Rider-Id": str(RIDER_1)})
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["policy_id"] == upload["policy_id"]
    assert item["categories_total"] == 9
    assert item["categories_found"] == 3
    assert item["clause_count"] == 3
    assert set(item["category_coverage"]) == set(CATEGORIES)
    assert item["summary_preview"]


def test_riders_cannot_access_other_riders_resources(client):
    upload = _upload(client).json()
    other_headers = {"X-Rider-Id": str(RIDER_2)}

    doc = client.get(f"/api/v1/policies/documents/{upload['document_id']}", headers=other_headers)
    assert doc.status_code == 404
    assert doc.json()["error"]["code"] == "document_not_found"

    policy = client.get(f"/api/v1/policies/{upload['policy_id']}", headers=other_headers)
    assert policy.status_code == 404
    assert policy.json()["error"]["code"] == "policy_not_found"

    patch = client.patch(
        f"/api/v1/policies/{upload['policy_id']}",
        headers=other_headers,
        json={"policy_number": "HACKED-1"},
    )
    assert patch.status_code == 404

    mismatch = client.get(f"/api/v1/riders/{RIDER_1}/policies", headers=other_headers)
    assert mismatch.status_code == 403
    assert mismatch.json()["error"]["code"] == "rider_scope_mismatch"

    upload_mismatch = _upload(client, rider_id=RIDER_1, header=RIDER_2)
    assert upload_mismatch.status_code == 403


def test_missing_or_invalid_rider_header_is_an_error_envelope(client):
    missing = client.get(f"/api/v1/policies/{uuid4()}")
    assert missing.status_code == 400
    envelope = missing.json()["error"]
    assert envelope["code"] == "rider_id_required"
    assert envelope["request_id"]

    invalid = client.get(f"/api/v1/policies/{uuid4()}", headers={"X-Rider-Id": "not-a-uuid"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_rider_id"


def test_upload_rejects_wrong_type_and_size(client):
    wrong_ext = _upload(client, filename="policy.txt", mime="text/plain", content=b"hello")
    assert wrong_ext.status_code == 422
    assert wrong_ext.json()["error"]["code"] == "unsupported_file_type"

    mismatch = _upload(client, filename="policy.pdf", mime="image/png")
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "mime_signature_mismatch"

    bad_signature = _upload(client, content=b"definitely not pdf")
    assert bad_signature.status_code == 422
    assert bad_signature.json()["error"]["code"] == "file_signature_mismatch"


def test_policy_identity_correction(client):
    upload = _upload(client).json()
    patched = client.patch(
        f"/api/v1/policies/{upload['policy_id']}",
        headers={"X-Rider-Id": str(RIDER_1)},
        json={"policy_number": "corrected-001", "policyholder_name": "Arjun K."},
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["policy_number"] == "CORRECTED-001"
    assert body["policyholder_name"] == "Arjun K."

    bad_dates = client.patch(
        f"/api/v1/policies/{upload['policy_id']}",
        headers={"X-Rider-Id": str(RIDER_1)},
        json={"start_date": "2026-02-01", "end_date": "2026-01-01"},
    )
    assert bad_dates.status_code == 409


def test_behavior_profile_put_and_get(client):
    headers = {"X-Rider-Id": str(RIDER_1)}
    missing = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)
    assert missing.status_code == 404

    payload = {
        "observation_days": 30,
        "average_shift_hours": 8.5,
        "night_shift_pct": 35,
        "rainy_shift_pct": 40,
        "high_risk_area_shift_pct": 20,
        "monthly_bandh_exposure": 2,
        "profile_source": "rider_reported",
    }
    saved = client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers, json=payload)
    assert saved.status_code == 200
    assert saved.json()["profile_source"] == "rider_reported"
    assert saved.json()["data_notice"]

    fetched = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["night_shift_pct"] == 35

    invalid = client.put(
        f"/api/v1/riders/{RIDER_1}/behavior",
        headers=headers,
        json={**payload, "night_shift_pct": 180, "extra_field": "nope"},
    )
    assert invalid.status_code == 422
    body = invalid.json()
    assert body["error"]["code"] == "validation_error"
    assert "180" not in invalid.text
    assert "nope" not in invalid.text

    mismatch = client.put(
        f"/api/v1/riders/{RIDER_1}/behavior",
        headers={"X-Rider-Id": str(RIDER_2)},
        json=payload,
    )
    assert mismatch.status_code == 403


def test_behavior_voice_draft_is_not_persisted(client):
    headers = {"X-Rider-Id": str(RIDER_1)}
    translator = FakeBehaviorTranslator()
    llm = FakeStructuredLLMClient(
        responses={
            "behavior_profile_voice_extraction": {
                "observation_days": 30,
                "average_shift_hours": 8,
                "night_shift_pct": None,
                "rainy_shift_pct": 20,
                "high_risk_area_shift_pct": None,
                "monthly_bandh_exposure": 2,
            }
        }
    )
    client.app.dependency_overrides[get_text_translation_provider] = lambda: translator
    client.app.dependency_overrides[get_local_llm_client] = lambda: llm

    before = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)
    response = client.post(
        f"/api/v1/riders/{RIDER_1}/behavior-drafts",
        headers=headers,
        json={
            "transcript": "मैं रोज़ आठ घंटे काम करता हूँ।",
            "language_code": "hi-IN",
        },
    )
    after = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=headers)

    assert before.status_code == 404
    assert response.status_code == 200
    assert response.json() == {
        "observation_days": 30,
        "average_shift_hours": 8,
        "night_shift_pct": None,
        "rainy_shift_pct": 20,
        "high_risk_area_shift_pct": None,
        "monthly_bandh_exposure": 2,
        "missing_fields": ["night_shift_pct", "high_risk_area_shift_pct"],
    }
    assert after.status_code == 404
    assert translator.calls == [("मैं रोज़ आठ घंटे काम करता हूँ।", "hi-IN", "en-IN")]
    assert llm.calls[0][1]["transcript"] == "I work eight hours each day."


def test_behavior_voice_draft_enforces_rider_scope_and_locale(client):
    translator = FakeBehaviorTranslator()
    llm = FakeStructuredLLMClient(default={})
    client.app.dependency_overrides[get_text_translation_provider] = lambda: translator
    client.app.dependency_overrides[get_local_llm_client] = lambda: llm

    mismatch = client.post(
        f"/api/v1/riders/{RIDER_1}/behavior-drafts",
        headers={"X-Rider-Id": str(RIDER_2)},
        json={"transcript": "I work eight hours.", "language_code": "en-IN"},
    )
    unsupported = client.post(
        f"/api/v1/riders/{RIDER_1}/behavior-drafts",
        headers={"X-Rider-Id": str(RIDER_1)},
        json={"transcript": "I work eight hours.", "language_code": "fr-FR"},
    )
    blank_transcript = client.post(
        f"/api/v1/riders/{RIDER_1}/behavior-drafts",
        headers={"X-Rider-Id": str(RIDER_1)},
        json={"transcript": "   ", "language_code": "en-IN"},
    )
    oversized_transcript = client.post(
        f"/api/v1/riders/{RIDER_1}/behavior-drafts",
        headers={"X-Rider-Id": str(RIDER_1)},
        json={"transcript": "a" * 2001, "language_code": "en-IN"},
    )

    assert mismatch.status_code == 403
    assert mismatch.json()["error"]["code"] == "rider_scope_mismatch"
    assert unsupported.status_code == 422
    assert unsupported.json()["error"]["code"] == "unsupported_speech_language"
    assert blank_transcript.status_code == 422
    assert oversized_transcript.status_code == 422
    assert translator.calls == []
    assert llm.calls == []


def test_behavior_voice_draft_route_is_documented(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/riders/{rider_id}/behavior-drafts" in response.json()["paths"]


def test_failed_document_can_be_retried(
    settings, session_factory, fake_llm, memory_storage, session
):
    from tests.conftest import seed_products, seed_rider

    seed_rider(session)
    seed_products(session)
    failing_extractor = StubExtractor(error=ExtractionError("Could not read the PDF document."))
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=failing_extractor,
        llm_client=fake_llm,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        uploaded = _upload(client)
        assert uploaded.status_code == 202
        body = uploaded.json()
        assert body["status"] == "failed"

        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        )
        status_body = status.json()
        assert status_body["processing_error"] == "Could not read the PDF document."

        failing_extractor.error = None
        retried = client.post(
            f"/api/v1/policies/documents/{body['document_id']}/retry",
            headers={"X-Rider-Id": str(RIDER_1)},
        )
        assert retried.status_code == 200
        assert retried.json()["status"] == "classified"

        already = client.post(
            f"/api/v1/policies/documents/{body['document_id']}/retry",
            headers={"X-Rider-Id": str(RIDER_1)},
        )
        assert already.status_code == 409
        assert already.json()["error"]["code"] == "document_already_classified"


def test_summary_falls_back_when_llm_fails(settings, session_factory, memory_storage, session):
    from tests.conftest import seed_products, seed_rider

    seed_rider(session)
    seed_products(session)

    def _fail_summary(_payload):
        raise ProviderError("LLM provider is unavailable.")

    fake = FakeStructuredLLMClient(
        responses={
            "policy_page_classification": classification_for_pages(),
            "policy_summary": _fail_summary,
        }
    )
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=StubExtractor(),
        llm_client=fake,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        upload = _upload(client)
        assert upload.status_code == 202
        body = upload.json()
        assert body["status"] == "classified"
        detail = client.get(
            f"/api/v1/policies/{body['policy_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        ).json()
        summary = detail["summary"]
        assert summary["model_provider"] == "deterministic_fallback"
        assert "not found in the provided documents" in summary["summary_text"].lower()
        assert "does not prove" in summary["summary_text"].lower()


def test_llm_hallucinated_clause_is_not_persisted(
    settings, session_factory, memory_storage, session
):
    from tests.conftest import seed_products, seed_rider

    seed_rider(session)
    seed_products(session)

    def _response(payload):
        if payload["page_number"] == 1:
            return {
                "clauses": [
                    {
                        "category": "coverage",
                        "original_text": "Accidental injury during an eligible delivery shift",
                        "simplified_explanation": "Covers accidental injury on eligible shifts.",
                    },
                    {
                        "category": "coverage_limits",
                        "original_text": "Maximum payout is INR 9,99,999.",
                        "simplified_explanation": "The limit is 9,99,999.",
                    },
                ]
            }
        return {"clauses": []}

    fake = FakeStructuredLLMClient(
        responses={
            "policy_page_classification": _response,
            "policy_summary": default_summary_response(),
        }
    )
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=StubExtractor(),
        llm_client=fake,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        body = _upload(client).json()
        detail = client.get(
            f"/api/v1/policies/{body['policy_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        ).json()
        assert [c["category"] for c in detail["clauses"]] == ["coverage"]
        status = {r["category"]: r for r in detail["category_status"]}
        assert status["coverage_limits"]["found_in_documents"] is False


def test_retryable_provider_error_marks_document_failed(
    settings, session_factory, memory_storage, session
):
    from tests.conftest import seed_products, seed_rider

    seed_rider(session)
    seed_products(session)
    fake = FakeStructuredLLMClient(
        responses={"policy_page_classification": {}, "policy_summary": default_summary_response()},
        errors=[ProviderError("LLM provider is temporarily unavailable.")],
    )
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=StubExtractor(),
        llm_client=fake,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        body = _upload(client).json()
        assert body["status"] == "failed"
        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}",
            headers={"X-Rider-Id": str(RIDER_1)},
        ).json()
        assert status["processing_error"] == "LLM provider is temporarily unavailable."


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
def test_health_endpoints(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
