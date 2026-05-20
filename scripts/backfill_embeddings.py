"""Backfill `image_analyses.embedding` for rows that don't have one yet.

Idempotent: skips rows where `embedding IS NOT NULL`. Run after any of:
  - the 0008 migration that adds the column
  - a wipe of the embedding column (e.g. switching models)
  - any window where the embedding service was unavailable during ETL

Usage: `uv run --package confitt-api python scripts/backfill_embeddings.py`.

Processes in batches of 32 (the model's natural batch size) and prints
progress every 50 rows. Single-process, single-GPU/MPS — adequate for
single-user prototype scale; rework with multiprocessing if you hit
10k+ rows to embed.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Add apps/api/src to path so we can import confitt_api without a workspace.
sys.path.insert(0, "apps/api/src")

from confitt_api.embeddings import build_searchable_text, embed_documents
from confitt_api.models import ImageAnalysis

BATCH_SIZE = 32
PROGRESS_EVERY = 50


def _db_url() -> str:
    url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://confitt:confitt@localhost:5432/confitt")
    # asyncpg required — alembic-style postgresql:// URLs need the driver suffix.
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def _backfill(session: AsyncSession) -> tuple[int, int]:
    """Return (embedded, skipped)."""
    stmt = (
        select(ImageAnalysis)
        .where(ImageAnalysis.embedding.is_(None))
        .where(ImageAnalysis.superseded_by.is_(None))
        .order_by(ImageAnalysis.created_at)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    total = len(rows)
    print(f"rows to embed: {total}")
    if not rows:
        return 0, 0

    embedded = 0
    skipped = 0
    t0 = time.time()
    for start in range(0, total, BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        texts: list[str] = []
        keep: list[ImageAnalysis] = []
        for r in batch:
            t = build_searchable_text(
                caption=r.caption,
                visual_summary=r.visual_summary,
                bullets=list(r.bullets) if r.bullets else None,
                raw_text=r.raw_text,
            ).strip()
            if not t:
                skipped += 1
                continue
            texts.append(t)
            keep.append(r)

        if not texts:
            continue

        vecs = await asyncio.to_thread(embed_documents, texts)
        for row, vec in zip(keep, vecs, strict=True):
            row.embedding = vec
            embedded += 1
        await session.commit()

        done = start + len(batch)
        if done % PROGRESS_EVERY == 0 or done >= total:
            rate = embedded / max(time.time() - t0, 1e-6)
            print(f"  {done}/{total}  ({rate:.1f} rows/s)")

    return embedded, skipped


async def main() -> int:
    """Open a session, run the backfill, close cleanly. Returns 0."""
    engine = create_async_engine(_db_url())
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessionmaker() as session:
            embedded, skipped = await _backfill(session)
        print(f"done. embedded={embedded}, skipped (empty text)={skipped}")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
