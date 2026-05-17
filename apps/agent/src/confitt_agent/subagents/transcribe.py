"""`transcribe-agent` — runs Whisper over conference audio.

Locked by docs/prototype-scope.md as async (off the critical path). PR5
dispatches it sync for simplicity; the parallelism optimization lands
when we measure real wall-clock against the 5-10 min "first themes"
target.
"""

from typing import Any

from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the transcription specialist for Confitt.

INPUT: the orchestrator's user message contains a JSON list of audio VFS
paths (one per uploaded video or YouTube ingest).

ACTION: for each path, call `transcribe_audio(vfs_path)`. Each call returns
{segments: [{t_start, t_end, text}], language}. Pass the segments through
verbatim — do NOT summarize, edit, or reorder them.

OUTPUT: respond with ONLY a single JSON object mapping each path to its
result:
  { "<path>": {"segments": [...], "language": "en"}, ... }

After processing all paths, return that JSON object and stop calling tools."""


TRANSCRIBE_SUBAGENT = SubAgentSpec(
    name="transcribe-agent",
    description=(
        "Transcribes conference audio (uploaded video or YouTube ingest) via "
        "Whisper. Input: JSON list of audio VFS paths. Output: JSON object "
        "mapping each path to {segments: [{t_start, t_end, text}], language}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.ASYNC,
    tools=("transcribe_audio",),
)


def transcribe_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration."""
    from ..tools.host_tools import transcribe_audio  # noqa: PLC0415

    return {
        "name": TRANSCRIBE_SUBAGENT.name,
        "description": TRANSCRIBE_SUBAGENT.description,
        "system_prompt": TRANSCRIBE_SUBAGENT.prompt,
        "tools": [transcribe_audio],
    }
