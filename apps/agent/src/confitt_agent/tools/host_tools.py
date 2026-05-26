"""Host-side tools the agent calls.

Image OCR + audio transcription used to live here as `analyze_image` and
`transcribe_audio` host tools. They moved to deterministic server-side
ETL when `DeterministicETLMiddleware` shipped — the orchestrator now
reads pre-computed `image_analyses` and `transcripts` from state instead
of dispatching LLM-driven loops over file paths.

Remaining tools:
- `propose_themes` — HITL interrupt that pauses the orchestrator until
  the user accepts/edits/rejects the candidate themes.
- `web_search` + `fetch_url` — Tavily / Exa / Jina via the SearchProvider
  abstraction; every response is wrapped in `<untrusted_external>` and
  subject to F11 capability gating.
- `execute_skill_script` — subprocess-runs a SKILL's render script
  against a stdin-supplied JSON payload (prototype's stand-in for
  deepagents' QuickJS/Modal `execute` capability).
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..api_client import (
    create_slide_via_api,
    delete_slide_via_api,
    get_design_style_via_api,
    get_image_analysis_via_api,
    get_slide_via_api,
    list_design_styles_via_api,
    list_image_analyses_via_api,
    list_slides_via_api,
    reorder_slides_via_api,
    search_image_analyses_via_api,
    update_slide_via_api,
)
from ..config import get_settings
from ..search import (
    ExaProvider,
    SearchProviderError,
    TavilyProvider,
)
from ..search import (
    extract_url as jina_extract_url,
)
from ..skills_loader import skills_root
from .capability_gate import (
    can_call,
    gated_denial_message,
    mark_untrusted_seen,
    query_hash,
    untrusted_wrap,
)


class ThemeCandidate(BaseModel):
    """One candidate theme passed into `propose_themes`."""

    claim: str = Field(description="Single declarative sentence stating the theme.")
    evidence_refs: list[str] = Field(
        default_factory=list,
        description="VFS paths of slides that support this theme.",
    )
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


@tool
async def propose_themes(
    themes: Annotated[list[ThemeCandidate], "Candidate themes to confirm with the user."],
) -> dict[str, Any]:
    """Pause and ask the user to accept, reject, or edit the candidate themes.

    The orchestrator should call this AFTER `theme-discovery-agent` returns
    its candidates. The agent loop pauses here (HITL via `interrupt_on=`
    in graph.py); when the user resumes via POST /api/.../resume the
    body of this function is replaced by the user's structured response.

    Args:
        themes: 3-5 candidate themes from `theme-discovery-agent`.

    Returns:
        `{accepted: [int], rejected: [int], edited: {int: str}}` — indices
        into the `themes` argument.
    """
    # Body never executes — HITL middleware intercepts and replaces the
    # output with the user's response. Kept here for documentation and
    # for the case where HITL is disabled in unit tests.
    return {"accepted": [], "rejected": [], "edited": {}}


# ─── External search (PR6) ────────────────────────────────────────────────


@tool
async def web_search(
    query: Annotated[str, "Search query text."],
    mode: Annotated[
        str,
        "Either 'lateral' (Tavily — keyword/topical) or 'adjacent' (Exa — semantic).",
    ] = "lateral",
    limit: Annotated[int, "Max results to return (default 5)."] = 5,
) -> str:
    """Search the web. Returns results wrapped in `<untrusted_external>`.

    F11: after this returns, any subsequent call to a network tool in this
    run is denied (the model must finish or emit an interrupt).
    """
    if not can_call("web_search"):
        return gated_denial_message()
    provider: TavilyProvider | ExaProvider
    provider = TavilyProvider() if mode != "adjacent" else ExaProvider()
    try:
        results = await provider.execute(query, limit=limit)
    except SearchProviderError as exc:
        return f"web_search failed: {exc}"
    payload = json.dumps(
        [
            {
                "url": r.url,
                "title": r.title,
                "snippet": r.snippet,
                "provider": r.provider,
                "score": r.score,
            }
            for r in results
        ]
    )
    mark_untrusted_seen()
    return untrusted_wrap(payload, source=f"search:{provider.name}:{query_hash(query)}")


@tool
async def fetch_url(
    url: Annotated[str, "Absolute https URL to fetch."],
) -> str:
    """Fetch a URL and return its content as Markdown (via Jina Reader).

    F11: see `web_search` — denied after any prior untrusted-external return.
    Returns content wrapped in `<untrusted_external>`.
    """
    if not can_call("fetch_url"):
        return gated_denial_message()
    try:
        markdown = await jina_extract_url(url)
    except SearchProviderError as exc:
        return f"fetch_url failed: {exc}"
    mark_untrusted_seen()
    return untrusted_wrap(markdown, source=f"fetch:jina:{query_hash(url)}")


# ─── Slide tools (chat-driven deck authoring) ─────────────────────────────


@tool
async def list_slides(
    project_id: Annotated[str, "Project UUID — pass from the user-message context."],
    limit: Annotated[int, "Maximum slides to return (1-200). Default 50."] = 50,
    offset: Annotated[int, "Skip this many slides for pagination. Default 0."] = 0,
) -> list[dict[str, Any]]:
    """List slides in the deck, ordered by position.

    Use this before editing to see the current deck shape, slide ids, and
    titles. Returns metadata only (no HTML bodies) — call `get_slide` for
    a specific slide's content.

    Pagination defends against unbounded growth: a deck with hundreds of
    slides would otherwise blow the orchestrator's context window. The
    default `limit=50` is comfortably above the current prototype's deck
    sizes (typically ~15 slides); pass a smaller value if you only need
    a window of the deck.
    """
    rows = await list_slides_via_api(project_id)
    return rows[offset : offset + limit]


@tool
async def get_slide(
    project_id: Annotated[str, "Project UUID."],
    slide_id: Annotated[str, "Slide UUID returned by `list_slides`."],
) -> dict[str, Any]:
    """Return one slide's full metadata AND its rendered HTML body.

    Use this when the user asks to see or modify a specific slide and you
    need the current contents to make a targeted edit.
    """
    return await get_slide_via_api(project_id, slide_id)


@tool
async def add_slide(
    project_id: Annotated[str, "Project UUID."],
    title: Annotated[str, "Short title — shown in the carousel."],
    html_content: Annotated[
        str,
        "Full HTML for the slide body. Self-contained: include any <style> "
        "inline; the renderer wraps in a minimal HTML5 doctype.",
    ],
    position: Annotated[
        float | None,
        "Order key. Omit to append at the end. Use a midpoint to insert "
        "between two existing slides (e.g. 1.5 between 1.0 and 2.0).",
    ] = None,
    notes: Annotated[
        str | None,
        "Speaker notes — what the presenter should SAY aloud when they "
        "reach this slide. 2-4 sentences of plain prose, written in the "
        "presenter's voice (first or second person). NOT a label like "
        "'Title slide' or a summary like 'Trend 1: deep agents'. Mention "
        "what to emphasize, what to skip, and the transition to the next "
        "slide. Example: 'Open with the contrast — old pattern was a "
        "single LLM call, new pattern is a stateful agent. Bridgewater "
        "Pat is the strongest example here; spend 30 seconds on him. "
        "Set up the next slide by framing what this means for insurers.'",
    ] = None,
) -> dict[str, Any]:
    """Create a new slide. Returns the created slide's metadata."""
    return await create_slide_via_api(
        project_id,
        title=title,
        html_content=html_content,
        position=position,
        notes=notes,
    )


@tool
async def update_slide(
    project_id: Annotated[str, "Project UUID."],
    slide_id: Annotated[str, "Slide UUID."],
    title: Annotated[str | None, "New title, or null to leave unchanged."] = None,
    html_content: Annotated[str | None, "New HTML body, or null to leave unchanged."] = None,
    position: Annotated[float | None, "New position, or null to leave unchanged."] = None,
    notes: Annotated[
        str | None,
        "New speaker notes (presenter script, 2-4 sentences, in the "
        "presenter's voice — see `add_slide` for the full guidance), or "
        "null to leave unchanged.",
    ] = None,
) -> dict[str, Any]:
    """Patch any subset of {title, html_content, position, notes} on a slide.

    Pass only the fields you want to change. To rewrite the slide's body,
    fetch it first with `get_slide` so your replacement is informed by the
    current content.
    """
    return await update_slide_via_api(
        project_id,
        slide_id,
        title=title,
        html_content=html_content,
        position=position,
        notes=notes,
    )


@tool
async def delete_slide(
    project_id: Annotated[str, "Project UUID."],
    slide_id: Annotated[str, "Slide UUID."],
) -> dict[str, str]:
    """Remove a slide permanently (its row AND its HTML file).

    Confirm with the user before destructive deletes — there's no undo.
    """
    await delete_slide_via_api(project_id, slide_id)
    return {"status": "deleted", "slide_id": slide_id}


@tool
async def reorder_slides(
    project_id: Annotated[str, "Project UUID."],
    slide_ids: Annotated[
        list[str],
        "Slide UUIDs in the desired final order. Slides not in the list "
        "get pushed to the end (relative order preserved).",
    ],
) -> list[dict[str, Any]]:
    """Bulk-reorder the deck. Returns the new ordered list."""
    return await reorder_slides_via_api(project_id, slide_ids)


# ─── Semantic search over the project's image-analysis corpus ─────────────

# Token-budget guards on the read tools. `_INDEX_CAPTION_MAX_CHARS` keeps
# each row of `list_artifact_index` to a single line (~20 tokens), so a
# default page of 20 rows lands under ~2 K tokens regardless of caption
# length on disk. `_FULL_ANALYSIS_RAW_TEXT_MAX_CHARS` caps the raw-OCR
# snippet returned by `get_image_analysis`, so a single drill-in tool call
# is bounded even for photos with multi-page OCR output.
_INDEX_CAPTION_MAX_CHARS = 80
_FULL_ANALYSIS_RAW_TEXT_MAX_CHARS = 600


@tool
async def list_artifact_index(
    project_id: Annotated[str, "Project UUID."],
    kind: Annotated[
        str,
        "Which artifact kind to index: 'photo' (default) or 'audio'. 'all' is "
        "accepted but currently routes to photos only — audio indexing is a "
        "follow-up.",
    ] = "photo",
    limit: Annotated[int, "Maximum rows to return (1-100). Default 20."] = 20,
    offset: Annotated[int, "Skip this many rows for pagination. Default 0."] = 0,
) -> str:
    """One-line summary per artifact — the at-a-glance read for the project.

    Use this when you need to see what photos / audio are in the project
    before deciding what to dig into. Returns rows in upload order with a
    trimmed caption (first ~80 chars) so the whole index stays under ~2 K
    tokens at the default limit. To pull a full analysis, call
    `get_image_analysis(artifact_id)`. To find content by topic, call
    `search_image_analyses(query=...)` instead.

    `kind="audio"` returns an informational message — audio listing is
    not wired yet; transcripts are accessible via the API directly until
    a follow-up tool lands.
    """
    if kind not in ("photo", "audio", "all"):
        return f"Invalid kind {kind!r}. Use 'photo', 'audio', or 'all'."
    if kind == "audio":
        return (
            "Audio index not yet implemented. The 3 audio transcripts for this "
            "project live in `artifact.source_jsonb.transcript` — fetch via "
            "the API directly until `list_artifact_index(kind='audio')` ships."
        )
    rows = await list_image_analyses_via_api(project_id, limit=limit, offset=offset)
    if not rows:
        return (
            f"No photo analyses at offset={offset}. The project may be empty, "
            "ETL may not have finished, or you've paged past the end."
        )
    lines = [f"Photos {offset + 1}-{offset + len(rows)} (kind={kind}):"]
    for row in rows:
        caption_full = row.get("caption") or ""
        caption_short = caption_full[:_INDEX_CAPTION_MAX_CHARS].replace("\n", " ").strip()
        if len(caption_full) > _INDEX_CAPTION_MAX_CHARS:
            caption_short += "…"
        if not caption_short:
            caption_short = "(no caption)"
        lines.append(f"- `{row['artifact_id']}` · {caption_short}")
    if len(rows) == limit:
        lines.append(f"\n*More rows available — call with `offset={offset + limit}` to continue.*")
    return "\n".join(lines)


@tool
async def get_image_analysis(
    project_id: Annotated[str, "Project UUID."],
    artifact_id: Annotated[
        str,
        "Artifact UUID — pick from `list_artifact_index` or `search_image_analyses` output.",
    ],
) -> str:
    """Return one photo's full analysis (caption, bullets, OCR text, summary).

    Use this after `list_artifact_index` or `search_image_analyses` has
    surfaced a candidate artifact and you need its full content to answer
    a user question or compose a deck slide. Returns a structured
    Markdown block; falls back to a clear "not analyzed yet" message if
    the artifact has no current analysis row.
    """
    row = await get_image_analysis_via_api(project_id, artifact_id)
    if row is None:
        return (
            f"No analysis exists for artifact {artifact_id} yet. "
            "Causes: ETL has not run for this artifact, the artifact failed "
            "vision OCR, or the artifact is not a photo."
        )
    caption = row.get("caption") or "(no caption)"
    bullets = row.get("bullets") or []
    raw_text = (row.get("raw_text") or "").strip()
    visual_summary = (row.get("visual_summary") or "").strip()
    parts = [
        f"**Caption:** {caption}",
        f"**Artifact id:** `{artifact_id}`",
    ]
    if bullets:
        parts.append("**Bullets:**\n" + "\n".join(f"- {b}" for b in bullets))
    if visual_summary:
        parts.append(f"**Visual summary:**\n{visual_summary}")
    if raw_text:
        snippet = (
            raw_text
            if len(raw_text) <= _FULL_ANALYSIS_RAW_TEXT_MAX_CHARS
            else raw_text[:_FULL_ANALYSIS_RAW_TEXT_MAX_CHARS] + "…"
        )
        parts.append(f"**Raw text (OCR):**\n{snippet}")
    return "\n\n".join(parts)


@tool
async def search_image_analyses(
    project_id: Annotated[str, "Project UUID."],
    query: Annotated[
        str,
        "Plain-English description of the photo the user is referring to. "
        "Don't include 'find a photo of' or similar — just describe what's "
        "in it. E.g. 'Uber blowing up their Claude budget' or 'bar chart of "
        "LLM costs by provider'.",
    ],
    k: Annotated[int, "How many ranked matches to return (1-25)."] = 5,
) -> str:
    """Find one of the user's uploaded conference PHOTOS by description.

    Inputs to this project are user-uploaded photos (slide photos,
    screenshots, whiteboards, vendor booths, candids). This tool searches
    THAT corpus — not the agent's output deck slides (use `list_slides`
    for those). Use it whenever the user references a photo vaguely
    ("the one with…", "the photo that showed…", "remember when we saw…").

    Returns top-k matches as Markdown bullets with cosine similarity,
    caption, and a snippet of the visual summary. Scores: 0.7+ = strong
    match, 0.5-0.7 = loose topical, <0.5 = noise.

    Returned `artifact_id` lets you drill in further — pass it to
    `add_slide` to embed the photo as a deck slide, or quote
    `visual_summary` in your reply.
    """
    hits = await search_image_analyses_via_api(project_id, query, k)
    if not hits:
        return (
            "No matches. Possible causes: no embeddings exist yet "
            "(operator: run `uv run python scripts/backfill_embeddings.py`), "
            "or the corpus is empty for this project."
        )
    lines = [f"Top {len(hits)} matches for {query!r}:"]
    for h in hits:
        title = h["caption"] or "(no title)"
        summary = (h["visual_summary"] or "")[:140].replace("\n", " ")
        lines.append(
            f"- **cos={h['score']:.3f}** · {title}\n"
            f"    artifact_id: `{h['artifact_id']}`\n"
            f"    {summary}"
        )
    return "\n".join(lines)


# ─── Design style catalog (VoltAgent/awesome-design-md, filesystem-backed) ─


@tool
async def list_design_styles() -> str:
    """List the design-style catalog (brand name + one-line description).

    Use this when the user asks "what design styles do you have?" or when
    you need to confirm a brand name exists before calling
    `apply_design_style`. Returns Markdown bullets — one per entry, e.g.:

        - **airbnb** — A warm, generous consumer marketplace...
        - **stripe** — Developer-first fintech with vibrant violet accents...
    """
    styles = await list_design_styles_via_api()
    if not styles:
        return (
            "No design styles are loaded. Operator: run "
            "`make sync-design-styles` (or rebuild the container image) "
            "to populate the catalog from VoltAgent/awesome-design-md."
        )
    return "\n".join(f"- **{s['name']}** — {s['description']}" for s in styles)


@tool
async def apply_design_style(
    name: Annotated[
        str,
        "Brand/style name from the catalog (lowercase, e.g. 'airbnb', "
        "'stripe', 'linear', 'notion'). Use `list_design_styles` first "
        "if you're not sure of the exact name.",
    ],
) -> str:
    """Load a brand's design spec (color palette + typography + layout).

    Returns the raw DESIGN.md content (YAML frontmatter + prose) sourced
    from VoltAgent/awesome-design-md. Use the returned `colors:` tokens
    and `typography:` rules when generating slide HTML for every
    SUBSEQUENT `add_slide` / `update_slide` call — inline them as CSS
    variables and matching font stacks in each slide's `<style>` block.

    Going-forward only: do NOT rewrite existing slides unless the user
    explicitly asks ("rewrite slide 3 in Stripe style"). If the user
    later names a different style, call this again to load the new spec
    and apply it to NEW slides from that point on.

    Returns a friendly error message (not an exception) when the name
    isn't in the catalog so you can surface it to the user and suggest
    they call `list_design_styles`.
    """
    content = await get_design_style_via_api(name)
    if content is None:
        return (
            f"Design style {name!r} is not in the catalog. "
            "Call `list_design_styles` to see what's available, then "
            "retry with one of those names."
        )
    return content


# ─── Skill execution (PR8b) ───────────────────────────────────────────────

_RENDER_SCRIPT_TIMEOUT_S = 30.0


@tool
async def execute_skill_script(
    skill_name: Annotated[
        str, "Skill directory name under apps/agent/skills/ (e.g. 'html-build')."
    ],
    args_json: Annotated[str, "JSON payload passed to the script on stdin."],
    output_relpath: Annotated[
        str,
        "Relative path inside CONFITT_VFS_ROOT where the script's output file should land.",
    ],
) -> dict[str, Any]:
    """Subprocess-run a SKILL's `render.py` against a stdin-supplied payload.

    Prototype's stand-in for deepagents' QuickJS / Modal `execute` capability
    (per docs/prototype-scope.md "Code execution: Direct Python for skill
    scripts; no QuickJS layer; prototype doesn't need the security/cost
    separation").

    Returns the script's stdout (parsed as JSON when possible) plus the
    resolved output path. On non-zero exit, returns ``{"error": stderr}``.
    """
    settings = get_settings()
    vfs_root = Path(settings.vfs_root).expanduser().resolve()  # noqa: ASYNC240  # local dev; trio not in stack
    skill_dir = skills_root() / skill_name
    script = skill_dir / "render.py"

    if not script.exists():
        return {"error": f"skill {skill_name!r} has no render.py at {script}"}

    out_abs = (vfs_root / output_relpath).resolve()
    if not out_abs.is_relative_to(vfs_root):
        return {"error": f"output_relpath escapes VFS root: {output_relpath!r}"}
    out_abs.parent.mkdir(parents=True, exist_ok=True)

    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        str(out_abs),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(args_json.encode("utf-8")),
            timeout=_RENDER_SCRIPT_TIMEOUT_S,
        )
    except TimeoutError:
        proc.kill()
        return {"error": f"skill {skill_name!r} timed out after {_RENDER_SCRIPT_TIMEOUT_S}s"}

    if proc.returncode != 0:
        return {"error": stderr.decode("utf-8", errors="replace").strip()}

    stdout_text = stdout.decode("utf-8", errors="replace").strip()
    try:
        parsed = json.loads(stdout_text) if stdout_text else {}
    except json.JSONDecodeError:
        parsed = {"raw_stdout": stdout_text}
    parsed["output_relpath"] = output_relpath
    return parsed
