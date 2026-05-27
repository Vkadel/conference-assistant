"""In-process wrapper around the embedded LangGraph agent.

Used to call `langgraph dev` over HTTP. After the embedded-agent
migration (langgraph#5790: dev refuses custom checkpointers), the
agent runs in this same FastAPI process — bound at startup via
`bind_embedded(...)` from `main.py`'s lifespan.

Function signatures are preserved so the route layer doesn't need
to change. Each function dispatches to the embedded agent via
`agent.astream(...)` / `agent.ainvoke(...)` with a config carrying
the thread_id.

Cancellation: the routes register their stream-iteration task via
`register_drain_task(thread_id, task)` before iterating. The Cancel
button calls `cancel_runs_on_thread(thread_id)` which cancels every
registered task for that thread. asyncio's normal cancellation
machinery then unwinds the iteration cleanly.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

_log = logging.getLogger(__name__)

# Module-level handles set once by FastAPI's lifespan. Tests can also
# bind a fake agent here directly.
_embedded_agent: Any | None = None
_embedded_checkpointer: Any | None = None

# Per-thread registry of in-flight drain tasks. The chat UI's Cancel
# button cancels every task in the bucket for a given thread_id.
_thread_drain_tasks: dict[str, set[asyncio.Task[Any]]] = {}


def bind_embedded(
    agent: Any,  # noqa: ANN401 — deepagents return type isn't worth importing here
    checkpointer: Any,  # noqa: ANN401 — same reason
) -> None:
    """Called by FastAPI's lifespan to publish the embedded agent + saver."""
    global _embedded_agent, _embedded_checkpointer  # noqa: PLW0603
    _embedded_agent = agent
    _embedded_checkpointer = checkpointer


def _agent() -> Any:  # noqa: ANN401 — see bind_embedded
    """Return the bound agent or raise if lifespan hasn't run."""
    if _embedded_agent is None:
        msg = (
            "Embedded agent not bound. FastAPI lifespan must call "
            "`bind_embedded(agent, checkpointer)` before any request."
        )
        raise RuntimeError(msg)
    return _embedded_agent


def register_drain_task(thread_id: str, task: asyncio.Task[Any]) -> None:
    """Register a thread's in-flight iteration task so Cancel can find it.

    Routes call this after spawning a `_drain_run_to_transcript` task so
    `cancel_runs_on_thread(thread_id)` can interrupt mid-stream when the
    user clicks Cancel. The done-callback prunes the entry on completion
    so the registry doesn't leak.
    """
    bucket = _thread_drain_tasks.setdefault(thread_id, set())
    bucket.add(task)
    task.add_done_callback(bucket.discard)


# ─── Public surface (preserved signatures) ────────────────────────────────


async def create_thread() -> str:
    """Mint a fresh thread id.

    With the embedded agent + AsyncPostgresSaver, threads are implicit:
    the first checkpoint write for a `thread_id` creates the thread row.
    No server-side registration step is needed — we just generate a UUID.
    """
    return str(uuid.uuid4())


def _config(thread_id: str) -> dict[str, Any]:
    """Build the LangGraph `config` dict that ties a call to a thread."""
    return {"configurable": {"thread_id": thread_id}}


def _normalize_chunk(chunk: Any) -> dict[str, Any]:  # noqa: ANN401
    """Coerce an `agent.astream(stream_mode=[...])` item to the SDK shape.

    With multiple stream modes, langgraph yields `(mode, payload)` tuples.
    The existing SSE proxy + transcript writer expects the SDK's
    `{"event": str, "data": Any}` envelope, so we wrap. Single-mode
    streams yield raw payloads; we surface those as `event: "message"`
    for parity.
    """
    if isinstance(chunk, tuple) and len(chunk) == 2:  # noqa: PLR2004
        mode, data = chunk
        return {"event": str(mode), "data": data}
    return {"event": "message", "data": chunk}


async def stream_run(
    thread_id: str,
    input_payload: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    """Yield events from a fresh agent invocation on `thread_id`."""
    agent = _agent()
    async for chunk in agent.astream(
        input_payload,
        config=_config(thread_id),
        stream_mode=["updates", "messages", "custom"],
    ):
        yield _normalize_chunk(chunk)


async def resume_run(
    thread_id: str,
    user_response: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    """Resume an interrupted run with the user's structured response.

    `Command(resume=...)` is langgraph's documented resume primitive. The
    interrupt point (e.g. `propose_themes`) reads the value as its return,
    and execution continues from there.
    """
    from langgraph.types import Command  # noqa: PLC0415  # defer heavy import

    agent = _agent()
    async for chunk in agent.astream(
        Command(resume=user_response),
        config=_config(thread_id),
        stream_mode=["updates", "messages", "custom"],
    ):
        yield _normalize_chunk(chunk)


async def stream_chat_message(
    thread_id: str,
    user_message: str,
) -> AsyncIterator[dict[str, Any]]:
    """Append a free-form user message and stream the agent's response.

    The orchestrator's prior state (chat history, ETL counts) is preserved
    by the thread's checkpoint — we only need to push the new message in.
    """
    chat_input: dict[str, Any] = {"messages": [{"role": "user", "content": user_message}]}
    async for envelope in stream_run(thread_id, chat_input):
        yield envelope


async def create_run(
    thread_id: str,
    *,
    input_payload: dict[str, Any] | None = None,
    command: dict[str, Any] | None = None,
) -> str:
    """Compatibility shim for the REST polling path.

    The legacy create-then-join pattern was an artifact of langgraph dev
    being a separate process. With the embedded agent there's no
    "running on a server" state — the iteration IS the run. The route
    layer's drain task does the iteration directly via `stream_run` /
    `resume_run`. This function therefore returns a synthetic run id so
    the legacy call sites still compile; the value is not used by the
    embedded code path.

    `input_payload` / `command` are unused for the same reason. Routes
    that previously called `create_run(...)` then `join_stream(...)`
    should be migrated to call `stream_run(...)` / `resume_run(...)`
    inside the drain task directly.
    """
    return f"embedded-{uuid.uuid4()}"


async def join_stream(
    thread_id: str,
    lg_run_id: str,
) -> AsyncIterator[dict[str, Any]]:
    """No-op shim. Legacy callers should use `stream_run` directly.

    The "join an already-running run" semantic only exists when the run
    lives on a separate server. Embedded runs are local iteration loops.
    Keeping this function defined so any lingering imports don't fail;
    it yields nothing.
    """
    if False:  # pragma: no cover  # guarantees async generator typing
        yield {}


async def cancel_runs_on_thread(thread_id: str) -> int:
    """Cancel every in-flight drain task on `thread_id`.

    Used by the Cancel button. asyncio's cancellation propagates through
    the agent's astream loop; any in-flight tool call finishes (no soft
    cancel here — when the route's iteration task is cancelled, the
    coroutine raises `CancelledError` at the next await point).

    Returns the count of cancelled tasks. Idempotent — a thread with no
    in-flight runs returns 0.
    """
    bucket = _thread_drain_tasks.get(thread_id) or set()
    cancelled = 0
    for task in list(bucket):
        if not task.done():
            task.cancel()
            cancelled += 1
    if cancelled:
        _log.info("cancel_runs_on_thread: cancelled %d task(s) on %s", cancelled, thread_id)
    return cancelled
