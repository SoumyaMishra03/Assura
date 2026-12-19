"""Deterministic policy-identity extraction from page text.

Only explicit labelled fields are captured. Missing fields stay ``None`` so
placeholder values (never fabricated identifiers) are obvious to the rider and
can be corrected through the policy update endpoint.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str


@dataclass(frozen=True)
class PolicyIdentity:
    policy_number: str | None = None
    insurer_name: str | None = None
    policyholder_name: str | None = None
    policy_name: str | None = None
    source_page: int | None = None
    confidence: float = 0.0

    @property
    def is_groupable(self) -> bool:
        return bool(self.policy_number and self.insurer_name)


class PolicyIdentityExtractor(Protocol):
    def extract(self, pages: Sequence[PageText]) -> PolicyIdentity: ...


_PATTERNS: dict[str, re.Pattern[str]] = {
    "policy_number": re.compile(
        r"(?im)^\s*policy\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,40})\s*$"
    ),
    "insurer_name": re.compile(
        r"(?im)^\s*(?:insurer(?:\s*name)?|insurance\s+company)\s*[:\-]\s*(.+?)\s*$"
    ),
    "policyholder_name": re.compile(
        r"(?im)^\s*(?:policy\s*holder(?:\s*name)?|insured\s*name|proposer\s*name)"
        r"\s*[:\-]\s*(.+?)\s*$"
    ),
    "policy_name": re.compile(r"(?im)^\s*(?:policy|plan)\s*name\s*[:\-]\s*(.+?)\s*$"),
}


def _clean_value(field: str, value: str) -> str | None:
    cleaned = " ".join(value.split()).strip(" .,:;-")
    if field == "policy_number":
        cleaned = cleaned.upper()
        if any(token in cleaned for token in ("XXXX", "UNKNOWN", "N/A")):
            return None
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-/]{2,40}", cleaned):
            return None
        return cleaned
    if len(cleaned) < 2 or len(cleaned) > 150:
        return None
    # Reject obvious placeholder text so we do not treat it as a real value.
    lowered = cleaned.lower()
    if any(token in lowered for token in ("unknown", "not available", "n/a", "xxxx")):
        return None
    return cleaned


class RegexPolicyIdentityExtractor:
    """Extracts explicit ``Label: value`` fields from page text."""

    def extract(self, pages: Sequence[PageText]) -> PolicyIdentity:
        found: dict[str, str | None] = {
            "policy_number": None,
            "insurer_name": None,
            "policyholder_name": None,
            "policy_name": None,
        }
        source_page: int | None = None

        for page in pages:
            for field, pattern in _PATTERNS.items():
                if found[field] is not None:
                    continue
                match = pattern.search(page.text)
                if not match:
                    continue
                cleaned = _clean_value(field, match.group(1))
                if cleaned is None:
                    continue
                found[field] = cleaned
                if field == "policy_number" and source_page is None:
                    source_page = page.page_number

        weights = {
            "policy_number": 0.4,
            "insurer_name": 0.25,
            "policyholder_name": 0.2,
            "policy_name": 0.15,
        }
        confidence = round(sum(weights[name] for name, value in found.items() if value), 2)
        if source_page is None and confidence > 0:
            for page in pages:
                if any(pattern.search(page.text) for pattern in _PATTERNS.values()):
                    source_page = page.page_number
                    break

        return PolicyIdentity(
            policy_number=found["policy_number"],
            insurer_name=found["insurer_name"],
            policyholder_name=found["policyholder_name"],
            policy_name=found["policy_name"],
            source_page=source_page,
            confidence=confidence,
        )
