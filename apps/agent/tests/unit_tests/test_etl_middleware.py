"""Tests for DeterministicETLMiddleware.

Covers the four shapes the middleware must handle:
  - happy path: both photo + audio ids → both endpoints called → both
    result maps populated → `_etl_complete` flag set.
  - empty inputs: no artifact ids → no API calls → flag set, maps empty.
  - per-artifact failure: one API call raises → the other artifacts still
    land in the result map; the failed one is skipped (not the whole run).
  - idempotency: a second call with `_etl_complete=True` already in state
    short-circuits without hitting the API.
"""

from __future__ import annotations

from typing import Any

import pytest
from confitt_agent.middleware.etl import DeterministicETLMiddleware


@pytest.fixture
def patched_endpoints(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """Replace the API calls with stubs that record their args.

    Returns the recorder dict so tests can inspect which artifact ids were
    fetched. Each test re-assigns the side-effect when it needs failure
    behavior.
    """
    recorder: dict[str, list[str]] = {"image": [], "audio": []}

    async def fake_analyze(_project_id: str, artifact_id: str) -> dict[str, Any]:
        recorder["image"].append(artifact_id)
        return {"artifact_id": artifact_id, "raw_text": "ok"}

    async def fake_transcribe(_project_id: str, artifact_id: str) -> dict[str, Any]:
        recorder["audio"].append(artifact_id)
        return {"artifact_id": artifact_id, "segments": [], "language": "en"}

    monkeypatch.setattr("confitt_agent.middleware.etl.analyze_artifact_via_api", fake_analyze)
    monkeypatch.setattr("confitt_agent.middleware.etl.transcribe_artifact_via_api", fake_transcribe)
    return recorder


async def test_happy_path_writes_counts_not_content(
    patched_endpoints: dict[str, list[str]],
) -> None:
    """ETL must persist counts to state, not the raw analysis/transcript rows.

    Regression guard against the orchestrator-prompt-bloat bug: with raw
    rows in state the agent prompt scales with project size. Counts are
    O(1).
    """
    mw = DeterministicETLMiddleware()
    state: dict[str, Any] = {
        "project_id": "proj-1",
        "photo_artifact_ids": ["p1", "p2"],
        "audio_artifact_ids": ["a1"],
        "messages": [],
    }
    update = await mw.abefore_agent(state, None)  # type: ignore[arg-type]

    assert update is not None
    assert update["_etl_complete"] is True
    assert update["photos_indexed_count"] == 2
    assert update["audio_indexed_count"] == 1
    # Crucial invariant: raw rows do NOT leak into state.
    assert "image_analyses" not in update
    assert "transcripts" not in update
    # Endpoints were still called (rows persist server-side via the API).
    assert set(patched_endpoints["image"]) == {"p1", "p2"}
    assert patched_endpoints["audio"] == ["a1"]


async def test_empty_inputs_short_circuit(patched_endpoints: dict[str, list[str]]) -> None:
    """No artifacts → flag is set, but no endpoints get called."""
    mw = DeterministicETLMiddleware()
    state: dict[str, Any] = {
        "project_id": "proj-1",
        "photo_artifact_ids": [],
        "audio_artifact_ids": [],
        "messages": [],
    }
    update = await mw.abefore_agent(state, None)  # type: ignore[arg-type]

    assert update == {"_etl_complete": True}
    assert patched_endpoints["image"] == []
    assert patched_endpoints["audio"] == []


async def test_per_artifact_failure_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """One bad image still lets the rest finish — the run should not die."""
    call_log: list[str] = []

    async def flaky_analyze(_project_id: str, artifact_id: str) -> dict[str, Any]:
        call_log.append(artifact_id)
        if artifact_id == "p2":
            msg = "simulated 500"
            raise RuntimeError(msg)
        return {"artifact_id": artifact_id, "raw_text": "ok"}

    async def fake_transcribe(_project_id: str, artifact_id: str) -> dict[str, Any]:
        return {"artifact_id": artifact_id, "segments": [], "language": "en"}

    monkeypatch.setattr("confitt_agent.middleware.etl.analyze_artifact_via_api", flaky_analyze)
    monkeypatch.setattr("confitt_agent.middleware.etl.transcribe_artifact_via_api", fake_transcribe)

    mw = DeterministicETLMiddleware()
    state: dict[str, Any] = {
        "project_id": "proj-1",
        "photo_artifact_ids": ["p1", "p2", "p3"],
        "audio_artifact_ids": [],
        "messages": [],
    }
    update = await mw.abefore_agent(state, None)  # type: ignore[arg-type]

    assert update is not None
    assert sorted(call_log) == ["p1", "p2", "p3"]  # all three attempted
    assert update["photos_indexed_count"] == 2  # p2 dropped, p1 + p3 ok
    assert update["_etl_complete"] is True


async def test_idempotent_when_flag_already_set(
    patched_endpoints: dict[str, list[str]],
) -> None:
    """Resume from checkpoint: middleware MUST NOT re-run ETL."""
    mw = DeterministicETLMiddleware()
    state: dict[str, Any] = {
        "project_id": "proj-1",
        "photo_artifact_ids": ["p1"],
        "audio_artifact_ids": ["a1"],
        "_etl_complete": True,
        "messages": [],
    }
    update = await mw.abefore_agent(state, None)  # type: ignore[arg-type]

    assert update is None
    assert patched_endpoints["image"] == []
    assert patched_endpoints["audio"] == []
