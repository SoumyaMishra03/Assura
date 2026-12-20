"""Pydantic request/response contracts for Component 1 routes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.component1.policies.categories import PolicyCategory

DocumentStatus = Literal["uploaded", "extracting", "extracted", "classified", "failed"]
ProfileSource = Literal["rider_reported", "partner_platform", "synthetic_demo"]
PolicyStatus = Literal["active", "expired", "cancelled", "pending_review", "unknown"]


class DocumentUploadOut(BaseModel):
    document_id: UUID
    rider_id: UUID
    policy_id: UUID | None
    status: DocumentStatus
    duplicate: bool
    uploaded_at: datetime


class DocumentStatusOut(BaseModel):
    document_id: UUID
    rider_id: UUID
    policy_id: UUID | None
    document_name: str
    original_filename: str
    detected_format: str
    mime_type: str
    status: DocumentStatus
    page_count: int
    extraction_methods: list[str]
    processing_error: str | None
    processing_attempts: int
    uploaded_at: datetime
    processing_started_at: datetime | None
    processing_completed_at: datetime | None


class DocumentRetryOut(BaseModel):
    document_id: UUID
    status: DocumentStatus


class ClauseSourceOut(BaseModel):
    document_id: UUID
    document_name: str
    page_number: int
    extraction_method: str
    extraction_confidence: float | None


class ClauseOut(BaseModel):
    clause_id: UUID
    category: PolicyCategory
    original_text: str
    simplified_explanation: str
    source: ClauseSourceOut


class CategoryStatusOut(BaseModel):
    category: PolicyCategory
    label: str
    found_in_documents: bool
    status_note: str
    clause_count: int


class PolicySummaryOut(BaseModel):
    summary_text: str
    important_coverage: list[str]
    important_exclusions: list[str]
    important_conditions: list[str]
    model_provider: str
    model_name: str | None
    generated_at: datetime
    disclaimer: str


class PolicyDocumentRefOut(BaseModel):
    document_id: UUID
    document_name: str
    original_filename: str
    detected_format: str
    status: DocumentStatus
    uploaded_at: datetime


class PolicyListItemOut(BaseModel):
    policy_id: UUID
    policy_number: str
    insurer_name: str
    policy_name: str
    policyholder_name: str
    status: PolicyStatus
    start_date: date | None
    end_date: date | None
    document_count: int
    clause_count: int
    categories_found: int
    categories_total: int
    category_coverage: dict[str, bool]
    summary_preview: str | None


class PolicyListOut(BaseModel):
    rider_id: UUID
    total: int
    limit: int
    offset: int
    items: list[PolicyListItemOut]


class PolicyDetailOut(BaseModel):
    policy_id: UUID
    rider_id: UUID
    policy_number: str
    insurer_name: str
    policy_name: str
    policyholder_name: str
    status: PolicyStatus
    start_date: date | None
    end_date: date | None
    premium_amount_inr: float | None
    category_status: list[CategoryStatusOut]
    clauses: list[ClauseOut]
    summary: PolicySummaryOut | None
    documents: list[PolicyDocumentRefOut]
    disclaimer: str


class PolicyUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_number: str | None = Field(default=None, min_length=1, max_length=100)
    insurer_name: str | None = Field(default=None, min_length=1, max_length=200)
    policy_name: str | None = Field(default=None, min_length=1, max_length=200)
    policyholder_name: str | None = Field(default=None, min_length=1, max_length=200)
    status: PolicyStatus | None = None
    start_date: date | None = None
    end_date: date | None = None

    @field_validator(
        "policy_number",
        "insurer_name",
        "policy_name",
        "policyholder_name",
        mode="before",
    )
    @classmethod
    def _strip_text(cls, value: object) -> object:
        if isinstance(value, str):
            return " ".join(value.split())
        return value

    @field_validator("policy_number")
    @classmethod
    def _normalise_policy_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ch.isspace() for ch in value):
            raise ValueError("Policy number must not contain spaces.")
        return value.upper()


class BehaviorUpsertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_days: int = Field(ge=0, le=3650)
    average_shift_hours: float = Field(ge=0, le=24)
    night_shift_pct: float = Field(ge=0, le=100)
    rainy_shift_pct: float = Field(ge=0, le=100)
    high_risk_area_shift_pct: float = Field(ge=0, le=100)
    monthly_bandh_exposure: int = Field(ge=0, le=31)
    profile_source: ProfileSource = "rider_reported"


class BehaviorVoiceDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(min_length=1, max_length=2000)
    language_code: str = Field(min_length=2, max_length=16)


class BehaviorVoiceDraftOut(BaseModel):
    observation_days: int | None
    average_shift_hours: float | None
    night_shift_pct: float | None
    rainy_shift_pct: float | None
    high_risk_area_shift_pct: float | None
    monthly_bandh_exposure: int | None
    missing_fields: list[str]


class BehaviorOut(BaseModel):
    rider_id: UUID
    observation_days: int
    average_shift_hours: float
    night_shift_pct: float
    rainy_shift_pct: float
    high_risk_area_shift_pct: float
    monthly_bandh_exposure: int
    profile_source: ProfileSource
    updated_at: datetime
    data_notice: str
