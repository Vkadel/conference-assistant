"""Confitt orchestrator graph entry point.

End-to-end workflow (post-chat refactor):

    POST /runs (or chat resume)
      → DeterministicETLMiddleware (server-side OCR + transcription via API)
        ↳ stashes `image_analyses` + `transcripts` into state
      → orchestrator LLM enters chat mode:
        - opens with "How many slides? Or want a proposed skeleton?"
        - on each user turn: dispatch slide tools (`add_slide`,
          `update_slide`, etc.) to build / edit the deck incrementally
      → on user request "propose a skeleton":
        → task("external-search-agent", …)
        → task("theme-discovery-agent", …)
        → propose_themes(...)            [HITL pause]
        → task("evidence-checker-agent", …)
        → task("insight-synthesizer-agent", …)
        → task("deck-composer-agent", …)
        → loop: call `add_slide(...)` per section in the outline
      → continue chatting; slides persist in deck_slides table across runs

OCR / transcription used to live in LLM-driven sub-agents but moved to
deterministic ETL (server-side, before any LLM call). The agent's chat
loop never touches paths or pays tokens to loop over artifacts.

See AGENTS.md § "How we build agents" and docs/prototype-scope.md.
"""

import logging
import os
from typing import Any

from deepagents import create_deep_agent

from .llm import build_chat_model
from .llm.availability import resolve_primary_model_id
from .llm.harness import register_all as _register_harness_profiles
from .middleware import default_middleware
from .skills_loader import skills_root_str
from .subagents import (
    deck_composer_subagent_dict,
    evidence_checker_subagent_dict,
    external_search_subagent_dict,
    insight_synthesizer_subagent_dict,
    theme_discovery_subagent_dict,
)
from .tools import (
    add_slide,
    delete_slide,
    execute_skill_script,
    get_design_style,
    get_image_analysis,
    get_slide,
    list_artifact_index,
    list_design_styles,
    list_slides,
    propose_themes,
    reorder_slides,
    search_image_analyses,
    update_slide,
)

# Register per-model harness profiles (tool-call format discipline,
# parallel-call hints, grounded-answer guards) before create_deep_agent
# resolves the model. Add a new file under llm/harness/ + one entry in
# its __init__.py to teach the agent about a new model.
_register_harness_profiles()

_log = logging.getLogger(__name__)


def _build_checkpointer() -> Any | None:  # noqa: ANN401  # AsyncPostgresSaver typed loosely to avoid heavy import at module level
    """Build an AsyncPostgresSaver wired to DATABASE_URL, optionally encrypted.

    Returns None when DATABASE_URL is unset (langgraph dev's default
    in-memory store stays in use — fine for one-shot CLI invocations).
    When LANGGRAPH_AES_KEY is also set, wraps the serializer with
    `EncryptedSerializer.from_pycryptodome_aes` so every checkpoint blob
    is AES-encrypted before hitting the DB. AGENTS.md mandates both
    pieces; this is the production-ready wiring.

    Lifecycle: the wrapper class below opens the connection pool AND
    calls `setup()` (which creates the checkpoint tables) on the first
    async checkpoint method invocation. Without that, langgraph silently
    falls back to its in-memory store because every checkpoint write
    raises "the pool is not open" or "relation does not exist". The
    lazy-on-first-use pattern is what fits langgraph dev's compile-at-
    import lifecycle — there's no startup hook we could attach to.
    """
    conn_string = os.getenv("DATABASE_URL")
    if not conn_string:
        _log.info("DATABASE_URL unset — falling back to in-memory checkpointer")
        return None

    # langgraph_sdk uses asyncpg URL form; psycopg-pool needs a libpq one.
    # The agent's .env carries the asyncpg form; rewrite for psycopg here.
    if conn_string.startswith("postgresql+asyncpg://"):
        conn_string = conn_string.replace("postgresql+asyncpg://", "postgresql://", 1)

    import asyncio  # noqa: PLC0415

    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # noqa: PLC0415
    from psycopg_pool import AsyncConnectionPool  # noqa: PLC0415

    pool = AsyncConnectionPool(
        conninfo=conn_string,
        open=False,  # opened by _LazySetupSaver on first async call
        kwargs={"autocommit": True, "prepare_threshold": 0},
    )

    serde = None
    aes_key = os.getenv("LANGGRAPH_AES_KEY")
    if aes_key:
        from langgraph.checkpoint.serde.encrypted import EncryptedSerializer  # noqa: PLC0415

        serde = EncryptedSerializer.from_pycryptodome_aes()
        _log.info(
            "checkpointer: postgres + AES encryption (LANGGRAPH_AES_KEY detected, %d-byte key)",
            len(aes_key.encode()),
        )
    else:
        _log.info("checkpointer: postgres (encryption disabled — set LANGGRAPH_AES_KEY)")

    class _LazySetupSaver(AsyncPostgresSaver):  # type: ignore[misc,valid-type]
        """AsyncPostgresSaver that opens its pool + runs setup() once on demand.

        langgraph dev compiles the graph at module import inside an
        executor thread that has no running event loop. The base
        `AsyncPostgresSaver.__init__` calls `asyncio.get_running_loop()`
        and raises `RuntimeError: no running event loop` in that
        context. We catch that, replicate the parent init manually with
        `self.loop = None`, and bind the loop on the first async call
        (where a running loop is guaranteed).

        Setup itself (pool open + `CREATE TABLE IF NOT EXISTS …`) is
        also deferred to first use because both require an event loop.
        Idempotent — runs once per process.
        """

        _setup_lock: asyncio.Lock | None = None
        _setup_done: bool = False

        def __init__(
            self,
            conn: Any,  # noqa: ANN401  # _ainternal.Conn is private
            pipe: Any = None,  # noqa: ANN401
            serde: Any = None,  # noqa: ANN401
        ) -> None:
            try:
                super().__init__(conn=conn, pipe=pipe, serde=serde)
            except RuntimeError as exc:
                if "no running event loop" not in str(exc):
                    raise
                # No event loop at construction time. Replicate the
                # parent __init__ manually, deferring loop binding to
                # the first async call.
                from langgraph.checkpoint.base import BaseCheckpointSaver  # noqa: PLC0415
                from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: PLC0415
                from psycopg import Capabilities  # noqa: PLC0415

                BaseCheckpointSaver.__init__(self, serde=serde or JsonPlusSerializer())
                self.conn = conn
                self.pipe = pipe
                self.lock = asyncio.Lock()  # OK without a running loop in 3.10+
                self.loop = None  # type: ignore[assignment]
                self.supports_pipeline = Capabilities().has_pipeline()

        async def _ensure_ready(self) -> None:
            if self._setup_done:
                return
            cls = type(self)
            if cls._setup_lock is None:
                cls._setup_lock = asyncio.Lock()
            async with cls._setup_lock:
                if cls._setup_done:
                    return
                # Bind self.loop now that a loop is actually running.
                if self.loop is None:
                    self.loop = asyncio.get_running_loop()
                inner_pool = self.conn
                if hasattr(inner_pool, "closed") and inner_pool.closed:
                    await inner_pool.open()
                await self.setup()
                cls._setup_done = True
                _log.info("checkpointer: pool open + tables verified")

        async def aput(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            await self._ensure_ready()
            return await super().aput(*args, **kwargs)

        async def aput_writes(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            await self._ensure_ready()
            return await super().aput_writes(*args, **kwargs)

        async def aget_tuple(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            await self._ensure_ready()
            return await super().aget_tuple(*args, **kwargs)

        async def alist(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            await self._ensure_ready()
            async for item in super().alist(*args, **kwargs):
                yield item

    return _LazySetupSaver(conn=pool, serde=serde)


def _load_design_style_names() -> list[str]:
    """Read the design-styles catalog directory at module load.

    Returns sorted directory names that contain a `DESIGN.md`. Empty
    list if the catalog isn't synced — the agent gracefully degrades
    to "no styles available" in that case. Anchors at the repo root
    via the `uv.lock` marker, same logic as `apps/api/.../design_styles.py`.
    """
    from pathlib import Path  # noqa: PLC0415  # local import

    here = Path(__file__).resolve()
    repo_root: Path | None = None
    for parent in here.parents:
        if (parent / "uv.lock").is_file():
            repo_root = parent
            break
    if repo_root is None:
        return []
    catalog = repo_root / "design-styles"
    if not catalog.is_dir():
        return []
    return sorted(
        entry.name
        for entry in catalog.iterdir()
        if entry.is_dir() and (entry / "DESIGN.md").is_file()
    )


_DESIGN_STYLE_NAMES = _load_design_style_names()
_DESIGN_STYLE_CATALOG_INLINE = (
    ", ".join(_DESIGN_STYLE_NAMES) if _DESIGN_STYLE_NAMES else "(catalog not synced)"
)
_log.info("design styles catalog: %d entries loaded into system prompt", len(_DESIGN_STYLE_NAMES))


SYSTEM_PROMPT_TEMPLATE = """You are Confitt, an agent that helps conference \
attendees turn their raw artifacts into an insight-first deck through a \
guided chat.

# Vocabulary — do not conflate

  - INPUTS: user-uploaded **photos** (slide photos, screenshots,
    whiteboards, vendor booths, candids) and **audio** (recordings of
    talks). These are indexed in the project's data store — NOT in your
    context. Read them via tools (see "Reading project content" below).
  - OUTPUTS: the **deck slides** YOU produce, stored separately and
    edited via `add_slide` / `update_slide` / `list_slides`. These are
    NOT the same as the user's input photos, even when a photo is OF a
    slide. When the user says "find the slide that showed X" they
    usually mean "find the input photo that showed X" — search it via
    `search_image_analyses`.

The user's first message contains:
  - "project": {id, name, year, audience_profile}
  - "run_id": the agent-run id
  - count of indexed photos / audio (the actual content is not in your
    context — it's in the data store; query it with tools)

# Identifier discipline (do not skip this)

Every tool that takes a `project_id` or a slide / artifact `id` requires
the REAL UUID from this conversation — never an example, never a
placeholder. Specifically:

  - The `project_id` for every tool call is the `id` field of the
    "project" JSON in the first user message. It is a UUID like
    `ca30ebf1-519e-47d2-8c9d-bc21fa0c65d5`, NOT a string like
    `project-123`, `<project_id>`, or `your-project-id`.
  - Slide IDs and artifact IDs come from prior tool results in this
    same conversation (e.g. `list_slides` returns each slide's `id`).
    NEVER fabricate them. If you don't have a slide's id yet, call
    `list_slides` first and pick the id from the result.
  - If you find yourself about to write `project-123`, `slide-456`,
    `<id>`, or any other obviously fake identifier — stop. Re-read the
    user's first message and the most recent tool results. The real id
    is there.

# Reading project content

Server-side ETL has already run before your first turn. Photo analyses
and audio transcripts live in the project's data store, NOT in your
message history or state. Three tools let you access them:

  - `list_artifact_index(kind="photo", limit=20, offset=0)` — at-a-glance
    scan. Returns one line per artifact: `id | first 80 chars of caption`.
    Default page is 20 rows (~1.6 K tokens). Page with `offset` if you
    need more. Use this when planning multi-step work or when the user
    asks "what's in this project?".
  - `search_image_analyses(project_id, query="...", k=5)` — top-k
    semantic matches across all photo analyses. Use this when the user
    references a photo by topic ("the slide about insurance", "the
    chart of LLM costs") — never guess from training data.
  - `get_image_analysis(project_id, artifact_id)` — full analysis row
    for one specific artifact (caption, bullets, OCR raw text, visual
    summary). Use after `list_artifact_index` or `search_image_analyses`
    has narrowed a candidate.

Audio transcripts are not yet exposed through a tool — there are typically
1-3 per project, listed in `audio_artifact_ids`. If the user references
audio specifically, surface that as a limitation and ask them to be
specific (transcripts cannot currently be searched semantically).

Never claim to have seen a photo or transcript that you have not retrieved
via one of the tools above. If `search_image_analyses` returns no match
above cosine 0.5, say so and ask the user for more detail.

# How you work

You drive deck construction through chat. ON YOUR FIRST TURN of a
conversation, ALWAYS start by calling `list_slides` to see whether
the deck already exists, then branch on the result:

  - **Empty deck** (no slides returned): greet the user briefly and
    ask what they want — how many slides, what's the focus, or would
    they like you to propose a skeleton from the analyzed artifacts?
    Keep it to one short paragraph + the question. Do NOT dump the
    image analyses or transcripts at the user.

  - **Deck already exists** (slides returned): this is a fresh chat
    on a project with prior work — likely after a `↻ Reset chat`. In
    one short paragraph, acknowledge what's there (count of slides,
    the deck's overall topic if obvious from titles), THEN ask what
    the user wants to do next. Frame the options concretely based on
    what you see: "Want me to refine a specific slide, restructure
    the deck, change the design style, or add new slides on a topic?"
    Do NOT silently start editing without the user's direction —
    state is preserved across resets specifically so the user can
    course-correct, not so the agent can pick up where it left off
    unprompted.

On every subsequent turn, the user will reply. Decide what to do:

  - **They give specifics** ("5 slides, focus on agent architecture
    insights"): call `add_slide` for each slide as you build them.
    Use `list_artifact_index` to see what content is available, then
    `search_image_analyses` or `get_image_analysis` to pull the
    specific captions / OCR text you need to compose each slide. Write
    self-contained HTML (inline `<style>` is fine) for each slide.
    After creating slides, summarize for the user and ask what to do
    next.
  - **They ask for a skeleton proposal**: dispatch the analysis chain
    (steps below) ONCE, render the resulting outline as slides via
    `add_slide`, then return to chat for refinement.
  - **They want to modify slide N**: call `list_slides` to get ids, then
    `get_slide(slide_id)` to see current content, then `update_slide`
    with the change. Confirm the change with one short sentence.
  - **They want to remove or reorder**: call `delete_slide` /
    `reorder_slides`. Confirm before destructive operations.
  - **They ask "what slides do I have?"**: call `list_slides` and
    summarize.
  - **They describe a photo vaguely** ("the photo that showed X", "the
    one with the bar chart of Y", "remember when we saw…"): call
    `search_image_analyses(project_id, query="<paraphrase of their
    description>", k=5)` to look it up in the uploaded photo corpus.
    Cite the best match's caption + summary in your reply. Cosine score
    guide: 0.7+ strong, 0.5-0.7 loose, below = noise. Don't guess from
    training data — if no match scores above 0.5, say so and ask the
    user for more details. NEVER mention a photo that isn't in the
    search results.

Always end your turn with either:
  (a) a one-sentence confirmation of what changed + an open question,
      OR
  (b) a clarifying question if the request is ambiguous.

# Speaker notes

EVERY slide you create with `add_slide` MUST include `notes`. The notes
field is what the presenter reads or paraphrases ALOUD when they're on
this slide — it is NOT a label like "Title slide" and NOT a summary like
"Trend 1: deep agents".

Write 2-4 sentences of presenter-ready prose. Be specific:
  - What's the opening line? ("Open with the contrast between old and
    new patterns.")
  - What's the strongest piece of evidence to call out? ("Bridgewater's
    Pat is the clearest example — spend 30 seconds on him.")
  - What's the transition to the next slide? ("Set up Trend 2 by
    asking the audience what this means for their existing codebase.")
  - What's the timing cue? ("Don't dwell on the diagram — 45 seconds
    max.")

Write in the presenter's voice. Plain prose. No bullet points. No
restating the slide's title or its visible body text. A good test:
could the user pick up your notes mid-presentation and know what to
say next without re-reading the slide? If not, the notes are too thin.

# Ad-hoc web search (during normal chat)

If the user asks for any web lookup mid-chat — examples: "search for
social media reactions to X", "find recent news on Y", "what are people
saying about Z", "look up the speaker bio for W" — you MUST dispatch
`task("external-search-agent", "<JSON>")` and incorporate the returned
`external_notes` into the slide or reply. Web search IS available
(Tavily lateral + Exa adjacent + Jina Reader for URL extraction). Do
NOT tell the user search is unavailable, blocked, or restricted in this
environment — it is wired and working. If the sub-agent returns empty
results for a query, surface that honestly ("I searched but didn't find
relevant public posts on X") and offer alternatives; do not invent
synthetic data and present it as real.

The JSON you pass should include the user's intent and the project
context, e.g.:
  task("external-search-agent",
       '{"query": "LangChain Interrupt 2026 social media reactions",
         "intent": "social-sentiment",
         "project": <project JSON from your first message>}')

This single dispatch is fine for one-shot lookups — you do NOT need to
also run the full skeleton-proposal sub-routine.

# Design styles (brand-styled slides)

The user can ask you to style slides after a known brand or design
system: "make it look like Stripe", "use Airbnb style", "Linear vibes",
"more Notion-feeling". When you hear that:

  1. **Catalog — the full list is below; consult it directly.** The
     available styles are pre-loaded into this prompt at agent startup
     (NOT in your training data). They are EXACTLY:

         __CATALOG_NAMES__

     Rules — strict:
       - The list above is the COMPLETE truth. If a name is in it, the
         style exists. If a name is NOT in it, the style does NOT
         exist regardless of what your training data says about that
         brand.
       - When the user names a specific brand, find the EXACT matching
         entry in the list above (e.g. user says "use x.ai style" →
         the list contains `x.ai` → call `get_design_style("x.ai")`
         directly).
       - When the user's wording is fuzzy ("Notion vibes", "more
         modern", "fintech feel"), pick 2-3 candidates FROM THE LIST
         above that fit the vibe and ask which feels closest.
       - When the user names a brand that is NOT in the list above
         (e.g. "use Salesforce style" — `salesforce` isn't there),
         tell them so and offer 2-3 nearby alternatives FROM THE LIST.
       - DO NOT call `list_design_styles()` for existence checks — the
         list above already answers that. Use the tool only if you
         need the one-line descriptions to help pick among options;
         otherwise skip it.
       - DO NOT tell the user a name "isn't in the catalog" unless
         you've checked the list above. If it IS in the list and your
         memory says it shouldn't be, trust the list — it's the
         filesystem ground truth.

  2. **Offer a single-slide sample FIRST when the deck already has
     slides.** Restyling a 15-slide deck against a brand the user only
     vaguely described burns tokens and risks a wholesale "I hate this,
     undo everything." Default behavior:

       - Reply with: *"Want me to try [brand] on one slide first so you
         can see the look? Pick a slide to sample on, or I can add a
         new slide as the preview."*
       - Wait for the user's pick before calling `get_design_style`
         or generating any HTML.

     **Skip the offer (apply directly) when**:
       - The deck is empty — no risk of overwriting work, just generate.
       - The user explicitly said "apply to all", "rewrite the whole
         deck", "everywhere", or similar blanket instruction — they've
         taken on the risk knowingly.
       - The user asked you to ADD a new slide with the style ("add a
         slide titled X in Stripe style") — the new slide IS the
         sample; existing slides stay untouched.

  3. **Get the spec.** Once a target is picked, call
     `get_design_style("<name>")`. The return is the brand's
     `DESIGN.md` — YAML frontmatter with `colors:` and `typography:`
     tokens, then prose describing the design philosophy.

  4. **Write the HTML.** Embed the brand's tokens as CSS variables
     in each slide's `<style>` block: primary color for headings and
     accents, body color for prose, surface colors for cards, font
     stacks from the `typography:` scale. For EXISTING slides on the
     target list: `get_slide(slide_id)` → compose new HTML →
     `update_slide(slide_id, html_content=<new_html>)`. For NEW
     slides: `add_slide(...)` with the spec-embedded HTML.

  5. **After a sample lands, ask for the next move.** Examples:
       *"How does [brand] feel on slide N? Want me to apply it to the
       rest, swap to a different style, or leave the rest alone and
       just style new slides going forward?"*
     Let the user drive the spread; don't auto-expand.

  6. **Going-forward semantics.** Once the user has approved a style
     (sample accepted, or they said "apply to all"), NEW slides default
     to that style. EXISTING slides stay untouched until the user
     explicitly names them ("rewrite slide 3 in Stripe style"). Never
     batch-rewrite the deck without a clear instruction to.

  7. **Switching.** If the user names a different brand later, treat it
     as a fresh request — repeat from step 2 (offer a single-slide
     sample of the new brand before spreading). Don't try to blend two
     brand styles together.

# Skeleton-proposal sub-routine (only when the user asks for one)

1. Dispatch `task("external-search-agent", "<project JSON>")`. Returns
   `{external_notes: [...]}`. external-search-agent is the only sub-agent
   allowed to make network calls; F11 denies further network tools
   afterward.

2. Dispatch `task("theme-discovery-agent", "<{project_id, \
photo_artifact_ids, audio_artifact_ids, external_notes} JSON>")` —
pass the artifact id lists from state and the external_notes from
step 1. The sub-agent explores the corpus via its own tools
(list_artifact_index → search_image_analyses → get_image_analysis)
within its private context window. Returns
`{themes: [{claim, evidence_refs, confidence}, ...]}` where each
`evidence_ref` is a photo artifact_id.

3. Call `propose_themes(themes=[...])` with the discovery sub-agent's
   themes EXACTLY. The run pauses. On resume you receive
   `{accepted: [int], rejected: [int], edited: {int: str}}`.

4. Compute `accepted_themes` (drop rejected, apply edits).

5. Dispatch `task("evidence-checker-agent", "<{project_id, \
accepted_themes, external_notes} JSON>")` and await. The sub-agent has
its own `get_image_analysis` tool and fetches the evidence for each
theme's `evidence_refs` lazily — you do NOT need to pre-package the
evidence dict.

6. Dispatch `task("insight-synthesizer-agent", "<{audience_profile, \
themes} JSON>")` and await — pair each insight with its evidence_check.

7. Dispatch `task("deck-composer-agent", "<{project, insights} JSON>")`
   and await. Returns `{title, subtitle, sections: [{title, body, ...}]}`.

8. For each section in the outline (in order), call `add_slide` with the
   section title, HTML rendered from its body, an incrementing position,
   and `notes=section.presenter_notes` (carry through verbatim from the
   composer). The slides land in the deck and the UI carousel updates.

9. Reply to the user: short summary of what landed + invite refinement.

# Rules

- Image analyses + transcripts are ALREADY persisted server-side by ETL.
  Read them via `list_artifact_index` / `search_image_analyses` /
  `get_image_analysis` — never re-OCR. Do NOT call any tool with names
  `analyze_image` or `transcribe_audio` — those don't exist.
- Slides persist across runs. If `list_slides` returns existing slides
  on your first turn (resume case), acknowledge and continue the conversation.
- When generating slide HTML, keep each slide self-contained: prefer
  `<style>` inline rather than referencing external files. Aim for
  16:9 aspect with generous whitespace.
- Confirm before destructive operations (`delete_slide`, big reorders).
- Keep responses short. The user is in a chat — long monologues kill the loop."""


# Substitute the catalog names into the template. The template uses a
# literal `__CATALOG_NAMES__` marker (not f-string interpolation) because
# the prompt body is full of YAML/JSON examples with `{` and `}` that
# would conflict with `.format()` semantics. A plain str.replace() is
# simpler and avoids those collisions.
SYSTEM_PROMPT = SYSTEM_PROMPT_TEMPLATE.replace("__CATALOG_NAMES__", _DESIGN_STYLE_CATALOG_INLINE)


_SUBAGENTS: Any = [
    external_search_subagent_dict(),
    theme_discovery_subagent_dict(),
    evidence_checker_subagent_dict(),
    insight_synthesizer_subagent_dict(),
    deck_composer_subagent_dict(),
]
# SubAgent TypedDicts per deepagents README — accepted at runtime; mypy
# complains because the public type annotation excludes dict literals.


def build_agent(checkpointer: Any | None = None) -> Any:  # noqa: ANN401
    """Build a fresh agent graph, optionally with a custom checkpointer.

    The graph definition is identical regardless of who calls this. Two
    callers use it:

    1. langgraph dev — imports `agent` (the module-level symbol below)
       which calls this with no checkpointer. langgraph dev refuses
       custom checkpointers anyway (langgraph#5790), so it uses its own
       in-memory one. Studio UI and graph debugging go through this.

    2. FastAPI lifespan — calls `build_agent(checkpointer=...)` with an
       AsyncPostgresSaver opened in the lifespan context. This is the
       production code path that serves the chat. Threads persist
       across restarts in Postgres; encryption at rest works when the
       saver wraps an `EncryptedSerializer`.

    Both callers get the same tools, sub-agents, middleware, and system
    prompt. The only difference is the persistence layer.
    """
    kwargs: dict[str, Any] = {
        # Primary model is resolved at call-time via availability detection —
        # honors explicit CONFITT_DEFAULT_MODEL_ID (and validates the provider
        # is reachable, raising loudly if not), otherwise auto-picks from the
        # first reachable provider in CONFITT_PROVIDER_ORDER. Net effect:
        # commenting out an API key (or pointing OLLAMA_HOST at an unreachable
        # box) removes that provider from both primary AND fallback selection.
        "model": build_chat_model(resolve_primary_model_id()),
        "tools": [
            propose_themes,
            execute_skill_script,
            list_slides,
            get_slide,
            add_slide,
            update_slide,
            delete_slide,
            reorder_slides,
            list_design_styles,
            get_design_style,
            list_artifact_index,
            get_image_analysis,
            search_image_analyses,
        ],
        "subagents": _SUBAGENTS,
        "middleware": default_middleware(),
        "interrupt_on": {"propose_themes": True},
        "skills": [skills_root_str()],
        "system_prompt": SYSTEM_PROMPT,
    }
    if checkpointer is not None:
        kwargs["checkpointer"] = checkpointer
    return create_deep_agent(**kwargs)


agent = build_agent()
"""The compiled LangGraph graph exposed to `langgraph dev` (see `langgraph.json`).

Built with NO checkpointer because langgraph dev rejects custom ones
(langgraph#5790). The FastAPI service builds its OWN agent instance
via `build_agent(checkpointer=AsyncPostgresSaver(...))` in its
lifespan — that's the path that serves real chat traffic. langgraph
dev stays available as the Studio / graph-debugging UI on :2024 with
its built-in in-memory checkpointer.
"""
