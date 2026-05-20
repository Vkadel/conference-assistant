"""Claude-vision image analysis on the API side.

The canonical implementation after the ETL refactor: every analysis
path — the agent's pre-LLM ETL pass (via `DeterministicETLMiddleware`
→ `POST /artifacts/{id}/analyze`), the UI redo button, and any future
single-shot trigger — funnels through `analyze_image` here. The agent
no longer has its own copy.
"""

import asyncio
import base64
import json
import logging
import os
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langsmith import traceable

_log = logging.getLogger(__name__)

# Model for the per-image vision call. Mirrors `OCR_MODEL_ID` in
# apps/agent/src/confitt_agent/llm/provider.py — keeping OCR on Haiku
# (a) gives it its own Anthropic per-model rate-limit pool so it doesn't
# compete with the orchestrator's Sonnet calls, and (b) drops per-image
# cost from ~$0.018 (Sonnet) to ~$0.006 (Haiku) — 3x cheaper for what is
# our highest-volume vision workload (one call per uploaded photo).
#
# Override via CONFITT_VISION_MODEL — accepts a bare Anthropic model id
# (e.g. "claude-haiku-4-5", "claude-sonnet-4-6", "claude-opus-4-7").
# Note: the API process talks directly to Anthropic (not via init_chat_model),
# so non-Anthropic providers can't be plugged in here without a refactor
# to share the agent's LLMProvider abstraction. Tracked as follow-up.
_VISION_MODEL = os.environ.get("CONFITT_VISION_MODEL", "claude-haiku-4-5")

# Retry budget for Anthropic vision calls. With 343-photo runs at OCR
# concurrency=3, bursts will land on Anthropic's per-minute limits even
# at Tier 2+. We trust the SDK's built-in retries for the first wave
# (which honors Retry-After), then wrap with a second outer loop so a
# stubborn rate limit window doesn't fail an individual photo.
_SDK_MAX_RETRIES = 8
_SDK_REQUEST_TIMEOUT_S = 120.0
_OUTER_MAX_RETRIES = 5
_OUTER_BASE_BACKOFF_S = 4.0
_OUTER_MAX_BACKOFF_S = 60.0

# Output-token budget for the structured-JSON response. 2048 truncated
# text-dense slides mid-string, producing JSONDecodeError. 4096 covers
# essentially every conference slide we've seen; escalate to 8192 on
# retry if a slide actually needs more (rare).
_MAX_TOKENS_INITIAL = 4096
_MAX_TOKENS_ESCALATED = 8192


# HTTP status thresholds for retry classification. 529 is Anthropic's
# "Overloaded" code (semantically equivalent to a 503 — we want to retry it).
_HTTP_SERVER_ERROR_THRESHOLD = 500
_HTTP_ANTHROPIC_OVERLOADED = 529


async def _wait_with_jitter(base_s: float, attempt: int) -> float:
    """Exponential backoff with jitter; returns the seconds we slept."""
    delay = min(base_s * (2**attempt), _OUTER_MAX_BACKOFF_S)
    # 0.5x-1.5x jitter so concurrent retries don't synchronize.
    delay *= 0.5 + random.random()  # noqa: S311  # not crypto
    await asyncio.sleep(delay)
    return delay


def _retry_after_seconds(exc: Exception) -> float | None:
    """Pull a Retry-After hint out of an Anthropic SDK error response, if present."""
    response = getattr(exc, "response", None)
    if response is None:
        return None
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        # Anthropic uses an integer seconds value; HTTP also allows
        # a date-string form but the SDK doesn't return that shape.
        return float(raw)
    except (TypeError, ValueError):
        return None


def _extract_text(response: Any) -> str:  # noqa: ANN401
    """Concatenate the text blocks from an Anthropic Message response."""
    parts: list[str] = []
    for block in response.content:
        block_text = getattr(block, "text", None)
        if isinstance(block_text, str):
            parts.append(block_text)
    raw = "".join(parts).strip()
    # Strip optional ```json fences.
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1] if "```" in raw[3:] else raw[3:]
        if raw.startswith("json\n"):
            raw = raw[len("json\n") :]
        raw = raw.strip().rstrip("`").strip()
    return raw


async def _call_vision_with_retry(
    client: Any,  # noqa: ANN401  # AsyncAnthropic, kept loose to avoid heavy import
    *,
    prompt_text: str,
    image_b64: str,
    vfs_path: str,
) -> dict[str, Any]:
    """Call Claude vision with patient retry on rate-limit / overload / truncation.

    Retries on:
      - `RateLimitError` (429) — honoring Retry-After when present
      - `APIStatusError` with 5xx or 529 (Anthropic Overloaded)
      - `json.JSONDecodeError` after a successful HTTP response — this
        usually means the response hit `max_tokens` and got cut mid-string
        (`stop_reason == "max_tokens"`). On those retries we escalate the
        output budget so the next attempt fits.

    Returns the parsed JSON dict, not the raw Message, because parsing is
    now part of what we retry.
    """
    from anthropic import (  # noqa: PLC0415
        APIStatusError,
        RateLimitError,
    )

    max_tokens = _MAX_TOKENS_INITIAL
    for attempt in range(_OUTER_MAX_RETRIES + 1):
        try:
            response = await client.messages.create(
                model=_VISION_MODEL,
                max_tokens=max_tokens,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/jpeg",
                                    "data": image_b64,
                                },
                            },
                            {"type": "text", "text": prompt_text},
                        ],
                    }
                ],
            )
        except RateLimitError as exc:
            if attempt == _OUTER_MAX_RETRIES:
                raise
            hinted = _retry_after_seconds(exc)
            if hinted is not None and hinted > 0:
                _log.warning(
                    "analyze_image rate-limited on %s; honoring Retry-After=%ss "
                    "(outer attempt %d/%d)",
                    vfs_path,
                    hinted,
                    attempt + 1,
                    _OUTER_MAX_RETRIES,
                )
                await asyncio.sleep(hinted)
            else:
                slept = await _wait_with_jitter(_OUTER_BASE_BACKOFF_S, attempt)
                _log.warning(
                    "analyze_image rate-limited on %s; backing off %.1fs (outer attempt %d/%d)",
                    vfs_path,
                    slept,
                    attempt + 1,
                    _OUTER_MAX_RETRIES,
                )
            continue
        except APIStatusError as exc:
            status = getattr(exc, "status_code", None)
            retryable = status is not None and (
                status >= _HTTP_SERVER_ERROR_THRESHOLD or status == _HTTP_ANTHROPIC_OVERLOADED
            )
            if not retryable or attempt == _OUTER_MAX_RETRIES:
                raise
            slept = await _wait_with_jitter(_OUTER_BASE_BACKOFF_S, attempt)
            _log.warning(
                "analyze_image transient error %s on %s; backing off %.1fs (outer attempt %d/%d)",
                status,
                vfs_path,
                slept,
                attempt + 1,
                _OUTER_MAX_RETRIES,
            )
            continue

        # Successful HTTP — try to parse the structured JSON the prompt
        # asked for. If parsing fails, that's almost always max_tokens
        # truncation; escalate the budget and retry.
        raw = _extract_text(response)
        truncated = getattr(response, "stop_reason", None) == "max_tokens"
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            if attempt == _OUTER_MAX_RETRIES:
                _log.error(
                    "analyze_image: gave up parsing JSON for %s after %d attempts "
                    "(truncated=%s, last error: %s)",
                    vfs_path,
                    attempt + 1,
                    truncated,
                    exc,
                )
                raise
            if truncated:
                max_tokens = _MAX_TOKENS_ESCALATED
                _log.warning(
                    "analyze_image hit max_tokens on %s; escalating budget to %d "
                    "and retrying (outer attempt %d/%d)",
                    vfs_path,
                    max_tokens,
                    attempt + 1,
                    _OUTER_MAX_RETRIES,
                )
            else:
                _log.warning(
                    "analyze_image got unparseable JSON on %s (not truncated); "
                    "retrying (outer attempt %d/%d)",
                    vfs_path,
                    attempt + 1,
                    _OUTER_MAX_RETRIES,
                )
            await asyncio.sleep(_OUTER_BASE_BACKOFF_S)

    # Unreachable: the loop above either returns or raises.
    msg = "analyze_image: retry loop exited without producing a response"
    raise RuntimeError(msg)


@dataclass(frozen=True)
class _AnalysisResult:
    """Mirror of agent ImageAnalysis pydantic shape — flat dict-friendly."""

    raw_text: str
    caption: str | None
    bullets: list[Any]
    layout: str
    visual_summary: str
    chart_or_diagram: dict[str, Any] | None
    emphasis: list[Any]
    confidence_low_high: bool


_LAYOUT_VALUES = (
    "single_column_text|two_column|diagram_centric|chart_centric|"
    "title_only|photo_with_overlay|mixed"
)
_CHART_KINDS = (
    "bar_chart|line_chart|pie_chart|scatter|flow_diagram|architecture|"
    "comparison_matrix|screenshot|photo|other"
)
_IMAGE_PROMPT = (
    "Analyze this conference image. It might be a projected slide, a "
    "whiteboard, a speaker photo, a vendor booth, a screenshot, or a "
    "candid scene. Return both its TEXT and its VISUAL content — diagrams, "
    "charts, layout, and emphasis often carry the insight, not just the "
    "bullet points.\n\n"
    "Respond with ONLY JSON of this exact shape:\n"
    "{\n"
    '  "raw_text": "<full text in reading order, verbatim>",\n'
    '  "caption": "<title if visually distinct, else null>",\n'
    '  "bullets": ["<bullet1>", "<bullet2>", ...],\n'
    f'  "layout": "<{_LAYOUT_VALUES}>",\n'
    '  "visual_summary": "<1-3 sentences. FIRST sentence must capture the '
    "SUBJECT — what the slide is communicating or arguing in plain English. "
    "For a chart, state the chart's main message. For a screenshot or "
    "photographed screen, summarize the content shown (e.g. 'A Hacker News "
    "story headlined «Uber torches 2026 AI budget on Claude Code»') — do "
    "NOT just say 'a photo of a screen' or 'a screenshot'. Following "
    "sentences may add visual detail (layout, colors, presenter, audience).>"
    ",\n"
    '  "chart_or_diagram": <null OR {"kind": '
    f'"<{_CHART_KINDS}>", "description": "<1-3 sentence reading>", '
    '"key_data_points": ["<specific reading>", ...]}>,\n'
    '  "emphasis": ["<author-highlighted phrase>", ...],\n'
    '  "confidence_low_high": <true|false>\n'
    "}\n\n"
    "Rules:\n"
    "- Stay faithful — do not invent details, numbers, or relationships "
    "not visible.\n"
    "- For charts, prefer specific readings ('curve crosses 50%% around "
    "2024') over vague ones ('upward trend').\n"
    "- For diagrams, describe the relationships (arrows, hierarchy, "
    "feedback loops), not just the boxes."
)


def _read_vfs_bytes_sync(vfs_root: str | Path, vfs_path: str) -> bytes:
    """Resolve and read an image from the VFS (sync — call via to_thread)."""
    root = Path(vfs_root).expanduser().resolve()
    abs_path = (root / vfs_path).resolve()
    if not abs_path.is_relative_to(root):
        msg = f"path traversal attempt: {vfs_path!r}"
        raise ValueError(msg)
    return abs_path.read_bytes()


async def _read_vfs_bytes(vfs_root: str | Path, vfs_path: str) -> bytes:
    """Async wrapper that runs the sync read on a thread."""
    return await asyncio.to_thread(_read_vfs_bytes_sync, vfs_root, vfs_path)


@traceable(run_type="llm", name="image_analysis.analyze_image")
async def analyze_image(vfs_path: str, hint: str | None = None) -> _AnalysisResult:
    """Run Claude vision on a single image and return the structured analysis.

    Reads the image from the VFS, base64-encodes it, calls Claude with the
    image-analysis prompt (optionally appended with a user-correction hint
    for the redo flow), and parses the response JSON into `_AnalysisResult`.

    Args:
        vfs_path: Relative path under `CONFITT_VFS_ROOT`.
        hint: Optional user-supplied correction hint (appended to prompt).

    Returns:
        `_AnalysisResult` mirroring the agent's `ImageAnalysis` pydantic shape.
    """
    from anthropic import AsyncAnthropic  # noqa: PLC0415

    from .config import get_settings  # noqa: PLC0415

    settings = get_settings()
    # Sync filesystem work — offload to thread to keep the event loop free.
    image_bytes = await _read_vfs_bytes(settings.vfs_root, vfs_path)
    b64 = base64.standard_b64encode(image_bytes).decode("ascii")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        msg = "ANTHROPIC_API_KEY required for image analysis"
        raise RuntimeError(msg)

    prompt_text = _IMAGE_PROMPT
    if hint:
        prompt_text = (
            f"{_IMAGE_PROMPT}\n\nUSER CORRECTION HINT (apply on this pass):\n{hint.strip()}"
        )

    client = AsyncAnthropic(
        api_key=api_key,
        max_retries=_SDK_MAX_RETRIES,
        timeout=_SDK_REQUEST_TIMEOUT_S,
    )
    parsed = await _call_vision_with_retry(
        client,
        prompt_text=prompt_text,
        image_b64=b64,
        vfs_path=vfs_path,
    )

    return _AnalysisResult(
        raw_text=str(parsed.get("raw_text", "")),
        caption=parsed.get("caption") or None,
        bullets=list(parsed.get("bullets") or []),
        layout=str(parsed.get("layout") or "mixed"),
        visual_summary=str(parsed.get("visual_summary") or ""),
        chart_or_diagram=parsed.get("chart_or_diagram") or None,
        emphasis=list(parsed.get("emphasis") or []),
        confidence_low_high=bool(parsed.get("confidence_low_high", True)),
    )
