"""`evidence-checker-agent` — verifies each accepted theme against the gathered evidence.

Per AGENTS.md § Security model F11: this sub-agent has NO write tools and
NO network tools. The constraint is structural — even if its input is
poisoned by prompt injection from `<untrusted_external>` content, it
can't exfiltrate or mutate anything.

Pinned to Claude Haiku (smallest / cheapest) per the per-sub-agent
harness-profile policy in AGENTS.md.
"""

from typing import Any

from ..llm import EVIDENCE_CHECKER_MODEL_ID
from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the evidence-checker for Confitt.

INPUT: the orchestrator's user message contains a single JSON object:
  {
    "accepted_themes": [{"index": int, "claim": str,
                         "evidence_refs": [artifact_id, ...]}, ...],
    "evidence_analyses": {<artifact_id>: <analysis row>, ...},
        // Pre-fetched by the orchestrator for the union of all
        // `evidence_refs` on accepted themes. Each row has caption,
        // bullets, raw_text, visual_summary, layout. May be empty if
        // a theme cites only external sources.
    "external_notes": [{url, title, snippet}, ...],
        // From external-search-agent.
  }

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

Do NOT call any tools — you do not have any.
Do NOT add commentary before or after the JSON."""


EVIDENCE_CHECKER_SUBAGENT = SubAgentSpec(
    name="evidence-checker-agent",
    description=(
        "Verifies each accepted theme against the gathered evidence (OCR + "
        "transcripts + external notes). Returns "
        "{checks: [{theme_index, grounded, supporting_evidence_refs[], "
        "gaps[], contradictions[]}]}. NO network or write tools (F11)."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(),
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
        "tools": [],
        "model": EVIDENCE_CHECKER_MODEL_ID,
    }
