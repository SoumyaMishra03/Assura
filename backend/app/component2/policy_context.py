"""Narrow source-cited policy read seam for claims assessment."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.component1.policies.queries import PolicyQueryService


@dataclass(frozen=True)
class PolicyClauseContext:
    clause_id: UUID
    category: str
    original_text: str
    simplified_explanation: str
    document_id: UUID
    document_name: str
    page_number: int
    extraction_method: str | None = None
    extraction_confidence: float | None = None


@dataclass(frozen=True)
class PolicyCategoryContext:
    category: str
    found_in_documents: bool
    status_note: str


@dataclass(frozen=True)
class PolicyContext:
    policy_id: UUID
    rider_id: UUID
    insurer_name: str
    policy_name: str
    policy_number: str
    status: str
    start_date: date | None
    end_date: date | None
    categories: tuple[PolicyCategoryContext, ...]
    clauses: tuple[PolicyClauseContext, ...]


class PolicyContextReader(Protocol):
    """Read only source-cited policy terms owned by one rider."""

    def get_rider_policies(self, rider_id: UUID) -> list[PolicyContext]: ...


class DatabasePolicyContextReader:
    """Adapter over Component 1's rider-scoped policy query interface."""

    def __init__(self, session: Session) -> None:
        self._queries = PolicyQueryService(session)

    def get_rider_policies(self, rider_id: UUID) -> list[PolicyContext]:
        page_size = 100
        first_page = self._queries.list_policies(
            rider_id=rider_id,
            limit=page_size,
            offset=0,
        )
        items = list(first_page.items)
        for offset in range(page_size, first_page.total, page_size):
            page = self._queries.list_policies(
                rider_id=rider_id,
                limit=page_size,
                offset=offset,
            )
            items.extend(page.items)

        contexts: list[PolicyContext] = []
        for item in items:
            detail = self._queries.get_policy_detail(
                policy_id=item.policy_id,
                rider_id=rider_id,
            )
            contexts.append(
                PolicyContext(
                    policy_id=detail.policy_id,
                    rider_id=detail.rider_id,
                    insurer_name=detail.insurer_name,
                    policy_name=detail.policy_name,
                    policy_number=detail.policy_number,
                    status=detail.status,
                    start_date=detail.start_date,
                    end_date=detail.end_date,
                    categories=tuple(
                        PolicyCategoryContext(
                            category=category.category,
                            found_in_documents=category.found_in_documents,
                            status_note=category.status_note,
                        )
                        for category in detail.category_status
                    ),
                    clauses=tuple(
                        PolicyClauseContext(
                            clause_id=clause.clause_id,
                            category=clause.category,
                            original_text=clause.original_text,
                            simplified_explanation=clause.simplified_explanation,
                            document_id=clause.source.document_id,
                            document_name=clause.source.document_name,
                            page_number=clause.source.page_number,
                            extraction_method=clause.source.extraction_method,
                            extraction_confidence=clause.source.extraction_confidence,
                        )
                        for clause in detail.clauses
                    ),
                )
            )
        return contexts
