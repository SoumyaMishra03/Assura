"""Shared rider model.

Policy and claim modules both reference ``riders``; it is owned by the shared
foundation, not by either component.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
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


class VoiceSession(Base):
    __tablename__ = "voice_sessions"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('policy_help', 'claim_intake')", name="voice_sessions_purpose"
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    language_code: Mapped[str] = mapped_column(Text, nullable=False, default="en-IN")
    provider: Mapped[str] = mapped_column(Text, nullable=False, default="sarvam")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    turns: Mapped[list[VoiceTurn]] = relationship(
        back_populates="voice_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="VoiceTurn.turn_number",
    )


class VoiceTurn(Base):
    __tablename__ = "voice_turns"
    __table_args__ = (
        CheckConstraint("turn_number > 0", name="voice_turns_turn_number"),
        CheckConstraint("speaker IN ('rider', 'assistant')", name="voice_turns_speaker"),
        UniqueConstraint("voice_session_id", "turn_number", name="voice_turns_session_turn"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    voice_session_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("voice_sessions.id", ondelete="CASCADE"), nullable=False
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(Text, nullable=False)
    transcript: Mapped[str] = mapped_column(Text, nullable=False)
    audio_storage_key: Mapped[str | None] = mapped_column(Text)
    stt_provider: Mapped[str | None] = mapped_column(Text)
    tts_provider: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    voice_session: Mapped[VoiceSession] = relationship(back_populates="turns")
