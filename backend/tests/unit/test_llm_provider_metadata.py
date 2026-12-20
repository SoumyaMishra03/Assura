"""Provider provenance defaults stay neutral for newly-created records."""

from __future__ import annotations

from app.component1.policies.models import PolicySummary
from app.component2.models import ClaimReadinessReport


def test_model_provider_defaults_do_not_assume_a_vendor():
    assert PolicySummary.__table__.c.model_provider.default.arg == "unknown"
    assert ClaimReadinessReport.__table__.c.model_provider.default.arg == "unknown"
