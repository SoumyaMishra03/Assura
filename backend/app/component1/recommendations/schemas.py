"""Pydantic request/response contracts for recommendation routes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

RecommendationInputSource = Literal["rider_reported", "partner_platform", "synthetic_demo"]
ClaimRateBasis = Literal["synthetic_demo", "verified_insurer_data", "not_available"]


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rider_id: UUID | None = None
    limit: int = Field(default=5, ge=1, le=10)


class ClaimRateEvidenceOut(BaseModel):
    claim_rate_pct: float | None
    basis: ClaimRateBasis
    note: str


class RecommendationItemOut(BaseModel):
    rank: int
    product_id: UUID
    product_code: str
    insurer_name: str
    product_name: str
    coverage_type: str
    description: str
    monthly_premium_inr: float
    coverage_limit_inr: float | None
    waiting_period_days: int
    eligible_conditions: list[str]
    exclusions: list[str]
    suitability_score: float
    rationale: str
    coverage_gaps_addressed: list[str]
    claim_rate_evidence: ClaimRateEvidenceOut


class RecommendationRunOut(BaseModel):
    run_id: UUID
    rider_id: UUID
    generated_at: datetime
    inputs_source: RecommendationInputSource
    behavior_snapshot: dict[str, object]
    caveats: list[str]
    items: list[RecommendationItemOut]
