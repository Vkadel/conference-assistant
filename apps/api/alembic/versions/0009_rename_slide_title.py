"""rename image_analyses.slide_title -> caption.

Revision ID: 0009_rename_slide_title
Revises: 0008_image_analysis_embeddings
Create Date: 2026-05-20

`slide_title` was a leaky abstraction — input artifacts to a project are
PHOTOS (slide photos, screenshots, candids, whiteboards, vendor booths),
not slides. `caption` is generic across all photo types; deck slides are
separate (`deck_slides` table).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_rename_slide_title"
down_revision: str | None = "0008_image_analysis_embeddings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """ALTER TABLE ... RENAME COLUMN. Preserves data, indexes, FKs."""
    op.alter_column("image_analyses", "slide_title", new_column_name="caption")


def downgrade() -> None:
    op.alter_column("image_analyses", "caption", new_column_name="slide_title")
