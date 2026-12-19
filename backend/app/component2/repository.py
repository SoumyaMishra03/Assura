"""Rider-scoped persistence operations for Component 2."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.component2.models import (
    Claim,
    ClaimEvent,
    ClaimEvidence,
    ClaimPolicyAssessment,
    ClaimReadinessReport,
)
from app.shared.core.errors import NotFoundError
from app.shared.core.time import utcnow
from app.shared.db.models import Rider
from app.shared.jobs.models import BackgroundJob


class ClaimRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure_rider(self, rider_id: UUID) -> Rider:
        rider = self.session.get(Rider, rider_id)
        if rider is None:
            raise NotFoundError("Rider not found.", code="rider_not_found")
        return rider

    def get_claim(self, claim_id: UUID, rider_id: UUID) -> Claim:
        claim = self.session.scalar(
            select(Claim)
            .where(Claim.id == claim_id, Claim.rider_id == rider_id)
            .options(selectinload(Claim.evidence))
        )
        if claim is None:
            raise NotFoundError("Claim not found.", code="claim_not_found")
        return claim

    def get_claim_for_update(self, claim_id: UUID, rider_id: UUID) -> Claim:
        claim = self.session.scalar(
            select(Claim)
            .where(Claim.id == claim_id, Claim.rider_id == rider_id)
            .with_for_update()
            .options(selectinload(Claim.evidence))
        )
        if claim is None:
            raise NotFoundError("Claim not found.", code="claim_not_found")
        return claim

    def get_claim_for_job(self, claim_id: UUID) -> Claim | None:
        return self.session.scalar(
            select(Claim).where(Claim.id == claim_id).options(selectinload(Claim.evidence))
        )

    def find_by_idempotency_key(self, rider_id: UUID, key: str) -> Claim | None:
        return self.session.scalar(
            select(Claim).where(
                Claim.rider_id == rider_id,
                Claim.idempotency_key == key,
            )
        )

    def find_evidence_by_hash(self, claim_id: UUID, content_sha256: str) -> ClaimEvidence | None:
        return self.session.scalar(
            select(ClaimEvidence).where(
                ClaimEvidence.claim_id == claim_id,
                ClaimEvidence.content_sha256 == content_sha256,
            )
        )

    def get_evidence(self, evidence_id: UUID, claim_id: UUID) -> ClaimEvidence:
        evidence = self.session.scalar(
            select(ClaimEvidence).where(
                ClaimEvidence.id == evidence_id,
                ClaimEvidence.claim_id == claim_id,
            )
        )
        if evidence is None:
            raise NotFoundError("Evidence not found.", code="claim_evidence_not_found")
        return evidence

    def latest_report(self, claim_id: UUID) -> ClaimReadinessReport | None:
        return self.session.scalar(
            select(ClaimReadinessReport)
            .where(ClaimReadinessReport.claim_id == claim_id)
            .order_by(ClaimReadinessReport.version.desc())
            .limit(1)
        )

    def report_for_job(self, job_id: UUID) -> ClaimReadinessReport | None:
        return self.session.scalar(
            select(ClaimReadinessReport).where(ClaimReadinessReport.source_job_id == job_id)
        )

    def assessments_for_version(self, claim_id: UUID, version: int) -> list[ClaimPolicyAssessment]:
        return list(
            self.session.scalars(
                select(ClaimPolicyAssessment)
                .where(
                    ClaimPolicyAssessment.claim_id == claim_id,
                    ClaimPolicyAssessment.version == version,
                )
                .order_by(ClaimPolicyAssessment.rank)
            )
        )

    def assessment_status(self, claim: Claim) -> tuple[str, UUID | None]:
        job_id = claim.current_assessment_job_id
        if job_id is not None:
            job = self.session.get(BackgroundJob, job_id)
            if job is not None:
                return job.status, job.id
        if self.latest_report(claim.id) is not None:
            return "succeeded", None
        latest_event = self.session.scalar(
            select(ClaimEvent)
            .where(
                ClaimEvent.claim_id == claim.id,
                ClaimEvent.event_type.in_(
                    {
                        "assessment_failed",
                        "assessment_superseded",
                        "assessment_queued",
                        "readiness_report_created",
                        "claim_details_corrected",
                        "evidence_uploaded",
                    }
                ),
            )
            .order_by(ClaimEvent.created_at.desc(), ClaimEvent.id.desc())
            .limit(1)
        )
        if latest_event is not None:
            if latest_event.event_type == "assessment_failed":
                return "failed", None
            if latest_event.event_type == "assessment_superseded":
                return "stale", None
        return "not_started", None

    def add_event(
        self,
        *,
        claim_id: UUID,
        event_type: str,
        actor_type: str,
        from_status: str | None = None,
        to_status: str | None = None,
        details: dict | None = None,
        created_at: datetime | None = None,
    ) -> ClaimEvent:
        event = ClaimEvent(
            id=uuid4(),
            claim_id=claim_id,
            event_type=event_type,
            actor_type=actor_type,
            from_status=from_status,
            to_status=to_status,
            details=details or {},
            created_at=created_at or utcnow(),
        )
        self.session.add(event)
        self.session.flush()
        return event

    def list_events(self, claim_id: UUID) -> list[ClaimEvent]:
        return list(
            self.session.scalars(
                select(ClaimEvent)
                .where(ClaimEvent.claim_id == claim_id)
                .order_by(ClaimEvent.created_at, ClaimEvent.id)
            )
        )
