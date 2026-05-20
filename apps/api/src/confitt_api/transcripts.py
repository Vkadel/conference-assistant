"""Write-behind for `agent_run_transcripts` during SSE streaming.

PR2 ships the synchronous (in-loop) writer for simplicity. A queued
write-behind worker lands when SSE latency matters.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AgentRunTranscript


async def record_transcript_event(
    session: AsyncSession,
    run_id: UUID,
    seq: int,
    event: dict[str, Any],
) -> None:
    """Append one transcript row for a single streamed agent event.

    `kind` + `langsmith_trace_id` are extracted from `event` BEFORE
    optional encryption so they remain queryable as plaintext columns
    (filter-by-kind queries still work without decrypting payloads).
    Only `payload_jsonb` becomes opaque when `LANGGRAPH_AES_KEY` is set.
    """
    from .encryption import encrypt_payload  # noqa: PLC0415  # local-only

    metadata_obj = event.get("metadata")
    metadata: dict[str, Any] = metadata_obj if isinstance(metadata_obj, dict) else {}
    transcript = AgentRunTranscript(
        run_id=run_id,
        seq=seq,
        kind=str(event.get("event") or event.get("type") or "unknown"),
        source="orchestrator",
        payload_jsonb=encrypt_payload(event),
        langsmith_trace_id=metadata.get("langsmith_trace_id"),
    )
    session.add(transcript)
    await session.flush()


async def collapse_redundant_partials(session: AsyncSession, run_id: UUID) -> int:
    """Compact `messages/partial` rows for a finished run.

    Each AI streaming chunk persists the FULL accumulated message-so-far,
    so a 5k-token reply produces ~500 partial rows with progressively
    larger payloads. The last partial per message id carries the final
    text — every earlier partial for the same id is redundant.

    LangGraph never emits `messages/complete` for AI messages in our
    stream config (only for tool messages), so we can't collapse
    incrementally on a complete event. Instead, call this once at drain
    end: keep MAX(seq) per message id, delete the rest.

    Encryption-aware: when `LANGGRAPH_AES_KEY` is set the payload is
    opaque ciphertext and we can't read the inner message id. In that
    mode this is a noop; addressing it needs a plaintext `message_id`
    column (deferred — single-user prototype, encryption is off).
    """
    from .encryption import encryption_enabled  # noqa: PLC0415

    if encryption_enabled():
        return 0

    # Keep the highest-seq partial per (run_id, message_id); delete
    # everything else. Guard with `jsonb_typeof` because data SHOULD be
    # a 1-element array but we don't trust SDK shape drift to keep it
    # that way; rows where it isn't are left alone.
    result = await session.execute(
        text("""
            WITH parts AS (
                SELECT
                    transcript_id,
                    (payload_jsonb::jsonb -> 'data' -> 0 ->> 'id') AS mid,
                    seq
                FROM agent_run_transcripts
                WHERE run_id = :rid
                  AND kind = 'messages/partial'
                  AND jsonb_typeof((payload_jsonb::jsonb) -> 'data') = 'array'
                  AND (payload_jsonb::jsonb -> 'data' -> 0 ->> 'id') IS NOT NULL
            ),
            keepers AS (
                SELECT mid, MAX(seq) AS max_seq
                FROM parts
                GROUP BY mid
            )
            DELETE FROM agent_run_transcripts
            WHERE transcript_id IN (
                SELECT p.transcript_id
                FROM parts p
                JOIN keepers k ON k.mid = p.mid
                WHERE p.seq < k.max_seq
            )
        """),
        {"rid": str(run_id)},
    )
    return int(result.rowcount or 0)


async def next_seq_for_run(session: AsyncSession, run_id: UUID) -> int:
    """Return the next monotonic `seq` for `run_id` (0 if no rows yet).

    Used when a resume call extends an existing run's transcript — `seq`
    must stay monotonic across all event batches for a single run.
    """
    result = await session.execute(
        select(func.max(AgentRunTranscript.seq)).where(AgentRunTranscript.run_id == run_id)
    )
    current_max = result.scalar()
    return 0 if current_max is None else int(current_max) + 1
