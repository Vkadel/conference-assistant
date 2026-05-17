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
