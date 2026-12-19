"""Component 2 ORM models for locally prepared rider claims."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, JSONType, UUIDType

CLAIM_STATUSES_SQL = "'draft', 'intake', 'evidence_needed', 'ready_for_review', 'logged', 'closed'"


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(
            "incident_type IN ('accident', 'hospitalization', 'bandh', "
            "'severe_weather', 'breakdown', 'other')",
            name="claims_incident_type",
        ),
        CheckConstraint(
            f"status IN ({CLAIM_STATUSES_SQL})",
            name="claims_status",
        ),
        CheckConstraint(
            "source_channel IN ('voice', 'text', 'mixed')",
            name="claims_source_channel",
        ),
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="claims_latitude"),
        CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180",
            name="claims_longitude",
        ),
        CheckConstraint(
            "estimated_income_loss_inr IS NULL OR estimated_income_loss_inr >= 0",
            name="claims_income_loss",
        ),
        CheckConstraint(
            "(status <> 'logged') OR logged_at IS NOT NULL",
            name="claims_logged_at",
        ),
        UniqueConstraint("rider_id", "idempotency_key", name="claims_rider_idempotency_key"),
        Index("idx_claims_rider_status", "rider_id", "status", "reported_at"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False
    )
    voice_session_id: Mapped[UUID | None] = mapped_column(
        UUIDType, ForeignKey("voice_sessions.id", ondelete="SET NULL")
    )
    incident_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    source_channel: Mapped[str] = mapped_column(Text, nullable=False, default="text")
    rider_description: Mapped[str] = mapped_column(Text, nullable=False)
    incident_summary: Mapped[str | None] = mapped_column(Text)
    incident_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    incident_location: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    estimated_income_loss_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    structured_profile: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    logged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    current_assessment_job_id: Mapped[UUID | None] = mapped_column(
        UUIDType, ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64))

    evidence: Mapped[list[ClaimEvidence]] = relationship(
        back_populates="claim",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ClaimEvidence.uploaded_at",
    )
    assessments: Mapped[list[ClaimPolicyAssessment]] = relationship(
        back_populates="claim",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ClaimPolicyAssessment.version, ClaimPolicyAssessment.rank",
    )
    readiness_reports: Mapped[list[ClaimReadinessReport]] = relationship(
        back_populates="claim",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ClaimReadinessReport.version",
    )
    events: Mapped[list[ClaimEvent]] = relationship(
        back_populates="claim",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ClaimEvent.created_at",
    )


class ClaimEvidence(Base):
    __tablename__ = "claim_evidence"
    __table_args__ = (
        CheckConstraint(
            "evidence_type IN ('photo', 'medical_bill', 'fir', 'platform_shift_log', "
            "'weather_record', 'repair_receipt', 'other')",
            name="claim_evidence_type",
        ),
        CheckConstraint(
            "verification_status IN ('pending', 'accepted', 'needs_review', 'rejected')",
            name="claim_evidence_verification_status",
        ),
        CheckConstraint(
            "storage_key !~ '^[A-Za-z]:[/\\\\]'",
            name="claim_evidence_storage_key",
        ).ddl_if(dialect="postgresql"),
        UniqueConstraint("claim_id", "content_sha256", name="claim_evidence_claim_content"),
        Index("idx_claim_evidence_claim", "claim_id"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    evidence_type: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    content_sha256: Mapped[str | None] = mapped_column(String(64))

    claim: Mapped[Claim] = relationship(back_populates="evidence")


class ClaimPolicyAssessment(Base):
    __tablename__ = "claim_policy_assessments"
    __table_args__ = (
        CheckConstraint("rank > 0", name="claim_policy_assessments_rank"),
        CheckConstraint(
            "fit_score BETWEEN 0 AND 100",
            name="claim_policy_assessments_fit_score",
        ),
        CheckConstraint(
            "estimated_success_likelihood_pct IS NULL OR "
            "estimated_success_likelihood_pct BETWEEN 0 AND 100",
            name="claim_policy_assessments_likelihood",
        ),
        CheckConstraint("version > 0", name="claim_policy_assessments_version"),
        UniqueConstraint(
            "claim_id",
            "rider_policy_id",
            "version",
            name="claim_policy_assessments_claim_policy_version",
        ),
        UniqueConstraint(
            "claim_id",
            "version",
            "rank",
            name="claim_policy_assessments_claim_rank_version",
        ),
        Index("idx_claim_assessments_claim_rank", "claim_id", "rank"),
        Index(
            "idx_claim_assessments_claim_rank_version",
            "claim_id",
            "version",
            "rank",
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    rider_policy_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("rider_policies.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fit_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    estimated_success_likelihood_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    is_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    assessment: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    disclaimer: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "AI estimate for preparation only; not an insurer decision or guarantee "
            "of claim approval."
        ),
    )
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped[Claim] = relationship(back_populates="assessments")


class ClaimReadinessReport(Base):
    __tablename__ = "claim_readiness_reports"
    __table_args__ = (
        CheckConstraint("version > 0", name="claim_readiness_reports_version"),
        CheckConstraint(
            "estimated_success_likelihood_pct IS NULL OR "
            "estimated_success_likelihood_pct BETWEEN 0 AND 100",
            name="claim_readiness_reports_likelihood",
        ),
        CheckConstraint(
            "readiness_band IN ('needs_information', 'potentially_ready_for_review', "
            "'no_matching_policy')",
            name="claim_readiness_reports_readiness_band",
        ),
        UniqueConstraint("claim_id", "version", name="claim_readiness_reports_claim_version"),
        UniqueConstraint("source_job_id", name="claim_readiness_reports_source_job"),
        Index(
            "idx_readiness_reports_claim_version",
            "claim_id",
            "version",
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    recommended_assessment_id: Mapped[UUID | None] = mapped_column(
        UUIDType,
        ForeignKey("claim_policy_assessments.id", ondelete="SET NULL"),
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    readiness_band: Mapped[str] = mapped_column(
        String(40), nullable=False, default="needs_information"
    )
    estimated_success_likelihood_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    supporting_factors: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    weakening_factors: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    potential_rejection_risks: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    missing_evidence: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    recommended_actions: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    report_text: Mapped[str] = mapped_column(Text, nullable=False)
    disclaimer: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "AI estimate for preparation only; not an insurer decision or guarantee "
            "of claim approval."
        ),
    )
    model_provider: Mapped[str] = mapped_column(Text, nullable=False, default="openrouter")
    model_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    source_job_id: Mapped[UUID | None] = mapped_column(
        UUIDType, ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    source_fingerprint: Mapped[str | None] = mapped_column(String(64))

    claim: Mapped[Claim] = relationship(back_populates="readiness_reports")


class ClaimEvent(Base):
    __tablename__ = "claim_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('rider', 'assistant', 'system')",
            name="claim_events_actor_type",
        ),
        Index("idx_claim_events_claim_created", "claim_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(20), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(40))
    to_status: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped[Claim] = relationship(back_populates="events")
