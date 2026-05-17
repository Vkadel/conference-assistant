"""`ocr-agent` — extracts text from slide photos via Claude vision.

PR2's first sub-agent. Async by spec (per docs/prototype-scope.md
"transcription/OCR async, off the critical path"); the orchestrator
can dispatch in parallel with external search in later PRs.
"""

from typing import Any

from ..tools.host_tools import extract_text_from_image
from .base import ExecutionMode, SubAgentSpec

_PROMPT = (
    "You are the OCR specialist for Confitt.\n\n"
    "INPUT: a list of slide-photo paths in the VFS. The orchestrator will give "
    "you these as JSON in your first user message.\n\n"
    "ACTION: for each path, call `extract_text_from_image(vfs_path)`. Do not "
    "modify or summarize the returned text — pass it through verbatim.\n\n"
    "OUTPUT: a single JSON object mapping each input path to its OCR result. "
    "After processing all photos, return that object as your final reply and "
    "stop calling tools."
)


OCR_SUBAGENT = SubAgentSpec(
    name="ocr-agent",
    description=(
        "Extracts text from slide-photo images via Claude vision. "
        "Input: a JSON list of VFS paths. Output: a JSON object mapping each "
        "path to {raw_text, slide_title?, bullets[], confidence_low_high}."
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
