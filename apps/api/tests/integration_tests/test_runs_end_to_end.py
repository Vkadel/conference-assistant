"""End-to-end integration test for the OCR walking skeleton.

Requires a running Postgres (`make up`) with migrations applied
(`make db-migrate`). Marked `integration`; skipped in default `pytest`.

Mocks the agent SDK so the test doesn't need `langgraph dev` running —
the wiring under test is FastAPI ↔ Postgres ↔ VFS ↔ SSE proxy, not
the agent itself.
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from confitt_api.main import app
from PIL import Image, ImageDraw

pytestmark = pytest.mark.integration


def _png_bytes(text: str) -> bytes:
    img = Image.new("RGB", (400, 200), color=(20, 20, 20))
    draw = ImageDraw.Draw(img)
    draw.text((20, 80), text, fill=(240, 240, 240))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


async def _fake_create_thread() -> str:
    """Return a fresh thread id per call — `agent_runs.langgraph_thread_id` is UNIQUE."""
    return f"test-thread-{uuid4()}"


async def _fake_stream_run(
    _thread_id: str,
    _input_payload: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    yield {"event": "updates", "data": {"orchestrator": "starting"}}
    yield {"event": "messages", "data": {"role": "assistant", "content": "dispatching ocr-agent"}}
    yield {"event": "custom", "data": {"status": "OCR running on 3 slides"}}
    yield {"event": "updates", "data": {"orchestrator": "complete"}}


@pytest.fixture(autouse=True)
def _mock_agent_client(monkeypatch: pytest.MonkeyPatch) -> None:
    # Inline import so this fixture doesn't trigger the agent_client's heavy
    # langgraph_sdk import at module-collection time.
    from confitt_api import agent_client  # noqa: PLC0415

    monkeypatch.setattr(agent_client, "create_thread", _fake_create_thread)
    monkeypatch.setattr(agent_client, "stream_run", _fake_stream_run)


@pytest.fixture(autouse=True)
async def _fresh_engine_per_test() -> AsyncIterator[None]:
    """Dispose the global async engine before+after each test.

    pytest-asyncio runs each test in its own event loop (function-scoped).
    The module-level `engine`'s connection pool gets pinned to whichever
    loop touches it first, so the second test sees `attached to a different
    loop`. Disposing forces a fresh pool that binds to the current loop.
    """
    from confitt_api.db import engine  # noqa: PLC0415

    await engine.dispose()
    yield
    await engine.dispose()


async def test_full_happy_path() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Create project
        payload = {
            "name": "ICML-test",
            "year": 2026,
            "dates_start": "2026-07-13",
            "dates_end": "2026-07-19",
            "audience_profile": "engineering leads at a mid-stage AI startup",
        }
        r = await client.post("/api/projects", json=payload)
        assert r.status_code == 201, r.text
        project = r.json()
        project_id = project["id"]

        # 2. Upload 3 synthetic slide photos
        for i, text in enumerate(["Scaling laws", "Eval rebuild", "Synthetic data"], start=1):
            files = {"file": (f"slide{i}.png", _png_bytes(text), "image/png")}
            r = await client.post(f"/api/projects/{project_id}/artifacts", files=files)
            assert r.status_code == 201, r.text

        # 3. Start a run
        r = await client.post(f"/api/projects/{project_id}/runs")
        assert r.status_code == 201, r.text
        run = r.json()
        run_id = run["id"]
        assert run["status"] == "pending"

        # 4. Consume SSE
        async with client.stream(
            "GET", f"/api/projects/{project_id}/runs/{run_id}/events"
        ) as stream:
            events: list[str] = []
            async for line in stream.aiter_lines():
                if line.startswith("data:"):
                    events.append(line[len("data:") :].strip())
        assert len(events) >= 4
        joined = " ".join(events)
        assert "ocr" in joined.lower() or "OCR" in joined

        # 5. Confirm transcripts landed
        from confitt_api.db import SessionLocal  # noqa: PLC0415
        from confitt_api.models import AgentRunTranscript  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        async with SessionLocal() as session:
            rows = (
                (
                    await session.execute(
                        select(AgentRunTranscript).where(AgentRunTranscript.run_id == run_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) >= 4
            seqs = sorted(r.seq for r in rows)
            assert seqs == list(range(len(seqs)))
