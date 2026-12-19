"""Shared rider model.

Policy and claim modules both reference ``riders``; it is owned by the shared
foundation, not by either component.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, UUIDType

if TYPE_CHECKING:
    from app.component1.policies.models import RiderBehaviorProfile, RiderPolicy
    from app.component1.recommendations.models import RecommendationRun


class Rider(Base):
    __tablename__ = "riders"
    __table_args__ = (
        CheckConstraint(
            "consent_status IN ('pending', 'granted', 'revoked')",
            name="riders_consent_status",
        ),
        CheckConstraint(
            "(consent_status <> 'granted') OR consented_at IS NOT NULL",
            name="riders_consent_timestamp",
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    full_name: Mapped[str] = mapped_column(String, nullable=False)
    phone_number: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(String)
    city: Mapped[str] = mapped_column(String, nullable=False, default="Bengaluru")
    preferred_language: Mapped[str] = mapped_column(String, nullable=False, default="en-IN")
    consent_status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    behavior_profile: Mapped[RiderBehaviorProfile | None] = relationship(
        back_populates="rider", uselist=False, cascade="all, delete-orphan"
    )
    policies: Mapped[list[RiderPolicy]] = relationship(
        back_populates="rider", cascade="all, delete-orphan"
    )
    recommendation_runs: Mapped[list[RecommendationRun]] = relationship(
        back_populates="rider", cascade="all, delete-orphan"
    )
