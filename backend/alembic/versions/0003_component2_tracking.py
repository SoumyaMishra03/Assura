"""Add claim assessment tracking, evidence idempotency, and audit events.

Revision ID: 0003_component2_tracking
Revises: 0002_processing_and_jobs
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_component2_tracking"
down_revision: str | Sequence[str] | None = "0002_processing_and_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "claims",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.add_column(
        "claims",
        sa.Column("current_assessment_job_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "claims",
        sa.Column("idempotency_key", sa.String(100), nullable=True),
    )
    op.add_column(
        "claims",
        sa.Column("idempotency_fingerprint", sa.String(64), nullable=True),
    )
    op.create_foreign_key(
        "fk_claims_current_assessment_job_id_background_jobs",
        "claims",
        "background_jobs",
        ["current_assessment_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "idx_claims_current_assessment_job",
        "claims",
        ["current_assessment_job_id"],
    )
    op.create_unique_constraint(
        "claims_rider_idempotency_key",
        "claims",
        ["rider_id", "idempotency_key"],
    )

    op.add_column(
        "claim_evidence",
        sa.Column("content_sha256", sa.String(64), nullable=True),
    )
    op.create_unique_constraint(
        "claim_evidence_claim_content",
        "claim_evidence",
        ["claim_id", "content_sha256"],
    )

    op.add_column(
        "claim_policy_assessments",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.drop_constraint(
        "claim_policy_assessments_claim_policy",
        "claim_policy_assessments",
        type_="unique",
    )
    op.drop_constraint(
        "claim_policy_assessments_claim_rank",
        "claim_policy_assessments",
        type_="unique",
    )
    op.create_unique_constraint(
        "claim_policy_assessments_claim_policy_version",
        "claim_policy_assessments",
        ["claim_id", "rider_policy_id", "version"],
    )
    op.create_unique_constraint(
        "claim_policy_assessments_claim_rank_version",
        "claim_policy_assessments",
        ["claim_id", "version", "rank"],
    )
    op.create_index(
        "idx_claim_assessments_claim_rank_version",
        "claim_policy_assessments",
        ["claim_id", "version", "rank"],
    )

    op.add_column(
        "claim_readiness_reports",
        sa.Column("source_job_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "claim_readiness_reports",
        sa.Column(
            "readiness_band",
            sa.String(40),
            nullable=False,
            server_default="needs_information",
        ),
    )
    op.add_column(
        "claim_readiness_reports",
        sa.Column("source_fingerprint", sa.String(64), nullable=True),
    )
    op.create_check_constraint(
        "claim_readiness_reports_readiness_band",
        "claim_readiness_reports",
        "readiness_band IN ('needs_information', 'potentially_ready_for_review', "
        "'no_matching_policy')",
    )
    op.create_foreign_key(
        "fk_claim_readiness_reports_source_job_id_background_jobs",
        "claim_readiness_reports",
        "background_jobs",
        ["source_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "claim_readiness_reports_source_job",
        "claim_readiness_reports",
        ["source_job_id"],
    )

    op.create_table(
        "claim_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("actor_type", sa.String(20), nullable=False),
        sa.Column("from_status", sa.String(40), nullable=True),
        sa.Column("to_status", sa.String(40), nullable=True),
        sa.Column("details", _json(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "actor_type IN ('rider', 'assistant', 'system')",
            name="claim_events_actor_type",
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.id"],
            name="fk_claim_events_claim_id_claims",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claim_events"),
    )
    op.create_index(
        "idx_claim_events_claim_created",
        "claim_events",
        ["claim_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_claim_events_claim_created", table_name="claim_events")
    op.drop_table("claim_events")

    op.drop_constraint(
        "claim_readiness_reports_source_job",
        "claim_readiness_reports",
        type_="unique",
    )
    op.drop_constraint(
        "fk_claim_readiness_reports_source_job_id_background_jobs",
        "claim_readiness_reports",
        type_="foreignkey",
    )
    op.drop_constraint(
        "claim_readiness_reports_readiness_band",
        "claim_readiness_reports",
        type_="check",
    )
    op.drop_column("claim_readiness_reports", "source_job_id")
    op.drop_column("claim_readiness_reports", "source_fingerprint")
    op.drop_column("claim_readiness_reports", "readiness_band")

    op.drop_index(
        "idx_claim_assessments_claim_rank_version",
        table_name="claim_policy_assessments",
    )
    op.drop_constraint(
        "claim_policy_assessments_claim_policy_version",
        "claim_policy_assessments",
        type_="unique",
    )
    op.drop_constraint(
        "claim_policy_assessments_claim_rank_version",
        "claim_policy_assessments",
        type_="unique",
    )
    op.drop_column("claim_policy_assessments", "version")
    op.create_unique_constraint(
        "claim_policy_assessments_claim_policy",
        "claim_policy_assessments",
        ["claim_id", "rider_policy_id"],
    )
    op.create_unique_constraint(
        "claim_policy_assessments_claim_rank",
        "claim_policy_assessments",
        ["claim_id", "rank"],
    )

    op.drop_constraint(
        "claim_evidence_claim_content",
        "claim_evidence",
        type_="unique",
    )
    op.drop_column("claim_evidence", "content_sha256")

    op.drop_index("idx_claims_current_assessment_job", table_name="claims")
    op.drop_constraint(
        "claims_rider_idempotency_key",
        "claims",
        type_="unique",
    )
    op.drop_constraint(
        "fk_claims_current_assessment_job_id_background_jobs",
        "claims",
        type_="foreignkey",
    )
    op.drop_column("claims", "idempotency_key")
    op.drop_column("claims", "idempotency_fingerprint")
    op.drop_column("claims", "current_assessment_job_id")
    op.drop_column("claims", "updated_at")
