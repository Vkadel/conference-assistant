"""Confitt orchestrator graph entry point.

PR3 surface: ocr-agent (async) + theme-discovery-agent (sync) + propose_themes
host tool wired as an HITL interrupt. The orchestrator owns the workflow:

    user message → task(ocr-agent) → task(theme-discovery-agent) →
    propose_themes(...)  [HITL pause]  → final reply with confirmed themes

See AGENTS.md § "How we build agents" and docs/prototype-scope.md.
"""

from deepagents import create_deep_agent

from .llm import DEFAULT_MODEL_ID
from .middleware import default_middleware
from .subagents import ocr_subagent_dict, theme_discovery_subagent_dict
from .tools import propose_themes

SYSTEM_PROMPT = """You are Confitt, an agent that turns conference attendees' \
raw artifacts into insight-first decks.

PR3 workflow — when the user's message contains a JSON list of slide-photo \
paths under CONFITT_VFS_ROOT, perform exactly these steps in order:

1. Dispatch `task("ocr-agent", "<verbatim user message>")` and await its
   structured return (a JSON object mapping each path to its OCR result).

2. Dispatch `task("theme-discovery-agent", "<the OCR JSON as a string>")` and
   await. It returns a JSON object `{themes: [{claim, evidence_refs, \
confidence}]}`.

3. Call `propose_themes(themes=[...])` with EXACTLY the themes the discovery
   sub-agent returned. The run pauses here for the user to accept / reject /
   edit. When it resumes, you will receive a dict:
   `{accepted: [int], rejected: [int], edited: {int: str}}`.

4. Reply to the user with the final themes — applying the user's edits,
   dropping the rejected ones, keeping the accepted set in order.

Do NOT summarize slide content yourself — let the user see the raw OCR.
Do NOT skip the `propose_themes` interrupt — the user must confirm before
the final reply."""


agent = create_deep_agent(
    model=DEFAULT_MODEL_ID,
    tools=[propose_themes],
    subagents=[ocr_subagent_dict(), theme_discovery_subagent_dict()],  # type: ignore[list-item]  # SubAgent TypedDict; dict literals are the canonical form per deepagents README
    middleware=default_middleware(),
    interrupt_on={"propose_themes": True},
    system_prompt=SYSTEM_PROMPT,
)
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`)."""
