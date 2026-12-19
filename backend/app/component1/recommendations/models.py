"""Component 1 recommendation ORM models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, JSONType, UUIDType

if TYPE_CHECKING:
    from app.component1.policies.models import InsuranceProduct
    from app.shared.db.models import Rider


class RecommendationRun(Base):
    __tablename__ = "recommendation_runs"
    __table_args__ = (
        CheckConstraint(
            "inputs_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')",
            name="recommendation_runs_source",
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False
    )
    behavior_snapshot: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    inputs_source: Mapped[str] = mapped_column(String, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    rider: Mapped[Rider] = relationship(back_populates="recommendation_runs")
    items: Mapped[list[PolicyRecommendation]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="PolicyRecommendation.rank"
    )


class PolicyRecommendation(Base):
    __tablename__ = "policy_recommendations"
    __table_args__ = (
        CheckConstraint("rank > 0", name="policy_recommendations_rank"),
        CheckConstraint(
            "suitability_score BETWEEN 0 AND 100",
            name="policy_recommendations_score",
        ),
        UniqueConstraint("recommendation_run_id", "rank", name="policy_recommendations_run_rank"),
        UniqueConstraint(
            "recommendation_run_id", "product_id", name="policy_recommendations_run_product"
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    recommendation_run_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("recommendation_runs.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("insurance_products.id", ondelete="RESTRICT"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    suitability_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    coverage_gaps_addressed: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    run: Mapped[RecommendationRun] = relationship(back_populates="items")
    product: Mapped[InsuranceProduct] = relationship()
