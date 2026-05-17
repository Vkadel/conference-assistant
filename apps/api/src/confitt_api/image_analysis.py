"""Claude-vision image analysis on the API side.

Separate module from the agent's `analyze_image` tool — exists so the
redo endpoint can re-extract a single image without invoking the full
LangGraph runtime. Lives here for the same reason `judge.py` does:
one-shot Anthropic calls don't belong in apps/agent's orchestrator
graph.

The agent's `analyze_image` tool still calls Claude directly during
extraction-agent runs (for streaming + observability through LangSmith);
this module is the parallel implementation the redo path uses.
"""

import asyncio
import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class _AnalysisResult:
    """Mirror of agent ImageAnalysis pydantic shape — flat dict-friendly."""

    raw_text: str
    slide_title: str | None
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
    '  "slide_title": "<title if visually distinct, else null>",\n'
    '  "bullets": ["<bullet1>", "<bullet2>", ...],\n'
    f'  "layout": "<{_LAYOUT_VALUES}>",\n'
    '  "visual_summary": "<1-3 sentences describing what the image SHOWS '
    'beyond the text>",\n'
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

    client = AsyncAnthropic(api_key=api_key)
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": b64,
                        },
                    },
                    {"type": "text", "text": prompt_text},
                ],
            }
        ],
    )

    text_parts: list[str] = []
    for block in response.content:
        block_text = getattr(block, "text", None)
        if isinstance(block_text, str):
            text_parts.append(block_text)
    raw = "".join(text_parts).strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1] if "```" in raw[3:] else raw[3:]
        if raw.startswith("json\n"):
            raw = raw[len("json\n") :]
        raw = raw.strip().rstrip("`").strip()

    parsed: dict[str, Any] = json.loads(raw)
    return _AnalysisResult(
        raw_text=str(parsed.get("raw_text", "")),
        slide_title=parsed.get("slide_title") or None,
        bullets=list(parsed.get("bullets") or []),
        layout=str(parsed.get("layout") or "mixed"),
        visual_summary=str(parsed.get("visual_summary") or ""),
        chart_or_diagram=parsed.get("chart_or_diagram") or None,
        emphasis=list(parsed.get("emphasis") or []),
        confidence_low_high=bool(parsed.get("confidence_low_high", True)),
    )
