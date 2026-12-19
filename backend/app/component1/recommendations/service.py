"""Behaviour-aware recommendation application service."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.component1.policies.models import InsuranceProduct, RiderBehaviorProfile, RiderPolicy
from app.component1.policies.repository import PolicyRepository
from app.component1.recommendations.models import PolicyRecommendation, RecommendationRun
from app.component1.recommendations.ranking import (
    BehaviorInput,
    ExistingCoverage,
    ProductInput,
    RankedProduct,
    claim_rate_caveat,
    rank_products,
)
from app.component1.recommendations.schemas import (
    ClaimRateEvidenceOut,
    RecommendationItemOut,
    RecommendationRunOut,
)
from app.shared.core.errors import ConflictError, NotFoundError

BASE_CAVEATS = [
    (
        "The prototype product catalogue is synthetic demo data: prices, limits, waiting "
        "periods, exclusions, and claim-rate figures are illustrative, not verified insurer terms."
    ),
    (
        "Claim-rate percentages, where shown, are not verified insurer statistics and are not "
        "a prediction or guarantee of claim approval."
    ),
    (
        "Recommendations are based on the stated behaviour profile and do not constitute "
        "financial, legal, or insurance advice."
    ),
]


class RecommendationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = PolicyRepository(session)

    def recommend(self, *, rider_id: UUID, limit: int) -> RecommendationRunOut:
        self.repo.get_rider_or_404(rider_id)
        profile = self.repo.get_behavior(rider_id)
        if profile is None:
            raise ConflictError(
                "A behaviour profile is required before recommendations can be generated.",
                code="behavior_profile_required",
            )

        behavior = self._behavior_input(profile)
        products = self.repo.list_active_products()
        existing = self._existing_coverage(rider_id)
        ranked = rank_products(
            [self._product_input(product) for product in products], behavior, existing
        )
        selected = ranked[:limit]

        run = RecommendationRun(
            rider_id=rider_id,
            behavior_snapshot=behavior.snapshot(),
            inputs_source=profile.profile_source,
        )
        self.session.add(run)
        self.session.flush()
        for item in selected:
            self.session.add(
                PolicyRecommendation(
                    recommendation_run_id=run.id,
                    product_id=item.product.id,
                    rank=item.rank,
                    suitability_score=Decimal(str(item.score)),
                    rationale=item.rationale,
                    coverage_gaps_addressed=list(item.coverage_gaps_addressed),
                )
            )
        self.session.commit()
        self.session.refresh(run)

        caveats = list(BASE_CAVEATS)
        if profile.profile_source == "synthetic_demo":
            caveats.append(
                "The behaviour profile used for this run is synthetic demo data, "
                "not rider-reported."
            )
        else:
            caveats.append(
                f"Behaviour profile source: {profile.profile_source}; observation window: "
                f"{profile.observation_days} day(s)."
            )

        return RecommendationRunOut(
            run_id=run.id,
            rider_id=rider_id,
            generated_at=run.generated_at,
            inputs_source=profile.profile_source,
            behavior_snapshot=behavior.snapshot(),
            caveats=caveats,
            items=[self._item_out(item) for item in selected],
        )

    def get_run(self, *, run_id: UUID, rider_id: UUID) -> RecommendationRunOut:
        self.repo.get_rider_or_404(rider_id)
        run = self.session.scalar(
            select(RecommendationRun)
            .options(
                selectinload(RecommendationRun.items).selectinload(PolicyRecommendation.product)
            )
            .where(
                RecommendationRun.id == run_id,
                RecommendationRun.rider_id == rider_id,
            )
        )
        if run is None:
            raise NotFoundError("Recommendation run not found.", code="recommendation_not_found")

        caveats = list(BASE_CAVEATS)
        if run.inputs_source == "synthetic_demo":
            caveats.append(
                "The behaviour profile used for this run is synthetic demo data, "
                "not rider-reported."
            )
        else:
            caveats.append(f"Behaviour profile source: {run.inputs_source}.")

        return RecommendationRunOut(
            run_id=run.id,
            rider_id=run.rider_id,
            generated_at=run.generated_at,
            inputs_source=run.inputs_source,
            behavior_snapshot=dict(run.behavior_snapshot or {}),
            caveats=caveats,
            items=[
                self._item_out_from_row(row)
                for row in sorted(run.items, key=lambda item: item.rank)
            ],
        )

    # Helpers ---------------------------------------------------------------
    @staticmethod
    def _behavior_input(profile: RiderBehaviorProfile) -> BehaviorInput:
        return BehaviorInput(
            observation_days=profile.observation_days,
            average_shift_hours=float(profile.average_shift_hours or 0),
            night_shift_pct=float(profile.night_shift_pct or 0),
            rainy_shift_pct=float(profile.rainy_shift_pct or 0),
            high_risk_area_shift_pct=float(profile.high_risk_area_shift_pct or 0),
            monthly_bandh_exposure=profile.monthly_bandh_exposure,
            profile_source=profile.profile_source,
        )

    @staticmethod
    def _product_input(product: InsuranceProduct) -> ProductInput:
        return ProductInput(
            id=product.id,
            product_code=product.product_code,
            insurer_name=product.insurer_name,
            product_name=product.product_name,
            coverage_type=product.coverage_type,
            description=product.description,
            monthly_premium_inr=float(product.monthly_premium_inr),
            coverage_limit_inr=(
                float(product.coverage_limit_inr)
                if product.coverage_limit_inr is not None
                else None
            ),
            waiting_period_days=product.waiting_period_days,
            claim_rate_pct=(
                float(product.claim_rate_pct) if product.claim_rate_pct is not None else None
            ),
            claim_rate_basis=product.claim_rate_basis,
            eligible_conditions=list(product.eligible_conditions or []),
            exclusions=list(product.exclusions or []),
        )

    def _existing_coverage(self, rider_id: UUID) -> ExistingCoverage:
        policies = list(
            self.session.scalars(
                select(RiderPolicy)
                .options(
                    selectinload(RiderPolicy.product),
                    selectinload(RiderPolicy.category_statuses),
                )
                .where(RiderPolicy.rider_id == rider_id)
            )
        )
        product_ids = frozenset(
            policy.product_id for policy in policies if policy.product_id is not None
        )
        coverage_types = frozenset(
            policy.product.coverage_type for policy in policies if policy.product is not None
        )
        found_categories = frozenset(
            status.category
            for policy in policies
            for status in policy.category_statuses
            if status.found_in_documents
        )
        return ExistingCoverage(
            product_ids=product_ids,
            coverage_types=coverage_types,
            found_categories=found_categories,
        )

    @staticmethod
    def _evidence(product: ProductInput) -> ClaimRateEvidenceOut:
        return ClaimRateEvidenceOut(
            claim_rate_pct=product.claim_rate_pct,
            basis=product.claim_rate_basis,
            note=claim_rate_caveat(product),
        )

    @classmethod
    def _item_out(cls, item: RankedProduct) -> RecommendationItemOut:
        product = item.product
        return RecommendationItemOut(
            rank=item.rank,
            product_id=product.id,
            product_code=product.product_code,
            insurer_name=product.insurer_name,
            product_name=product.product_name,
            coverage_type=product.coverage_type,
            description=product.description,
            monthly_premium_inr=product.monthly_premium_inr,
            coverage_limit_inr=product.coverage_limit_inr,
            waiting_period_days=product.waiting_period_days,
            eligible_conditions=product.eligible_conditions,
            exclusions=product.exclusions,
            suitability_score=item.score,
            rationale=item.rationale,
            coverage_gaps_addressed=item.coverage_gaps_addressed,
            claim_rate_evidence=cls._evidence(product),
        )

    @classmethod
    def _item_out_from_row(cls, row: PolicyRecommendation) -> RecommendationItemOut:
        product = cls._product_input(row.product)
        return RecommendationItemOut(
            rank=row.rank,
            product_id=product.id,
            product_code=product.product_code,
            insurer_name=product.insurer_name,
            product_name=product.product_name,
            coverage_type=product.coverage_type,
            description=product.description,
            monthly_premium_inr=product.monthly_premium_inr,
            coverage_limit_inr=product.coverage_limit_inr,
            waiting_period_days=product.waiting_period_days,
            eligible_conditions=product.eligible_conditions,
            exclusions=product.exclusions,
            suitability_score=float(row.suitability_score),
            rationale=row.rationale,
            coverage_gaps_addressed=list(row.coverage_gaps_addressed or []),
            claim_rate_evidence=cls._evidence(product),
        )
