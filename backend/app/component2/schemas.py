"""Typed contracts for Component 2 claim preparation routes."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

IncidentType = Literal[
    "accident",
    "hospitalization",
    "bandh",
    "severe_weather",
    "breakdown",
    "other",
]
SourceChannel = Literal["voice", "text", "mixed"]
EvidenceType = Literal[
    "photo",
    "medical_bill",
    "fir",
    "platform_shift_log",
    "weather_record",
    "repair_receipt",
    "other",
]
ClaimStatus = Literal[
    "draft",
    "intake",
    "evidence_needed",
    "ready_for_review",
    "logged",
    "closed",
]
AssessmentStatus = Literal["not_started", "pending", "running", "succeeded", "failed", "stale"]

CLAIM_DISCLAIMER = (
    "This is an AI-assisted preparation report, not an insurer decision, coverage "
    "determination, legal advice, or guarantee of claim approval."
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimIntakeIn(StrictModel):
    description: str = Field(min_length=3, max_length=10_000)
    source_channel: SourceChannel = "text"
    language_code: str = Field(default="en-IN", min_length=2, max_length=16)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 3:
            raise ValueError("Description must contain at least three non-whitespace characters.")
        return normalized

    @field_validator("language_code")
    @classmethod
    def normalize_language_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or any(character.isspace() for character in normalized):
            raise ValueError("Language code must be a non-empty language tag.")
        return normalized


class ClaimProfile(StrictModel):
    incident_type: IncidentType
    incident_summary: str = Field(min_length=1, max_length=2000)
    incident_at: datetime | None = None
    incident_location: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    estimated_income_loss_inr: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=2
    )
    injury_or_damage: list[str] = Field(default_factory=list, max_length=20)
    involved_parties: list[str] = Field(default_factory=list, max_length=20)
    work_context: str | None = Field(default=None, max_length=2000)
    evidence_available: list[str] = Field(default_factory=list, max_length=30)
    missing_details: list[str] = Field(default_factory=list, max_length=20)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=20)

    @field_validator(
        "incident_summary",
        "incident_location",
        "work_context",
        mode="before",
    )
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = " ".join(value.split())
            return normalized or None
        return value

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> ClaimProfile:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be supplied together.")
        return self


class ClaimCorrectionIn(StrictModel):
    incident_type: IncidentType | None = None
    incident_summary: str | None = Field(default=None, min_length=1, max_length=2000)
    incident_at: datetime | None = None
    incident_location: str | None = Field(default=None, max_length=500)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    estimated_income_loss_inr: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=2
    )
    injury_or_damage: list[str] | None = Field(default=None, max_length=20)
    involved_parties: list[str] | None = Field(default=None, max_length=20)
    work_context: str | None = Field(default=None, max_length=2000)
    evidence_available: list[str] | None = Field(default=None, max_length=30)

    @field_validator(
        "incident_summary",
        "incident_location",
        "work_context",
        mode="before",
    )
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = " ".join(value.split())
            return normalized or None
        return value

    @model_validator(mode="after")
    def require_change(self) -> ClaimCorrectionIn:
        if not self.model_fields_set:
            raise ValueError("At least one claim field must be supplied.")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be supplied together.")
        return self


class ClaimEvidenceOut(StrictModel):
    evidence_id: UUID
    evidence_type: EvidenceType
    original_filename: str
    description: str | None
    verification_status: Literal["pending", "accepted", "needs_review", "rejected"]
    uploaded_at: datetime


class EvidenceChecklistItem(StrictModel):
    evidence_type: EvidenceType
    status: Literal["missing", "not_provided", "provided", "not_required", "unknown"]
    required: bool
    rationale: str
    source_clause_id: UUID | None = None


class ClaimIntakeOut(StrictModel):
    claim_id: UUID
    rider_id: UUID
    status: ClaimStatus
    source_channel: SourceChannel
    voice_session_id: UUID | None
    profile: ClaimProfile
    duplicate: bool
    disclaimer: str = CLAIM_DISCLAIMER


class ClaimDetailOut(StrictModel):
    claim_id: UUID
    rider_id: UUID
    incident_type: IncidentType
    status: ClaimStatus
    source_channel: SourceChannel
    rider_description: str
    incident_summary: str | None
    incident_at: datetime | None
    incident_location: str | None
    latitude: Decimal | None
    longitude: Decimal | None
    estimated_income_loss_inr: Decimal | None
    profile: ClaimProfile
    evidence: list[ClaimEvidenceOut]
    reported_at: datetime
    logged_at: datetime | None
    assessment_status: AssessmentStatus


class ClaimCorrectionOut(ClaimDetailOut):
    pass


class EvidenceUploadOut(StrictModel):
    evidence: ClaimEvidenceOut
    duplicate: bool
    checklist: list[EvidenceChecklistItem]


class ClauseCitation(StrictModel):
    clause_id: UUID
    category: str
    excerpt: str = Field(max_length=1000)
    document_id: UUID
    document_name: str
    page_number: int = Field(ge=1)
    extraction_method: str | None = None
    extraction_confidence: Decimal | None = Field(default=None, ge=0, le=1)


class ClaimPolicyAssessmentOut(StrictModel):
    assessment_id: UUID
    policy_id: UUID
    rank: int = Field(ge=1)
    version: int = Field(ge=1)
    fit_score: Decimal = Field(ge=0, le=100)
    fit_score_label: str = "Relative policy-fit index; not an approval likelihood."
    outcome: Literal["potential_match", "uncertain", "unlikely"]
    is_recommended: bool
    rationale: str
    supporting_factors: list[str]
    weakening_factors: list[str]
    citations: list[ClauseCitation]
    disclaimer: str = CLAIM_DISCLAIMER


class ClaimReadinessReportOut(StrictModel):
    report_id: UUID
    version: int = Field(ge=1)
    readiness_band: Literal[
        "needs_information", "potentially_ready_for_review", "no_matching_policy"
    ]
    supporting_factors: list[str]
    weakening_factors: list[str]
    potential_rejection_risks: list[str]
    missing_evidence: list[EvidenceChecklistItem]
    recommended_actions: list[str]
    assessments: list[ClaimPolicyAssessmentOut]
    report_text: str
    created_at: datetime
    disclaimer: str = CLAIM_DISCLAIMER


class ClaimAssessmentStatusOut(StrictModel):
    claim_id: UUID
    assessment_status: AssessmentStatus
    job_id: UUID | None
    report: ClaimReadinessReportOut | None


class ClaimLogOut(StrictModel):
    claim_id: UUID
    status: Literal["logged"]
    logged_at: datetime
    report_version: int | None
    selected_policy_rationale: str | None
    caveats: list[str]
    disclaimer: str = CLAIM_DISCLAIMER
