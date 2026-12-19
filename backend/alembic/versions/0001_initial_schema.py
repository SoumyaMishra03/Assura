"""Initial schema matching data/assura_prototype.sql (all modules).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATEGORIES_SQL = (
    "category IN ('coverage', 'exclusions', 'coverage_limits', 'sub_limits', "
    "'eligibility', 'waiting_periods', 'claim_conditions', 'required_documents', 'definitions')"
)


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "riders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("phone_number", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=False, server_default="Bengaluru"),
        sa.Column("preferred_language", sa.Text(), nullable=False, server_default="en-IN"),
        sa.Column("consent_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint(
            "consent_status IN ('pending', 'granted', 'revoked')", name="riders_consent_status"
        ),
        sa.CheckConstraint(
            "(consent_status <> 'granted') OR consented_at IS NOT NULL",
            name="riders_consent_timestamp",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_riders"),
        sa.UniqueConstraint("phone_number", name="uq_riders_phone_number"),
    )
    op.create_table(
        "insurance_products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_code", sa.Text(), nullable=False),
        sa.Column("insurer_name", sa.Text(), nullable=False),
        sa.Column("product_name", sa.Text(), nullable=False),
        sa.Column("coverage_type", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("monthly_premium_inr", sa.Numeric(10, 2), nullable=False),
        sa.Column("coverage_limit_inr", sa.Numeric(12, 2), nullable=True),
        sa.Column("waiting_period_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claim_rate_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("claim_rate_basis", sa.Text(), nullable=False, server_default="synthetic_demo"),
        sa.Column(
            "eligible_conditions",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "exclusions", _json(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint(
            "coverage_type IN ('accident', 'hospitalization', 'income_protection', "
            "'vehicle_assistance', 'bundle')",
            name="insurance_products_coverage_type",
        ),
        sa.CheckConstraint("monthly_premium_inr >= 0", name="insurance_products_premium"),
        sa.CheckConstraint(
            "coverage_limit_inr IS NULL OR coverage_limit_inr >= 0",
            name="insurance_products_limit",
        ),
        sa.CheckConstraint(
            "waiting_period_days >= 0", name="insurance_products_waiting"
        ),
        sa.CheckConstraint(
            "claim_rate_pct IS NULL OR claim_rate_pct BETWEEN 0 AND 100",
            name="insurance_products_claim_rate",
        ),
        sa.CheckConstraint(
            "claim_rate_basis IN ('synthetic_demo', 'verified_insurer_data', 'not_available')",
            name="insurance_products_claim_rate_basis",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_insurance_products"),
        sa.UniqueConstraint("product_code", name="uq_insurance_products_product_code"),
    )
    op.create_table(
        "rider_behavior_profiles",
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("observation_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("average_shift_hours", sa.Numeric(4, 2), nullable=True),
        sa.Column("night_shift_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("rainy_shift_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("high_risk_area_shift_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("monthly_bandh_exposure", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "profile_source", sa.Text(), nullable=False, server_default="rider_reported"
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint("observation_days >= 0", name="behavior_observation_days"),
        sa.CheckConstraint(
            "average_shift_hours IS NULL OR average_shift_hours BETWEEN 0 AND 24",
            name="behavior_shift_hours",
        ),
        sa.CheckConstraint(
            "night_shift_pct IS NULL OR night_shift_pct BETWEEN 0 AND 100",
            name="behavior_night_shift",
        ),
        sa.CheckConstraint(
            "rainy_shift_pct IS NULL OR rainy_shift_pct BETWEEN 0 AND 100",
            name="behavior_rainy_shift",
        ),
        sa.CheckConstraint(
            "high_risk_area_shift_pct IS NULL OR high_risk_area_shift_pct BETWEEN 0 AND 100",
            name="behavior_high_risk_area",
        ),
        sa.CheckConstraint(
            "monthly_bandh_exposure >= 0", name="behavior_bandh_exposure"
        ),
        sa.CheckConstraint(
            "profile_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')",
            name="behavior_profile_source",
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_rider_behavior_profiles_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("rider_id", name="pk_rider_behavior_profiles"),
    )
    op.create_table(
        "rider_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("policy_number", sa.Text(), nullable=False),
        sa.Column("insurer_name", sa.Text(), nullable=False),
        sa.Column("policy_name", sa.Text(), nullable=False),
        sa.Column("policyholder_name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("premium_amount_inr", sa.Numeric(10, 2), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="INR"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'expired', 'cancelled', 'pending_review', 'unknown')",
            name="rider_policies_status",
        ),
        sa.CheckConstraint(
            "premium_amount_inr IS NULL OR premium_amount_inr >= 0",
            name="rider_policies_premium",
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="rider_policies_dates",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["insurance_products.id"],
            name="fk_rider_policies_product_id_insurance_products",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_rider_policies_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rider_policies"),
        sa.UniqueConstraint(
            "rider_id", "policy_number", name="rider_policies_rider_number"
        ),
    )
    op.create_index(
        "idx_rider_policies_rider", "rider_policies", ["rider_id", "status"]
    )
    op.create_table(
        "policy_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("rider_policy_id", sa.Uuid(), nullable=True),
        sa.Column("document_name", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("detected_format", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("document_status", sa.Text(), nullable=False, server_default="uploaded"),
        sa.Column(
            "uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint(
            "detected_format IN ('pdf', 'docx', 'jpg', 'jpeg', 'png')",
            name="policy_documents_format",
        ),
        sa.CheckConstraint(
            "document_status IN ('uploaded', 'extracting', 'extracted', 'classified', 'failed')",
            name="policy_documents_status",
        ),
        sa.CheckConstraint(
            "storage_key !~ '^[A-Za-z]:[/\\\\]'", name="policy_documents_storage_key"
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_policy_documents_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rider_policy_id"],
            ["rider_policies.id"],
            name="fk_policy_documents_rider_policy_id_rider_policies",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_policy_documents"),
    )
    op.create_index(
        "idx_documents_rider",
        "policy_documents",
        ["rider_id", sa.text("uploaded_at DESC")],
    )
    op.create_table(
        "document_pages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("extraction_method", sa.Text(), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=False),
        sa.Column("extraction_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint("page_number > 0", name="document_pages_number"),
        sa.CheckConstraint(
            "extraction_method IN ('native_pdf', 'docx_parser', 'ocr', 'vision_ocr', 'manual_demo')",
            name="document_pages_method",
        ),
        sa.CheckConstraint(
            "extraction_confidence IS NULL OR extraction_confidence BETWEEN 0 AND 1",
            name="document_pages_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["policy_documents.id"],
            name="fk_document_pages_document_id_policy_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_pages"),
        sa.UniqueConstraint(
            "document_id", "page_number", name="document_pages_document_page"
        ),
    )
    op.create_index(
        "idx_document_pages_document", "document_pages", ["document_id", "page_number"]
    )
    op.create_table(
        "policy_clauses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_policy_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("simplified_explanation", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint(CATEGORIES_SQL, name="policy_clauses_category"),
        sa.ForeignKeyConstraint(
            ["document_page_id"],
            ["document_pages.id"],
            name="fk_policy_clauses_document_page_id_document_pages",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rider_policy_id"],
            ["rider_policies.id"],
            name="fk_policy_clauses_rider_policy_id_rider_policies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_policy_clauses"),
    )
    op.create_index(
        "idx_policy_clauses_policy_category",
        "policy_clauses",
        ["rider_policy_id", "category"],
    )
    op.create_table(
        "policy_category_status",
        sa.Column("rider_policy_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("found_in_documents", sa.Boolean(), nullable=False),
        sa.Column("status_note", sa.Text(), nullable=False),
        sa.CheckConstraint(CATEGORIES_SQL, name="category_status_category"),
        sa.CheckConstraint(
            "found_in_documents OR status_note = 'Not found in provided documents'",
            name="category_status_missing_note",
        ),
        sa.ForeignKeyConstraint(
            ["rider_policy_id"],
            ["rider_policies.id"],
            name="fk_policy_category_status_rider_policy_id_rider_policies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "rider_policy_id", "category", name="pk_policy_category_status"
        ),
    )
    op.create_table(
        "policy_summaries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_policy_id", sa.Uuid(), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column(
            "important_coverage",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "important_exclusions",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "important_conditions",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "model_provider", sa.Text(), nullable=False, server_default="openrouter"
        ),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["rider_policy_id"],
            ["rider_policies.id"],
            name="fk_policy_summaries_rider_policy_id_rider_policies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_policy_summaries"),
        sa.UniqueConstraint(
            "rider_policy_id", name="uq_policy_summaries_rider_policy_id"
        ),
    )
    op.create_table(
        "recommendation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("behavior_snapshot", _json(), nullable=False),
        sa.Column("inputs_source", sa.Text(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "inputs_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')",
            name="recommendation_runs_source",
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_recommendation_runs_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recommendation_runs"),
    )
    op.create_index(
        "idx_recommendation_runs_rider",
        "recommendation_runs",
        ["rider_id", sa.text("generated_at DESC")],
    )
    op.create_table(
        "policy_recommendations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("recommendation_run_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("suitability_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column(
            "coverage_gaps_addressed",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint("rank > 0", name="policy_recommendations_rank"),
        sa.CheckConstraint(
            "suitability_score BETWEEN 0 AND 100", name="policy_recommendations_score"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["insurance_products.id"],
            name="fk_policy_recommendations_product_id_insurance_products",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_run_id"],
            ["recommendation_runs.id"],
            name="fk_policy_recommendations_recommendation_run_id_recomme_5c69",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_policy_recommendations"),
        sa.UniqueConstraint(
            "recommendation_run_id", "rank", name="policy_recommendations_run_rank"
        ),
        sa.UniqueConstraint(
            "recommendation_run_id",
            "product_id",
            name="policy_recommendations_run_product",
        ),
    )

    # --- Shared tables owned by Component 2 (created now so the foundation is complete) ---
    op.create_table(
        "voice_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("language_code", sa.Text(), nullable=False, server_default="en-IN"),
        sa.Column("provider", sa.Text(), nullable=False, server_default="sarvam"),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('policy_help', 'claim_intake')", name="voice_sessions_purpose"
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_voice_sessions_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_voice_sessions"),
    )
    op.create_index(
        "idx_voice_sessions_rider",
        "voice_sessions",
        ["rider_id", sa.text("started_at DESC")],
    )
    op.create_table(
        "voice_turns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("voice_session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.Text(), nullable=False),
        sa.Column("transcript", sa.Text(), nullable=False),
        sa.Column("audio_storage_key", sa.Text(), nullable=True),
        sa.Column("stt_provider", sa.Text(), nullable=True),
        sa.Column("tts_provider", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.CheckConstraint("turn_number > 0", name="voice_turns_turn_number"),
        sa.CheckConstraint("speaker IN ('rider', 'assistant')", name="voice_turns_speaker"),
        sa.ForeignKeyConstraint(
            ["voice_session_id"],
            ["voice_sessions.id"],
            name="fk_voice_turns_voice_session_id_voice_sessions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_voice_turns"),
        sa.UniqueConstraint(
            "voice_session_id", "turn_number", name="voice_turns_session_turn"
        ),
    )
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rider_id", sa.Uuid(), nullable=False),
        sa.Column("voice_session_id", sa.Uuid(), nullable=True),
        sa.Column("incident_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("source_channel", sa.Text(), nullable=False, server_default="text"),
        sa.Column("rider_description", sa.Text(), nullable=False),
        sa.Column("incident_summary", sa.Text(), nullable=True),
        sa.Column("incident_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("incident_location", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("estimated_income_loss_inr", sa.Numeric(10, 2), nullable=True),
        sa.Column(
            "structured_profile",
            _json(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("logged_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "incident_type IN ('accident', 'hospitalization', 'bandh', 'severe_weather', "
            "'breakdown', 'other')",
            name="claims_incident_type",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'intake', 'evidence_needed', 'ready_for_review', 'logged', 'closed')",
            name="claims_status",
        ),
        sa.CheckConstraint(
            "source_channel IN ('voice', 'text', 'mixed')", name="claims_source_channel"
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR latitude BETWEEN -90 AND 90", name="claims_latitude"
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180", name="claims_longitude"
        ),
        sa.CheckConstraint(
            "estimated_income_loss_inr IS NULL OR estimated_income_loss_inr >= 0",
            name="claims_income_loss",
        ),
        sa.CheckConstraint(
            "(status <> 'logged') OR logged_at IS NOT NULL", name="claims_logged_at"
        ),
        sa.ForeignKeyConstraint(
            ["rider_id"],
            ["riders.id"],
            name="fk_claims_rider_id_riders",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voice_session_id"],
            ["voice_sessions.id"],
            name="fk_claims_voice_session_id_voice_sessions",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claims"),
    )
    op.create_index(
        "idx_claims_rider_status",
        "claims",
        ["rider_id", "status", sa.text("reported_at DESC")],
    )
    op.create_table(
        "claim_evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_type", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "verification_status", sa.Text(), nullable=False, server_default="pending"
        ),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "evidence_type IN ('photo', 'medical_bill', 'fir', 'platform_shift_log', "
            "'weather_record', 'repair_receipt', 'other')",
            name="claim_evidence_type",
        ),
        sa.CheckConstraint(
            "verification_status IN ('pending', 'accepted', 'needs_review', 'rejected')",
            name="claim_evidence_verification_status",
        ),
        sa.CheckConstraint(
            "storage_key !~ '^[A-Za-z]:[/\\\\]'", name="claim_evidence_storage_key"
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.id"],
            name="fk_claim_evidence_claim_id_claims",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_evidence"),
    )
    op.create_index("idx_claim_evidence_claim", "claim_evidence", ["claim_id"])
    op.create_table(
        "claim_policy_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("rider_policy_id", sa.Uuid(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("fit_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("estimated_success_likelihood_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column(
            "is_recommended", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "assessment", _json(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column(
            "disclaimer",
            sa.Text(),
            nullable=False,
            server_default=(
                "AI estimate for preparation only; not an insurer decision or guarantee of claim approval."
            ),
        ),
        sa.Column(
            "assessed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("rank > 0", name="claim_policy_assessments_rank"),
        sa.CheckConstraint(
            "fit_score BETWEEN 0 AND 100", name="claim_policy_assessments_fit_score"
        ),
        sa.CheckConstraint(
            "estimated_success_likelihood_pct IS NULL OR estimated_success_likelihood_pct "
            "BETWEEN 0 AND 100",
            name="claim_policy_assessments_likelihood",
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.id"],
            name="fk_claim_policy_assessments_claim_id_claims",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rider_policy_id"],
            ["rider_policies.id"],
            name="fk_claim_policy_assessments_rider_policy_id_rider_policies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_policy_assessments"),
        sa.UniqueConstraint(
            "claim_id", "rider_policy_id", name="claim_policy_assessments_claim_policy"
        ),
        sa.UniqueConstraint(
            "claim_id", "rank", name="claim_policy_assessments_claim_rank"
        ),
    )
    op.create_index(
        "idx_claim_assessments_claim_rank",
        "claim_policy_assessments",
        ["claim_id", "rank"],
    )
    op.create_table(
        "claim_readiness_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("recommended_assessment_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("estimated_success_likelihood_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column(
            "supporting_factors",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "weakening_factors",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "potential_rejection_risks",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "missing_evidence",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "recommended_actions",
            _json(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("report_text", sa.Text(), nullable=False),
        sa.Column(
            "disclaimer",
            sa.Text(),
            nullable=False,
            server_default=(
                "AI estimate for preparation only; not an insurer decision or guarantee of claim approval."
            ),
        ),
        sa.Column(
            "model_provider", sa.Text(), nullable=False, server_default="openrouter"
        ),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("version > 0", name="claim_readiness_reports_version"),
        sa.CheckConstraint(
            "estimated_success_likelihood_pct IS NULL OR estimated_success_likelihood_pct "
            "BETWEEN 0 AND 100",
            name="claim_readiness_reports_likelihood",
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.id"],
            name="fk_claim_readiness_reports_claim_id_claims",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recommended_assessment_id"],
            ["claim_policy_assessments.id"],
            name="fk_claim_readiness_reports_recommended_assessment_id_cl_3312",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_readiness_reports"),
        sa.UniqueConstraint(
            "claim_id", "version", name="claim_readiness_reports_claim_version"
        ),
    )
    op.create_index(
        "idx_readiness_reports_claim_version",
        "claim_readiness_reports",
        ["claim_id", sa.text("version DESC")],
    )


def downgrade() -> None:
    for table in (
        "claim_readiness_reports",
        "claim_policy_assessments",
        "claim_evidence",
        "claims",
        "voice_turns",
        "voice_sessions",
        "policy_recommendations",
        "recommendation_runs",
        "policy_summaries",
        "policy_category_status",
        "policy_clauses",
        "document_pages",
        "policy_documents",
        "rider_policies",
        "rider_behavior_profiles",
        "insurance_products",
        "riders",
    ):
        op.drop_table(table)
