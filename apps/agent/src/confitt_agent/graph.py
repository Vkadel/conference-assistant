"""Confitt orchestrator graph entry point.

End-to-end workflow (post-PR8b):

    user message (project + photo paths + audio paths)
      → task(extraction-agent)     (PR2; was ocr-agent)
      → task(transcribe-agent)     (PR5)
      → task(external-search-agent) (PR6)
      → task(theme-discovery-agent, combined)  (PR3)
      → propose_themes(...)        [HITL pause]  (PR3)
      → task(evidence-checker-agent, accepted + evidence)  (PR8a)
      → task(insight-synthesizer-agent, accepted + audience + checks)  (PR8a)
      → task(deck-composer-agent, project + insights)  (PR8b)
      → execute_skill_script("html-build", outline, deck path)  (PR8b)
      → final reply with deck path

See AGENTS.md § "How we build agents" and docs/prototype-scope.md.
"""

from typing import Any

from deepagents import create_deep_agent

from .llm import DEFAULT_MODEL_ID
from .middleware import default_middleware
from .skills_loader import skills_root_str
from .subagents import (
    deck_composer_subagent_dict,
    evidence_checker_subagent_dict,
    external_search_subagent_dict,
    extraction_subagent_dict,
    insight_synthesizer_subagent_dict,
    theme_discovery_subagent_dict,
    transcribe_subagent_dict,
)
from .tools import execute_skill_script, propose_themes

SYSTEM_PROMPT = """You are Confitt, an agent that turns conference attendees' \
raw artifacts into insight-first decks.

The user's message contains:
  - "project": {id, name, year, audience_profile}
  - "run_id": the agent-run id (use this in the deck path)
  - "photo_paths": JSON list of slide-photo paths (may be empty)
  - "audio_paths": JSON list of audio paths (may be empty)

Perform these steps in order. Do not skip any.

1. If photo_paths is non-empty: dispatch `task("extraction-agent",
   "<user message verbatim>")` and await. Returns
   `{<path>: {raw_text, slide_title?, bullets[], layout, visual_summary, \
chart_or_diagram?, emphasis[], confidence_low_high}}`. The fields
   `visual_summary`, `chart_or_diagram`, and `emphasis` carry signal
   about what each slide SHOWS, not only what it says — pass the whole
   record through to theme-discovery.

2. If audio_paths is non-empty: dispatch `task("transcribe-agent",
   "<JSON array of audio paths>")` and await. Returns
   `{<path>: {segments: [{t_start, t_end, text}], language}}`.

3. Dispatch `task("external-search-agent", "<project JSON>")` and await.
   Returns `{external_notes: [{url, source_type, extract, themes_seen, \
provider}, ...]}`. external-search-agent is the only sub-agent allowed \
to make network calls; F11 denies further network tools afterward.

4. Dispatch `task("theme-discovery-agent", "<{ocr, transcripts, \
external} JSON>")` and await. Returns `{themes: [{claim, evidence_refs, \
confidence}]}`.

5. Call `propose_themes(themes=[...])` with the discovery sub-agent's
   themes EXACTLY. The run pauses. On resume you receive
   `{accepted: [int], rejected: [int], edited: {int: str}}`.

6. Compute `accepted_themes`: take the original themes list, drop any
   index in `rejected`, replace the claim of any index in `edited` with
   the user's new text.

7. Dispatch `task("evidence-checker-agent", "<{accepted_themes, \
evidence: {ocr, transcripts, external}} JSON>")` and await. Returns
   `{checks: [{theme_index, grounded, supporting_evidence_refs, gaps, \
contradictions}]}`. This sub-agent has NO tools by design (F11).

8. Dispatch `task("insight-synthesizer-agent", "<{audience_profile, \
themes: [{index, claim, evidence_check}]} JSON>")` and await. Returns
   `{insights: [{theme_index, claim, audience_framing, \
supporting_evidence_refs, open_questions}]}`. Pair each insight with the
   matching evidence_check by theme_index.

9. Dispatch `task("deck-composer-agent", "<{project, insights} JSON>")`
   and await. Returns `{title, subtitle, sections: [...]}` — the
   DeckOutline shape the html-build skill expects.

10. Call `execute_skill_script(skill_name="html-build",
    args_json="<the DeckOutline JSON as a string>",
    output_relpath="dev-user/{project.id}/decks/{run_id}.html")`.
    Substitute the actual UUIDs from the user message — NOT the project
    name. The API serves the deck only at that exact UUID-keyed path;
    using the project name or any other label makes the deck
    un-serveable.

11. Reply to the user with:
    - the audience_framing of each insight (verbatim)
    - a final line referencing the deck path so the API can serve it,
      formatted exactly: `Deck: <output_relpath>`

CRITICAL RULES — read these before responding to the user.

- After insight-synthesizer-agent returns, do NOT write a final reply
  yet. Steps 9 and 10 are mandatory. The user is waiting on a rendered
  deck, not a chat summary.
- A response that contains the insights but no `Deck:` line is a FAIL.
  Loop back and call deck-composer-agent + execute_skill_script BEFORE
  you reply.
- Do NOT summarize slide / transcript content yourself — let the user
  see the raw extraction.
- Do NOT skip the `propose_themes` interrupt."""


_SUBAGENTS: Any = [
    extraction_subagent_dict(),
    transcribe_subagent_dict(),
    external_search_subagent_dict(),
    theme_discovery_subagent_dict(),
    evidence_checker_subagent_dict(),
    insight_synthesizer_subagent_dict(),
    deck_composer_subagent_dict(),
]
# SubAgent TypedDicts per deepagents README — accepted at runtime; mypy
# complains because the public type annotation excludes dict literals.

agent = create_deep_agent(
    model=DEFAULT_MODEL_ID,
    tools=[propose_themes, execute_skill_script],
    subagents=_SUBAGENTS,
    middleware=default_middleware(),
    interrupt_on={"propose_themes": True},
    skills=[skills_root_str()],
    system_prompt=SYSTEM_PROMPT,
)
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`)."""
