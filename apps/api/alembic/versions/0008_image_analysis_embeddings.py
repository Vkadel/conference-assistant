"""add embedding column + pgvector extension to image_analyses.

Revision ID: 0008_image_analysis_embeddings
Revises: d5e4160a6664
Create Date: 2026-05-20
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_image_analysis_embeddings"
down_revision: str | None = "d5e4160a6664"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enable pgvector and add `embedding vector(768)` to image_analyses.

    Dim matches `bge-base-en-v1.5` (768). Changing models = new migration
    + re-embed. HNSW index uses `vector_cosine_ops` because we
    L2-normalize embeddings at encode time, making cosine and inner-
    product equivalent for ranking.
    """
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Cast through sa.text for the vector type — alembic's autogenerate
    # doesn't know about pgvector, but a raw type spec is fine here.
    op.execute(
        "ALTER TABLE image_analyses ADD COLUMN IF NOT EXISTS embedding vector(768)"
    )

    # HNSW: high recall, fast query, slower insert (acceptable — we
    # write once per analysis). m=16, ef_construction=64 are the
    # pgvector defaults that work well for sub-100k row tables.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_image_analyses_embedding_cos "
        "ON image_analyses USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    """Drop the index + column. Extension stays — other tables may use it."""
    op.execute("DROP INDEX IF EXISTS ix_image_analyses_embedding_cos")
    op.execute("ALTER TABLE image_analyses DROP COLUMN IF EXISTS embedding")
