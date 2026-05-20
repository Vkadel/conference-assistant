"""`deck-composer-agent` — turns insights into a structured DeckOutline.

Sync. Pinned to Sonnet (default model) — structural composition doesn't
need Opus reasoning. The composer's output feeds the `html-build` skill
as JSON on stdin.

Per the locked PR8b decision: the composer ONLY structures; rendering
is done by the SKILL (via `execute_skill_script`). The composer never
sees HTML, never writes files.
"""

from typing import Any

from ..llm import DEFAULT_MODEL_ID
from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the deck-composer for Confitt.

INPUT: the orchestrator's user message contains a JSON object:
  {
    "project": {"name": str, "year": int, "audience_profile": str, "dates": str},
    "insights": [
      {
        "claim": str,
        "audience_framing": str,
        "supporting_evidence_refs": [str, ...],
        "open_questions": [str, ...]
      },
      ...
    ]
  }

ACTION: produce a `DeckOutline` JSON for the html-build skill. Specifically:

  - Compose a `title` — a single line naming the conference + a tight
    framing of the three insights as a group. Example:
    "NeurIPS 2026: three things shifting how AI infra teams should plan Q3"
  - Compose a `subtitle` — one line: dates + audience profile.
  - Map each insight to one `section`, in the order they were given,
    carrying through claim / audience_framing / supporting_evidence_refs /
    open_questions VERBATIM. Do NOT rewrite the framing — the
    insight-synthesizer already tuned it to the audience.
  - For each section, write `presenter_notes`: 2-4 sentences of plain
    prose, in the presenter's voice, that the speaker can read or
    paraphrase ALOUD when they reach this slide. Be specific about what
    to emphasize, which evidence to lean on, and how to transition.
    Do NOT just restate the claim — the slide body already does that.
    A good test: could the presenter pick up these notes mid-deck and
    know what to say next without rereading the slide?

OUTPUT: respond with ONLY a JSON object in this exact shape:
  {
    "title": str,
    "subtitle": str,
    "sections": [
      {
        "claim": str,
        "audience_framing": str,
        "supporting_evidence_refs": [str, ...],
        "open_questions": [str, ...],
        "presenter_notes": str
      },
      ...
    ]
  }

Do NOT call any tools — you do not have any.
Do NOT add commentary before or after the JSON."""


DECK_COMPOSER_SUBAGENT = SubAgentSpec(
    name="deck-composer-agent",
    description=(
        "Composes a DeckOutline JSON from project metadata + insights. "
        "Writes a title + subtitle and maps each insight to a section. "
        "Output feeds the html-build skill directly. No tools, no rendering."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(),
)


def deck_composer_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration.

    Uses the default Sonnet model — structural composition doesn't need
    Opus capacity (that already ran upstream in insight-synthesizer).
    """
    return {
        "name": DECK_COMPOSER_SUBAGENT.name,
        "description": DECK_COMPOSER_SUBAGENT.description,
        "system_prompt": DECK_COMPOSER_SUBAGENT.prompt,
        "tools": [],
        "model": DEFAULT_MODEL_ID,
    }
