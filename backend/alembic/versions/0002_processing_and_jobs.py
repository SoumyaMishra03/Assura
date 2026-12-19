"""Add document processing/status columns and the background job table.

Revision ID: 0002_processing_and_jobs
Revises: 0001_initial_schema
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_processing_and_jobs"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "policy_documents", sa.Column("content_sha256", sa.String(64), nullable=True)
    )
    op.add_column(
        "policy_documents", sa.Column("processing_error", sa.String(1000), nullable=True)
    )
    op.add_column(
        "policy_documents",
        sa.Column(
            "processing_attempts", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "policy_documents",
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "policy_documents",
        sa.Column("processing_completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "policy_documents_rider_content",
        "policy_documents",
        ["rider_id", "content_sha256"],
    )

    op.create_table(
        "background_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_type", sa.String(100), nullable=False),
        sa.Column("payload", _json(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column(
            "run_after",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="background_jobs_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="background_jobs_attempts"),
        sa.CheckConstraint("max_attempts >= 1", name="background_jobs_max_attempts"),
        sa.PrimaryKeyConstraint("id", name="pk_background_jobs"),
    )
    op.create_index(
        "ix_background_jobs_job_type", "background_jobs", ["job_type"]
    )


def downgrade() -> None:
    op.drop_index("ix_background_jobs_job_type", table_name="background_jobs")
    op.drop_table("background_jobs")
    op.drop_constraint(
        "policy_documents_rider_content", "policy_documents", type_="unique"
    )
    op.drop_column("policy_documents", "processing_completed_at")
    op.drop_column("policy_documents", "processing_started_at")
    op.drop_column("policy_documents", "processing_attempts")
    op.drop_column("policy_documents", "processing_error")
    op.drop_column("policy_documents", "content_sha256")
