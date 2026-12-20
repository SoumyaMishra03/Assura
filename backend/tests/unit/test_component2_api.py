"""Component 2 API tests using injected provider, storage, and policy fakes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID

import pytest
from app.component1.policies.models import RiderPolicy
from app.component2.models import (
    Claim,
    ClaimEvent,
    ClaimEvidence,
    ClaimPolicyAssessment,
    ClaimReadinessReport,
)
from app.component2.policy_context import (
    PolicyCategoryContext,
    PolicyClauseContext,
    PolicyContext,
)
from app.shared.core.errors import ProviderError
from app.shared.factory import create_app
from app.shared.providers.fakes import FakeStructuredLLMClient, FakeVoiceProvider
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import (
    PDF_BYTES,
    PNG_BYTES,
    PRODUCT_ACC,
    RIDER_1,
    RIDER_2,
    MemoryStorage,
    StubExtractor,
    seed_products,
    seed_rider,
)

POLICY_ID = UUID("30000000-0000-4000-8000-000000000001")
COVERAGE_CLAUSE_ID = UUID("40000000-0000-4000-8000-000000000001")
REQUIRED_DOC_CLAUSE_ID = UUID("40000000-0000-4000-8000-000000000002")
DOCUMENT_ID = UUID("50000000-0000-4000-8000-000000000001")
HEADERS = {"X-Rider-Id": str(RIDER_1)}

INTAKE_PROFILE = {
    "incident_type": "accident",
    "incident_summary": "The rider slipped during a delivery shift and injured a wrist.",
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
}


@dataclass
class FakePolicyContextReader:
    policies: list[PolicyContext]

    def get_rider_policies(self, rider_id: UUID) -> list[PolicyContext]:
        return list(self.policies)


@pytest.fixture
def claims_api(settings, session_factory, memory_storage: MemoryStorage):
    def _matching_response(payload: dict) -> dict:
        assessments = []
        for policy in payload["policies"]:
            clause_by_category = {
                clause["category"]: clause["clause_id"] for clause in policy["clauses"]
            }
            supporting = (
                [clause_by_category["coverage"]] if "coverage" in clause_by_category else []
            )
            required = (
                [
                    {
                        "evidence_type": "medical_bill",
                        "clause_id": clause_by_category["required_documents"],
                        "rationale": "The cited document list names medical records.",
                    }
                ]
                if "required_documents" in clause_by_category
                else []
            )
            assessments.append(
                {
                    "policy_id": policy["policy_id"],
                    "outcome": "potential_match",
                    "rationale": "The supplied wording may be relevant; verify all conditions.",
                    "supporting_clause_ids": supporting,
                    "weakening_clause_ids": [],
                    "required_evidence": required,
                }
            )
        return {"assessments": assessments}

    llm_client = FakeStructuredLLMClient(
        responses={
            "claim_intake": INTAKE_PROFILE,
            "claim_policy_matching": _matching_response,
            "claim_readiness_synthesis": {
                "report_text": (
                    "Review the supplied policy citations and missing information. "
                    "This is not a coverage decision or approval estimate."
                )
            },
        }
    )
    voice = FakeVoiceProvider(transcript="I slipped during a delivery shift.")
    policies: list[PolicyContext] = []
    app = create_app(
        settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=StubExtractor(),
        llm_client=llm_client,
        voice_provider=voice,
        policy_context_reader_factory=lambda _session: FakePolicyContextReader(policies),
        inline_jobs=True,
        run_worker=False,
    )
    with session_factory() as session:
        seed_rider(session)
        seed_rider(
            session,
            rider_id=RIDER_2,
            full_name="Meera Das",
            phone="+91-90000-00002",
        )
        seed_products(session)
    with TestClient(app) as client:
        yield {
            "client": client,
            "llm_client": llm_client,
            "voice": voice,
            "policies": policies,
            "session_factory": session_factory,
            "storage": memory_storage,
        }


def _intake(api, *, key: str = "intake-1") -> dict:
    response = api["client"].post(
        "/api/v1/claims/intake",
        headers={**HEADERS, "Idempotency-Key": key},
        json={
            "description": "Rider slipped on a delivery shift and hurt their wrist.",
            "source_channel": "text",
            "language_code": "en-IN",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _seed_policy(api, *, rider_id: UUID = RIDER_1) -> PolicyContext:
    with api["session_factory"]() as session:
        session.add(
            RiderPolicy(
                id=POLICY_ID,
                rider_id=rider_id,
                product_id=PRODUCT_ACC,
                policy_number=f"DEMO-{rider_id.hex[:6]}",
                insurer_name="Demo General Insurance",
                policy_name="Rider Accident Basic",
                policyholder_name="Demo Rider",
                status="active",
                start_date=date(2025, 1, 1),
                end_date=date(2027, 1, 1),
            )
        )
        session.commit()

    context = PolicyContext(
        policy_id=POLICY_ID,
        rider_id=rider_id,
        insurer_name="Demo General Insurance",
        policy_name="Rider Accident Basic",
        policy_number=f"DEMO-{rider_id.hex[:6]}",
        status="active",
        start_date=date(2025, 1, 1),
        end_date=date(2027, 1, 1),
        categories=(
            PolicyCategoryContext("coverage", True, "Found in provided documents"),
            PolicyCategoryContext("required_documents", True, "Found in provided documents"),
        ),
        clauses=(
            PolicyClauseContext(
                clause_id=COVERAGE_CLAUSE_ID,
                category="coverage",
                original_text=(
                    "Accidental injury during an eligible delivery shift may be covered."
                ),
                simplified_explanation="Accidental injury may be covered during eligible shifts.",
                document_id=DOCUMENT_ID,
                document_name="sample-policy.pdf",
                page_number=3,
                extraction_method="native_pdf",
                extraction_confidence=0.98,
            ),
            PolicyClauseContext(
                clause_id=REQUIRED_DOC_CLAUSE_ID,
                category="required_documents",
                original_text="Medical bills and shift records should be provided.",
                simplified_explanation="Provide medical bills and shift records.",
                document_id=DOCUMENT_ID,
                document_name="sample-policy.pdf",
                page_number=7,
                extraction_method="ocr",
                extraction_confidence=0.81,
            ),
        ),
    )
    api["policies"].append(context)
    return context


def _upload_evidence(
    api,
    claim_id: str,
    *,
    evidence_type: str,
    content=PDF_BYTES,
    filename="proof.pdf",
):
    return api["client"].post(
        f"/api/v1/claims/{claim_id}/evidence",
        headers=HEADERS,
        data={"evidence_type": evidence_type},
        files={
            "file": (
                filename,
                content,
                "application/pdf" if content.startswith(b"%PDF") else "image/png",
            )
        },
    )


def test_text_intake_is_rider_scoped_and_idempotent(claims_api):
    api = claims_api
    first = _intake(api)
    duplicate = api["client"].post(
        "/api/v1/claims/intake",
        headers={**HEADERS, "Idempotency-Key": "intake-1"},
        json={
            "description": "Rider slipped on a delivery shift and hurt their wrist.",
            "source_channel": "text",
            "language_code": "en-IN",
        },
    )
    changed_body = api["client"].post(
        "/api/v1/claims/intake",
        headers={**HEADERS, "Idempotency-Key": "intake-1"},
        json={"description": "Different incident details for the same key."},
    )

    assert first["status"] == "intake"
    assert first["profile"]["incident_type"] == "accident"
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["claim_id"] == first["claim_id"]
    assert changed_body.status_code == 409
    assert changed_body.json()["error"]["code"] == "idempotency_key_reused"
    assert [call[0] for call in api["llm_client"].calls].count("claim_intake") == 1

    other_rider = api["client"].get(
        f"/api/v1/claims/{first['claim_id']}",
        headers={"X-Rider-Id": str(RIDER_2)},
    )
    assert other_rider.status_code == 404
    assert other_rider.json()["error"]["code"] == "claim_not_found"


def test_voice_intake_persists_session_and_turns_without_logging_transcript(claims_api):
    api = claims_api
    audio = b"RIFFfake-audio-content"
    response = api["client"].post(
        "/api/v1/claims/intake/voice",
        headers={**HEADERS, "Idempotency-Key": "voice-intake-1"},
        data={"language_code": "en-IN"},
        files={"file": ("incident.wav", audio, "audio/wav")},
    )
    duplicate = api["client"].post(
        "/api/v1/claims/intake/voice",
        headers={**HEADERS, "Idempotency-Key": "voice-intake-1"},
        data={"language_code": "en-IN"},
        files={"file": ("incident.wav", audio, "audio/wav")},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_channel"] == "voice"
    assert body["voice_session_id"]
    assert duplicate.status_code == 200
    assert duplicate.json()["claim_id"] == body["claim_id"]
    assert len(api["voice"].transcribe_calls) == 1
    detail = api["client"].get(f"/api/v1/claims/{body['claim_id']}", headers=HEADERS)
    assert detail.status_code == 200
    assert detail.json()["rider_description"] == "I slipped during a delivery shift."

    with api["session_factory"]() as session:
        turns = session.scalars(
            select(ClaimEvent).where(ClaimEvent.claim_id == UUID(body["claim_id"]))
        ).all()
        claim = session.get(Claim, UUID(body["claim_id"]))
        assert claim is not None
        assert claim.voice_session_id == UUID(body["voice_session_id"])
        from app.shared.db.models import VoiceTurn

        voice_turns = session.scalars(
            select(VoiceTurn)
            .where(VoiceTurn.voice_session_id == claim.voice_session_id)
            .order_by(VoiceTurn.turn_number)
        ).all()
        assert [turn.speaker for turn in voice_turns] == ["rider", "assistant"]
        assert voice_turns[0].transcript == "I slipped during a delivery shift."
        assert len(turns) == 1

    log_contents = api["client"].app.state.settings.log_file_path.read_text(encoding="utf-8")
    assert "I slipped during a delivery shift." not in log_contents


def test_voice_provider_failure_does_not_create_claim(claims_api):
    api = claims_api
    api["voice"].errors.append(ProviderError("provider failed"))

    response = api["client"].post(
        "/api/v1/claims/intake/voice",
        headers={**HEADERS, "Idempotency-Key": "voice-failure-1"},
        data={"language_code": "en-IN"},
        files={"file": ("incident.wav", b"RIFFfake-audio-content", "audio/wav")},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    with api["session_factory"]() as session:
        assert session.scalar(select(func.count(Claim.id))) == 0


def test_low_confidence_voice_transcription_requires_retry(claims_api):
    api = claims_api
    api["voice"].confidence = 0.1

    response = api["client"].post(
        "/api/v1/claims/intake/voice",
        headers={**HEADERS, "Idempotency-Key": "voice-low-confidence-1"},
        data={"language_code": "en-IN"},
        files={"file": ("incident.wav", b"RIFFfake-audio-content", "audio/wav")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "transcription_confidence_too_low"
    with api["session_factory"]() as session:
        assert session.scalar(select(func.count(Claim.id))) == 0


def test_intake_provider_failure_does_not_create_claim(claims_api):
    api = claims_api
    api["llm_client"].errors.append(ProviderError("provider failed"))

    response = api["client"].post(
        "/api/v1/claims/intake",
        headers={**HEADERS, "Idempotency-Key": "provider-failure-1"},
        json={"description": "Rider slipped during a delivery shift."},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    with api["session_factory"]() as session:
        assert session.scalar(select(func.count(Claim.id))) == 0


def test_evidence_upload_is_private_and_deduplicated(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]

    first = _upload_evidence(api, claim_id, evidence_type="medical_bill")
    duplicate = _upload_evidence(
        api,
        claim_id,
        evidence_type="medical_bill",
        filename="renamed-proof.pdf",
    )

    assert first.status_code == 201, first.text
    assert first.json()["evidence"]["verification_status"] == "pending"
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert first.json()["evidence"]["evidence_id"] == duplicate.json()["evidence"]["evidence_id"]
    assert len(api["storage"].files) == 1
    storage_key = next(iter(api["storage"].files))
    assert storage_key.startswith(f"claims/{claim_id}/")
    assert "proof.pdf" not in storage_key

    with api["session_factory"]() as session:
        assert session.scalar(select(func.count(ClaimEvidence.id))) == 1
        claim = session.get(Claim, UUID(claim_id))
        assert claim is not None
        assert claim.status == "evidence_needed"


def test_evidence_upload_rejects_mismatched_content_and_other_rider(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]
    invalid = api["client"].post(
        f"/api/v1/claims/{claim_id}/evidence",
        headers=HEADERS,
        data={"evidence_type": "photo"},
        files={"file": ("proof.pdf", b"not a PDF", "application/pdf")},
    )
    forbidden = api["client"].post(
        f"/api/v1/claims/{claim_id}/evidence",
        headers={"X-Rider-Id": str(RIDER_2)},
        data={"evidence_type": "photo"},
        files={"file": ("proof.pdf", PDF_BYTES, "application/pdf")},
    )

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "file_signature_mismatch"
    assert forbidden.status_code == 404
    assert api["storage"].files == {}
    log_contents = api["client"].app.state.settings.log_file_path.read_text(encoding="utf-8")
    assert "claim_evidence_rejected" in log_contents
    assert "proof.pdf" not in log_contents


def test_claim_correction_updates_extracted_profile(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]

    response = api["client"].patch(
        f"/api/v1/claims/{claim_id}",
        headers=HEADERS,
        json={
            "incident_summary": "Rider slipped and injured a wrist during work.",
            "estimated_income_loss_inr": "1500.00",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["incident_summary"] == ("Rider slipped and injured a wrist during work.")
    assert response.json()["estimated_income_loss_inr"] == "1500.00"
    with api["session_factory"]() as session:
        events = session.scalars(
            select(ClaimEvent).where(
                ClaimEvent.claim_id == UUID(claim_id),
                ClaimEvent.event_type == "claim_details_corrected",
            )
        ).all()
        assert len(events) == 1
        assert events[0].details["fields"] == [
            "estimated_income_loss_inr",
            "incident_summary",
        ]


def test_assessment_is_source_cited_versioned_and_qualitative(claims_api):
    api = claims_api
    _seed_policy(api)
    claim_id = _intake(api)["claim_id"]
    evidence = _upload_evidence(api, claim_id, evidence_type="medical_bill")
    assert evidence.status_code == 201

    first = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )
    assert first.status_code == 200, first.text
    assert first.json()["assessment_status"] == "succeeded"
    first_report = first.json()["report"]
    assert first_report["version"] == 1
    assert first_report["readiness_band"] == "potentially_ready_for_review"
    assessment = first_report["assessments"][0]
    assert assessment["policy_id"] == str(POLICY_ID)
    assert assessment["fit_score_label"].startswith("Relative policy-fit index")
    assert assessment["citations"][0]["document_id"] == str(DOCUMENT_ID)
    assert assessment["citations"][0]["extraction_method"] == "native_pdf"
    assert assessment["citations"][0]["extraction_confidence"] == "0.98"
    assert "not an insurer decision" in first_report["disclaimer"].lower()

    second_evidence = _upload_evidence(
        api,
        claim_id,
        evidence_type="photo",
        content=PNG_BYTES,
        filename="scene.png",
    )
    assert second_evidence.status_code == 201
    assert not any(item["status"] == "unknown" for item in second_evidence.json()["checklist"])
    stale = api["client"].get(
        f"/api/v1/claims/{claim_id}/readiness",
        headers=HEADERS,
    )
    assert stale.json()["assessment_status"] == "stale"
    second = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )
    assert second.status_code == 200, second.text
    assert second.json()["report"]["version"] == 2

    with api["session_factory"]() as session:
        reports = session.scalars(
            select(ClaimReadinessReport)
            .where(ClaimReadinessReport.claim_id == UUID(claim_id))
            .order_by(ClaimReadinessReport.version)
        ).all()
        assessments = session.scalars(
            select(ClaimPolicyAssessment).where(ClaimPolicyAssessment.claim_id == UUID(claim_id))
        ).all()
        assert [report.version for report in reports] == [1, 2]
        assert all(report.model_provider == "fake" for report in reports)
        assert all(report.model_name == "fake-model" for report in reports)
        assert [assessment.version for assessment in assessments] == [1, 2]
        assert all(
            assessment.estimated_success_likelihood_pct is None for assessment in assessments
        )


def test_assessment_without_policies_returns_no_match_not_probability(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.status_code == 200
    report = response.json()["report"]
    assert report["readiness_band"] == "no_matching_policy"
    assert report["assessments"] == []
    assert "not a coverage decision" in report["report_text"].lower()
    assert not any(call[0] == "claim_policy_matching" for call in api["llm_client"].calls)


def test_assessment_marks_missing_policy_categories_as_unknown(claims_api):
    api = claims_api
    policy = _seed_policy(api)
    api["policies"][0] = replace(
        policy,
        categories=(
            PolicyCategoryContext("coverage", False, "Not found in provided documents"),
            PolicyCategoryContext("required_documents", False, "Not found in provided documents"),
        ),
        clauses=(),
    )
    claim_id = _intake(api)["claim_id"]

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    report = response.json()["report"]
    assert response.status_code == 200
    assert report["readiness_band"] == "needs_information"
    assert any(item["status"] == "unknown" for item in report["missing_evidence"])
    assert report["assessments"][0]["outcome"] == "uncertain"


def test_policy_reader_results_are_filtered_to_current_rider(claims_api):
    api = claims_api
    policy = _seed_policy(api)
    other_policy_id = UUID("30000000-0000-4000-8000-000000000099")
    api["policies"].append(replace(policy, policy_id=other_policy_id, rider_id=RIDER_2))
    claim_id = _intake(api)["claim_id"]

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.status_code == 200
    matching_payload = next(
        payload for task, payload in api["llm_client"].calls if task == "claim_policy_matching"
    )
    assert [item["policy_id"] for item in matching_payload["policies"]] == [str(POLICY_ID)]
    assert "policy_number" not in matching_payload["policies"][0]
    assert "source" not in matching_payload["policies"][0]["clauses"][0]


def test_policy_context_change_makes_report_stale_and_versions_reassessment(claims_api):
    api = claims_api
    policy = _seed_policy(api)
    claim_id = _intake(api)["claim_id"]
    assert _upload_evidence(api, claim_id, evidence_type="medical_bill").status_code == 201

    first = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )
    api["policies"][0] = replace(policy, status="expired")
    stale = api["client"].get(
        f"/api/v1/claims/{claim_id}/readiness",
        headers=HEADERS,
    )
    second = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert first.json()["report"]["version"] == 1
    assert stale.json()["assessment_status"] == "stale"
    assert second.json()["report"]["version"] == 2
    assert second.json()["report"]["readiness_band"] == "no_matching_policy"
    assert second.json()["report"]["assessments"][0]["outcome"] == "unlikely"


def test_assessment_provider_failure_is_recorded_safely(claims_api):
    api = claims_api
    _seed_policy(api)
    claim_id = _intake(api)["claim_id"]
    api["llm_client"].errors.append(ProviderError("provider failed"))

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["assessment_status"] == "failed"
    with api["session_factory"]() as session:
        events = session.scalars(
            select(ClaimEvent).where(
                ClaimEvent.claim_id == UUID(claim_id),
                ClaimEvent.event_type == "assessment_failed",
            )
        ).all()
        assert len(events) == 1
        assert events[0].details["error_type"] == "ProviderError"
        assert "provider failed" not in str(events[0].details)


def test_invalid_policy_citation_fails_closed_without_report(claims_api):
    api = claims_api
    _seed_policy(api)
    claim_id = _intake(api)["claim_id"]

    def _invalid_citation(payload: dict) -> dict:
        return {
            "assessments": [
                {
                    "policy_id": payload["policies"][0]["policy_id"],
                    "outcome": "potential_match",
                    "rationale": "This should not be accepted without a supplied citation.",
                    "supporting_clause_ids": ["40000000-0000-4000-8000-000000000099"],
                    "weakening_clause_ids": [],
                    "required_evidence": [],
                }
            ]
        }

    api["llm_client"].responses["claim_policy_matching"] = _invalid_citation
    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["assessment_status"] == "failed"
    with api["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count(ClaimReadinessReport.id)).where(
                    ClaimReadinessReport.claim_id == UUID(claim_id)
                )
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count(ClaimPolicyAssessment.id)).where(
                    ClaimPolicyAssessment.claim_id == UUID(claim_id)
                )
            )
            == 0
        )


def test_malformed_readiness_synthesis_rolls_back_partial_assessment(claims_api):
    api = claims_api
    _seed_policy(api)
    claim_id = _intake(api)["claim_id"]
    api["llm_client"].responses["claim_readiness_synthesis"] = {"summary": "wrong shape"}

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.json()["assessment_status"] == "failed"
    with api["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count(ClaimReadinessReport.id)).where(
                    ClaimReadinessReport.claim_id == UUID(claim_id)
                )
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count(ClaimPolicyAssessment.id)).where(
                    ClaimPolicyAssessment.claim_id == UUID(claim_id)
                )
            )
            == 0
        )


def test_readiness_synthesis_rejects_approval_promises(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]
    api["llm_client"].responses["claim_readiness_synthesis"] = {
        "report_text": "Your claim will be approved."
    }

    response = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )

    assert response.json()["assessment_status"] == "failed"
    with api["session_factory"]() as session:
        assert (
            session.scalar(
                select(func.count(ClaimReadinessReport.id)).where(
                    ClaimReadinessReport.claim_id == UUID(claim_id)
                )
            )
            == 0
        )


def test_invalid_local_log_is_rejected_and_success_is_idempotent(claims_api):
    api = claims_api
    claim_id = _intake(api)["claim_id"]
    with api["session_factory"]() as session:
        claim = session.get(Claim, UUID(claim_id))
        assert claim is not None
        claim.incident_summary = ""
        session.commit()

    invalid = api["client"].post(
        f"/api/v1/claims/{claim_id}/log",
        headers=HEADERS,
    )
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "claim_intake_incomplete"

    with api["session_factory"]() as session:
        claim = session.get(Claim, UUID(claim_id))
        assert claim is not None
        claim.incident_summary = INTAKE_PROFILE["incident_summary"]
        session.commit()

    assessment = api["client"].post(
        f"/api/v1/claims/{claim_id}/assess",
        headers=HEADERS,
    )
    assert assessment.status_code == 200
    logged = api["client"].post(
        f"/api/v1/claims/{claim_id}/log",
        headers=HEADERS,
    )
    replay = api["client"].post(
        f"/api/v1/claims/{claim_id}/log",
        headers=HEADERS,
    )
    assert logged.status_code == 200
    assert logged.json()["status"] == "logged"
    assert logged.json()["report_version"] == 1
    assert "No rider-owned policy" in " ".join(logged.json()["caveats"])
    assert replay.json()["logged_at"] == logged.json()["logged_at"]

    with api["session_factory"]() as session:
        events = session.scalars(
            select(ClaimEvent).where(
                ClaimEvent.claim_id == UUID(claim_id),
                ClaimEvent.event_type == "claim_logged_locally",
            )
        ).all()
        assert len(events) == 1
