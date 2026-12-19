"""Deterministic behaviour-aware ranking tests."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from app.component1.recommendations.ranking import (
    BehaviorInput,
    ExistingCoverage,
    ProductInput,
    claim_rate_caveat,
    rank_products,
    score_product,
)


def _product(
    *,
    code: str,
    coverage_type: str,
    premium: float = 100.0,
    waiting: int = 0,
    claim_basis: str = "synthetic_demo",
    product_id: UUID | None = None,
) -> ProductInput:
    return ProductInput(
        id=product_id or uuid4(),
        product_code=code,
        insurer_name="Demo Insurer",
        product_name=f"Product {code}",
        coverage_type=coverage_type,
        description="Demo description",
        monthly_premium_inr=premium,
        coverage_limit_inr=100000.0,
        waiting_period_days=waiting,
        claim_rate_pct=80.0,
        claim_rate_basis=claim_basis,
        eligible_conditions=["Active delivery work"],
        exclusions=["Intoxication"],
    )


def _behavior(*, rain: float = 60.0, night: float = 10.0, bandh: int = 2) -> BehaviorInput:
    return BehaviorInput(
        observation_days=30,
        average_shift_hours=9.0,
        night_shift_pct=night,
        rainy_shift_pct=rain,
        high_risk_area_shift_pct=15.0,
        monthly_bandh_exposure=bandh,
        profile_source="rider_reported",
    )


def test_score_is_deterministic_and_bounded():
    product = _product(code="A", coverage_type="income_protection")
    behavior = _behavior()
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset({"coverage", "claim_conditions", "coverage_limits"}),
    )
    first = score_product(product, behavior, existing)
    second = score_product(product, behavior, existing)
    assert first == second
    assert 0.0 <= first <= 100.0


def test_ranking_excludes_already_held_products():
    held_id = uuid4()
    products = [
        _product(code="HELD", coverage_type="accident", product_id=held_id),
        _product(code="NEW", coverage_type="income_protection"),
    ]
    existing = ExistingCoverage(
        product_ids=frozenset({held_id}),
        coverage_types=frozenset({"accident"}),
        found_categories=frozenset(),
    )
    ranked = rank_products(products, _behavior(), existing)
    assert [item.product.product_code for item in ranked] == ["NEW"]
    assert ranked[0].rank == 1
    assert ranked[0].is_coverage_gap is True


def test_ranking_changes_with_behaviour_profile():
    products = [
        _product(code="ACC", coverage_type="accident"),
        _product(code="INC", coverage_type="income_protection"),
    ]
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset(),
    )
    rainy = rank_products(products, _behavior(rain=90.0, night=5.0, bandh=4), existing)
    assert rainy[0].product.product_code == "INC"

    night = rank_products(products, _behavior(rain=0.0, night=90.0, bandh=0), existing)
    assert night[0].product.product_code == "ACC"


def test_already_held_coverage_type_is_down_ranked():
    products = [
        _product(code="HELD_TYPE", coverage_type="accident"),
        _product(code="GAP", coverage_type="hospitalization"),
    ]
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset({"accident"}),
        found_categories=frozenset(),
    )
    behavior = _behavior()
    ranked = rank_products(products, behavior, existing)
    # Identical behavior fit is impossible across types, so compare raw gap scores.
    gap_scores = {p.product_code: score_product(p, behavior, existing) for p in products}
    assert gap_scores["GAP"] > gap_scores["HELD_TYPE"]
    assert ranked[0].rank == 1


def test_coverage_gaps_are_explained_without_claiming_non_coverage():
    product = _product(code="A", coverage_type="accident")
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset({"coverage"}),
    )
    ranked = rank_products([product], _behavior(), existing)
    gaps = ranked[0].coverage_gaps_addressed
    assert any("No accident cover found in your uploaded policies" in gap for gap in gaps)
    assert any("Claim conditions not found" in gap for gap in gaps)
    assert all("not covered" not in gap.lower() for gap in gaps)


def test_synthetic_claim_rate_is_labelled_synthetic():
    synthetic = _product(code="S", coverage_type="accident", claim_basis="synthetic_demo")
    assert "Synthetic demo figure" in claim_rate_caveat(synthetic)
    assert "not verified insurer data" in claim_rate_caveat(synthetic)

    verified = _product(code="V", coverage_type="accident", claim_basis="verified_insurer_data")
    assert "verified_insurer_data" in claim_rate_caveat(verified)

    missing = _product(code="M", coverage_type="accident", claim_basis="not_available")
    assert "No claim-rate figure" in claim_rate_caveat(missing)


def test_score_ignores_claim_rate_figure():
    low = _product(code="L", coverage_type="accident")
    low_claim = ProductInput(**{**low.__dict__, "claim_rate_pct": 1.0})
    high_claim = ProductInput(**{**low.__dict__, "claim_rate_pct": 99.0})
    behavior = _behavior()
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset(),
    )
    assert score_product(low_claim, behavior, existing) == score_product(
        high_claim, behavior, existing
    )


def test_score_components_have_documented_values():
    from app.component1.recommendations.ranking import behavior_fit

    product = _product(code="ACC", coverage_type="accident", premium=100.0, waiting=0)
    behavior = BehaviorInput(
        observation_days=30,
        average_shift_hours=12.0,
        night_shift_pct=100.0,
        rainy_shift_pct=100.0,
        high_risk_area_shift_pct=100.0,
        monthly_bandh_exposure=4,
        profile_source="rider_reported",
    )
    empty = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset(),
    )
    assert behavior_fit("accident", behavior) == pytest.approx(1.0)
    # 40 base + 30 behaviour + 20 gap + 4 premium + 5 waiting = 99
    assert score_product(product, behavior, empty) == pytest.approx(99.0)

    custom = _product(
        code="CUSTOM",
        coverage_type="custom",
        premium=1000.0,
        waiting=70,
    )
    mid_behavior = BehaviorInput(
        observation_days=30,
        average_shift_hours=6.0,
        night_shift_pct=40.0,
        rainy_shift_pct=20.0,
        high_risk_area_shift_pct=80.0,
        monthly_bandh_exposure=0,
        profile_source="partner_platform",
    )
    assert behavior_fit("custom", mid_behavior) == pytest.approx(0.475)
    # 40 base + 14.25 behaviour + 20 gap + 0 premium + 0 waiting
    assert score_product(custom, mid_behavior, empty) == pytest.approx(74.25)


def test_scores_stay_bounded_for_extreme_inputs():
    extreme_high = _product(
        code="HIGH", coverage_type="bundle", premium=0.0, waiting=0, product_id=uuid4()
    )
    extreme_low = _product(
        code="LOW",
        coverage_type="accident",
        premium=100_000.0,
        waiting=10_000,
        product_id=uuid4(),
    )
    behavior_high = _behavior(rain=1000.0, night=1000.0, bandh=100)
    behavior_low = BehaviorInput(
        observation_days=0,
        average_shift_hours=0.0,
        night_shift_pct=0.0,
        rainy_shift_pct=0.0,
        high_risk_area_shift_pct=0.0,
        monthly_bandh_exposure=0,
        profile_source="rider_reported",
    )
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset({"accident"}),
        found_categories=frozenset(),
    )
    high = score_product(extreme_high, behavior_high, existing)
    low = score_product(extreme_low, behavior_low, existing)
    assert 0.0 <= high <= 100.0
    assert 0.0 <= low <= 100.0
    assert high > low


def test_coverage_gaps_explain_missing_conditions_and_limits_when_coverage_exists():
    product = _product(code="A", coverage_type="hospitalization")
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset({"coverage", "eligibility"}),
    )
    gaps = rank_products([product], _behavior(), existing)[0].coverage_gaps_addressed
    assert gaps == [
        "No hospitalization cover found in your uploaded policies",
        "Claim conditions not found in your uploaded policies",
        "Coverage limits not found in your uploaded policies",
    ]

    no_policies = rank_products(
        [product],
        _behavior(),
        ExistingCoverage(frozenset(), frozenset(), frozenset()),
    )[0]
    assert no_policies.coverage_gaps_addressed == [
        "No hospitalization cover found in your uploaded policies"
    ]


@pytest.mark.parametrize(
    ("coverage_type", "expected_phrase"),
    [
        ("accident", "Night-shift"),
        ("income_protection", "Rainy-shift exposure"),
        ("hospitalization", "high-risk-area"),
        ("vehicle_assistance", "vehicle assistance"),
        ("bundle", "bundled product"),
        ("other_type", "bundled product"),
    ],
)
def test_rationale_mentions_expected_coverage_signals(coverage_type, expected_phrase):
    product = _product(code="P", coverage_type=coverage_type)
    behavior = _behavior()
    ranked = rank_products(
        [product], behavior, ExistingCoverage(frozenset(), frozenset(), frozenset())
    )
    rationale = ranked[0].rationale
    assert expected_phrase in rationale
    assert "Ranked #1" in rationale
    assert "1,00,000" not in rationale  # standard thousands grouping is used
    assert "100,000" in rationale
    assert "synthetic demo data" in rationale


def test_rationale_labels_profile_source_held_cover_missing_limit_and_verified_claim_basis():
    behavior = _behavior()
    behavior = BehaviorInput(**{**behavior.__dict__, "profile_source": "synthetic_demo"})
    product = _product(
        code="V",
        coverage_type="bundle",
        claim_basis="verified_insurer_data",
    )
    product = ProductInput(**{**product.__dict__, "coverage_limit_inr": None, "exclusions": []})
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset({"bundle"}),
        found_categories=frozenset(),
    )
    ranked = rank_products([product], behavior, existing)
    rationale = ranked[0].rationale
    assert "synthetic demo profile" in rationale
    assert "already hold cover of this type" in rationale
    assert "not stated" in rationale
    assert "see product terms" in rationale
    assert "synthetic demo data" not in rationale


def test_ranking_tie_breaks_deterministically_by_product_code():
    products = [
        _product(code="B", coverage_type="accident", premium=1000.0, waiting=50),
        _product(code="A", coverage_type="accident", premium=1000.0, waiting=50),
    ]
    behavior = _behavior(rain=0.0, night=0.0, bandh=0)
    existing = ExistingCoverage(
        product_ids=frozenset(),
        coverage_types=frozenset(),
        found_categories=frozenset(),
    )
    ranked = rank_products(products, behavior, existing)
    assert [item.product.product_code for item in ranked] == ["A", "B"]
    assert [item.score for item in ranked] == [ranked[0].score, ranked[0].score]
    assert [item.rank for item in ranked] == [1, 2]
