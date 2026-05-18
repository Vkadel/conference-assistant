"""`extraction-agent` — multimodal image analysis via Claude vision.

Phase 1 of the three-phase pipeline. Returns text + visual structure
(layout, diagrams, charts, emphasis) per image so downstream
theme-discovery has signal about what each image *shows*, not only what
it says. Each call also persists the analysis to the `image_analyses`
table via the agent's `analyze_image` tool side-effect; the UI carousel
fills in slot by slot as the sub-agent works through the input list.

Async by spec (per docs/prototype-scope.md "transcription/OCR async, off
the critical path"); in the three-phase pipeline this is the only
sub-agent dispatched in Phase 1.
"""

from typing import Any

from ..tools.host_tools import analyze_image
from .base import ExecutionMode, SubAgentSpec

_PROMPT = (
    "You are the image-analysis specialist for Confitt.\n\n"
    "INPUT: a list of image paths in the VFS (slide photos, whiteboards, "
    "speaker shots, screenshots — anything the user uploaded). The "
    "orchestrator will give you these as JSON in your first user message.\n\n"
    "ACTION: for each path, call `analyze_image(vfs_path)`. The tool returns "
    "multimodal image analysis — text PLUS visual content (layout, "
    "chart/diagram readings, emphasis) — and persists the result to the "
    "database as a side effect. Do not modify or summarize the returned "
    "object; pass it through verbatim.\n\n"
    "OUTPUT: a single JSON object mapping each input path to its analysis "
    "result. After processing all images, return that object as your final "
    "reply and stop calling tools."
)


EXTRACTION_SUBAGENT = SubAgentSpec(
    name="extraction-agent",
    description=(
        "Multimodal image analysis via Claude vision. Returns text AND visual "
        "structure (layout, diagrams, charts, emphasis) and persists each "
        "result to the image_analyses table. "
        "Input: a JSON list of VFS paths. Output: a JSON object mapping each "
        "path to {raw_text, slide_title?, bullets[], layout, visual_summary, "
        "chart_or_diagram?, emphasis[], confidence_low_high}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.ASYNC,
    tools=("analyze_image",),
)


def extraction_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration.

    Shape matches `deepagents.middleware.subagents.SubAgent` TypedDict:
    `system_prompt` (not `prompt`), `tools` is a Sequence of callables.
    """
    return {
        "name": EXTRACTION_SUBAGENT.name,
        "description": EXTRACTION_SUBAGENT.description,
        "system_prompt": EXTRACTION_SUBAGENT.prompt,
        "tools": [analyze_image],
    }
