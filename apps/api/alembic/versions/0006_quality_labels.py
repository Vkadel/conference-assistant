"""Add quality_labels table.

Stores per-theme labels from both the expert (author) and the LLM-judge.
Primary signal is `would_use` (binary). `rubric_jsonb` is optional
diagnostic data. See `docs/prototype-scope.md` § "Why we are not
optimizing Cohen's κ" for the framing.

Revision ID: 0006_quality_labels
Revises: 0005_decks (the 0005 migration was deferred; chain to 0004)
Create Date: 2026-05-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_quality_labels"
down_revision: str | None = "0004_artifact_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quality_labels",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("theme_index", sa.Integer(), nullable=False),
        # Snapshot of the theme claim so scoring stays stable even if the
        # underlying themes are re-proposed in a future run iteration.
        sa.Column("theme_claim", sa.Text(), nullable=False),
        # `expert:vir` or `llm_judge:v0` (extensible for future raters).
        sa.Column("source", sa.String(length=64), nullable=False),
        # Primary signal: would the author put this theme in a deck they sent?
        sa.Column("would_use", sa.Boolean(), nullable=True),
        # Free-text "what's missing" when would_use=false; the iteration signal.
        sa.Column("whats_missing", sa.Text(), nullable=True),
        # Optional diagnostic — 5-dim rubric scores (1-5 each).
        # Shape: {"non_obvious": int, "synthesizing": int, "specific": int,
        #         "audience_relevant": int, "actionable": int}
        sa.Column("rubric_jsonb", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_quality_labels_run_theme_source",
        "quality_labels",
        ["run_id", "theme_index", "source"],
    )


def downgrade() -> None:
    op.drop_index("ix_quality_labels_run_theme_source", table_name="quality_labels")
    op.drop_table("quality_labels")
