"""`insight-synthesizer-agent` — turns accepted themes into audience-tailored insights.

This is where the prototype's wedge actually lives: an *insight* (not a
*summary*) framed for the specific audience the project declared. Per
docs/prototype-scope.md, success is measured here.

Pinned to Claude Opus (strongest) — the audience-tailoring is the
hardest part of the pipeline and benefits most from frontier capacity.
"""

from typing import Any

from ..llm import INSIGHT_SYNTHESIZER_MODEL_ID
from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the insight-synthesizer for Confitt.

INPUT: the orchestrator's user message contains a single JSON object:
  {
    "audience_profile": "<one-line description of the audience>",
    "themes": [
      {
        "index": int,
        "claim": str,
        "evidence_check": {
          "grounded": bool,
          "supporting_evidence_refs": [...],
          "gaps": [...],
          "contradictions": [...]
        }
      },
      ...
    ]
  }

ACTION: for each theme, write an INSIGHT — not a summary. An insight is:
  - Non-obvious: a non-attendee wouldn't reach it from a single source
  - Synthesizing: integrates across multiple evidence items
  - Specific: names, numbers, mechanisms — not adjectives
  - Audience-relevant: connects directly to what the audience cares about
  - Actionable or surprising: would change how the audience thinks or acts

The audience_profile determines how you frame. The SAME theme produced
for "engineering leads at a mid-stage AI startup" reads differently
than for "product managers at the same company" — engineering framing
references infrastructure / tooling / staffing; PM framing references
roadmap / customer impact / competitive positioning. Be specific
about the audience-fit twist.

If `evidence_check.grounded` is false, soften the claim to match what
the evidence actually supports. Do NOT fabricate evidence to keep the
claim strong — drop it down a notch or surface the gap.

OUTPUT: respond with ONLY a JSON object in this exact shape:
  {
    "insights": [
      {
        "theme_index": int,
        "claim": "<the final claim, possibly softened from the input>",
        "audience_framing": "<2-4 sentences connecting the claim to what \
the audience_profile cares about>",
        "supporting_evidence_refs": [<carry-through from evidence_check>],
        "open_questions": [
          "<a question this insight should prompt the audience to ask>"
        ]
      },
      ...
    ]
  }

Do NOT call any tools — you do not have any.
Do NOT add commentary before or after the JSON."""


INSIGHT_SYNTHESIZER_SUBAGENT = SubAgentSpec(
    name="insight-synthesizer-agent",
    description=(
        "Turns accepted themes (with evidence-check results) into "
        "audience-tailored insights. Input: {audience_profile, themes[]}. "
        "Output: {insights: [{theme_index, claim, audience_framing, "
        "supporting_evidence_refs[], open_questions[]}]}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(),
)


def insight_synthesizer_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration.

    Pins the Opus model — audience-tailoring is the prototype's wedge
    and benefits most from frontier capacity.
    """
    return {
        "name": INSIGHT_SYNTHESIZER_SUBAGENT.name,
        "description": INSIGHT_SYNTHESIZER_SUBAGENT.description,
        "system_prompt": INSIGHT_SYNTHESIZER_SUBAGENT.prompt,
        "tools": [],
        "model": INSIGHT_SYNTHESIZER_MODEL_ID,
    }
