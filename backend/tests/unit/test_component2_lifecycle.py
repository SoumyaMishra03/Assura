"""Claim lifecycle and transition safety tests."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.component2.lifecycle import transition_claim
from app.component2.models import Claim
from app.component2.repository import ClaimRepository
from app.shared.core.errors import ConflictError

from tests.conftest import RIDER_1, seed_rider


def test_invalid_transition_is_rejected_without_mutating_claim(session):
    seed_rider(session)
    claim = Claim(
        id=uuid4(),
        rider_id=RIDER_1,
        incident_type="accident",
        status="logged",
        source_channel="text",
        rider_description="Synthetic test incident",
        incident_summary="Synthetic incident summary",
        logged_at=datetime.now(UTC),
    )
    session.add(claim)
    session.commit()

    with pytest.raises(ConflictError) as error:
        transition_claim(
            claim,
            "intake",
            repository=ClaimRepository(session),
            actor_type="rider",
            event_type="invalid_test_transition",
        )

    assert error.value.code == "invalid_claim_transition"
    assert claim.status == "logged"
