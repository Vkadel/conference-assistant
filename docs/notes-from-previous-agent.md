# Notes from the previous agent

Picking up this repo? You're inheriting it from another agent. Manual
testing by the author (Virginia) will surface issues she wants
resolved — your job is reactive triage + fixes. This note is the
quickest way to get useful in your first hour.

## Start here — there's a live blocker

**Issue #38: `BadRequestError` after `external-search-agent` returns its
tool payload.** Surfaced in Virginia's manual testing on 2026-05-18.
Hard-stops any agent run that gets past Phase 2 search. The good news
is the search-agent now actually calls Tavily and returns real results
(5 Interrupt-2026 recap URLs, ~12 KB of JSON); the bad news is Anthropic
rejects the orchestrator's next call. The issue body has ranked
hypotheses, a SQL query to pull the right transcript rows, and ranked
fixes. **Diagnose before patching** — the hypothesis ranking depends on
what was actually sent to Anthropic at the moment of failure.

Companion: **#37 (LangSmith tracing)** — flipping `LANGSMITH_TRACING=true`
in both `.env` files is a one-minute change that makes #38 dramatically
easier to debug because you'll see the exact Anthropic request and
response in LangSmith. Recommend doing that before opening #38.

## Before you do anything

Read these in order:

1. `docs/handoff-2026-05-18.md` — current state, what just shipped,
   env, fixtures, what NOT to touch
2. `AGENTS.md` — repo conventions; load-bearing for every PR
3. `docs/prototype-scope.md` — what the prototype must prove
   (validation, not production)
4. `gh issue list` — open issues, prioritized P1/P2/P3

## How Virginia likes to work

- **Scope before execute** on anything non-trivial. Say what you'd do;
  ask before doing. Two-line scope + ask is enough.
- **Don't merge without explicit permission.** Open PRs, leave them for
  review. She'll say "merge" when ready.
- **Surface trade-offs honestly** in your scope. "Here are the two
  options; I'd pick A because X." Don't hide ambiguity.
- **Commit incrementally per logical chunk** so she can revert slices.
  Squash-merge at PR time.
- **Stop on signs of trouble.** If you hit a foundational issue
  mid-task (like a framework version conflict), pause and check in
  rather than barreling through unsupervised. The previous agent did
  this with Tailwind v3→v4 and it was the right call.
- **No defensive code, no comments restating WHAT.** Comments only when
  the WHY is non-obvious. See AGENTS.md § Code style.

## How to test

Three commands cover most of what you'll need:

```bash
# 125 unit tests, ~1s, free
uv run --group test pytest apps/agent/tests/unit_tests apps/api/tests/unit_tests

# 4 Playwright specs, ~27s, ~$0.08
pnpm --filter web test:e2e

# full single-shot agent run, ~5min, ~$0.50 — opt-in
pnpm --filter web test:e2e:agent
```

Don't run the `:agent` suite casually — it costs real money. Run it
when you've changed the agent path or the orchestrator prompt.

## Hot areas where bugs were just fixed (be careful if you touch these)

Four real production bugs landed in the session before this note. If
Virginia reports something weird in the agent flow, check these first:

1. **`_normalize_event` / `_detect_interrupt`** in
   `apps/api/src/confitt_api/routes/projects.py` — coerces langgraph
   `StreamPart` objects to dicts so `__interrupt__` is detectable.
   **Don't revert.**
2. **`_interrupt_kind` + `_extract_themes_from_interrupt`** handle both
   `value.tool_call` AND `value.action_requests[]` shapes (deepagents
   v0.6 emits the latter).
3. **`_translate_resume_response`** maps legacy
   `{accepted, rejected, edited}` to deepagents-native
   `{decisions: [...]}`.
4. **Orchestrator user-message in `stream_run_events`** includes
   `project.id` + `run_id`. Without these, the deck file lands at the
   wrong path and `GET /deck` 404s.

## Things NOT to do

- **Don't drop `langgraph dev --allow-blocking`** without first
  wrapping `LocalVfsBackend.read_bytes` in `asyncio.to_thread`. Photo
  extraction will explode otherwise. See issue #26.
- **Don't change the orchestrator prompt in
  `apps/agent/src/confitt_agent/graph.py` blindly.** The CRITICAL
  RULES block is load-bearing — earlier versions caused the model to
  skip steps 9-10 (deck render). Re-run
  `pnpm --filter web test:e2e:agent` after any prompt change.
- **Don't rewrite the single-shot orchestrator** before the three-graph
  split (issue #21). It'll be dismantled anyway.
- **Don't merge to main on your own.** Open PRs. Even for one-line
  fixes.
- **Don't add `--no-verify` or skip pre-commit hooks.** If something
  fails, fix the root cause.

## What's queued (don't push this at Virginia)

- **P1**: #19 Phase 2 backend, #20 Phase 3 wiring, #21 three-graph
  split — the path to full pipeline
- **P2**: #22, #23, #24 — UI for Phase 2 + 3
- **P3**: #25 (InterruptCard payload), #26 (VFS async), #27
  (run.status), #28 (DELETE project), #29 (external-search prompt),
  #33 (Tailwind v4 → reopens #31)

Two `good first issue` items if you want to warm up: **#25** and
**#28**, both ~1 hour. But Virginia said the next agent will be
reactive — her manual testing dictates priority. Listen to what she
finds; don't push the queue at her.

## When you commit

Conventional Commits with the project's scope vocabulary (`agent`,
`api`, `web`, `infra`, `skills`, `evals`, `docs`, `db`). Sign each
commit with:

```
Co-Authored-By: <your-model-id> <noreply@anthropic.com>
```

Good luck.
