"""The nine policy clause categories and their explicit status wording."""

from __future__ import annotations

from typing import Literal, get_args

PolicyCategory = Literal[
    "coverage",
    "exclusions",
    "coverage_limits",
    "sub_limits",
    "eligibility",
    "waiting_periods",
    "claim_conditions",
    "required_documents",
    "definitions",
]

CATEGORIES: tuple[PolicyCategory, ...] = get_args(PolicyCategory)

MISSING_CATEGORY_NOTE = "Not found in provided documents"
FOUND_CATEGORY_NOTE = "Found in provided documents ({count} clause(s))"

CATEGORY_LABELS: dict[PolicyCategory, str] = {
    "coverage": "Coverage",
    "exclusions": "Exclusions",
    "coverage_limits": "Coverage limits",
    "sub_limits": "Sub-limits",
    "eligibility": "Eligibility",
    "waiting_periods": "Waiting periods",
    "claim_conditions": "Claim conditions",
    "required_documents": "Required documents",
    "definitions": "Definitions",
}


def category_status_note(category: str, clause_count: int) -> tuple[bool, str]:
    if clause_count > 0:
        return True, FOUND_CATEGORY_NOTE.format(count=clause_count)
    return False, MISSING_CATEGORY_NOTE
