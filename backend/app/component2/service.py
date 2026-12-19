"""Small application interface coordinating the claim workflow modules."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.component2.evidence import EvidenceService, EvidenceUploadResult
from app.component2.intake import ClaimIntakeService
from app.component2.lifecycle import (
    ensure_claim_editable,
    record_claim_event,
    transition_claim,
)
from app.component2.models import Claim, ClaimReadinessReport
from app.component2.readiness import (
    PROCESS_CLAIM_ASSESSMENT_JOB,
    ClaimAssessmentProcessor,
)
from app.component2.repository import ClaimRepository
from app.component2.schemas import (
    AssessmentStatus,
    ClaimAssessmentStatusOut,
    ClaimCorrectionIn,
    ClaimCorrectionOut,
    ClaimDetailOut,
    ClaimEvidenceOut,
    ClaimIntakeIn,
    ClaimIntakeOut,
    ClaimLogOut,
    ClaimPolicyAssessmentOut,
    ClaimProfile,
    ClaimReadinessReportOut,
    ClauseCitation,
    EvidenceType,
)
from app.shared.core.errors import ConflictError
from app.shared.core.time import utcnow
from app.shared.jobs.base import JobQueue
from app.shared.jobs.models import BackgroundJob

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClaimAssessmentResult:
    status: AssessmentStatus
    job_id: UUID | None
    report: ClaimReadinessReportOut | None


class ClaimsService:
    """Coordinate intake, evidence, assessment, and local logging operations."""

    def __init__(
        self,
        *,
        intake: ClaimIntakeService,
        evidence: EvidenceService,
        assessment: ClaimAssessmentProcessor,
        queue: JobQueue,
    ) -> None:
        self._intake = intake
        self._evidence = evidence
        self._assessment = assessment
        self._queue = queue

    def create_intake(
        self,
        session: Session,
        *,
        rider_id: UUID,
        payload: ClaimIntakeIn,
        idempotency_key: str | None,
    ) -> ClaimIntakeOut:
        result = self._intake.intake(
            session,
            rider_id=rider_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )
        return ClaimIntakeOut(
            claim_id=result.claim.id,
            rider_id=result.claim.rider_id,
            status=result.claim.status,
            source_channel=result.claim.source_channel,
            voice_session_id=result.claim.voice_session_id,
            profile=result.profile,
            duplicate=result.duplicate,
        )

    def create_voice_intake(
        self,
        session: Session,
        *,
        rider_id: UUID,
        audio: bytes,
        filename: str | None,
        language_code: str,
        idempotency_key: str | None,
    ) -> ClaimIntakeOut:
        result = self._intake.transcribe_and_intake(
            session,
            rider_id=rider_id,
            audio=audio,
            filename=filename,
            language_code=language_code,
            idempotency_key=idempotency_key,
        )
        return ClaimIntakeOut(
            claim_id=result.claim.id,
            rider_id=result.claim.rider_id,
            status=result.claim.status,
            source_channel=result.claim.source_channel,
            voice_session_id=result.claim.voice_session_id,
            profile=result.profile,
            duplicate=result.duplicate,
        )

    def get_claim(self, session: Session, *, claim_id: UUID, rider_id: UUID) -> ClaimDetailOut:
        repository = ClaimRepository(session)
        claim = repository.get_claim(claim_id, rider_id)
        assessment_status, _ = repository.assessment_status(claim)
        logger.info(
            "claim_retrieved",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "claim_status": claim.status,
            },
        )
        return _claim_detail(claim, _assessment_status(assessment_status))

    def correct_claim(
        self,
        session: Session,
        *,
        claim_id: UUID,
        rider_id: UUID,
        correction: ClaimCorrectionIn,
    ) -> ClaimCorrectionOut:
        repository = ClaimRepository(session)
        claim = repository.get_claim_for_update(claim_id, rider_id)
        self._intake.update(
            session,
            claim=claim,
            updated_fields=correction.model_dump(exclude_unset=True, mode="json"),
        )
        refreshed = repository.get_claim(claim_id, rider_id)
        status, _ = repository.assessment_status(refreshed)
        return ClaimCorrectionOut(
            **_claim_detail(refreshed, _assessment_status(status)).model_dump()
        )

    def upload_evidence(
        self,
        session: Session,
        *,
        rider_id: UUID,
        claim_id: UUID,
        evidence_type: EvidenceType,
        filename: str | None,
        declared_mime: str | None,
        description: str | None,
        data: bytes,
    ) -> EvidenceUploadResult:
        return self._evidence.upload(
            session,
            rider_id=rider_id,
            claim_id=claim_id,
            evidence_type=evidence_type,
            filename=filename,
            declared_mime=declared_mime,
            description=description,
            data=data,
        )

    def assess(self, session: Session, *, claim_id: UUID, rider_id: UUID) -> ClaimAssessmentResult:
        repository = ClaimRepository(session)
        claim = repository.get_claim_for_update(claim_id, rider_id)
        ensure_claim_editable(claim)
        fingerprint = self._assessment.input_fingerprint(
            session,
            claim=claim,
            rider_id=rider_id,
        )
        latest_report = repository.latest_report(claim.id)
        if latest_report is not None and latest_report.source_fingerprint == fingerprint:
            return ClaimAssessmentResult(
                status="succeeded",
                job_id=latest_report.source_job_id,
                report=_readiness_report(repository, latest_report),
            )

        current_job = (
            session.get(BackgroundJob, claim.current_assessment_job_id)
            if claim.current_assessment_job_id is not None
            else None
        )
        if (
            current_job is not None
            and current_job.status in {"pending", "running"}
            and current_job.payload.get("input_fingerprint") == fingerprint
        ):
            return ClaimAssessmentResult(
                status=_assessment_status(current_job.status),
                job_id=current_job.id,
                report=None,
            )

        job_id = self._queue.enqueue(
            session,
            PROCESS_CLAIM_ASSESSMENT_JOB,
            {
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "input_fingerprint": fingerprint,
            },
        )
        inline_job = job_id.int == 0
        if not inline_job:
            queued_job = session.get(BackgroundJob, job_id)
            if queued_job is not None:
                queued_job.payload = {**queued_job.payload, "job_id": str(job_id)}
        claim.current_assessment_job_id = None if inline_job else job_id
        record_claim_event(
            claim,
            repository=repository,
            event_type="assessment_queued",
            actor_type="assistant",
            details={"job_id": str(job_id) if not inline_job else None},
        )
        session.commit()
        logger.info(
            "claim_assessment_queued",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "job_id": str(job_id) if not inline_job else None,
                "duplicate": False,
            },
        )

        self._queue.drain()
        session.refresh(claim)
        latest_report = repository.latest_report(claim.id)
        if inline_job and latest_report is not None:
            return ClaimAssessmentResult(
                status="succeeded",
                job_id=None,
                report=_readiness_report(repository, latest_report),
            )
        if inline_job:
            status, _ = repository.assessment_status(claim)
            if status == "failed":
                return ClaimAssessmentResult(
                    status="failed",
                    job_id=None,
                    report=None,
                )
        return ClaimAssessmentResult(
            status="pending",
            job_id=job_id if not inline_job else None,
            report=None,
        )

    def get_readiness(
        self, session: Session, *, claim_id: UUID, rider_id: UUID
    ) -> ClaimAssessmentStatusOut:
        repository = ClaimRepository(session)
        claim = repository.get_claim(claim_id, rider_id)
        job_status, job_id = repository.assessment_status(claim)
        report = repository.latest_report(claim.id)

        if (
            report is not None
            and report.source_fingerprint is not None
            and report.source_fingerprint
            != self._assessment.input_fingerprint(session, claim=claim, rider_id=rider_id)
            and job_status not in {"pending", "running"}
        ):
            job_status = "stale"
            logger.info(
                "claim_readiness_stale",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "report_version": report.version if report else None,
                },
            )
        logger.info(
            "claim_readiness_retrieved",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "assessment_status": job_status,
                "report_version": report.version if report else None,
            },
        )
        return ClaimAssessmentStatusOut(
            claim_id=claim.id,
            assessment_status=_assessment_status(job_status),
            job_id=job_id,
            report=(_readiness_report(repository, report) if report is not None else None),
        )

    def log_claim(self, session: Session, *, claim_id: UUID, rider_id: UUID) -> ClaimLogOut:
        repository = ClaimRepository(session)
        claim = repository.get_claim_for_update(claim_id, rider_id)
        if claim.status == "closed":
            raise ConflictError(
                "Closed claims cannot be logged again.",
                code="claim_already_closed",
            )
        if claim.status == "logged":
            return self._local_log_result(repository, claim)
        if not claim.incident_type or not (claim.incident_summary or "").strip():
            raise ConflictError(
                "Incident type and a clear incident summary are required before local logging.",
                code="claim_intake_incomplete",
            )

        report = repository.latest_report(claim.id)
        claim.logged_at = utcnow()
        transition_claim(
            claim,
            "logged",
            repository=repository,
            actor_type="rider",
            event_type="claim_logged_locally",
            details={"report_version": report.version if report else None},
        )
        session.commit()
        session.refresh(claim)
        logger.info(
            "claim_logged_locally",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "status": claim.status,
                "report_version": report.version if report else None,
            },
        )
        return self._local_log_result(repository, claim)

    def _local_log_result(self, repository: ClaimRepository, claim: Claim) -> ClaimLogOut:
        report = repository.latest_report(claim.id)
        current_report = report
        if (
            report is not None
            and report.source_fingerprint is not None
            and report.source_fingerprint
            != self._assessment.input_fingerprint(
                repository.session,
                claim=claim,
                rider_id=claim.rider_id,
            )
        ):
            current_report = None

        caveats: list[str] = []
        if current_report is None:
            caveats.append("No current readiness report is available.")
        else:
            caveats.extend(current_report.weakening_factors)
            caveats.extend(current_report.potential_rejection_risks)
            caveats.extend(current_report.recommended_actions)
            for item in current_report.missing_evidence:
                evidence_type = item.get("evidence_type", "evidence")
                if item.get("status") in {"missing", "unknown"}:
                    caveats.append(f"{evidence_type} evidence remains {item.get('status')}.")
        profile_missing = (claim.structured_profile or {}).get("missing_details", [])
        caveats.extend(f"Incident detail not confirmed: {item}" for item in profile_missing)

        selected_rationale: str | None = None
        if current_report is not None:
            assessments = repository.assessments_for_version(claim.id, current_report.version)
            selected = next((item for item in assessments if item.is_recommended), None)
            if selected is not None:
                selected_rationale = selected.rationale
        if current_report is None and report is not None:
            caveats.append("The latest report predates a claim detail or evidence change.")

        return ClaimLogOut(
            claim_id=claim.id,
            status="logged",
            logged_at=claim.logged_at or utcnow(),
            report_version=current_report.version if current_report else None,
            selected_policy_rationale=selected_rationale,
            caveats=sorted(set(caveats)),
        )


def _claim_detail(claim: Claim, status: AssessmentStatus) -> ClaimDetailOut:
    profile_values = {
        key: value
        for key, value in (claim.structured_profile or {}).items()
        if key in ClaimProfile.model_fields
    }
    profile_values.update(
        {
            "incident_type": claim.incident_type,
            "incident_summary": claim.incident_summary
            or "Summary not available; review the original incident description.",
            "incident_at": claim.incident_at,
            "incident_location": claim.incident_location,
            "latitude": claim.latitude,
            "longitude": claim.longitude,
            "estimated_income_loss_inr": claim.estimated_income_loss_inr,
        }
    )
    profile = ClaimProfile.model_validate(profile_values)
    evidence = [
        ClaimEvidenceOut(
            evidence_id=item.id,
            evidence_type=item.evidence_type,
            original_filename=item.original_filename,
            description=item.description,
            verification_status=item.verification_status,
            uploaded_at=item.uploaded_at,
        )
        for item in claim.evidence
    ]
    return ClaimDetailOut(
        claim_id=claim.id,
        rider_id=claim.rider_id,
        incident_type=claim.incident_type,
        status=claim.status,
        source_channel=claim.source_channel,
        rider_description=claim.rider_description,
        incident_summary=claim.incident_summary,
        incident_at=claim.incident_at,
        incident_location=claim.incident_location,
        latitude=claim.latitude,
        longitude=claim.longitude,
        estimated_income_loss_inr=claim.estimated_income_loss_inr,
        profile=profile,
        evidence=evidence,
        reported_at=claim.reported_at,
        logged_at=claim.logged_at,
        assessment_status=status,
    )


def _assessment_status(value: str) -> AssessmentStatus:
    if value in {"pending", "running", "succeeded", "failed", "stale"}:
        return value  # type: ignore[return-value]
    return "not_started"


def _readiness_report(
    repository: ClaimRepository,
    report: ClaimReadinessReport,
) -> ClaimReadinessReportOut:
    assessments = repository.assessments_for_version(report.claim_id, report.version)
    outputs = [
        ClaimPolicyAssessmentOut(
            assessment_id=item.id,
            policy_id=item.rider_policy_id,
            rank=item.rank,
            version=item.version,
            fit_score=item.fit_score,
            outcome=item.assessment.get("outcome", "uncertain"),
            is_recommended=item.is_recommended,
            rationale=item.rationale,
            supporting_factors=item.assessment.get("supporting_factors", []),
            weakening_factors=item.assessment.get("weakening_factors", []),
            citations=[
                ClauseCitation.model_validate(citation)
                for citation in item.assessment.get("citations", [])
            ],
        )
        for item in assessments
    ]
    return ClaimReadinessReportOut(
        report_id=report.id,
        version=report.version,
        readiness_band=report.readiness_band,
        supporting_factors=report.supporting_factors,
        weakening_factors=report.weakening_factors,
        potential_rejection_risks=report.potential_rejection_risks,
        missing_evidence=report.missing_evidence,
        recommended_actions=report.recommended_actions,
        assessments=outputs,
        report_text=report.report_text,
        created_at=report.created_at,
        disclaimer=report.disclaimer,
    )
