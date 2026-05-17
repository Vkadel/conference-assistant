"""LLM-judge — second-opinion rubric scoring of agent-proposed themes.

Per `docs/prototype-scope.md` § "Why we are not optimizing Cohen's κ",
the judge is a *diagnostic*, not a primary metric. It writes parallel
labels to `quality_labels` with `source='llm_judge:v0'`; the scoring
page surfaces judge-vs-author disagreements as rubric-ambiguity signal.

Lives in apps/api (not apps/agent) because it's a one-shot Anthropic
call against a single theme — no orchestrator, no sub-agents. Keeps the
agent process focused on the production-run path.
"""

import json
import os
from dataclasses import dataclass
from typing import Any

from .config import get_settings

_JUDGE_PROMPT = """You are an evaluation judge for Confitt. You score a \
single conference-theme claim against a 5-dimension rubric AND give a \
would-use verdict.

INPUT — you will be given:
  - audience_profile: a one-line description of the deck's target audience
  - theme: the candidate claim
  - evidence_refs: the supporting evidence (slide-text snippets, transcript \
quotes, external URLs) the agent gathered

ACTION — score the theme on each rubric dimension from 1 (worst) to 5 (best):

  - non_obvious: Could a non-attendee infer this from a single source?
    1 = "AI is moving fast" generic; 5 = "three independent teams reported \
the same threshold crossing in the corridor track"
  - synthesizing: Does it integrate multiple sources?
    1 = one quote from one slide; 5 = own-notes + recap + speaker tweet \
+ cross-conference echo
  - specific: Names, numbers, mechanisms — not adjectives?
    1 = "models are getting bigger"; 5 = "frontier labs train on >50% \
synthetic tokens"
  - audience_relevant: Matters for the stated audience profile?
    1 = generic industry trend; 5 = explicit consequence for the audience's \
work
  - actionable: Would the audience think or act differently?
    1 = reinforces prior belief; 5 = reframes a held assumption or \
prescribes a near-term move

Then a binary `would_use`: would a thoughtful version of the stated \
audience put this claim in a deck they sent? `would_use: true` only if \
mean rubric score >= 3.5 AND no dimension is below 2.

OUTPUT — respond with ONLY this JSON shape:
{
  "would_use": <bool>,
  "rubric": {
    "non_obvious": <1-5>,
    "synthesizing": <1-5>,
    "specific": <1-5>,
    "audience_relevant": <1-5>,
    "actionable": <1-5>
  },
  "whats_missing": "<one-line, only when would_use=false>"
}

Do NOT add commentary before or after the JSON."""


@dataclass(frozen=True)
class JudgeVerdict:
    """One judge label for one theme."""

    would_use: bool
    rubric: dict[str, int]
    whats_missing: str | None


async def judge_theme(
    audience_profile: str,
    theme_claim: str,
    evidence_refs: list[str],
) -> JudgeVerdict:
    """Call Anthropic to score one theme. Returns a structured verdict.

    Lazy imports — `anthropic` is heavy and only loaded when scoring fires.
    """
    from anthropic import AsyncAnthropic  # noqa: PLC0415

    settings = get_settings()
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        msg = "ANTHROPIC_API_KEY required to run the judge"
        raise RuntimeError(msg)

    # The agent's settings module syncs .env keys into os.environ on import
    # but apps/api may not have done that. Read from settings as fallback.
    _ = settings  # marker; future: pin model id here from a shared config

    client = AsyncAnthropic(api_key=api_key)
    user_payload = json.dumps(
        {
            "audience_profile": audience_profile,
            "theme": theme_claim,
            "evidence_refs": evidence_refs,
        },
        ensure_ascii=False,
    )

    response = await client.messages.create(
        model="claude-haiku-4-5",  # cheap, fast — matches the prototype scope's "small judge"
        max_tokens=512,
        system=_JUDGE_PROMPT,
        messages=[{"role": "user", "content": user_payload}],
    )

    text_parts: list[str] = []
    for block in response.content:
        # Only TextBlock has `.text`; other block types are tool / vision /
        # thinking outputs the judge prompt isn't expected to produce.
        block_text = getattr(block, "text", None)
        if isinstance(block_text, str):
            text_parts.append(block_text)
    raw = "".join(text_parts).strip()
    # Some models wrap JSON in ```json fences; strip if present.
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1] if "```" in raw[3:] else raw[3:]
        if raw.startswith("json\n"):
            raw = raw[len("json\n") :]
        raw = raw.strip().rstrip("`").strip()

    parsed: dict[str, Any] = json.loads(raw)
    would_use = bool(parsed.get("would_use", False))
    rubric_raw = parsed.get("rubric") or {}
    rubric = {k: int(v) for k, v in rubric_raw.items() if isinstance(v, int | float)}
    whats_missing = parsed.get("whats_missing") or None
    return JudgeVerdict(would_use=would_use, rubric=rubric, whats_missing=whats_missing)
