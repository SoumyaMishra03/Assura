"""Policy-to-claim matching with deterministic checks and cited model analysis."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy.orm import Session

from app.component2.guardrails import validate_non_adjudicative_text
from app.component2.models import Claim, ClaimPolicyAssessment
from app.component2.policy_context import PolicyClauseContext, PolicyContext
from app.component2.schemas import EvidenceType, StrictModel
from app.shared.core.errors import ProviderMalformedOutputError
from app.shared.core.time import utcnow
from app.shared.providers.structured_llm import StructuredLLMClient

logger = logging.getLogger(__name__)
MATCH_TASK = "claim_policy_matching"


class RequiredEvidenceDraft(StrictModel):
    evidence_type: EvidenceType
    clause_id: UUID
    rationale: str = Field(min_length=1, max_length=500)


class PolicyMatchDecision(StrictModel):
    policy_id: UUID
    outcome: Literal["potential_match", "uncertain", "unlikely"]
    rationale: str = Field(min_length=1, max_length=2000)
    supporting_clause_ids: list[UUID] = Field(default_factory=list, max_length=30)
    weakening_clause_ids: list[UUID] = Field(default_factory=list, max_length=30)
    required_evidence: list[RequiredEvidenceDraft] = Field(default_factory=list, max_length=20)


class PolicyMatchBatch(StrictModel):
    assessments: list[PolicyMatchDecision] = Field(max_length=100)


def match_and_persist_policies(
    session: Session,
    *,
    claim: Claim,
    policies: list[PolicyContext],
    llm_client: StructuredLLMClient,
    version: int,
) -> list[ClaimPolicyAssessment]:
    if not policies:
        return []

    result = llm_client.generate_structured(
        MATCH_TASK,
        (
            "Compare the incident facts with only the supplied policy context. Do not "
            "make an insurer decision or estimate approval probability. Return one "
            "assessment for every supplied policy_id. Cite only supplied clause IDs. "
            "If terms are absent or ambiguous, choose uncertain. Required evidence "
            "must cite a clause in the required_documents category."
        ),
        {
            "incident": {
                "incident_type": claim.incident_type,
                "incident_summary": claim.incident_summary,
                "incident_at": claim.incident_at.isoformat() if claim.incident_at else None,
                "incident_location": claim.incident_location,
                "estimated_income_loss_inr": (
                    str(claim.estimated_income_loss_inr)
                    if claim.estimated_income_loss_inr is not None
                    else None
                ),
                "profile": claim.structured_profile,
            },
            "policies": [_policy_payload(policy) for policy in policies],
        },
        PolicyMatchBatch,
    )
    logger.info(
        "claim_policy_match_generated",
        extra={"provider": result.provider, "model": result.model},
    )
    decisions = result.value
    decisions_by_id = _validate_decisions(policies, decisions.assessments)
    for decision in decisions.assessments:
        validate_non_adjudicative_text(
            decision.rationale,
            *(item.rationale for item in decision.required_evidence),
        )

    selected_outcomes: list[tuple[PolicyContext, PolicyMatchDecision, str, Decimal, list[str]]] = []
    for policy in policies:
        decision = decisions_by_id[policy.policy_id]
        outcome, deterministic_factors = _apply_deterministic_checks(
            claim=claim,
            policy=policy,
            model_outcome=decision.outcome,
        )
        fit_score = _fit_score(outcome)
        selected_outcomes.append((policy, decision, outcome, fit_score, deterministic_factors))

    recommended_policy_id: UUID | None = None
    eligible = [item for item in selected_outcomes if item[2] in {"potential_match", "uncertain"}]
    if eligible:
        recommended_policy_id = max(eligible, key=lambda item: item[3])[0].policy_id

    persisted: list[ClaimPolicyAssessment] = []
    for rank, (policy, decision, outcome, score, deterministic_factors) in enumerate(
        sorted(selected_outcomes, key=lambda item: (-item[3], str(item[0].policy_id))),
        start=1,
    ):
        _validate_citations(policy, decision)
        citations = _citations_for_decision(policy, decision)
        supporting_factors = [
            f"Relevant {citation.category} wording appears in {citation.document_name}, page "
            f"{citation.page_number}."
            for citation in citations
            if citation.clause_id in decision.supporting_clause_ids
        ]
        weakening_factors = list(deterministic_factors)
        weakening_factors.extend(
            f"Potentially limiting {citation.category} wording appears in "
            f"{citation.document_name}, page {citation.page_number}."
            for citation in citations
            if citation.clause_id in decision.weakening_clause_ids
        )

        row = ClaimPolicyAssessment(
            claim_id=claim.id,
            rider_policy_id=policy.policy_id,
            rank=rank,
            version=version,
            fit_score=score,
            estimated_success_likelihood_pct=None,
            is_recommended=policy.policy_id == recommended_policy_id,
            assessment={
                "outcome": outcome,
                "supporting_clause_ids": [
                    str(clause_id) for clause_id in decision.supporting_clause_ids
                ],
                "weakening_clause_ids": [
                    str(clause_id) for clause_id in decision.weakening_clause_ids
                ],
                "required_evidence": [
                    {
                        "evidence_type": item.evidence_type,
                        "clause_id": str(item.clause_id),
                        "rationale": item.rationale,
                    }
                    for item in decision.required_evidence
                ],
                "supporting_factors": supporting_factors,
                "weakening_factors": weakening_factors,
                "citations": [
                    {
                        "clause_id": str(citation.clause_id),
                        "category": citation.category,
                        "excerpt": citation.original_text[:1000],
                        "document_id": str(citation.document_id),
                        "document_name": citation.document_name,
                        "page_number": citation.page_number,
                        "extraction_method": citation.extraction_method,
                        "extraction_confidence": citation.extraction_confidence,
                    }
                    for citation in citations
                ],
            },
            rationale=decision.rationale,
            assessed_at=utcnow(),
        )
        session.add(row)
        persisted.append(row)

    session.flush()
    return persisted


def _policy_payload(policy: PolicyContext) -> dict:
    return {
        "policy_id": str(policy.policy_id),
        "status": policy.status,
        "start_date": policy.start_date.isoformat() if policy.start_date else None,
        "end_date": policy.end_date.isoformat() if policy.end_date else None,
        "category_status": [
            {
                "category": item.category,
                "found_in_documents": item.found_in_documents,
                "status_note": item.status_note,
            }
            for item in policy.categories
        ],
        "clauses": [
            {
                "clause_id": str(clause.clause_id),
                "category": clause.category,
                "original_text": clause.original_text[:3000],
                "simplified_explanation": clause.simplified_explanation[:1000],
            }
            for clause in policy.clauses
        ],
    }


def _validate_decisions(
    policies: list[PolicyContext],
    decisions: list[PolicyMatchDecision],
) -> dict[UUID, PolicyMatchDecision]:
    known_ids = {policy.policy_id for policy in policies}
    decision_ids = [decision.policy_id for decision in decisions]
    if len(decision_ids) != len(set(decision_ids)) or set(decision_ids) != known_ids:
        raise ProviderMalformedOutputError(
            "Policy matching returned incomplete or unknown policy identifiers."
        )
    if any(
        decision.outcome not in {"potential_match", "uncertain", "unlikely"}
        for decision in decisions
    ):
        raise ProviderMalformedOutputError("Policy matching returned an unsupported outcome.")
    return {decision.policy_id: decision for decision in decisions}


def _validate_citations(policy: PolicyContext, decision: PolicyMatchDecision) -> None:
    clauses_by_id = {clause.clause_id: clause for clause in policy.clauses}
    cited_ids = set(decision.supporting_clause_ids + decision.weakening_clause_ids)
    if not cited_ids.issubset(clauses_by_id):
        raise ProviderMalformedOutputError(
            "Policy matching cited a clause outside the rider's policy context."
        )
    for item in decision.required_evidence:
        clause = clauses_by_id.get(item.clause_id)
        if clause is None or clause.category != "required_documents":
            raise ProviderMalformedOutputError(
                "Required evidence must cite a supplied required-documents clause."
            )


def _citations_for_decision(
    policy: PolicyContext, decision: PolicyMatchDecision
) -> list[PolicyClauseContext]:
    ids = set(decision.supporting_clause_ids + decision.weakening_clause_ids)
    ids.update(item.clause_id for item in decision.required_evidence)
    return [clause for clause in policy.clauses if clause.clause_id in ids]


def _apply_deterministic_checks(
    *,
    claim: Claim,
    policy: PolicyContext,
    model_outcome: str,
) -> tuple[str, list[str]]:
    factors: list[str] = []
    outcome = model_outcome
    if policy.status in {"expired", "cancelled"}:
        factors.append(
            f"Policy status is {policy.status}; confirm whether any continuation applies."
        )
        outcome = "unlikely"
    elif policy.status in {"unknown", "pending_review"}:
        factors.append("Policy status is not confirmed in the available documents.")
        if outcome == "potential_match":
            outcome = "uncertain"

    incident_day: date | None = claim.incident_at.date() if claim.incident_at else None
    if incident_day is not None:
        if policy.start_date is not None and incident_day < policy.start_date:
            factors.append("Reported incident date is before the available policy start date.")
            outcome = "unlikely"
        if policy.end_date is not None and incident_day > policy.end_date:
            factors.append("Reported incident date is after the available policy end date.")
            outcome = "unlikely"

    coverage_found = any(
        category.category == "coverage" and category.found_in_documents
        for category in policy.categories
    )
    if not coverage_found:
        factors.append(
            "Coverage wording was not found in the provided documents; this is not proof "
            "that the risk is excluded."
        )
        if outcome == "potential_match":
            outcome = "uncertain"
    return outcome, factors


def _fit_score(outcome: str) -> Decimal:
    # This is a relative policy-fit index, not an approval or success probability.
    return {
        "potential_match": Decimal("80.00"),
        "uncertain": Decimal("50.00"),
        "unlikely": Decimal("20.00"),
    }[outcome]
