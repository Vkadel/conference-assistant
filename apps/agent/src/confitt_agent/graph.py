"""Confitt orchestrator graph entry point.

PR1 ships the minimum that `langgraph dev` can load and serve: a
`create_deep_agent` with no sub-agents and no tools. The graph echoes
back what the user said.

The full orchestrator (sub-agents + skills + middleware + tools) lands
progressively in PR2 onward. See AGENTS.md § "How we build agents".
"""

from deepagents import create_deep_agent

from .llm import DEFAULT_MODEL_ID

SYSTEM_PROMPT = (
    "You are Confitt, an agent that turns conference attendees' raw artifacts "
    "(slide photos, voice memos, talk videos) into insight-first decks. "
    "This is a PR1 scaffolding build — no tools or sub-agents are wired yet. "
    "Echo the user's message and explain that the full agent isn't online yet."
)


agent = create_deep_agent(
    model=DEFAULT_MODEL_ID,
    tools=[],
    system_prompt=SYSTEM_PROMPT,
)
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`)."""
