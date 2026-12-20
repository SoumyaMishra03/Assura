"""Use a neutral default for newly generated LLM provenance.

Revision ID: 0004_llm_provider_defaults
Revises: 0003_component2_tracking
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_llm_provider_defaults"
down_revision: str | Sequence[str] | None = "0003_component2_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "policy_summaries",
        "model_provider",
        existing_type=sa.String(),
        server_default=sa.text("'unknown'"),
    )
    op.alter_column(
        "claim_readiness_reports",
        "model_provider",
        existing_type=sa.Text(),
        server_default=sa.text("'unknown'"),
    )


def downgrade() -> None:
    op.alter_column(
        "claim_readiness_reports",
        "model_provider",
        existing_type=sa.Text(),
        server_default=sa.text("'openrouter'"),
    )
    op.alter_column(
        "policy_summaries",
        "model_provider",
        existing_type=sa.String(),
        server_default=sa.text("'openrouter'"),
    )
