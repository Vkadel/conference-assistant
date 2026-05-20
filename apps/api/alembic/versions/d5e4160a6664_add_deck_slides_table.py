"""add deck_slides table.

Revision ID: d5e4160a6664
Revises: 0007_three_phase_pipeline
Create Date: 2026-05-18 15:37:19.360042+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5e4160a6664"
down_revision: str | None = "0007_three_phase_pipeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add deck_slides — one row per slide, paired with its HTML file in the VFS."""
    op.create_table(
        "deck_slides",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Float(), nullable=False),
        sa.Column("vfs_path", sa.String(length=1024), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_deck_slides_project_id"), "deck_slides", ["project_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_deck_slides_project_id"), table_name="deck_slides")
    op.drop_table("deck_slides")
