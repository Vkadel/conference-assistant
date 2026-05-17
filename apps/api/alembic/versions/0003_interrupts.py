"""Add interrupts table.

Tracks every HITL pause emitted by the agent (`propose_themes`, etc.)
and the user's eventual response. See `docs/plan.md` § Data model.

Revision ID: 0003_interrupts
Revises: 0002_walking_skeleton
Create Date: 2026-05-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_interrupts"
down_revision: str | None = "0002_walking_skeleton"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "interrupts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "kind",
            sa.String(length=32),
            nullable=False,
        ),  # propose_themes | confirm_audience_profile | flag_illegible_artifact
        sa.Column("prompt_jsonb", sa.JSON(), nullable=False),
        sa.Column("response_jsonb", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("interrupts")
