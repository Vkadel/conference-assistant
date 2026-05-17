"""Confitt orchestrator graph entry point.

PR2: orchestrator dispatches `ocr-agent` for slide-photo inputs. Theme
discovery, interrupts, deck composition land in PR3+.
See AGENTS.md § "How we build agents".
"""

from deepagents import create_deep_agent

from .llm import DEFAULT_MODEL_ID
from .middleware import default_middleware
from .subagents import ocr_subagent_dict

SYSTEM_PROMPT = (
    "You are Confitt, an agent that turns conference attendees' raw artifacts "
    "into insight-first decks.\n\n"
    "PR2 capability: when the user gives you a JSON list of slide-photo paths, "
    "dispatch `ocr-agent` via `task('ocr-agent', <user message verbatim>)`. "
    "Wait for it to return, then summarize the OCR results back to the user. "
    "Do not summarize the slide content itself — let the user see the raw "
    "per-slide extraction."
)


agent = create_deep_agent(
    model=DEFAULT_MODEL_ID,
    tools=[],
    subagents=[ocr_subagent_dict()],  # type: ignore[list-item]  # SubAgent TypedDict; dict literal is the canonical form per deepagents README
    middleware=default_middleware(),
    system_prompt=SYSTEM_PROMPT,
)
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`)."""
