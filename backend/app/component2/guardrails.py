"""Content checks that keep provider-generated claim text non-adjudicative."""

from __future__ import annotations

from app.shared.core.errors import ProviderMalformedOutputError

_PROHIBITED_CLAIM_PROMISES = (
    "will be approved",
    "guaranteed approval",
    "approval is guaranteed",
    "you are covered",
    "claim is covered",
    "claim will be paid",
    "insurer will pay",
    "will pay out",
    "approval probability",
    "success probability",
)


def validate_non_adjudicative_text(*values: str) -> None:
    combined = " ".join(values).casefold()
    if any(phrase in combined for phrase in _PROHIBITED_CLAIM_PROMISES):
        raise ProviderMalformedOutputError(
            "Provider output contains a claim approval or coverage promise."
        )
