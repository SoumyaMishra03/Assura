"""Data access for the policy module.

Every rider-scoped query filters by ``rider_id`` and raises the same 404 whether
a row is missing or belongs to another rider, so IDs cannot be used to probe
other riders' records.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.component1.policies.models import (
    DocumentPage,
    InsuranceProduct,
    PolicyClause,
    PolicyDocument,
    PolicySummary,
    RiderBehaviorProfile,
    RiderPolicy,
)
from app.shared.core.errors import NotFoundError
from app.shared.db.models import Rider


class PolicyRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ Riders
    def get_rider(self, rider_id: UUID) -> Rider | None:
        return self.session.get(Rider, rider_id)

    def get_rider_or_404(self, rider_id: UUID) -> Rider:
        rider = self.get_rider(rider_id)
        if rider is None:
            raise NotFoundError("Rider not found.", code="rider_not_found")
        return rider

    # --------------------------------------------------------------- Documents
    def get_document(self, document_id: UUID, rider_id: UUID) -> PolicyDocument:
        document = self.session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.id == document_id,
                PolicyDocument.rider_id == rider_id,
            )
        )
        if document is None:
            raise NotFoundError("Document not found.", code="document_not_found")
        return document

    def find_document_by_content(
        self, rider_id: UUID, content_sha256: str
    ) -> PolicyDocument | None:
        return self.session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.rider_id == rider_id,
                PolicyDocument.content_sha256 == content_sha256,
            )
        )

    def document_page_summary(self, document_id: UUID) -> tuple[int, list[str]]:
        rows = self.session.execute(
            select(DocumentPage.page_number, DocumentPage.extraction_method).where(
                DocumentPage.document_id == document_id
            )
        ).all()
        if not rows:
            return 0, []
        methods = sorted({method for _, method in rows})
        return len(rows), methods

    # ---------------------------------------------------------------- Policies
    def _policy_base(self):
        return select(RiderPolicy).options(
            selectinload(RiderPolicy.category_statuses),
            selectinload(RiderPolicy.summary),
            selectinload(RiderPolicy.documents),
            selectinload(RiderPolicy.product),
        )

    def get_policy(self, policy_id: UUID, rider_id: UUID, *, detail: bool = False) -> RiderPolicy:
        statement = select(RiderPolicy).where(
            RiderPolicy.id == policy_id,
            RiderPolicy.rider_id == rider_id,
        )
        statement = statement.options(
            selectinload(RiderPolicy.category_statuses),
            selectinload(RiderPolicy.summary),
            selectinload(RiderPolicy.documents),
            selectinload(RiderPolicy.product),
        )
        if detail:
            statement = statement.options(
                selectinload(RiderPolicy.clauses)
                .selectinload(PolicyClause.page)
                .selectinload(DocumentPage.document)
            )
        policy = self.session.scalar(statement)
        if policy is None:
            raise NotFoundError("Policy not found.", code="policy_not_found")
        return policy

    def get_policy_by_number(self, rider_id: UUID, policy_number: str) -> RiderPolicy | None:
        return self.session.scalar(
            select(RiderPolicy).where(
                RiderPolicy.rider_id == rider_id,
                RiderPolicy.policy_number == policy_number,
            )
        )

    def list_policies(
        self, rider_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[RiderPolicy], int]:
        total = self.session.scalar(
            select(func.count()).select_from(RiderPolicy).where(RiderPolicy.rider_id == rider_id)
        )
        statement = (
            self._policy_base()
            .where(RiderPolicy.rider_id == rider_id)
            .order_by(RiderPolicy.created_at.desc(), RiderPolicy.id.asc())
            .limit(limit)
            .offset(offset)
        )
        policies = list(self.session.scalars(statement).unique())
        return policies, int(total or 0)

    def count_clauses_by_policy(self, policy_ids: list[UUID]) -> dict[UUID, int]:
        if not policy_ids:
            return {}
        rows = self.session.execute(
            select(PolicyClause.rider_policy_id, func.count())
            .where(PolicyClause.rider_policy_id.in_(policy_ids))
            .group_by(PolicyClause.rider_policy_id)
        ).all()
        return {policy_id: int(count) for policy_id, count in rows}

    # -------------------------------------------------------------- Summaries
    def get_summary(self, rider_policy_id: UUID) -> PolicySummary | None:
        return self.session.scalar(
            select(PolicySummary).where(PolicySummary.rider_policy_id == rider_policy_id)
        )

    # ------------------------------------------------------------- Behaviours
    def get_behavior(self, rider_id: UUID) -> RiderBehaviorProfile | None:
        return self.session.get(RiderBehaviorProfile, rider_id)

    # --------------------------------------------------------------- Products
    def list_active_products(self) -> list[InsuranceProduct]:
        return list(
            self.session.scalars(
                select(InsuranceProduct)
                .where(InsuranceProduct.active.is_(True))
                .order_by(InsuranceProduct.product_code.asc())
            )
        )
