"""Component 1 ORM models: policies, documents, clauses, and behaviour."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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
    from app.shared.db.models import Rider

CATEGORY_VALUES_SQL = (
    "'coverage', 'exclusions', 'coverage_limits', 'sub_limits', 'eligibility', "
    "'waiting_periods', 'claim_conditions', 'required_documents', 'definitions'"
)


class RiderBehaviorProfile(Base):
    __tablename__ = "rider_behavior_profiles"
    __table_args__ = (
        CheckConstraint("observation_days >= 0", name="behavior_observation_days"),
        CheckConstraint(
            "average_shift_hours IS NULL OR average_shift_hours BETWEEN 0 AND 24",
            name="behavior_shift_hours",
        ),
        CheckConstraint(
            "night_shift_pct IS NULL OR night_shift_pct BETWEEN 0 AND 100",
            name="behavior_night_shift",
        ),
        CheckConstraint(
            "rainy_shift_pct IS NULL OR rainy_shift_pct BETWEEN 0 AND 100",
            name="behavior_rainy_shift",
        ),
        CheckConstraint(
            "high_risk_area_shift_pct IS NULL OR high_risk_area_shift_pct BETWEEN 0 AND 100",
            name="behavior_high_risk_area",
        ),
        CheckConstraint("monthly_bandh_exposure >= 0", name="behavior_bandh_exposure"),
        CheckConstraint(
            "profile_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')",
            name="behavior_profile_source",
        ),
    )

    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), primary_key=True
    )
    observation_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    average_shift_hours: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    night_shift_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    rainy_shift_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    high_risk_area_shift_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    monthly_bandh_exposure: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    profile_source: Mapped[str] = mapped_column(String, nullable=False, default="rider_reported")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    rider: Mapped[Rider] = relationship(back_populates="behavior_profile")


class InsuranceProduct(Base):
    __tablename__ = "insurance_products"
    __table_args__ = (
        CheckConstraint(
            "coverage_type IN ('accident', 'hospitalization', 'income_protection', "
            "'vehicle_assistance', 'bundle')",
            name="insurance_products_coverage_type",
        ),
        CheckConstraint("monthly_premium_inr >= 0", name="insurance_products_premium"),
        CheckConstraint(
            "coverage_limit_inr IS NULL OR coverage_limit_inr >= 0",
            name="insurance_products_limit",
        ),
        CheckConstraint("waiting_period_days >= 0", name="insurance_products_waiting"),
        CheckConstraint(
            "claim_rate_pct IS NULL OR claim_rate_pct BETWEEN 0 AND 100",
            name="insurance_products_claim_rate",
        ),
        CheckConstraint(
            "claim_rate_basis IN ('synthetic_demo', 'verified_insurer_data', 'not_available')",
            name="insurance_products_claim_rate_basis",
        ),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    product_code: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    insurer_name: Mapped[str] = mapped_column(String, nullable=False)
    product_name: Mapped[str] = mapped_column(String, nullable=False)
    coverage_type: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    monthly_premium_inr: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    coverage_limit_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    waiting_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claim_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    claim_rate_basis: Mapped[str] = mapped_column(String, nullable=False, default="synthetic_demo")
    eligible_conditions: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    exclusions: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    rider_policies: Mapped[list[RiderPolicy]] = relationship(back_populates="product")


class RiderPolicy(Base):
    __tablename__ = "rider_policies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'expired', 'cancelled', 'pending_review', 'unknown')",
            name="rider_policies_status",
        ),
        CheckConstraint(
            "premium_amount_inr IS NULL OR premium_amount_inr >= 0",
            name="rider_policies_premium",
        ),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="rider_policies_dates",
        ),
        UniqueConstraint("rider_id", "policy_number", name="rider_policies_rider_number"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[UUID | None] = mapped_column(
        UUIDType, ForeignKey("insurance_products.id", ondelete="SET NULL")
    )
    policy_number: Mapped[str] = mapped_column(String, nullable=False)
    insurer_name: Mapped[str] = mapped_column(String, nullable=False)
    policy_name: Mapped[str] = mapped_column(String, nullable=False)
    policyholder_name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    premium_amount_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    rider: Mapped[Rider] = relationship(back_populates="policies")
    product: Mapped[InsuranceProduct | None] = relationship(back_populates="rider_policies")
    documents: Mapped[list[PolicyDocument]] = relationship(
        back_populates="policy", passive_deletes=True
    )
    clauses: Mapped[list[PolicyClause]] = relationship(
        back_populates="policy", cascade="all, delete-orphan", passive_deletes=True
    )
    category_statuses: Mapped[list[PolicyCategoryStatus]] = relationship(
        back_populates="policy", cascade="all, delete-orphan", passive_deletes=True
    )
    summary: Mapped[PolicySummary | None] = relationship(
        back_populates="policy",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PolicyDocument(Base):
    __tablename__ = "policy_documents"
    __table_args__ = (
        CheckConstraint(
            "detected_format IN ('pdf', 'docx', 'jpg', 'jpeg', 'png')",
            name="policy_documents_format",
        ),
        CheckConstraint(
            "document_status IN ('uploaded', 'extracting', 'extracted', 'classified', 'failed')",
            name="policy_documents_status",
        ),
        CheckConstraint(
            "storage_key !~ '^[A-Za-z]:[/\\\\]'",
            name="policy_documents_storage_key",
        ).ddl_if(dialect="postgresql"),
        UniqueConstraint("rider_id", "content_sha256", name="policy_documents_rider_content"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False
    )
    rider_policy_id: Mapped[UUID | None] = mapped_column(
        UUIDType, ForeignKey("rider_policies.id", ondelete="SET NULL")
    )
    document_name: Mapped[str] = mapped_column(String, nullable=False)
    original_filename: Mapped[str] = mapped_column(String, nullable=False)
    detected_format: Mapped[str] = mapped_column(String, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    storage_key: Mapped[str] = mapped_column(String, nullable=False)
    document_status: Mapped[str] = mapped_column(String, nullable=False, default="uploaded")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Additive columns (migration 0002) for idempotency and processing status.
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    processing_error: Mapped[str | None] = mapped_column(String(1000))
    processing_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    policy: Mapped[RiderPolicy | None] = relationship(back_populates="documents")
    pages: Mapped[list[DocumentPage]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        CheckConstraint(
            "extraction_method IN ('native_pdf', 'docx_parser', 'ocr', 'vision_ocr', "
            "'manual_demo')",
            name="document_pages_method",
        ),
        CheckConstraint("page_number > 0", name="document_pages_number"),
        CheckConstraint(
            "extraction_confidence IS NULL OR extraction_confidence BETWEEN 0 AND 1",
            name="document_pages_confidence",
        ),
        UniqueConstraint("document_id", "page_number", name="document_pages_document_page"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("policy_documents.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String, nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    document: Mapped[PolicyDocument] = relationship(back_populates="pages")
    clauses: Mapped[list[PolicyClause]] = relationship(
        back_populates="page", cascade="all, delete-orphan"
    )


class PolicyClause(Base):
    __tablename__ = "policy_clauses"
    __table_args__ = (
        CheckConstraint(f"category IN ({CATEGORY_VALUES_SQL})", name="policy_clauses_category"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_policy_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("rider_policies.id", ondelete="CASCADE"), nullable=False
    )
    document_page_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    simplified_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    policy: Mapped[RiderPolicy] = relationship(back_populates="clauses")
    page: Mapped[DocumentPage] = relationship(back_populates="clauses")


class PolicyCategoryStatus(Base):
    __tablename__ = "policy_category_status"
    __table_args__ = (
        CheckConstraint(f"category IN ({CATEGORY_VALUES_SQL})", name="category_status_category"),
        CheckConstraint(
            "found_in_documents OR status_note = 'Not found in provided documents'",
            name="category_status_missing_note",
        ),
    )

    rider_policy_id: Mapped[UUID] = mapped_column(
        UUIDType, ForeignKey("rider_policies.id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[str] = mapped_column(String, primary_key=True)
    found_in_documents: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status_note: Mapped[str] = mapped_column(String, nullable=False)

    policy: Mapped[RiderPolicy] = relationship(back_populates="category_statuses")


class PolicySummary(Base):
    __tablename__ = "policy_summaries"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    rider_policy_id: Mapped[UUID] = mapped_column(
        UUIDType,
        ForeignKey("rider_policies.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    important_coverage: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    important_exclusions: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    important_conditions: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    model_provider: Mapped[str] = mapped_column(String, nullable=False, default="openrouter")
    model_name: Mapped[str | None] = mapped_column(String)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    policy: Mapped[RiderPolicy] = relationship(back_populates="summary")
