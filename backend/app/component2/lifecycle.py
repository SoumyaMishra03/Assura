"""Claim state transitions and audit-event creation."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from app.component2.models import Claim
from app.component2.repository import ClaimRepository
from app.shared.core.errors import ConflictError
from app.shared.core.time import utcnow

logger = logging.getLogger(__name__)

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"intake"},
    "intake": {"evidence_needed", "ready_for_review", "logged"},
    "evidence_needed": {"intake", "ready_for_review", "logged"},
    "ready_for_review": {"intake", "evidence_needed", "logged"},
    "logged": {"closed"},
    "closed": set(),
}


def transition_claim(
    claim: Claim,
    new_status: str,
    *,
    repository: ClaimRepository,
    actor_type: str,
    event_type: str,
    details: dict | None = None,
) -> bool:
    if claim.status == new_status:
        return False
    if new_status not in ALLOWED_TRANSITIONS.get(claim.status, set()):
        raise ConflictError(
            f"Claim cannot transition from {claim.status} to {new_status}.",
            code="invalid_claim_transition",
        )

    old_status = claim.status
    claim.status = new_status
    claim.updated_at = utcnow()
    repository.add_event(
        claim_id=claim.id,
        event_type=event_type,
        actor_type=actor_type,
        from_status=old_status,
        to_status=new_status,
        details=details,
    )
    logger.info(
        "claim_state_transition",
        extra={
            "claim_id": str(claim.id),
            "rider_id": str(claim.rider_id),
            "from_status": old_status,
            "to_status": new_status,
            "event_type": event_type,
        },
    )
    return True


def record_claim_event(
    claim: Claim,
    *,
    repository: ClaimRepository,
    event_type: str,
    actor_type: str,
    details: dict | None = None,
) -> None:
    repository.add_event(
        claim_id=claim.id,
        event_type=event_type,
        actor_type=actor_type,
        from_status=claim.status,
        to_status=claim.status,
        details=details,
    )
    claim.updated_at = utcnow()
    logger.info(
        "claim_event_recorded",
        extra={
            "claim_id": str(claim.id),
            "rider_id": str(claim.rider_id),
            "event_type": event_type,
            "actor_type": actor_type,
        },
    )


def ensure_claim_editable(claim: Claim) -> None:
    if claim.status in {"logged", "closed"}:
        raise ConflictError(
            "Logged or closed claims cannot be changed.",
            code="claim_not_editable",
        )


def changed_fields(fields: Iterable[str]) -> list[str]:
    return sorted(set(fields))
