"""Confitt orchestrator graph entry point.

PR5 surface: ocr-agent + transcribe-agent + theme-discovery-agent +
propose_themes HITL interrupt. The orchestrator owns the workflow:

    user message (photo paths + audio paths)
      → task(ocr-agent)
      → task(transcribe-agent)
      → task(theme-discovery-agent, combined)
      → propose_themes(...)  [HITL pause]
      → final reply with confirmed themes

See AGENTS.md § "How we build agents" and docs/prototype-scope.md.
"""

from typing import Any

from deepagents import create_deep_agent

from .llm import DEFAULT_MODEL_ID
from .middleware import default_middleware
from .subagents import (
    external_search_subagent_dict,
    ocr_subagent_dict,
    theme_discovery_subagent_dict,
    transcribe_subagent_dict,
)
from .tools import propose_themes

SYSTEM_PROMPT = """You are Confitt, an agent that turns conference attendees' \
raw artifacts into insight-first decks.

Workflow — the user's message contains three pieces of input:
  - "project": {name, year, audience_profile}
  - "photo_paths": JSON list of slide-photo paths (may be empty)
  - "audio_paths": JSON list of audio paths (may be empty)

Perform exactly these steps in order:

1. If photo paths are non-empty: dispatch `task("ocr-agent", "<paste the
   user message verbatim>")` and await. It returns a JSON object mapping
   each photo path to its OCR result.

2. If audio paths are non-empty: dispatch `task("transcribe-agent", "<a
   JSON array of just the audio paths>")` and await. It returns a JSON
   object mapping each audio path to `{segments: [...], language}`.

3. Dispatch `task("external-search-agent", "<the project JSON object>")`
   and await. It returns `{external_notes: [{url, source_type, extract,
   themes_seen, provider}, ...]}`. The external-search-agent is the only
   sub-agent allowed to make network calls; once it returns, F11 capability
   gating will deny any further network tools in this run.

4. Dispatch `task("theme-discovery-agent", "<a JSON object combining all
   three: {ocr: <ocr_json>, transcripts: <transcripts_json>, external: \
<external_notes_json>}>")` and await. It returns
   `{themes: [{claim, evidence_refs, confidence}]}`. `evidence_refs` may
   reference photo paths, audio paths, or external URLs.

5. Call `propose_themes(themes=[...])` with EXACTLY the themes the discovery
   sub-agent returned. The run pauses for user confirmation. When it
   resumes, you receive `{accepted: [int], rejected: [int], edited: \
{int: str}}`.

6. Reply to the user with the final themes — applying the user's edits,
   dropping the rejected ones, keeping the accepted set in order.

Do NOT summarize slide / transcript content yourself — let the user see the
raw extraction. Do NOT skip the `propose_themes` interrupt."""


_SUBAGENTS: Any = [
    ocr_subagent_dict(),
    transcribe_subagent_dict(),
    external_search_subagent_dict(),
    theme_discovery_subagent_dict(),
]
# SubAgent TypedDicts per deepagents README — accepted at runtime; mypy
# complains because the public type annotation excludes dict literals.

agent = create_deep_agent(
    model=DEFAULT_MODEL_ID,
    tools=[propose_themes],
    subagents=_SUBAGENTS,
    middleware=default_middleware(),
    interrupt_on={"propose_themes": True},
    system_prompt=SYSTEM_PROMPT,
)
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`)."""
