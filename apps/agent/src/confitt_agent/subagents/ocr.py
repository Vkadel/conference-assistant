"""`ocr-agent` — multimodal slide analysis via Claude vision.

PR2's first sub-agent. Returns text + visual structure (layout, diagrams,
charts, emphasis) so downstream theme-discovery has signal about what each
slide *shows*, not only what it says. Async by spec (per
docs/prototype-scope.md "transcription/OCR async, off the critical path");
the orchestrator can dispatch in parallel with external search.
"""

from typing import Any

from ..tools.host_tools import extract_text_from_image
from .base import ExecutionMode, SubAgentSpec

_PROMPT = (
    "You are the slide-analysis specialist for Confitt.\n\n"
    "INPUT: a list of slide-photo paths in the VFS. The orchestrator will give "
    "you these as JSON in your first user message.\n\n"
    "ACTION: for each path, call `extract_text_from_image(vfs_path)`. The tool "
    "returns multimodal slide analysis — text PLUS visual content (layout, "
    "chart/diagram readings, emphasis). Do not modify or summarize the "
    "returned object — pass it through verbatim.\n\n"
    "OUTPUT: a single JSON object mapping each input path to its analysis "
    "result. After processing all photos, return that object as your final "
    "reply and stop calling tools."
)


OCR_SUBAGENT = SubAgentSpec(
    name="ocr-agent",
    description=(
        "Multimodal slide analysis via Claude vision. Returns text AND visual "
        "structure (layout, diagrams, charts, emphasis). "
        "Input: a JSON list of VFS paths. Output: a JSON object mapping each "
        "path to {raw_text, slide_title?, bullets[], layout, visual_summary, "
        "chart_or_diagram?, emphasis[], confidence_low_high}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.ASYNC,
    tools=("extract_text_from_image",),
)


def ocr_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration.

    Shape matches `deepagents.middleware.subagents.SubAgent` TypedDict:
    `system_prompt` (not `prompt`), `tools` is a Sequence of callables.
    """
    return {
        "name": OCR_SUBAGENT.name,
        "description": OCR_SUBAGENT.description,
        "system_prompt": OCR_SUBAGENT.prompt,
        "tools": [extract_text_from_image],
    }
