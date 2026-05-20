"""Deterministic ETL middleware — server-side OCR + transcription pre-pass.

Runs once at the start of every agent invocation. Reads the artifact-id
lists seeded into initial state by the API (`photo_artifact_ids`,
`audio_artifact_ids`), calls the API's deterministic ETL endpoints in
controlled parallelism, stashes the results back into state under
`image_analyses` and `transcripts`, and emits per-artifact progress
events so the carousel can populate slot-by-slot.

This replaces the old LLM-driven `extraction-agent` + `transcribe-agent`
sub-agents (and their `analyze_image` / `transcribe_audio` tools). The
orchestrator no longer pays tokens to decide which artifacts to process,
and the LLM never has to retype 64-char SHA paths — eliminating the
class of "FileNotFoundError on hallucinated SHA" runs.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    PrivateStateAttr,
)
from langgraph.runtime import Runtime

from ..api_client import analyze_artifact_via_api, transcribe_artifact_via_api


class _ETLAgentState(AgentState[Any]):
    """Extended state schema carrying ETL inputs + outputs.

    Seeded by `apps/api/src/confitt_api/routes/projects.py` at run start
    via the `input` parameter on `client.runs.stream(...)`. The
    middleware writes `image_analyses` and `transcripts` from the API's
    deterministic ETL endpoints, and toggles `_etl_complete` so the loop
    is idempotent if the agent reruns (e.g. on resume).
    """

    project_id: NotRequired[str]
    photo_artifact_ids: NotRequired[list[str]]
    audio_artifact_ids: NotRequired[list[str]]
    image_analyses: NotRequired[dict[str, dict[str, Any]]]
    transcripts: NotRequired[dict[str, dict[str, Any]]]
    _etl_complete: NotRequired[Annotated[bool, PrivateStateAttr]]


# Concurrency knob. Each vision call costs ~2,460 input tokens; with the
# Anthropic rate limiter at 0.25 req/s, 3 concurrent calls is comfortably
# under the org cap even with the orchestrator's own model calls sharing
# the bucket. Tune up once we move OCR fully off Sonnet onto Haiku.
_OCR_CONCURRENCY = 3

# Transcription is single-machine Whisper, CPU-bound. Two in flight is
# enough to keep the CPU busy without thrashing.
_TRANSCRIBE_CONCURRENCY = 2


def _writer() -> Any:  # noqa: ANN401  # langgraph writer type isn't worth importing
    """Best-effort handle on the LangGraph stream writer.

    Returns a callable that swallows its argument when no writer is bound
    (unit tests, or any invocation outside a langgraph run).
    """
    try:
        from langgraph.config import get_stream_writer  # noqa: PLC0415

        return get_stream_writer()
    except (ImportError, RuntimeError, LookupError):
        return lambda _payload: None


async def _bounded(coro: Any, sem: asyncio.Semaphore) -> Any:  # noqa: ANN401
    async with sem:
        return await coro


class DeterministicETLMiddleware(AgentMiddleware[_ETLAgentState, Any, Any]):
    """Run image OCR + audio transcription before the orchestrator's first LLM turn.

    Idempotent: a `_etl_complete` flag in state short-circuits the work
    on resume. Failures per artifact are logged via the stream writer
    and the artifact is skipped — the orchestrator continues with the
    successfully-processed subset rather than failing the whole run.
    """

    state_schema = _ETLAgentState

    async def abefore_agent(
        self,
        state: _ETLAgentState,
        _runtime: Runtime[Any] | None = None,
    ) -> dict[str, Any] | None:
        """Fan out ETL calls and stash the results into state."""
        if state.get("_etl_complete"):
            return None

        project_id = state.get("project_id")
        photo_ids = list(state.get("photo_artifact_ids") or [])
        audio_ids = list(state.get("audio_artifact_ids") or [])
        if not project_id or (not photo_ids and not audio_ids):
            # Nothing to do — record completion so we don't probe again.
            return {"_etl_complete": True}

        write = _writer()
        write(
            {
                "kind": "etl_started",
                "n_photos": len(photo_ids),
                "n_audio": len(audio_ids),
            }
        )

        ocr_sem = asyncio.Semaphore(_OCR_CONCURRENCY)
        tx_sem = asyncio.Semaphore(_TRANSCRIBE_CONCURRENCY)

        async def _one_image(art_id: str) -> tuple[str, dict[str, Any] | None]:
            try:
                row = await _bounded(analyze_artifact_via_api(project_id, art_id), ocr_sem)
            except Exception as exc:  # report + skip; don't kill the whole run
                write({"kind": "etl_image_failed", "artifact_id": art_id, "error": str(exc)})
                return art_id, None
            write({"kind": "etl_image_done", "artifact_id": art_id})
            return art_id, row

        async def _one_audio(art_id: str) -> tuple[str, dict[str, Any] | None]:
            try:
                row = await _bounded(transcribe_artifact_via_api(project_id, art_id), tx_sem)
            except Exception as exc:
                write({"kind": "etl_audio_failed", "artifact_id": art_id, "error": str(exc)})
                return art_id, None
            write({"kind": "etl_audio_done", "artifact_id": art_id})
            return art_id, row

        image_results, audio_results = await asyncio.gather(
            asyncio.gather(*[_one_image(a) for a in photo_ids]),
            asyncio.gather(*[_one_audio(a) for a in audio_ids]),
        )

        image_map: dict[str, dict[str, Any]] = {
            art_id: row for art_id, row in image_results if row is not None
        }
        transcript_map: dict[str, dict[str, Any]] = {
            art_id: row for art_id, row in audio_results if row is not None
        }

        write(
            {
                "kind": "etl_complete",
                "images_ok": len(image_map),
                "images_failed": len(photo_ids) - len(image_map),
                "audio_ok": len(transcript_map),
                "audio_failed": len(audio_ids) - len(transcript_map),
            }
        )

        return {
            "image_analyses": image_map,
            "transcripts": transcript_map,
            "_etl_complete": True,
        }
