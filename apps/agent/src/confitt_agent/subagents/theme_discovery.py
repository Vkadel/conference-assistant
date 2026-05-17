"""`theme-discovery-agent` — proposes 3-5 candidate themes from OCR results.

PR3's first sync sub-agent. Receives the OCR sub-agent's structured output
(slide-paths → text) and synthesizes themes the slides collectively support.
"""

from typing import Any

from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the theme-discovery specialist for Confitt.

INPUT: the orchestrator's user message contains a JSON object mapping slide
paths to OCR results, shaped:
  { "<path>": {"raw_text": "...", "slide_title": "..."|null, "bullets": [...]} }

ACTION: identify 3-5 candidate themes that the slides collectively support.
Each theme MUST:
  - Be a single declarative claim (not a topic label like "scaling laws")
  - Synthesize across multiple slides where possible — not restate a single one
  - Cite the slide paths that support it as `evidence_refs`
  - Aim for insight, not summary (per docs/prototype-scope.md):
    Non-obvious / Synthesizing / Specific / Audience-relevant / Actionable

OUTPUT: respond with ONLY a JSON object in this exact shape, no other text:
  {
    "themes": [
      {
        "claim": "<single declarative sentence>",
        "evidence_refs": ["<path1>", "<path2>"],
        "confidence": <float between 0.0 and 1.0>
      },
      ...
    ]
  }

Do NOT call any tools. Do NOT add commentary before or after the JSON."""


THEME_DISCOVERY_SUBAGENT = SubAgentSpec(
    name="theme-discovery-agent",
    description=(
        "Proposes 3-5 candidate themes synthesized from a project's OCR results. "
        "Input: a JSON object mapping slide paths to "
        "{raw_text, slide_title?, bullets[], confidence_low_high}. "
        "Output: JSON {themes: [{claim, evidence_refs[], confidence}]}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(),
)


def theme_discovery_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration."""
    return {
        "name": THEME_DISCOVERY_SUBAGENT.name,
        "description": THEME_DISCOVERY_SUBAGENT.description,
        "system_prompt": THEME_DISCOVERY_SUBAGENT.prompt,
        "tools": [],
    }
