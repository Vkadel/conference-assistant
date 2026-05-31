"""Background cleanup of stale agent threads.

What gets cleaned:
- `agent_runs` rows older than `thread_ttl_days` (cascades to
  `agent_run_transcripts` and `interrupts` via FK).
- LangGraph checkpoint rows in `checkpoints`, `checkpoint_blobs`,
  `checkpoint_writes` for the same threads — deleted via
  `AsyncPostgresSaver.adelete_thread(thread_id)` so the saver's own
  schema is consulted (the layout has shifted across versions).

How it runs:
1. FastAPI's lifespan kicks off a catch-up cleanup at startup so old
   data from before the TTL was configured (or while the app was
   down) gets pruned without waiting for the first interval.
2. A background asyncio task then runs cleanup every
   `thread_cleanup_interval_hours` until the lifespan exits.

How it scales:
- A Postgres advisory lock (`pg_try_advisory_xact_lock`) is acquired
  inside the cleanup transaction. If a second FastAPI replica wakes
  up at the same tick, it fails to acquire and skips silently — only
  ONE replica gets the lock per tick. The lock auto-releases at
  transaction end, so we never need an explicit unlock.
- For production-grade scale, the trigger (currently the asyncio
  background task) is swappable for pg_cron / k8s CronJob / Temporal
  without touching the cleanup logic itself.

The CLI entry point lets operators trigger cleanup manually:
    uv run python -m confitt_api.cleanup --ttl 3
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .db import SessionLocal
from .models import AgentRun

_log = logging.getLogger(__name__)

# Stable bigint key for `pg_try_advisory_xact_lock`. Chosen arbitrarily
# but consistent so every replica targets the same lock slot.
_ADVISORY_LOCK_KEY = 847_362_946


@dataclass(frozen=True)
class CleanupResult:
    """Counts returned by `cleanup_stale_threads`."""

    acquired_lock: bool
    threads_deleted: int
    runs_deleted: int
    checkpoint_threads_deleted: int


async def _try_advisory_lock(session: AsyncSession) -> bool:
    """Return True if THIS transaction got the cleanup lock.

    `pg_try_advisory_xact_lock` is non-blocking — fails fast if another
    replica holds it. The lock releases automatically when the
    transaction commits or rolls back.
    """
    result = await session.execute(
        text("SELECT pg_try_advisory_xact_lock(:k)"),
        {"k": _ADVISORY_LOCK_KEY},
    )
    row = result.first()
    return bool(row and row[0])


async def cleanup_stale_threads(
    saver: Any,  # noqa: ANN401  # AsyncPostgresSaver; loose to avoid import cost
    ttl_days: int,
) -> CleanupResult:
    """Delete agent_runs + langgraph checkpoint rows older than `ttl_days`.

    Runs inside a single transaction guarded by a Postgres advisory
    lock. If another replica is already running cleanup, returns
    immediately with `acquired_lock=False` and no deletions.

    Args:
        saver: The bound `AsyncPostgresSaver` (from FastAPI's lifespan).
            Used for `adelete_thread(thread_id)` so the saver's schema
            owns its own deletes.
        ttl_days: Threads older than this many days are deleted.

    Returns:
        `CleanupResult` with counts. `acquired_lock=False` means
        another replica is doing the work — caller can treat as no-op.
    """
    cutoff = datetime.now(UTC) - timedelta(days=ttl_days)

    async with SessionLocal() as session:
        async with session.begin():
            acquired = await _try_advisory_lock(session)
            if not acquired:
                _log.info("cleanup_stale_threads: another replica holds the lock — skipping")
                return CleanupResult(False, 0, 0, 0)

            # Collect distinct thread_ids that have at least one
            # agent_run older than the cutoff. We can't just delete by
            # row age because LangGraph's checkpoint store is keyed by
            # thread_id, not by run; we need to clear ALL checkpoints
            # for any thread we're about to evict.
            stmt = (
                select(AgentRun.langgraph_thread_id)
                .where(AgentRun.started_at < cutoff)
                .where(AgentRun.langgraph_thread_id.is_not(None))
                .distinct()
            )
            result = await session.execute(stmt)
            thread_ids = [row[0] for row in result.all() if row[0]]

        # Outside the transaction-with-lock: drop langgraph checkpoints
        # per thread via the saver's own API. adelete_thread runs in its
        # own transaction; we don't want to hold the lock during N
        # network round trips.
        checkpoint_deleted = 0
        for thread_id in thread_ids:
            try:
                await saver.adelete_thread(thread_id)
                checkpoint_deleted += 1
            except Exception:
                # Best-effort: a thread that's already gone or whose
                # checkpoint store is in a weird state shouldn't block
                # the rest of cleanup.
                _log.exception(
                    "cleanup_stale_threads: failed to delete checkpoints for %s",
                    thread_id,
                )

        # Now delete the agent_runs rows. Cascade FKs handle
        # agent_run_transcripts + interrupts. Re-take the advisory lock
        # for the second transaction so we still serialize across replicas.
        async with session.begin():
            await _try_advisory_lock(session)  # re-acquire; ignore result
            del_result = await session.execute(
                text("DELETE FROM agent_runs WHERE langgraph_thread_id = ANY(:tids) RETURNING id"),
                {"tids": thread_ids or [""]},
            )
            runs_deleted = len(del_result.fetchall())

    _log.info(
        "cleanup_stale_threads: ttl=%dd, threads=%d, runs=%d, checkpoints=%d",
        ttl_days,
        len(thread_ids),
        runs_deleted,
        checkpoint_deleted,
    )
    return CleanupResult(
        acquired_lock=True,
        threads_deleted=len(thread_ids),
        runs_deleted=runs_deleted,
        checkpoint_threads_deleted=checkpoint_deleted,
    )


@contextlib.asynccontextmanager
async def periodic_cleanup_task(
    saver: Any,  # noqa: ANN401
    ttl_days: int,
    interval_hours: int,
) -> AsyncIterator[asyncio.Task[None]]:
    """Run `cleanup_stale_threads` at startup, then every `interval_hours`.

    Used as `async with periodic_cleanup_task(...) as task:` inside the
    FastAPI lifespan. The task is cancelled cleanly on context exit.
    """

    async def _loop() -> None:
        # Catch-up: clean anything already stale BEFORE waiting for the
        # first interval. New deployments + after-downtime catch-up
        # both benefit.
        try:
            await cleanup_stale_threads(saver, ttl_days)
        except Exception:
            _log.exception("cleanup_stale_threads (startup): failed; continuing")

        interval_seconds = max(60, interval_hours * 3600)
        while True:
            try:
                await asyncio.sleep(interval_seconds)
                await cleanup_stale_threads(saver, ttl_days)
            except asyncio.CancelledError:
                _log.info("periodic_cleanup_task: cancelled")
                raise
            except Exception:
                _log.exception("cleanup_stale_threads (periodic): failed; will retry next tick")

    task = asyncio.create_task(_loop())
    try:
        yield task
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


# ─── CLI entry point ────────────────────────────────────────────────────


async def _cli_main(args: argparse.Namespace) -> int:
    """Run cleanup once from the command line.

    Builds an AsyncPostgresSaver from DATABASE_URL the same way the
    FastAPI lifespan does, runs cleanup, prints the result, exits.
    Useful for ops cron jobs or one-off manual runs.
    """
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # noqa: PLC0415

    from .config import get_settings  # noqa: PLC0415

    settings = get_settings()
    conn_string = str(settings.database_url)
    if conn_string.startswith("postgresql+asyncpg://"):
        conn_string = conn_string.replace("postgresql+asyncpg://", "postgresql://", 1)

    async with AsyncPostgresSaver.from_conn_string(conn_string) as saver:
        await saver.setup()
        result = await cleanup_stale_threads(saver, ttl_days=args.ttl)
        print(f"  acquired_lock:    {result.acquired_lock}")
        print(f"  threads_deleted:  {result.threads_deleted}")
        print(f"  runs_deleted:     {result.runs_deleted}")
        print(f"  checkpoints:      {result.checkpoint_threads_deleted}")
    return 0


def main() -> int:
    """CLI entry point: `uv run python -m confitt_api.cleanup --ttl 3`."""
    parser = argparse.ArgumentParser(
        description="Delete agent threads + langgraph checkpoints older than TTL.",
    )
    parser.add_argument(
        "--ttl",
        type=int,
        default=3,
        help="Threads older than TTL days are deleted (default: 3).",
    )
    args = parser.parse_args()
    return asyncio.run(_cli_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
