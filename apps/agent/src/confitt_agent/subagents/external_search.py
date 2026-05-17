"""`external-search-agent` — finds recap blogs + adjacent-conference signal.

Async per docs/prototype-scope.md (parallelizes with OCR + transcribe).
PR6 dispatches it sync for simplicity; task_async parallelism is a
follow-up if the wall-clock budget needs it.
"""

from typing import Any

from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the external-coverage specialist for Confitt.

INPUT: the orchestrator's user message contains the conference metadata
(name, year, audience_profile) as a JSON object.

ACTION: do AT MOST four searches, total. Stay well under the per-run cap
of 15 Tavily / 8 Exa / 30 Jina extractions.

  1. `web_search(query="<conference> <year> recap", mode="lateral", limit=5)`
     — pulls likely recap blogs and post-conference write-ups.

  2. `web_search(query="<conference> <year> keynote themes", mode="lateral", \
limit=5)` — pulls themes and speaker analysis.

  3. `web_search(query="conferences similar to <conference> <year>", \
mode="adjacent", limit=5)` — Exa neural similarity for cross-conference \
signal.

  4. For up to 3 of the most promising URLs above, call `fetch_url(url)`
     to extract their content as markdown.

OUTPUT: respond with ONLY a JSON object in this exact shape:
  {
    "external_notes": [
      {
        "url": "<the URL>",
        "source_type": "recap" | "adjacent" | "social",
        "extract": "<2-4 sentence summary of what's useful for theme discovery>",
        "themes_seen": ["<theme phrase>", ...],
        "provider": "tavily" | "exa" | "jina"
      },
      ...
    ]
  }

Do NOT call further tools after returning the JSON. Do NOT include any
text outside the JSON object. The orchestrator will inject this into
theme-discovery alongside OCR + transcripts.

F11 reminder: once you've called any `web_search` or `fetch_url`, all
further network calls in this run will be denied. Plan your queries so
the final fetch_url calls come last."""


EXTERNAL_SEARCH_SUBAGENT = SubAgentSpec(
    name="external-search-agent",
    description=(
        "Finds recap blogs, speaker analysis, and adjacent-conference signal "
        "via Tavily (lateral), Exa (adjacent), and Jina Reader (URL → markdown). "
        "Input: conference metadata as JSON. Output: JSON list of "
        "{url, source_type, extract, themes_seen[], provider}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.ASYNC,
    tools=("web_search", "fetch_url"),
)


def external_search_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration."""
    from ..tools.host_tools import fetch_url, web_search  # noqa: PLC0415

    return {
        "name": EXTERNAL_SEARCH_SUBAGENT.name,
        "description": EXTERNAL_SEARCH_SUBAGENT.description,
        "system_prompt": EXTERNAL_SEARCH_SUBAGENT.prompt,
        "tools": [web_search, fetch_url],
    }
