"""Recommendation and voice API edge-case tests."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from app.component1.policies.models import InsuranceProduct, RiderPolicy
from app.shared.core.errors import ProviderError, ProviderMalformedOutputError, ProviderTimeoutError
from app.shared.providers.fakes import FakeVoiceProvider

from tests.conftest import (
    PRODUCT_ACC,
    PRODUCT_BND,
    PRODUCT_VEH,
    PRODUCT_WX,
    RIDER_1,
    RIDER_2,
)

HEADERS = {"X-Rider-Id": str(RIDER_1)}


def _behavior_payload(**overrides):
    payload = {
        "observation_days": 30,
        "average_shift_hours": 8.25,
        "night_shift_pct": 35,
        "rainy_shift_pct": 42,
        "high_risk_area_shift_pct": 18,
        "monthly_bandh_exposure": 1,
        "profile_source": "rider_reported",
    }
    payload.update(overrides)
    return payload


def test_recommendations_missing_rider_and_missing_run(client):
    unknown_rider = uuid4()
    no_rider = client.post(
        "/api/v1/recommendations",
        headers={"X-Rider-Id": str(unknown_rider)},
        json={"limit": 5},
    )
    assert no_rider.status_code == 404
    assert no_rider.json()["error"]["code"] == "rider_not_found"

    missing_run = client.get(f"/api/v1/recommendations/{uuid4()}", headers=HEADERS)
    assert missing_run.status_code == 404
    assert missing_run.json()["error"]["code"] == "recommendation_not_found"

    unknown_get = client.get(
        f"/api/v1/recommendations/{uuid4()}",
        headers={"X-Rider-Id": str(unknown_rider)},
    )
    assert unknown_get.status_code == 404
    assert unknown_get.json()["error"]["code"] == "rider_not_found"


def test_recommendations_default_limit_and_explicit_limit(client):
    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload())

    defaulted = client.post("/api/v1/recommendations", headers=HEADERS, json={})
    assert defaulted.status_code == 201
    assert len(defaulted.json()["items"]) == 4

    limited = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 1})
    assert limited.status_code == 201
    body = limited.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["rank"] == 1
    assert "rider_reported" in " ".join(body["caveats"])


def test_recommendations_with_no_active_products_or_all_held(client, session):
    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload())

    session.query(InsuranceProduct).update({"active": False})
    session.commit()
    empty = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 5})
    assert empty.status_code == 201
    empty_body = empty.json()
    assert empty_body["items"] == []
    assert any("synthetic demo data" in caveat.lower() for caveat in empty_body["caveats"])

    session.query(InsuranceProduct).update({"active": True})
    for index, product_id in enumerate((PRODUCT_ACC, PRODUCT_WX, PRODUCT_VEH, PRODUCT_BND)):
        session.add(
            RiderPolicy(
                rider_id=RIDER_1,
                product_id=product_id,
                policy_number=f"HELD-{index}",
                insurer_name="Demo General Insurance",
                policy_name=f"Held Product {index}",
                policyholder_name="Arjun Kumar",
                premium_amount_inr=Decimal("100.00"),
                status="active",
            )
        )
    session.commit()

    held = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 10})
    assert held.status_code == 201
    assert held.json()["items"] == []


def test_recommendations_handle_product_without_claim_data_and_limit(client, session):
    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload())
    session.add(
        InsuranceProduct(
            id=uuid4(),
            product_code="DEMO-CUSTOM-01",
            insurer_name="Sample Mutual Cover",
            product_name="Custom Cover",
            coverage_type="bundle",
            description="Illustrative custom cover.",
            monthly_premium_inr=Decimal("120.00"),
            coverage_limit_inr=None,
            waiting_period_days=10,
            claim_rate_pct=None,
            claim_rate_basis="not_available",
            eligible_conditions=[],
            exclusions=[],
            active=True,
        )
    )
    session.commit()

    response = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 10})
    assert response.status_code == 201
    body = response.json()
    custom = next(item for item in body["items"] if item["product_code"] == "DEMO-CUSTOM-01")
    assert custom["claim_rate_evidence"]["basis"] == "not_available"
    assert custom["claim_rate_evidence"]["claim_rate_pct"] is None
    assert "No claim-rate figure is available" in custom["claim_rate_evidence"]["note"]
    assert "No bundle cover found" in custom["coverage_gaps_addressed"][0]
    assert "coverage limit (not stated)" in custom["rationale"]
    assert "see product terms" in custom["rationale"]


def test_recommendation_run_is_scoped_to_owner_and_ordered(client):
    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload())
    created = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 4}).json()

    fetched = client.get(f"/api/v1/recommendations/{created['run_id']}", headers=HEADERS)
    assert fetched.status_code == 200
    assert [item["rank"] for item in fetched.json()["items"]] == [1, 2, 3, 4]
    assert fetched.json()["run_id"] == created["run_id"]

    other = client.get(
        f"/api/v1/recommendations/{created['run_id']}",
        headers={"X-Rider-Id": str(RIDER_2)},
    )
    assert other.status_code == 404


def test_behavior_profile_scope_mismatch_and_missing_profile(client):
    mismatch = client.get(
        f"/api/v1/riders/{RIDER_1}/behavior",
        headers={"X-Rider-Id": str(RIDER_2)},
    )
    assert mismatch.status_code == 403
    assert mismatch.json()["error"]["code"] == "rider_scope_mismatch"

    missing = client.get(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "behavior_profile_not_found"

    unknown = uuid4()
    unknown_rider = client.get(
        f"/api/v1/riders/{unknown}/behavior",
        headers={"X-Rider-Id": str(unknown)},
    )
    assert unknown_rider.status_code == 404
    assert unknown_rider.json()["error"]["code"] == "rider_not_found"


class _FilenameRecordingVoiceProvider(FakeVoiceProvider):
    def __init__(self) -> None:
        super().__init__()
        self.filenames: list[str] = []

    def transcribe(self, audio: bytes, language: str, *, filename: str = "audio.wav"):
        self.filenames.append(filename)
        return super().transcribe(audio, language, filename=filename)


def test_voice_transcription_cleans_filename_and_forwards_language(client, app):
    provider = _FilenameRecordingVoiceProvider()
    app.state.voice_provider = provider
    response = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        data={"language": "hi-IN"},
        files={"file": (r"C:\Users\me\note.wav", b"RIFFaudio", "audio/wav")},
    )
    assert response.status_code == 200
    assert provider.filenames == ["note.wav"]
    assert provider.transcribe_calls == [(9, "hi-IN")]


def test_voice_requires_rider_header_for_synthesis_and_validates_payload(client, app):
    provider = FakeVoiceProvider()
    app.state.voice_provider = provider

    no_rider = client.post(
        "/api/v1/voice/syntheses",
        json={"text": "Hello rider", "language_code": "en-IN"},
    )
    assert no_rider.status_code == 400
    assert no_rider.json()["error"]["code"] == "rider_id_required"

    invalid_rider = client.post(
        "/api/v1/voice/syntheses",
        headers={"X-Rider-Id": "bad"},
        json={"text": "Hello rider", "language_code": "en-IN"},
    )
    assert invalid_rider.status_code == 422
    assert invalid_rider.json()["error"]["code"] == "invalid_rider_id"

    hidden_extra = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "Hello", "language_code": "en-IN", "secret": "do-not-echo"},
    )
    assert hidden_extra.status_code == 422
    assert "do-not-echo" not in hidden_extra.text

    too_long = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "x" * 2001, "language_code": "en-IN"},
    )
    assert too_long.status_code == 422

    short_language = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "Hello", "language_code": "e"},
    )
    assert short_language.status_code == 422
    assert provider.synthesize_calls == []


def test_voice_synthesis_forwards_speaker_and_rejects_oversized_audio(client, app):
    provider = FakeVoiceProvider()
    app.state.voice_provider = provider
    response = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "Hello rider", "language_code": "hi-IN", "speaker": "anushka"},
    )
    assert response.status_code == 200
    assert provider.synthesize_calls == [("Hello rider", "hi-IN", "anushka")]

    oversized = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        files={"file": ("note.wav", b"x" * (2 * 1024 * 1024 + 1), "audio/wav")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "file_too_large"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (ProviderError("down"), 503, "provider_unavailable"),
        (ProviderTimeoutError("timed out"), 503, "provider_timeout"),
        (ProviderMalformedOutputError("bad output"), 502, "provider_malformed_output"),
    ],
)
def test_voice_provider_errors_use_error_envelope(client, app, error, status_code, code):
    app.state.voice_provider = FakeVoiceProvider(errors=[error])
    response = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        files={"file": ("note.wav", b"RIFFaudio", "audio/wav")},
    )
    assert response.status_code == status_code
    body = response.json()["error"]
    assert body["code"] == code
    assert body["request_id"] == response.headers["x-request-id"]


def test_voice_synthesis_provider_error_uses_error_envelope(client, app):
    app.state.voice_provider = FakeVoiceProvider(errors=[ProviderMalformedOutputError("bad audio")])
    response = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "Hello", "language_code": "en-IN"},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_malformed_output"


def test_voice_missing_file_returns_validation_envelope(client):
    response = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        data={"language": "en-IN"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
