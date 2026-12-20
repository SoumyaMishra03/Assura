"""Durable claim assessment jobs and versioned readiness reports."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy.orm import Session, sessionmaker

from app.component2.evidence import EvidenceRequirement, build_evidence_checklist
from app.component2.guardrails import validate_non_adjudicative_text
from app.component2.lifecycle import transition_claim
from app.component2.matching import match_and_persist_policies
from app.component2.models import Claim, ClaimReadinessReport
from app.component2.policy_context import (
    DatabasePolicyContextReader,
    PolicyContext,
    PolicyContextReader,
)
from app.component2.repository import ClaimRepository
from app.component2.schemas import StrictModel
from app.shared.core.config import Settings
from app.shared.core.time import utcnow
from app.shared.jobs.base import PermanentJobError
from app.shared.providers.structured_llm import StructuredLLMClient

logger = logging.getLogger(__name__)

PROCESS_CLAIM_ASSESSMENT_JOB = "process_claim_assessment"
PolicyContextReaderFactory = Callable[[Session], PolicyContextReader]


class ClaimReadinessNarrative(StrictModel):
    report_text: str = Field(min_length=1, max_length=4000)


def claim_input_fingerprint(claim: Claim) -> str:
    payload = {
        "incident_type": claim.incident_type,
        "rider_description": claim.rider_description,
        "structured_profile": claim.structured_profile or {},
        "evidence": sorted(
            (
                evidence.evidence_type,
                evidence.content_sha256 or "",
                str(evidence.id),
                evidence.verification_status,
                evidence.description or "",
            )
            for evidence in claim.evidence
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def assessment_input_fingerprint(
    claim: Claim,
    policies: list[PolicyContext],
) -> str:
    policy_payload = [
        {
            "policy_id": str(policy.policy_id),
            "rider_id": str(policy.rider_id),
            "status": policy.status,
            "start_date": policy.start_date.isoformat() if policy.start_date else None,
            "end_date": policy.end_date.isoformat() if policy.end_date else None,
            "categories": sorted(
                (
                    category.category,
                    category.found_in_documents,
                    category.status_note,
                )
                for category in policy.categories
            ),
            "clauses": sorted(
                (
                    str(clause.clause_id),
                    clause.category,
                    clause.original_text,
                    clause.simplified_explanation,
                    str(clause.document_id),
                    clause.document_name,
                    clause.page_number,
                    clause.extraction_method,
                    clause.extraction_confidence,
                )
                for clause in policy.clauses
            ),
        }
        for policy in sorted(policies, key=lambda item: str(item.policy_id))
    ]
    canonical = json.dumps(
        {
            "claim_fingerprint": claim_input_fingerprint(claim),
            "policies": policy_payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ClaimAssessmentProcessor:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        llm_client: StructuredLLMClient,
        settings: Settings,
        policy_reader_factory: PolicyContextReaderFactory = DatabasePolicyContextReader,
    ) -> None:
        self._session_factory = session_factory
        self._llm_client = llm_client
        self._settings = settings
        self._policy_reader_factory = policy_reader_factory

    def input_fingerprint(
        self,
        session: Session,
        *,
        claim: Claim,
        rider_id: UUID,
    ) -> str:
        policies = self._rider_policies(session, rider_id)
        return assessment_input_fingerprint(claim, policies)

    def _rider_policies(self, session: Session, rider_id: UUID) -> list[PolicyContext]:
        return [
            policy
            for policy in self._policy_reader_factory(session).get_rider_policies(rider_id)
            if policy.rider_id == rider_id
        ]

    def job_handler(self) -> Callable[[dict], None]:
        def _handle(payload: dict) -> None:
            try:
                claim_id = UUID(str(payload["claim_id"]))
                rider_id = UUID(str(payload["rider_id"]))
                expected_fingerprint = str(payload["input_fingerprint"])
                job_id = UUID(str(payload["job_id"])) if payload.get("job_id") else None
            except (KeyError, TypeError, ValueError) as exc:
                raise PermanentJobError("invalid_claim_assessment_job") from exc

            self.assess(
                claim_id=claim_id,
                rider_id=rider_id,
                expected_fingerprint=expected_fingerprint,
                job_id=job_id,
            )

        return _handle

    def assess(
        self,
        *,
        claim_id: UUID,
        rider_id: UUID,
        expected_fingerprint: str,
        job_id: UUID | None,
    ) -> ClaimReadinessReport:
        try:
            report = self._assess(
                claim_id=claim_id,
                rider_id=rider_id,
                expected_fingerprint=expected_fingerprint,
                job_id=job_id,
            )
            logger.info(
                "claim_assessment_completed",
                extra={
                    "claim_id": str(claim_id),
                    "rider_id": str(rider_id),
                    "job_id": str(job_id) if job_id else None,
                    "report_version": report.version,
                    "readiness_band": report.readiness_band,
                },
            )
            return report
        except PermanentJobError:
            self._record_assessment_event(
                claim_id=claim_id,
                event_type="assessment_superseded",
                job_id=job_id,
                error_type="PermanentJobError",
            )
            raise
        except Exception as exc:
            logger.error(
                "claim_assessment_failed",
                extra={
                    "claim_id": str(claim_id),
                    "rider_id": str(rider_id),
                    "job_id": str(job_id) if job_id else None,
                    "error_type": type(exc).__name__,
                    "error_code": getattr(exc, "code", None),
                },
            )
            self._record_assessment_event(
                claim_id=claim_id,
                event_type="assessment_failed",
                job_id=job_id,
                error_type=type(exc).__name__,
            )
            raise

    def _record_assessment_event(
        self,
        *,
        claim_id: UUID,
        event_type: str,
        job_id: UUID | None,
        error_type: str,
    ) -> None:
        try:
            with self._session_factory() as session:
                claim = ClaimRepository(session).get_claim_for_job(claim_id)
                if claim is None:
                    return
                ClaimRepository(session).add_event(
                    claim_id=claim.id,
                    event_type=event_type,
                    actor_type="assistant",
                    from_status=claim.status,
                    to_status=claim.status,
                    details={
                        "job_id": str(job_id) if job_id else None,
                        "error_type": error_type,
                    },
                )
                session.commit()
        except Exception as exc:
            logger.error(
                "claim_assessment_failure_event_persist_failed",
                extra={
                    "claim_id": str(claim_id),
                    "error_type": type(exc).__name__,
                },
            )

    def _assess(
        self,
        *,
        claim_id: UUID,
        rider_id: UUID,
        expected_fingerprint: str,
        job_id: UUID | None,
    ) -> ClaimReadinessReport:
        with self._session_factory() as session:
            repository = ClaimRepository(session)
            claim = repository.get_claim(claim_id, rider_id)
            logger.info(
                "claim_assessment_started",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "job_id": str(job_id) if job_id else None,
                },
            )
            if job_id is None:
                job_id = claim.current_assessment_job_id
            if job_id is not None:
                existing = repository.report_for_job(job_id)
                if existing is not None:
                    return existing

            policies = self._rider_policies(session, rider_id)
            actual_fingerprint = assessment_input_fingerprint(claim, policies)
            if actual_fingerprint != expected_fingerprint:
                raise PermanentJobError("assessment_superseded_by_claim_update")

            latest = repository.latest_report(claim.id)
            version = latest.version + 1 if latest is not None else 1
            assessments = match_and_persist_policies(
                session,
                claim=claim,
                policies=policies,
                llm_client=self._llm_client,
                version=version,
            )
            logger.info(
                "claim_policy_matching_completed",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "policy_count": len(policies),
                    "assessment_count": len(assessments),
                },
            )

            requirements = _requirements_from_assessments(assessments)
            evidence_types = {evidence.evidence_type for evidence in claim.evidence}
            required_documents_found = any(
                category.category == "required_documents" and category.found_in_documents
                for policy in policies
                for category in policy.categories
            )
            checklist = build_evidence_checklist(
                incident_type=claim.incident_type,
                evidence_types=evidence_types,
                requirements=requirements,
                policy_terms_unknown=not required_documents_found,
            )
            missing_evidence = [
                item.model_dump(mode="json")
                for item in checklist
                if item.status in {"missing", "unknown"}
            ]

            supporting_factors = _unique_factors(assessments, "supporting_factors")
            weakening_factors = _unique_factors(assessments, "weakening_factors")
            risks = list(weakening_factors)
            profile_missing = list((claim.structured_profile or {}).get("missing_details", []))
            if profile_missing:
                weakening_factors.extend(
                    f"Incident detail is not confirmed: {item}" for item in profile_missing
                )
                risks.extend(
                    f"Assessment is limited until this detail is clarified: {item}"
                    for item in profile_missing
                )
            if not assessments:
                risks.append("No rider-owned policy was available to match against this incident.")

            readiness_band = _readiness_band(
                assessments=assessments,
                missing_evidence=missing_evidence,
                profile_missing=profile_missing,
            )
            recommended = next((item for item in assessments if item.is_recommended), None)
            recommended_actions = _recommended_actions(checklist, profile_missing)
            narrative_result = self._llm_client.generate_structured(
                "claim_readiness_synthesis",
                (
                    "Write a concise preparation summary using only the supplied "
                    "incident profile, evidence checklist, policy assessments, and "
                    "citations. Do not invent facts, policy terms, insurer decisions, "
                    "or approval probabilities. Treat pending evidence as unverified. "
                    "Call out unknown or missing inputs plainly and direct the rider "
                    "to verify citations against the complete policy. This is not "
                    "coverage advice or claim adjudication."
                ),
                {
                    "readiness_band": readiness_band,
                    "incident_profile": claim.structured_profile,
                    "missing_incident_details": profile_missing,
                    "evidence_checklist": [item.model_dump(mode="json") for item in checklist],
                    "policy_assessments": [
                        {
                            "policy_id": str(item.rider_policy_id),
                            "outcome": item.assessment.get("outcome"),
                            "rationale": item.rationale,
                            "supporting_factors": item.assessment.get("supporting_factors", []),
                            "weakening_factors": item.assessment.get("weakening_factors", []),
                            "citations": item.assessment.get("citations", []),
                        }
                        for item in assessments
                    ],
                },
                ClaimReadinessNarrative,
            )
            narrative = narrative_result.value
            validate_non_adjudicative_text(narrative.report_text)
            report_text = narrative.report_text

            session.flush()
            session.expire_all()
            refreshed_claim = repository.get_claim_for_job(claim_id)
            refreshed_policies = self._rider_policies(session, rider_id)
            if (
                refreshed_claim is None
                or assessment_input_fingerprint(refreshed_claim, refreshed_policies)
                != expected_fingerprint
            ):
                raise PermanentJobError("assessment_superseded_by_claim_update")

            if claim.status not in {"logged", "closed"}:
                next_status = (
                    "evidence_needed"
                    if readiness_band == "needs_information"
                    else "ready_for_review"
                )
                if claim.status != next_status:
                    transition_claim(
                        claim,
                        next_status,
                        repository=repository,
                        actor_type="assistant",
                        event_type="claim_assessment_finished",
                        details={"readiness_band": readiness_band},
                    )

            report = ClaimReadinessReport(
                id=uuid4(),
                claim_id=claim.id,
                recommended_assessment_id=recommended.id if recommended else None,
                version=version,
                readiness_band=readiness_band,
                estimated_success_likelihood_pct=None,
                supporting_factors=supporting_factors,
                weakening_factors=weakening_factors,
                potential_rejection_risks=risks,
                missing_evidence=missing_evidence,
                recommended_actions=recommended_actions,
                report_text=report_text,
                disclaimer=(
                    "AI-assisted preparation only; not an insurer decision or guarantee "
                    "of claim approval."
                ),
                model_provider=narrative_result.provider,
                model_name=narrative_result.model,
                created_at=utcnow(),
                source_job_id=job_id,
                source_fingerprint=actual_fingerprint,
            )
            session.add(report)
            session.flush()
            repository.add_event(
                claim_id=claim.id,
                event_type="readiness_report_created",
                actor_type="assistant",
                from_status=claim.status,
                to_status=claim.status,
                details={
                    "report_id": str(report.id),
                    "report_version": version,
                    "job_id": str(job_id) if job_id else None,
                    "readiness_band": readiness_band,
                },
            )
            session.commit()
            session.refresh(report)
            return report


def _requirements_from_assessments(assessments) -> list[EvidenceRequirement]:
    requirements: list[EvidenceRequirement] = []
    seen: set[tuple[str, str]] = set()
    for assessment in assessments:
        if assessment.assessment.get("outcome") == "unlikely":
            continue
        for item in assessment.assessment.get("required_evidence", []):
            key = (item["evidence_type"], item["clause_id"])
            if key in seen:
                continue
            seen.add(key)
            requirements.append(
                EvidenceRequirement(
                    evidence_type=item["evidence_type"],
                    rationale=item["rationale"],
                    source_clause_id=UUID(item["clause_id"]),
                    required=True,
                )
            )
    return requirements


def _unique_factors(assessments, field: str) -> list[str]:
    values = {
        factor for assessment in assessments for factor in assessment.assessment.get(field, [])
    }
    return sorted(values)


def _readiness_band(
    *,
    assessments,
    missing_evidence: list[dict],
    profile_missing: list[str],
) -> str:
    if not assessments or all(item.assessment.get("outcome") == "unlikely" for item in assessments):
        return "no_matching_policy"
    if profile_missing or any(
        item.get("status") in {"missing", "unknown"} for item in missing_evidence
    ):
        return "needs_information"
    return "potentially_ready_for_review"


def _recommended_actions(checklist, profile_missing: list[str]) -> list[str]:
    actions = [f"Clarify this incident detail: {item}" for item in profile_missing]
    actions.extend(
        f"Consider providing {item.evidence_type}: {item.rationale}"
        for item in checklist
        if item.status in {"missing", "not_provided"}
    )
    if not actions:
        actions.append(
            "Review the cited policy wording and verify all details against the original documents."
        )
    return actions
