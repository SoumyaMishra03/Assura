"""Recommendation API tests."""

from __future__ import annotations

from decimal import Decimal

from app.component1.policies.models import RiderPolicy

from tests.conftest import (
    PRODUCT_ACC,
    RIDER_1,
    RIDER_2,
    seed_behavior,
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


def test_recommendations_require_behaviour_profile(client):
    response = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 5})
    assert response.status_code == 409
    body = response.json()["error"]
    assert body["code"] == "behavior_profile_required"


def test_recommendations_are_ranked_and_labelled(client):
    saved = client.put(
        f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload()
    )
    assert saved.status_code == 200

    response = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 10})
    assert response.status_code == 201
    body = response.json()
    assert body["rider_id"] == str(RIDER_1)
    assert body["inputs_source"] == "rider_reported"
    assert body["behavior_snapshot"]["rainy_shift_pct"] == 42.0
    assert len(body["items"]) == 4
    ranks = [item["rank"] for item in body["items"]]
    assert ranks == [1, 2, 3, 4]
    scores = [item["suitability_score"] for item in body["items"]]
    assert scores == sorted(scores, reverse=True)
    for item in body["items"]:
        assert item["rationale"]
        assert item["claim_rate_evidence"]["basis"] == "synthetic_demo"
        assert "Synthetic demo figure" in item["claim_rate_evidence"]["note"]
    assert any("synthetic demo data" in caveat.lower() for caveat in body["caveats"])
    assert any("not verified insurer" in caveat.lower() for caveat in body["caveats"])

    stored = client.get(f"/api/v1/recommendations/{body['run_id']}", headers=HEADERS)
    assert stored.status_code == 200
    stored_body = stored.json()
    assert [i["product_id"] for i in stored_body["items"]] == [
        i["product_id"] for i in body["items"]
    ]
    assert stored_body["caveats"]

    other = client.get(
        f"/api/v1/recommendations/{body['run_id']}",
        headers={"X-Rider-Id": str(RIDER_2)},
    )
    assert other.status_code == 404


def test_recommendations_exclude_already_held_products(client, session):
    session.add(
        RiderPolicy(
            rider_id=RIDER_1,
            product_id=PRODUCT_ACC,
            policy_number="HELD-ACC-001",
            insurer_name="Demo General Insurance",
            policy_name="Rider Accident Basic",
            policyholder_name="Arjun Kumar",
            premium_amount_inr=Decimal("149.00"),
            status="active",
        )
    )
    session.commit()

    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=_behavior_payload())
    response = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 10})
    assert response.status_code == 201
    product_codes = [item["product_code"] for item in response.json()["items"]]
    assert "DEMO-ACC-01" not in product_codes
    assert len(product_codes) == 3


def test_synthetic_behavior_profile_is_labelled_in_recommendations(client, session):
    seed_behavior(session, RIDER_1, source="synthetic_demo")
    response = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 3})
    assert response.status_code == 201
    body = response.json()
    assert body["inputs_source"] == "synthetic_demo"
    assert len(body["items"]) == 3
    assert any("synthetic demo data" in caveat.lower() for caveat in body["caveats"])


def test_recommendation_rider_scope_and_limit_validation(client):
    payload = _behavior_payload()
    client.put(f"/api/v1/riders/{RIDER_1}/behavior", headers=HEADERS, json=payload)

    mismatch = client.post(
        "/api/v1/recommendations",
        headers=HEADERS,
        json={"rider_id": str(RIDER_2)},
    )
    assert mismatch.status_code == 403

    too_many = client.post("/api/v1/recommendations", headers=HEADERS, json={"limit": 50})
    assert too_many.status_code == 422
    assert too_many.json()["error"]["code"] == "validation_error"

    extra = client.post("/api/v1/recommendations", headers=HEADERS, json={"unexpected": True})
    assert extra.status_code == 422
