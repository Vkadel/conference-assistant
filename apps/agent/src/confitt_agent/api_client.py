"""Thin httpx client for posting persistence data from the agent to the API.

Used by host tools like `analyze_image` to write structured results
(image analyses, search hits) into the API's tables so the UI can render
partial state via the carousel/grid even while the agent run is still in
flight.

Keeps timeouts short and failures non-fatal — if the API is down, the
agent still returns the analysis to its sub-agent (so the run can
proceed), but the row won't be persisted. Logged via the caller.
"""

import re
from typing import Any

import httpx

from .config import get_settings

_HTTP_TIMEOUT_S = 10.0

# `dev-user/<uuid>/photos/<sha256>.jpg` — capture the second path segment.
_PROJECT_ID_FROM_VFS_PATH = re.compile(
    r"^[^/]+/(?P<project_id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/"
)


def project_id_from_vfs_path(vfs_path: str) -> str | None:
    """Extract the project UUID from a VFS path.

    The API stores artifacts under `{user_id}/{project_id}/photos/{sha}.jpg`
    so the project_id is the second path segment. Returns None if the
    path doesn't match the expected shape (caller can skip persistence).
    """
    match = _PROJECT_ID_FROM_VFS_PATH.match(vfs_path)
    return match.group("project_id") if match else None


async def persist_image_analysis(
    project_id: str,
    vfs_path: str,
    analysis: dict[str, Any],
    *,
    run_id: str | None = None,
    user_correction_hint: str | None = None,
) -> dict[str, Any] | None:
    """POST one image analysis to the API. Returns the created row, or None on failure.

    Failure modes (network down, API down, 4xx/5xx) are swallowed and
    returned as None so the agent loop keeps running — the analysis is
    still returned to the calling sub-agent.
    """
    settings = get_settings()
    url = f"{settings.api_base_url}/api/projects/{project_id}/image_analyses"
    body: dict[str, Any] = {
        "vfs_path": vfs_path,
        "raw_text": analysis.get("raw_text", ""),
        "slide_title": analysis.get("slide_title"),
        "bullets": analysis.get("bullets") or [],
        "layout": analysis.get("layout") or "mixed",
        "visual_summary": analysis.get("visual_summary") or "",
        "chart_or_diagram": analysis.get("chart_or_diagram"),
        "emphasis": analysis.get("emphasis") or [],
        "confidence_low_high": bool(analysis.get("confidence_low_high", True)),
    }
    if run_id:
        body["run_id"] = run_id
    if user_correction_hint:
        body["user_correction_hint"] = user_correction_hint

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT_S) as client:
            response = await client.post(url, json=body)
            response.raise_for_status()
            parsed: dict[str, Any] = response.json()
            return parsed
    except (httpx.HTTPError, ValueError):
        # Non-fatal: log via stderr and keep going. The sub-agent still
        # receives the analysis result, so the run can complete; the row
        # just won't show up in the carousel.
        return None
