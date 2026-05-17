"""Write-behind for `agent_run_transcripts` during SSE streaming.

PR2 ships the synchronous (in-loop) writer for simplicity. A queued
write-behind worker lands when SSE latency matters.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AgentRunTranscript


async def record_transcript_event(
    session: AsyncSession,
    run_id: UUID,
    seq: int,
    event: dict[str, Any],
) -> None:
    """Append one transcript row for a single streamed agent event."""
    metadata_obj = event.get("metadata")
    metadata: dict[str, Any] = metadata_obj if isinstance(metadata_obj, dict) else {}
    transcript = AgentRunTranscript(
        run_id=run_id,
        seq=seq,
        kind=str(event.get("event") or event.get("type") or "unknown"),
        source="orchestrator",
        payload_jsonb=event,
        langsmith_trace_id=metadata.get("langsmith_trace_id"),
    )
    session.add(transcript)
    await session.flush()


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
