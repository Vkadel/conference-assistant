"""Three-phase pipeline foundation: image_analyses, search_results, agent_runs.phase.

The agent flow becomes:
  Phase 1 (extraction) -> Phase 2 (search) -> Phase 3 (synthesis)

Each phase is its own agent run that the user explicitly advances via a
"Next" click in the UI. Persisting per-image and per-search-result rows
lets the carousel/grid UI show partial output and lets the user edit,
redo, or dismiss individual items before the next phase consumes them.

Revision ID: 0007_three_phase_pipeline
Revises: 0006_quality_labels
Create Date: 2026-05-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_three_phase_pipeline"
down_revision: str | None = "0006_quality_labels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── image_analyses ────────────────────────────────────────────────────
    # One row per (artifact, attempt). Latest non-superseded row per artifact
    # is the "current" analysis — what theme-discovery downstream consumes.
    # Redoing an image inserts a new row and points the old one's
    # `superseded_by` at it; no destructive overwrites.
    op.create_table(
        "image_analyses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "artifact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("artifacts.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            # Nullable: a manual edit / redo from the API may not be tied to
            # an active agent run, and analyses should survive run deletion.
            sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        # Mirrors apps/agent SlideAnalysis (soon ImageAnalysis) schema.
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("slide_title", sa.Text(), nullable=True),
        sa.Column(
            "bullets",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("layout", sa.String(length=64), nullable=False, server_default="mixed"),
        sa.Column("visual_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("chart_or_diagram", postgresql.JSONB(), nullable=True),
        sa.Column(
            "emphasis",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("confidence_low_high", sa.Boolean(), nullable=False, server_default=sa.true()),
        # Hint the user provided when requesting a redo; appended to the OCR
        # prompt on the next attempt.
        sa.Column("user_correction_hint", sa.Text(), nullable=True),
        # Free-form notes the user typed about this image; carried forward
        # but not fed back into the model (yet).
        sa.Column("user_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        # Self-FK: when set, this row was replaced by a redo or manual edit.
        # The "current" analysis for an artifact is the row with
        # superseded_by IS NULL.
        sa.Column(
            "superseded_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("image_analyses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # Fast lookup of the current analysis per artifact (partial index over
    # only rows that haven't been superseded — small, hot, frequent read).
    op.create_index(
        "ix_image_analyses_current",
        "image_analyses",
        ["artifact_id"],
        postgresql_where=sa.text("superseded_by IS NULL"),
    )

    # ── search_results ────────────────────────────────────────────────────
    # One row per result the agent surfaces from Tavily / Exa / Jina. The
    # UI lets the user dismiss noisy results (sets dismissed_at) and trigger
    # follow-up searches ("find more", "find more about X") which create
    # new rows with parent_search_id pointing at the result that prompted
    # them — gives us a search-tree for replay later.
    op.create_table(
        "search_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("query", sa.Text(), nullable=False),
        # 'initial' (auto from project context) | 'find_more' (broader)
        # | 'find_more_about' (drill-down on a chosen topic).
        sa.Column("query_source", sa.String(length=32), nullable=False, server_default="initial"),
        sa.Column(
            "parent_search_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("search_results.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        # 'tavily' (lateral) | 'exa' (adjacent neural) | 'jina' (URL extract)
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        # Set when Jina Reader has hydrated the URL to full markdown.
        sa.Column("full_content", sa.Text(), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # Fast lookup of active (non-dismissed) results for a project — the hot
    # read path for the search results panel and Phase 3 input assembly.
    op.create_index(
        "ix_search_results_active",
        "search_results",
        ["project_id"],
        postgresql_where=sa.text("dismissed_at IS NULL"),
    )

    # ── agent_runs.phase / phase_status ───────────────────────────────────
    # NULL on legacy rows (pre-three-phase runs). New rows always set both.
    op.add_column(
        "agent_runs",
        sa.Column("phase", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("phase_status", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "phase_status")
    op.drop_column("agent_runs", "phase")
    op.drop_index("ix_search_results_active", table_name="search_results")
    op.drop_table("search_results")
    op.drop_index("ix_image_analyses_current", table_name="image_analyses")
    op.drop_table("image_analyses")
