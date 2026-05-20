"""Integration test for the propose_themes interrupt round-trip.

Requires real Postgres (`make up` + `make db-migrate`). Mocks the agent
SDK so it doesn't need `langgraph dev` running — the wiring under test
is FastAPI ↔ Postgres ↔ Interrupt persistence ↔ SSE proxy + resume route,
not the agent itself.
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from confitt_api.db import engine
from confitt_api.main import app
from PIL import Image


def _tiny_jpeg() -> bytes:
    """1x1 black JPEG — valid bytes for Pillow's decoder."""
    out = io.BytesIO()
    Image.new("RGB", (1, 1), color=(0, 0, 0)).save(out, format="JPEG")
    return out.getvalue()


pytestmark = pytest.mark.integration


_CANDIDATE_THEMES = [
    {
        "claim": "Frontier labs are training on >50% synthetic tokens.",
        "evidence_refs": ["dev-user/p1/photos/a.jpg", "dev-user/p1/photos/b.jpg"],
        "confidence": 0.8,
    },
    {
        "claim": "Eval rebuild is the next 12-month bottleneck.",
        "evidence_refs": ["dev-user/p1/photos/c.jpg"],
        "confidence": 0.6,
    },
]


_resume_received: list[dict[str, Any]] = []


async def _fake_create_thread() -> str:
    return f"test-thread-{uuid4()}"


async def _fake_stream_run_with_interrupt(
    _thread_id: str,
    _input_payload: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    yield {"event": "updates", "data": {"orchestrator": "ocr complete"}}
    yield {"event": "updates", "data": {"orchestrator": "themes proposed"}}
    # The langgraph stream signals an interrupt via the `__interrupt__` marker.
    yield {
        "event": "updates",
        "data": {
            "__interrupt__": [
                {
                    "id": "li-interrupt-1",
                    "value": {
                        "tool_call": {
                            "name": "propose_themes",
                            "args": {"themes": _CANDIDATE_THEMES},
                        }
                    },
                }
            ]
        },
    }


async def _fake_resume_run(
    _thread_id: str,
    user_response: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    _resume_received.append(user_response)
    yield {"event": "messages", "data": {"role": "assistant", "content": "resumed"}}
    yield {"event": "updates", "data": {"orchestrator": "complete"}}


@pytest.fixture(autouse=True)
def _mock_agent_client(monkeypatch: pytest.MonkeyPatch) -> None:
    from confitt_api import agent_client  # noqa: PLC0415

    monkeypatch.setattr(agent_client, "create_thread", _fake_create_thread)
    monkeypatch.setattr(agent_client, "stream_run", _fake_stream_run_with_interrupt)
    monkeypatch.setattr(agent_client, "resume_run", _fake_resume_run)
    _resume_received.clear()


@pytest.fixture(autouse=True)
async def _fresh_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def _read_sse(stream: httpx.Response) -> list[tuple[str, str]]:
    """Return (event, data) pairs from the SSE response."""
    pairs: list[tuple[str, str]] = []
    current_event = "message"
    async for line in stream.aiter_lines():
        if line.startswith("event:"):
            current_event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            pairs.append((current_event, line[len("data:") :].strip()))
    return pairs


async def test_interrupt_then_resume_roundtrip() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Create a project + 1 artifact + run
        r = await client.post(
            "/api/projects",
            json={
                "name": "interrupt-test",
                "year": 2026,
                "dates_start": "2026-12-01",
                "dates_end": "2026-12-06",
                "audience_profile": "engineering leads",
            },
        )
        assert r.status_code == 201, r.text
        project_id = r.json()["id"]

        files = {"file": ("dummy.jpg", _tiny_jpeg(), "image/jpeg")}
        r = await client.post(f"/api/projects/{project_id}/artifacts", files=files)
        assert r.status_code == 201

        r = await client.post(f"/api/projects/{project_id}/runs")
        assert r.status_code == 201
        run_id = r.json()["id"]

        # 1. Consume initial stream → expect an `interrupt` event
        async with client.stream(
            "GET", f"/api/projects/{project_id}/runs/{run_id}/events"
        ) as stream:
            pairs = await _read_sse(stream)

        interrupt_events = [p for p in pairs if p[0] == "interrupt"]
        assert len(interrupt_events) == 1, f"expected exactly one interrupt SSE event, got: {pairs}"

        import json  # noqa: PLC0415

        interrupt_data = json.loads(interrupt_events[0][1])
        assert interrupt_data["kind"] == "propose_themes"
        interrupt_id = interrupt_data["interrupt_id"]

        # 2. Confirm Interrupt row landed with NULL response
        from confitt_api.db import SessionLocal  # noqa: PLC0415
        from confitt_api.models import Interrupt  # noqa: PLC0415

        async with SessionLocal() as session:
            row = await session.get(Interrupt, interrupt_id)
            assert row is not None
            assert row.kind == "propose_themes"
            assert row.response_jsonb is None
            assert row.resolved_at is None

        # 3. POST resume with user's selection
        user_response = {"accepted": [0], "rejected": [1], "edited": {}}
        async with client.stream(
            "POST",
            f"/api/projects/{project_id}/runs/{run_id}/resume",
            json={"interrupt_id": interrupt_id, "response": user_response},
        ) as stream:
            resume_pairs = await _read_sse(stream)

        # 4. Resume forwarded the user's response to the agent SDK
        assert _resume_received == [user_response]

        # 5. Resume stream included the post-interrupt events
        events = " ".join(p[1] for p in resume_pairs).lower()
        assert "resumed" in events or "complete" in events

        # 6. Interrupt row is now resolved
        async with SessionLocal() as session:
            row = await session.get(Interrupt, interrupt_id)
            assert row is not None
            assert row.response_jsonb == user_response
            assert row.resolved_at is not None
