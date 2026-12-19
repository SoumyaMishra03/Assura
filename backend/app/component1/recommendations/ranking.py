"""Deterministic, explainable behaviour-aware product ranking.

No LLM is used to compute scores. Claim-rate figures never influence the score
because the prototype figures are unverified; they are returned only with an
explicit evidence caveat.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

COVERAGE_TYPE_LABELS: dict[str, str] = {
    "accident": "accident",
    "hospitalization": "hospitalization",
    "income_protection": "income protection",
    "vehicle_assistance": "vehicle assistance",
    "bundle": "bundle",
}


@dataclass(frozen=True)
class BehaviorInput:
    observation_days: int
    average_shift_hours: float
    night_shift_pct: float
    rainy_shift_pct: float
    high_risk_area_shift_pct: float
    monthly_bandh_exposure: int
    profile_source: str

    def snapshot(self) -> dict[str, object]:
        return {
            "observation_days": self.observation_days,
            "average_shift_hours": self.average_shift_hours,
            "night_shift_pct": self.night_shift_pct,
            "rainy_shift_pct": self.rainy_shift_pct,
            "high_risk_area_shift_pct": self.high_risk_area_shift_pct,
            "monthly_bandh_exposure": self.monthly_bandh_exposure,
            "profile_source": self.profile_source,
        }


@dataclass(frozen=True)
class ProductInput:
    id: UUID
    product_code: str
    insurer_name: str
    product_name: str
    coverage_type: str
    description: str
    monthly_premium_inr: float
    coverage_limit_inr: float | None
    waiting_period_days: int
    claim_rate_pct: float | None
    claim_rate_basis: str
    eligible_conditions: list[str]
    exclusions: list[str]


@dataclass(frozen=True)
class ExistingCoverage:
    product_ids: frozenset[UUID]
    coverage_types: frozenset[str]
    found_categories: frozenset[str]


@dataclass(frozen=True)
class RankedProduct:
    rank: int
    product: ProductInput
    score: float
    rationale: str
    coverage_gaps_addressed: list[str]
    behavior_fit: float
    is_coverage_gap: bool


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def claim_rate_caveat(product: ProductInput) -> str:
    if product.claim_rate_basis == "synthetic_demo":
        return (
            "Synthetic demo figure: not verified insurer data and not a predictor of "
            "claim approval."
        )
    if product.claim_rate_basis == "verified_insurer_data":
        return (
            "Marked as verified_insurer_data by the catalogue source; the prototype does not "
            "independently audit this figure."
        )
    return "No claim-rate figure is available for this product."


def behavior_fit(coverage_type: str, behavior: BehaviorInput) -> float:
    """Return a 0..1 behavioural alignment score for a coverage type."""

    night = _clamp(behavior.night_shift_pct / 100.0)
    rain = _clamp(behavior.rainy_shift_pct / 100.0)
    risk = _clamp(behavior.high_risk_area_shift_pct / 100.0)
    shift = _clamp(behavior.average_shift_hours / 12.0)
    bandh = _clamp(behavior.monthly_bandh_exposure / 4.0)

    if coverage_type == "income_protection":
        return _clamp(0.55 * rain + 0.30 * bandh + 0.15 * risk)
    if coverage_type == "accident":
        return _clamp(0.35 * night + 0.30 * risk + 0.20 * shift + 0.15 * rain)
    if coverage_type == "hospitalization":
        return _clamp(0.30 * night + 0.30 * risk + 0.25 * shift + 0.15 * rain)
    if coverage_type == "vehicle_assistance":
        return _clamp(0.35 * shift + 0.35 * risk + 0.20 * night + 0.10 * rain)
    if coverage_type == "bundle":
        return _clamp(0.30 * night + 0.25 * rain + 0.25 * risk + 0.20 * shift)
    return _clamp(0.25 * night + 0.25 * rain + 0.25 * risk + 0.25 * shift)


def score_product(
    product: ProductInput, behavior: BehaviorInput, existing: ExistingCoverage
) -> float:
    """0..100 suitability score. Deterministic and documented in README."""

    fit = behavior_fit(product.coverage_type, behavior)
    behavior_component = 30.0 * fit
    gap_component = 6.0 if product.coverage_type in existing.coverage_types else 20.0
    premium_component = max(0.0, 5.0 - product.monthly_premium_inr / 100.0)
    if product.waiting_period_days == 0:
        waiting_component = 5.0
    else:
        waiting_component = max(0.0, 5.0 - product.waiting_period_days / 7.0)
    total = 40.0 + behavior_component + gap_component + premium_component + waiting_component
    return round(max(0.0, min(100.0, total)), 2)


def coverage_gaps(product: ProductInput, existing: ExistingCoverage) -> list[str]:
    gaps: list[str] = []
    if product.coverage_type not in existing.coverage_types:
        label = COVERAGE_TYPE_LABELS.get(product.coverage_type, product.coverage_type)
        gaps.append(f"No {label} cover found in your uploaded policies")
    if existing.found_categories:
        if "claim_conditions" not in existing.found_categories:
            gaps.append("Claim conditions not found in your uploaded policies")
        if "coverage_limits" not in existing.found_categories:
            gaps.append("Coverage limits not found in your uploaded policies")
    return gaps[:3]


def build_rationale(
    *,
    rank: int,
    product: ProductInput,
    behavior: BehaviorInput,
    existing: ExistingCoverage,
    score: float,
) -> str:
    profile_label = (
        "the synthetic demo profile"
        if behavior.profile_source == "synthetic_demo"
        else f"a {behavior.profile_source.replace('_', ' ')} profile"
    )
    parts = [f"Ranked #{rank} for {profile_label} with a suitability score of {score:.1f}/100."]

    if product.coverage_type == "income_protection":
        parts.append(
            f"Rainy-shift exposure ({behavior.rainy_shift_pct:.0f}%) and monthly bandh "
            f"exposure ({behavior.monthly_bandh_exposure} day(s)/month) are the main "
            "behaviour signals for income protection."
        )
    elif product.coverage_type == "accident":
        parts.append(
            f"Night-shift ({behavior.night_shift_pct:.0f}%), high-risk-area "
            f"({behavior.high_risk_area_shift_pct:.0f}%), and shift-length "
            f"({behavior.average_shift_hours:.1f} h) exposure are the main behaviour signals "
            "for accident cover."
        )
    elif product.coverage_type == "hospitalization":
        parts.append(
            f"Night-shift ({behavior.night_shift_pct:.0f}%) and high-risk-area "
            f"({behavior.high_risk_area_shift_pct:.0f}%) exposure are the main behaviour "
            "signals for hospitalization cover."
        )
    elif product.coverage_type == "vehicle_assistance":
        parts.append(
            f"Shift length ({behavior.average_shift_hours:.1f} h) and high-risk-area "
            f"({behavior.high_risk_area_shift_pct:.0f}%) exposure are the main behaviour "
            "signals for vehicle assistance."
        )
    else:
        parts.append(
            "This bundled product combines several protection types and is scored against "
            "overall shift, weather, and night-work exposure."
        )

    if product.coverage_type in existing.coverage_types:
        parts.append("You already hold cover of this type, so it is down-ranked.")
    else:
        parts.append("Your uploaded policies do not currently include this cover type.")

    limit = (
        f"INR {product.coverage_limit_inr:,.0f}"
        if product.coverage_limit_inr is not None
        else "not stated"
    )
    exclusions = ", ".join(product.exclusions[:3]) if product.exclusions else "see product terms"
    parts.append(
        f"Compare the INR {product.monthly_premium_inr:,.0f}/month premium, coverage limit "
        f"({limit}), waiting period ({product.waiting_period_days} day(s)), and exclusions "
        f"({exclusions}); confirm final terms with the insurer."
    )
    if product.claim_rate_basis == "synthetic_demo":
        parts.append("Catalogue prices and claim-rate figures are synthetic demo data.")
    return " ".join(parts)[:2000]


def rank_products(
    products: list[ProductInput],
    behavior: BehaviorInput,
    existing: ExistingCoverage,
) -> list[RankedProduct]:
    """Return ranked products, excluding products the rider already holds."""

    scored: list[tuple[ProductInput, float, float, bool]] = []
    for product in products:
        if product.id in existing.product_ids:
            continue
        fit = behavior_fit(product.coverage_type, behavior)
        score = score_product(product, behavior, existing)
        is_gap = product.coverage_type not in existing.coverage_types
        scored.append((product, score, fit, is_gap))

    scored.sort(
        key=lambda row: (
            -row[1],
            0 if row[3] else 1,
            row[0].monthly_premium_inr,
            row[0].product_code,
        )
    )

    ranked: list[RankedProduct] = []
    for index, (product, score, fit, is_gap) in enumerate(scored, start=1):
        ranked.append(
            RankedProduct(
                rank=index,
                product=product,
                score=score,
                rationale=build_rationale(
                    rank=index,
                    product=product,
                    behavior=behavior,
                    existing=existing,
                    score=score,
                ),
                coverage_gaps_addressed=coverage_gaps(product, existing),
                behavior_fit=fit,
                is_coverage_gap=is_gap,
            )
        )
    return ranked
