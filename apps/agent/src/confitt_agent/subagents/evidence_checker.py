"""`evidence-checker-agent` — verifies each accepted theme against the gathered evidence.

Per AGENTS.md § Security model F11: this sub-agent has NO write tools and
NO network tools. Read-only access to image analyses via
`get_image_analysis` is allowed — the tool calls our own local API,
not external services. The constraint that matters (no exfiltration,
no mutation) still holds: even if a poisoned theme tries to make the
sub-agent fetch sensitive content, the worst case is a wasted token.

Pinned to Claude Haiku (smallest / cheapest) per the per-sub-agent
harness-profile policy in AGENTS.md.
"""

from typing import Any

from ..llm import EVIDENCE_CHECKER_MODEL_ID
from ..tools.host_tools import get_image_analysis
from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the evidence-checker for Confitt.

INPUT: the orchestrator's user message contains a single JSON object:
  {
    "project_id": str,                       # required for tool calls
    "accepted_themes": [{"index": int, "claim": str,
                         "evidence_refs": [artifact_id, ...]}, ...],
    "external_notes": [{url, title, snippet}, ...],
        // From external-search-agent.
  }

For each theme's `evidence_refs`, call
`get_image_analysis(project_id, artifact_id)` to fetch the full analysis
(caption, bullets, raw_text, visual_summary, layout). Verify against
the claim. Fetch lazily — only the artifacts a theme actually cites,
not the whole corpus.

ACTION: for each accepted theme, judge whether the cited evidence
actually supports the claim. Be skeptical: a slide saying "X is \
important" does NOT support a claim that "industry has converged on X".

  - `grounded` is true only if at least two independent evidence items
    (slides, transcript segments, external sources) clearly support the
    claim.
  - `gaps` lists specific things you'd want evidence for that you don't
    see in the input.
  - `contradictions` lists evidence items that ARGUE AGAINST the claim
    (not just absence of evidence — actual counter-statements).

OUTPUT: respond with ONLY a JSON object in this exact shape:
  {
    "checks": [
      {
        "theme_index": <int matching the input>,
        "grounded": <bool>,
        "supporting_evidence_refs": [<list of paths/URLs that support it>],
        "gaps": [<short strings>],
        "contradictions": [<short strings>]
      },
      ...
    ]
  }

You have ONE read-only tool: `get_image_analysis`. Do NOT attempt to
call any other tools — you do not have them. Do NOT add commentary
before or after the JSON output."""


EVIDENCE_CHECKER_SUBAGENT = SubAgentSpec(
    name="evidence-checker-agent",
    description=(
        "Verifies each accepted theme against the gathered evidence. Fetches "
        "per-artifact analyses via get_image_analysis (read-only). Input: "
        "JSON with project_id + accepted_themes (with evidence_refs) + "
        "external_notes. Output: {checks: [{theme_index, grounded, "
        "supporting_evidence_refs[], gaps[], contradictions[]}]}. "
        "NO network or write tools (F11)."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(get_image_analysis,),
)


def evidence_checker_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration.

    Pins the Haiku model — this is a factual-verification task that
    doesn't need Opus reasoning depth, and we run it every time the
    user resumes after the propose_themes interrupt.
    """
    return {
        "name": EVIDENCE_CHECKER_SUBAGENT.name,
        "description": EVIDENCE_CHECKER_SUBAGENT.description,
        "system_prompt": EVIDENCE_CHECKER_SUBAGENT.prompt,
        "tools": list(EVIDENCE_CHECKER_SUBAGENT.tools),
        "model": EVIDENCE_CHECKER_MODEL_ID,
    }
