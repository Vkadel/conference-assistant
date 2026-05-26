"""Thin wrapper around the langgraph SDK pointing at the local dev server.

Per AGENTS.md "Defer heavy imports" — langgraph_sdk is imported inside
each call so the FastAPI cold-start path stays light.
"""

from collections.abc import AsyncIterator
from typing import Any

from .config import get_settings


async def create_thread() -> str:
    """Create a new langgraph thread and return its id."""
    from langgraph_sdk import get_client  # noqa: PLC0415  # defer heavy import

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    thread = await client.threads.create()
    return str(thread["thread_id"])


# ─── Fire-and-forget run creation (REST polling path) ─────────────────────
#
# `stream_run` below is one SDK call that BOTH creates the run AND streams
# events; closing the connection cancels the run. For the REST polling
# transport we instead want:
#
#   1. `runs.create` — fire the run, return immediately with a run_id. The
#      agent keeps running inside `langgraph dev` independent of any HTTP
#      client.
#   2. `runs.join_stream(cancel_on_disconnect=False)` — observe an
#      already-running run. A background task on the API side reads this
#      and writes transcript rows; if it's killed and respawned, the run
#      keeps running and the new observer picks up from where the SDK is.
#
# The SSE handlers (below) still use `stream_run` etc. — they're unchanged
# for backward compat.


async def create_run(
    thread_id: str,
    *,
    input_payload: dict[str, Any] | None = None,
    command: dict[str, Any] | None = None,
) -> str:
    """Start a run on `thread_id` without holding the connection.

    Pass `input_payload` for a fresh turn (initial run / chat message);
    pass `command={"resume": ...}` to resume a paused run. Returns the
    langgraph run id, which the caller passes to `join_stream` from a
    background task.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    kwargs: dict[str, Any] = {}
    if input_payload is not None:
        kwargs["input"] = input_payload
    if command is not None:
        kwargs["command"] = command
    run = await client.runs.create(
        thread_id=thread_id,
        assistant_id=settings.langgraph_graph_id,
        stream_mode=["updates", "messages", "custom"],
        **kwargs,
    )
    return str(run["run_id"])


async def cancel_runs_on_thread(thread_id: str) -> int:
    """Cancel every running/pending langgraph run on `thread_id`.

    Used by the chat UI's Cancel button to interrupt the agent mid-turn —
    typically because the user wants to course-correct after the agent
    started down the wrong path. Uses `action="interrupt"` (soft cancel):
    LangGraph finishes any in-flight node cleanly and then stops, rather
    than aborting mid-call and risking partially-applied tool effects
    (e.g. a `delete_slide` that fired before the cancel landed).

    Returns the count of cancelled runs. Idempotent — calling on a
    thread with no running runs returns 0 without erroring.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    runs = await client.runs.list(thread_id=thread_id)
    cancelled = 0
    for r in runs:
        if r.get("status") in ("running", "pending"):
            await client.runs.cancel(
                thread_id=thread_id,
                run_id=r["run_id"],
                wait=False,
                action="interrupt",
            )
            cancelled += 1
    return cancelled


async def join_stream(thread_id: str, lg_run_id: str) -> AsyncIterator[Any]:
    """Observe an already-started run; survives observer disconnects.

    `cancel_on_disconnect=False` is critical: a closed observer must NOT
    cancel the underlying run. The background drain task is allowed to
    die (e.g. uvicorn --reload) and a new observer can join the same
    stream later without losing events.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    async for event in client.runs.join_stream(
        thread_id=thread_id,
        run_id=lg_run_id,
        cancel_on_disconnect=False,
        stream_mode=["updates", "messages", "custom"],
    ):
        yield event


async def stream_run(
    thread_id: str,
    input_payload: dict[str, Any],
) -> AsyncIterator[Any]:
    """Yield events as they stream from the langgraph dev server.

    Args:
        thread_id: The langgraph thread to stream into.
        input_payload: The initial input (messages + any custom state keys).

    Yields:
        Raw SDK event objects — each is a `{"event": str, "data": ...}` envelope
        plus optional metadata. The caller is responsible for shaping these for
        SSE output and for writing transcript rows.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    async for event in client.runs.stream(
        thread_id=thread_id,
        assistant_id=settings.langgraph_graph_id,
        input=input_payload,
        stream_mode=["updates", "messages", "custom"],
    ):
        yield event


async def resume_run(
    thread_id: str,
    user_response: dict[str, Any],
) -> AsyncIterator[Any]:
    """Resume an interrupted run with the user's structured response.

    Args:
        thread_id: The langgraph thread to resume into.
        user_response: The structured payload that replaces the interrupted
            tool's output (e.g. `{accepted: [...], rejected: [...], edited: {}}`
            for `propose_themes`).

    Yields:
        Raw SDK event objects from the resumed run.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    async for event in client.runs.stream(
        thread_id=thread_id,
        assistant_id=settings.langgraph_graph_id,
        command={"resume": user_response},
        stream_mode=["updates", "messages", "custom"],
    ):
        yield event


async def stream_chat_message(
    thread_id: str,
    user_message: str,
) -> AsyncIterator[Any]:
    """Send a free-form user message and stream the agent's response.

    Used by the chat-driven deck authoring flow: each user turn becomes a
    new LangGraph run on the existing thread, with the user's text
    appended as a fresh HumanMessage. The orchestrator's state
    (image_analyses, transcripts, prior chat history) is preserved by
    the thread's checkpoint.

    Args:
        thread_id: The LangGraph thread that's been carrying this chat.
        user_message: Plain-text body of the user's reply.

    Yields:
        Raw SDK event objects from the new run.
    """
    from langgraph_sdk import get_client  # noqa: PLC0415

    settings = get_settings()
    client = get_client(url=settings.langgraph_url)
    # The SDK's `input` parameter has a tighter declared type than what the
    # LangGraph runtime actually accepts (dicts of arbitrary shape land in
    # state). Cast to Any to thread the message through verbatim.
    chat_input: Any = {"messages": [{"role": "user", "content": user_message}]}
    async for event in client.runs.stream(
        thread_id=thread_id,
        assistant_id=settings.langgraph_graph_id,
        input=chat_input,
        stream_mode=["updates", "messages", "custom"],
    ):
        yield event
