"""Component 1 recommendation routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.core.errors import ForbiddenError
from app.deps import DbSession, RiderHeader
from app.modules.recommendations.schemas import RecommendationRequest, RecommendationRunOut
from app.modules.recommendations.service import RecommendationService

router = APIRouter(tags=["recommendations"])


@router.post(
    "/recommendations",
    response_model=RecommendationRunOut,
    status_code=201,
    summary="Generate ranked, behaviour-aware policy recommendations",
)
def create_recommendations(
    payload: RecommendationRequest,
    rider: RiderHeader,
    session: DbSession,
) -> RecommendationRunOut:
    if payload.rider_id is not None and payload.rider_id != rider:
        raise ForbiddenError(
            "Rider header does not match the requested rider.",
            code="rider_scope_mismatch",
        )
    return RecommendationService(session).recommend(rider_id=rider, limit=payload.limit)


@router.get(
    "/recommendations/{run_id}",
    response_model=RecommendationRunOut,
    summary="Retrieve a stored recommendation run",
)
def get_recommendations(
    run_id: UUID,
    rider: RiderHeader,
    session: DbSession,
) -> RecommendationRunOut:
    return RecommendationService(session).get_run(run_id=run_id, rider_id=rider)
