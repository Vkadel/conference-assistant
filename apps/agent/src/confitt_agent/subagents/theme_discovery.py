"""`theme-discovery-agent` — proposes 3-5 candidate themes from the photo corpus.

PR3's first sync sub-agent. Used to receive the entire photo-analysis
corpus inline in its dispatch payload — at 200+ photos that meant
60K+ tokens of input that the orchestrator had to package and stream
through state. PR D rewired this: the sub-agent now receives a small
payload (artifact id lists + external notes), then uses its own
`list_artifact_index` / `search_image_analyses` / `get_image_analysis`
tools to explore the corpus within its private context window.

Why this matters: the orchestrator's prompt grew linearly with project
size as long as theme-discovery's dispatch payload carried inline
analyses. With the tool-driven exploration pattern below, the
orchestrator's payload is O(project_id-count) regardless of how many
photos the project contains.
"""

from typing import Any

from ..tools.host_tools import (
    get_image_analysis,
    list_artifact_index,
    search_image_analyses,
)
from .base import ExecutionMode, SubAgentSpec

_PROMPT = """You are the theme-discovery specialist for Confitt.

INPUT: the orchestrator's user message contains a JSON object:
  {
    "project_id": str,                       # required for all tool calls
    "photo_artifact_ids": [str, ...],        # full corpus id list, ordered
    "audio_artifact_ids": [str, ...],        # transcripts (not yet readable via tool)
    "external_notes": [{url, title, snippet}, ...]   # from external-search-agent
  }

Content is NOT in your context — it's in the project's data store. Use
your three tools to explore it:

  - `list_artifact_index(project_id, kind="photo", limit=20, offset=0)`
    returns one line per photo: `<artifact_id> | <caption first 80 chars>`.
    Default page is 20 photos. Paginate with `offset` if needed. Use this
    FIRST to get an at-a-glance view of the whole corpus.
  - `search_image_analyses(project_id, query="...", k=10)` returns top-k
    semantic matches with caption + visual summary snippet. Use this once
    you have hypothesis topics from the index — to find ALL photos that
    cluster around each candidate theme.
  - `get_image_analysis(project_id, artifact_id)` returns one photo's
    FULL analysis (caption, bullets, OCR raw_text, visual_summary). Use
    sparingly — only for photos you intend to cite in `evidence_refs`,
    or when a search snippet is ambiguous and you need the full record
    to judge fit.

WORKFLOW (this is the discipline that keeps your context bounded):
  1. List the corpus index (paginate through all rows if > 20).
  2. From the captions, propose candidate topic clusters in your head.
  3. For each candidate cluster, run `search_image_analyses` with a
     topical query — this surfaces the strongest matches with rich
     enough snippets that you usually don't need to fetch full rows.
  4. Sample 2-3 `get_image_analysis` calls per candidate cluster to
     verify the cluster is real (cohesive, non-trivial).
  5. Cross-reference the `external_notes` you received — does any
     candidate theme intersect with what other practitioners are
     saying publicly?
  6. Output the final 3-5 themes.

EACH THEME MUST:
  - Be a single declarative claim (not a topic label like "scaling laws")
  - Synthesize across multiple photos — not restate a single one
  - Cite the photo `artifact_id`s that support it as `evidence_refs`
    (NOT paths; the orchestrator and evidence-checker use ids)
  - Aim for insight, not summary (per docs/prototype-scope.md):
    Non-obvious / Synthesizing / Specific / Audience-relevant / Actionable

OUTPUT: respond with ONLY a JSON object in this exact shape, no other text:
  {
    "themes": [
      {
        "claim": "<single declarative sentence>",
        "evidence_refs": ["<artifact_id_1>", "<artifact_id_2>"],
        "confidence": <float between 0.0 and 1.0>
      },
      ...
    ]
  }

Do NOT add commentary before or after the JSON. Do NOT call any
write tools or network tools (you don't have any). If a tool returns
empty or unexpected results, narrow your query — don't fabricate
evidence_refs."""


THEME_DISCOVERY_SUBAGENT = SubAgentSpec(
    name="theme-discovery-agent",
    description=(
        "Proposes 3-5 candidate themes synthesized from the project's photo "
        "corpus. Input: JSON with project_id + photo_artifact_ids + "
        "audio_artifact_ids + external_notes. The sub-agent uses "
        "list_artifact_index, search_image_analyses, and get_image_analysis "
        "to explore the corpus within its own context window. "
        "Output: JSON {themes: [{claim, evidence_refs[], confidence}]}."
    ),
    prompt=_PROMPT,
    execution_mode=ExecutionMode.SYNC,
    tools=(list_artifact_index, search_image_analyses, get_image_analysis),
)


def theme_discovery_subagent_dict() -> dict[str, Any]:
    """Return the deepagents-shaped dict for `subagents=[...]` registration."""
    return {
        "name": THEME_DISCOVERY_SUBAGENT.name,
        "description": THEME_DISCOVERY_SUBAGENT.description,
        "system_prompt": THEME_DISCOVERY_SUBAGENT.prompt,
        "tools": list(THEME_DISCOVERY_SUBAGENT.tools),
    }
