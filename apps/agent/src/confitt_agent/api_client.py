"""Thin httpx client for calling the API from the agent.

After the ETL refactor, the agent's only API interaction is via
`DeterministicETLMiddleware`, which calls these endpoints once at run
start to trigger server-side image analysis + audio transcription.

The old `persist_image_analysis` / `project_id_from_vfs_path` helpers
were retired alongside the `analyze_image` and `transcribe_audio` host
tools — the API now owns the full ETL lifecycle (compute + persist),
and the agent just consumes results from state.
"""

from typing import Any

import httpx

from .config import get_settings

# Long-ish because vision calls can stretch under the Anthropic rate
# limiter; the middleware caps wall-clock via Semaphore-gated concurrency
# instead of per-call timeout.
_ETL_HTTP_TIMEOUT_S = 300.0


async def analyze_artifact_via_api(project_id: str, artifact_id: str) -> dict[str, Any]:
    """POST /artifacts/{id}/analyze — return the created ImageAnalysis row.

    Used by the ETL middleware in place of the LLM-driven `analyze_image`
    tool. Raises `httpx.HTTPError` on failure — the middleware logs and
    skips rather than failing the whole run.
    """
    settings = get_settings()
    url = f"{settings.api_base_url}/api/projects/{project_id}/artifacts/{artifact_id}/analyze"
    async with httpx.AsyncClient(timeout=_ETL_HTTP_TIMEOUT_S) as client:
        response = await client.post(url)
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed


async def transcribe_artifact_via_api(project_id: str, artifact_id: str) -> dict[str, Any]:
    """POST /artifacts/{id}/transcribe — return `{segments, language}`.

    Idempotent on the API side: a second call returns the cached transcript
    from `artifact.source_jsonb.transcript` rather than re-running Whisper.
    """
    settings = get_settings()
    url = f"{settings.api_base_url}/api/projects/{project_id}/artifacts/{artifact_id}/transcribe"
    async with httpx.AsyncClient(timeout=_ETL_HTTP_TIMEOUT_S) as client:
        response = await client.post(url)
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed


# ─── Slide CRUD (called by the chat orchestrator's slide tools) ────────────


_SLIDE_HTTP_TIMEOUT_S = 30.0


def _slides_url(project_id: str, suffix: str = "") -> str:
    return f"{get_settings().api_base_url}/api/projects/{project_id}/slides{suffix}"


async def list_slides_via_api(project_id: str) -> list[dict[str, Any]]:
    """GET /slides — ordered list of slide metadata (no HTML bodies)."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(_slides_url(project_id))
        response.raise_for_status()
        parsed: list[dict[str, Any]] = response.json()
        return parsed


async def get_slide_via_api(project_id: str, slide_id: str) -> dict[str, Any]:
    """GET /slides/{id} — full metadata + HTML body."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(_slides_url(project_id, f"/{slide_id}"))
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed


async def create_slide_via_api(
    project_id: str,
    *,
    title: str,
    html_content: str,
    position: float | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """POST /slides — create a new slide; returns the created metadata row."""
    body: dict[str, Any] = {"title": title, "html_content": html_content}
    if position is not None:
        body["position"] = position
    if notes is not None:
        body["notes"] = notes
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.post(_slides_url(project_id), json=body)
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed


async def update_slide_via_api(
    project_id: str,
    slide_id: str,
    *,
    title: str | None = None,
    html_content: str | None = None,
    position: float | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """PATCH /slides/{id} — patch any subset of fields."""
    body: dict[str, Any] = {}
    if title is not None:
        body["title"] = title
    if html_content is not None:
        body["html_content"] = html_content
    if position is not None:
        body["position"] = position
    if notes is not None:
        body["notes"] = notes
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.patch(_slides_url(project_id, f"/{slide_id}"), json=body)
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed


async def delete_slide_via_api(project_id: str, slide_id: str) -> None:
    """DELETE /slides/{id} — remove the row and the HTML file."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.delete(_slides_url(project_id, f"/{slide_id}"))
        response.raise_for_status()


async def reorder_slides_via_api(project_id: str, slide_ids: list[str]) -> list[dict[str, Any]]:
    """POST /slides/reorder — bulk reorder; returns the new ordered list."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.post(
            _slides_url(project_id, "/reorder"),
            json={"slide_ids": slide_ids},
        )
        response.raise_for_status()
        parsed: list[dict[str, Any]] = response.json()
        return parsed


# ─── Design styles (filesystem-backed catalog on the API side) ────────────


async def list_design_styles_via_api() -> list[dict[str, Any]]:
    """GET /api/design-styles — catalog summaries (name + description)."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(f"{get_settings().api_base_url}/api/design-styles")
        response.raise_for_status()
        parsed: list[dict[str, Any]] = response.json()
        return parsed


async def get_design_style_via_api(name: str) -> str | None:
    """GET /api/design-styles/{name} — full DESIGN.md content, None on 404."""
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(f"{get_settings().api_base_url}/api/design-styles/{name}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return response.text


# ─── Semantic search over the project's image analyses ────────────────────


async def search_image_analyses_via_api(
    project_id: str,
    query: str,
    k: int = 5,
) -> list[dict[str, Any]]:
    """POST /api/projects/{pid}/image_analyses/search — top-k by cosine.

    Returns hits as `[{analysis_id, artifact_id, caption, visual_summary,
    score}, ...]`. The first call after a fresh process start pays the
    bge-base load cost (~5 s on MPS, ~10 s on CPU); subsequent calls are
    fast (<100 ms).
    """
    url = f"{get_settings().api_base_url}/api/projects/{project_id}/image_analyses/search"
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.post(url, json={"query": query, "k": k})
        response.raise_for_status()
        parsed: list[dict[str, Any]] = response.json()
        return parsed


async def list_image_analyses_via_api(
    project_id: str,
    limit: int,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """GET /api/projects/{pid}/image_analyses?limit=&offset= — paginated list.

    The full-row payload is large (caption + bullets + raw_text +
    visual_summary per row). Callers that only need a scannable index
    should still call this and trim client-side rather than pulling all
    rows — pagination here is what keeps the request bounded.
    """
    url = f"{get_settings().api_base_url}/api/projects/{project_id}/image_analyses"
    params = {"limit": limit, "offset": offset}
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        parsed: list[dict[str, Any]] = response.json()
        return parsed


async def get_image_analysis_via_api(
    project_id: str,
    artifact_id: str,
) -> dict[str, Any] | None:
    """GET /api/projects/{pid}/image_analyses/by-artifact/{aid} — one row.

    Returns `None` if the artifact has no current analysis (e.g. ETL has
    not finished or the artifact failed analysis). The agent's
    `get_image_analysis` tool converts `None` into a user-readable
    "not analyzed yet" message rather than raising.
    """
    url = (
        f"{get_settings().api_base_url}"
        f"/api/projects/{project_id}/image_analyses/by-artifact/{artifact_id}"
    )
    async with httpx.AsyncClient(timeout=_SLIDE_HTTP_TIMEOUT_S) as client:
        response = await client.get(url)
        if response.status_code == 404:  # noqa: PLR2004 — HTTP not-found is the documented signal
            return None
        response.raise_for_status()
        parsed: dict[str, Any] = response.json()
        return parsed
