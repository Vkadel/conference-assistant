"""Add artifacts.source_jsonb for provenance (YouTube, local upload, etc.).

Nullable — existing rows unaffected.

Revision ID: 0004_artifact_source
Revises: 0003_interrupts
Create Date: 2026-05-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_artifact_source"
down_revision: str | None = "0003_interrupts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("source_jsonb", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("artifacts", "source_jsonb")
