"""Unit tests for `list_artifact_index` and `get_image_analysis`.

These are the at-a-glance and drill-in read tools added in the harness-
improvement PR B. Tests pin three invariants that matter for keeping the
orchestrator's prompt bounded:

1. `list_artifact_index` respects its `limit`/`offset` params (the API
   client must forward them; the tool must not silently inflate a result
   page).
2. The one-line summary per row is short — single line, ≤ ~100 chars —
   so the index stays compact regardless of caption length on disk.
3. `get_image_analysis` returns a graceful "no analysis yet" message
   instead of raising when the API returns 404.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from confitt_agent.tools.host_tools import get_image_analysis, list_artifact_index


def _fake_row(artifact_id: str, caption: str) -> dict[str, Any]:
    return {
        "id": "analysis-" + artifact_id[:8],
        "artifact_id": artifact_id,
        "caption": caption,
        "bullets": [],
        "raw_text": "",
        "visual_summary": "",
    }


async def test_list_artifact_index_forwards_pagination() -> None:
    """Tool must pass `limit` and `offset` through to the API client.

    Without this, the orchestrator can think it's paginating but the API
    actually returns the full project — defeating the purpose of the new
    tool.
    """
    captured: dict[str, Any] = {}

    async def fake_list(project_id: str, limit: int, offset: int = 0) -> list[dict[str, Any]]:
        captured["limit"] = limit
        captured["offset"] = offset
        return [_fake_row("a1", "first photo"), _fake_row("a2", "second photo")]

    with patch("confitt_agent.tools.host_tools.list_image_analyses_via_api", fake_list):
        result = await list_artifact_index.ainvoke(
            {"project_id": "proj-1", "limit": 10, "offset": 5}
        )
    assert captured == {"limit": 10, "offset": 5}
    assert "first photo" in result
    assert "second photo" in result


async def test_list_artifact_index_truncates_long_captions() -> None:
    """Each row in the index must be one line, ≤ ~100 chars total.

    Captions on disk can be sentences. The index tool must trim so a
    20-row page stays under ~2 K tokens regardless of underlying caption
    length.
    """
    long_caption = "x" * 500
    rows = [_fake_row("a1", long_caption)]

    async def fake_list(project_id: str, limit: int, offset: int = 0) -> list[dict[str, Any]]:
        return rows

    with patch("confitt_agent.tools.host_tools.list_image_analyses_via_api", fake_list):
        result = await list_artifact_index.ainvoke({"project_id": "p", "limit": 1})
    # Find the row line (the one starting with `- `)
    row_lines = [line for line in result.split("\n") if line.startswith("- ")]
    assert len(row_lines) == 1
    # Each row line should be short — caption is truncated to 80 chars + ellipsis
    assert len(row_lines[0]) < 120


async def test_list_artifact_index_audio_returns_informational_message() -> None:
    """`kind='audio'` is reserved for a follow-up; the tool must say so clearly."""
    result = await list_artifact_index.ainvoke({"project_id": "p", "kind": "audio"})
    assert "not yet implemented" in result.lower() or "follow-up" in result.lower()


async def test_get_image_analysis_handles_missing_analysis() -> None:
    """API 404 → user-readable message, not an exception bubbling to the model."""

    async def fake_get(project_id: str, artifact_id: str) -> dict[str, Any] | None:
        return None

    with patch("confitt_agent.tools.host_tools.get_image_analysis_via_api", fake_get):
        result = await get_image_analysis.ainvoke(
            {"project_id": "p", "artifact_id": "missing-artifact"}
        )
    assert "No analysis" in result or "no analysis" in result.lower()


async def test_get_image_analysis_truncates_long_raw_text() -> None:
    """A photo with multi-page OCR text would otherwise blow context on a single fetch."""
    long_text = "OCR " * 500  # 2,000 chars

    async def fake_get(project_id: str, artifact_id: str) -> dict[str, Any] | None:
        return {
            "id": "analysis-1",
            "artifact_id": artifact_id,
            "caption": "test slide",
            "bullets": ["bullet a", "bullet b"],
            "raw_text": long_text,
            "visual_summary": "",
        }

    with patch("confitt_agent.tools.host_tools.get_image_analysis_via_api", fake_get):
        result = await get_image_analysis.ainvoke({"project_id": "p", "artifact_id": "a1"})
    # Raw text section exists but is capped
    assert "Raw text" in result
    # The full 2000-char string should NOT appear; the truncated version (600 chars) ends with …
    assert long_text not in result
    assert "…" in result
