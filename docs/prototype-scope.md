# Prototype scope

**Companion to `docs/plan.md`.** The plan describes the production-ready system. This document specifies the **walking-skeleton prototype** whose only purpose is to validate one assumption before we invest in the rest: **the agent actually extracts insightful themes — not just chronological summary — from real conference material.**

Everything in this document is sized to that one question. Decisions that conflict with production-doc intent are deliberate: this is throw-away-grade infra that we run on the author's laptop, against a real conference corpus, to learn whether the wedge is real.

## The one question we are answering

> Given ~30+ slide photos, a few talk videos, and agent-discovered external coverage from a single conference the author attended, does the agent propose 2–3 themes that the author judges *insightful* — not merely summary?

Everything else (visual polish, multi-user, observability stack, cost optimization, security hardening) is deferred. If the answer to this question is "no," nothing else matters.

## Definition: insight vs. summary

A **summary** restates what happened: "Day 2 keynote covered scaling laws for foundation models."

An **insight** synthesizes across sources and surfaces something a non-attendee wouldn't conclude from a single talk:

> "The community is converging on synthetic data as the training bottleneck — three independent teams (DeepMind, Mistral, an unnamed Chinese lab in the corridor track) reported >50% of training tokens are now synthetic. The unspoken consequence: existing public evals are being trained on, and the eval rebuild is the next 12-month bottleneck."

An insight has five components, each scored 1–5:

| Dimension | What it measures | 1 | 5 |
|---|---|---|---|
| **Non-obvious** | Could a non-attendee infer this from a single source? | "AI is moving fast" | "Three independent teams reported the same threshold crossing in the corridor track" |
| **Synthesizing** | Does it draw from multiple sources / sessions / external coverage? | One quote from one slide | Owns-notes + recap + speaker tweet + cross-conference echo |
| **Specific** | Numbers, names, mechanisms — not adjectives | "Models are getting bigger" | "Frontier labs are now training on >50% synthetic tokens" |
| **Audience-relevant** | Matters for the deck's stated audience profile | Generic industry trend | "This changes how our eval pipeline should be staffed in Q3" |
| **Actionable or surprising** | Would the audience think or act differently? | Reinforces prior beliefs | Reframes a held assumption |

**Validation rule**: for the test conference, the author scores each proposed theme on each dimension. A theme passes if the mean is ≥ 3.5. **The prototype is judged successful if ≥ 2 of the 3 proposed themes pass.**

Scores land in the `quality_labels` table (already in the plan's schema; `source = 'expert:vir'`). Even though we are not yet running CI evals, this gives us our first ~10 hand-labeled examples toward the golden dataset.

## Corpus

Provided by the author:

```
prototype-corpus/
  conference-<name>-<year>/
    metadata.yaml          # conference name, year, dates, the author's audience for the deck,
                           #   sessions attended (optional; agent infers from photos otherwise)
    photos/                # ~30+ slide photos (.jpg / .heic / .png)
    videos/                # 1–N talk videos (.mp4 / .mov)
```

Discovered by the agent (this is part of what we're validating):

- Recap blogs of the conference (Tavily lateral search).
- Speaker tweets / LinkedIn posts about specific talks (Tavily, filtered to social domains).
- Cross-conference adjacency — "what other 2024–2026 conferences had similar themes?" (Exa).
- For academic conferences: arXiv + OpenAlex bibliographic data.

The author does **not** provide URLs or external context — the agent has to find it. If the search-provider stack fails at that, we'll see it immediately.

## In scope vs. stubbed vs. skipped

| Plan component | Prototype choice | Rationale |
|---|---|---|
| LLM provider | **Anthropic API direct** (Opus 4.7 + Haiku for cheap sub-agents) | Skip Bedrock setup; real keys; real latency. |
| Agent runtime | **`langgraph dev`** (local server, identical SDK) | Free; no Cloud account needed; same surface as production. |
| Sub-agents in scope | `ocr-agent`, `transcribe-agent`, `session-summarizer-agent`, `external-search-agent`, `theme-discovery-agent`, `evidence-checker-agent`, `insight-synthesizer-agent`, `deck-composer-agent`, `deck-export-agent` (.html only) | The minimum chain to produce a deck. |
| Sub-agents stubbed/skipped | `influencer-finder-agent` (search-filtered slice is good enough), `asset-matcher-agent` (no image inlining for v1 deck), `design-agent` (single hardcoded style), `template-ingest-agent` (no template upload), `deck-export-agent` for .pptx (`.html` only) | None of these affect insight quality. |
| Search providers | **Real Tavily + Exa + Jina** with `.env` keys | Core to the validation. If search returns garbage, themes will be garbage. |
| OCR | **Tesseract local** via `pytesseract` | Textract requires AWS; Tesseract is good enough to test whether agent reasoning works over slide text. Real OCR quality is a Phase-1 problem. |
| Transcription | **`faster-whisper` local** (CPU OK for short clips; GPU optional) | Same logic. Skip Transcribe + AWS account. |
| Video handling | `ffmpeg` extracts audio for transcription + samples keyframes every 10s; OCR runs on keyframes only when perceptual hash changes significantly | Cheap; keeps OCR volume sane. |
| Sandbox | **Local Python subprocess** (no Modal) | Prototype isn't multi-tenant; security model irrelevant on one laptop. |
| Code execution | **Direct Python** for skill scripts (`cluster-claims`, etc.); no QuickJS layer | Prototype doesn't need the security/cost separation. |
| DB | **Postgres 16 + pgvector** via single `docker-compose.yml` container | Run one Alembic migration with just the tables actually used at runtime. |
| VFS | **Local filesystem** under `./vfs/{user_id}/{project_id}/` | Same interface as the planned `S3VfsBackend`. |
| Auth | **Hardcoded `user_id = "dev-user"`** in API middleware | WorkOS deferred. |
| Frontend | **Next.js chat UI with SSE** | Yes — the chat / interrupt / theme-confirmation UX is part of what we're validating. |
| Upload | Drag-drop in the chat UI, **or** point the API at a local directory path (`/api/projects/{id}/ingest_local_path`) — whichever is faster | Local-path option lets the author skip drag-drop friction for the first run. |
| Email (interrupt fallback) | **Print to console** | The "we email you when the agent needs input" UX is real, but a log line proves the wiring; visual fidelity isn't being validated. |
| Long-term memory | **Postgres + pgvector**, real `memory_read`/`memory_write` | Same code path as production. We want to start accumulating real preferences from session one. |
| `feedback_events` + `decision_snapshots` + `quality_labels` | **Written** even though no automated consumer reads them yet | Cheap to leave on; gives us real data for the first eval set. |
| `agent_run_transcripts` | **Written** to local Postgres | Same reasoning — we want real run history from the first run for replay/eval later. |
| `outcome_signals` + nightly attribution job | **Skipped** for prototype | Author is the only "user"; lagged outcomes don't exist yet. |
| `conference_corpus` rollups | **Skipped** for prototype | Needs k≥5 users; not meaningful for one author. |
| **LLM-judge for theme-quality** | **Real** | Calibrated against the author's rubric scores; runs after every agent run alongside the manual scoring page. Closes the loop from "subjective vibe" to "measurable, comparable." |
| **`golden-v0` dataset** | **Built incrementally as a deliverable** | Every theme the author scores becomes a row. Target: 20 rows by end of validation phase, drawn from at least 2 distinct conferences. This is the first asset that compounds beyond the prototype. |
| LangSmith integration | **On**, free tier | Useful for trace debugging during prototype iteration. |
| PostHog / Sentry / OTel / Grafana | **All stubbed** | Stdout + LangSmith are sufficient observability for a one-laptop prototype. |
| Secrets | **`.env` per app** + `.env.example` + gitleaks pre-commit + `.gitignore` | Per the secrets decision; no vault. |
| Replay harness | **Skipped** for prototype | Cheap to add later once we have real transcripts. |
| Eval harness | **Manual scoring** by the author into `quality_labels` after each run | Automated eval needs golden dataset that doesn't exist yet. |
| Capability gating / `<untrusted_external>` | **Implemented** (it's a small amount of code and we want to test the pattern) | Easier than retrofitting later. |
| Per-org quotas, GDPR-delete, RLS, KMS, IAM | **Skipped** | Single laptop; single user; no multi-tenant story to enforce. |

## Runtime topology

Fully local — no LangGraph Cloud, no AWS, no managed services. The whole stack runs on one laptop.

```
docker-compose up      # postgres:16 + pgvector + LangGraph OSS server on :2024
pnpm dev:web           # Next.js on :3000
uv run uvicorn         # FastAPI on :8000 (API + SSE proxy)
```

Three processes. Two terminals. One browser tab. That's the entire prototype runtime. Anthropic + Tavily + Exa + Jina are reached over the public internet from the API/agent processes using `.env` keys; no other network dependencies.

## The validation session — what the author actually does

1. **Setup** (one-time): `git clone`, copy `.env.example` files to `.env`, fill in Anthropic + Tavily + Exa + Jina keys, `docker-compose up`, `pnpm install`, `uv sync`, run Alembic migration, `pnpm dev:web` + `uv run uvicorn` + `uv run langgraph dev`.
2. **Prepare corpus** (one-time per conference): drop the conference folder into `./prototype-corpus/`. Fill `metadata.yaml` with conference name + year + dates + audience profile.
3. **Run**: open `localhost:3000`. Click "New project." Paste the corpus directory path or drag-drop the photos + videos. Set the audience profile (e.g. "engineering leads at a mid-stage AI startup").
4. **Watch the agent work**: stream of sub-agent dispatch events in chat — OCR progress, transcription progress, external search ("found 7 recap posts about NeurIPS 2025"), theme clustering. Author makes a coffee.
5. **Theme-confirmation interrupt**: chat shows 3–5 candidate themes with evidence references inline. Author accepts/rejects/edits.
6. **Deck render**: agent produces `.html`; chat shows a download link; author opens it.
7. **Score** (manual): a `/admin/score-themes/[run_id]` page presents each proposed theme (accepted or not) against the 5-dimension rubric; author scores each. Scores write to `quality_labels` with `source = 'expert:vir'`.
8. **LLM-judge runs in the background** on the same themes; its per-dimension scores write to `quality_labels` with `source = 'llm_judge:v0'`. Side-by-side comparison view on the same page surfaces disagreements — these are the most valuable data points for refining the judge prompt.

Expected wall-clock: ~5–10 min from "drop folder" to "themes proposed" (mostly bounded by OCR + transcription + external search). ~2–5 min from "themes accepted" to "deck ready." Manual scoring of 3–5 themes takes the author ~3 min.

## Success / failure criteria

**Per-run success**: ≥ 2 of 3 proposed themes score mean ≥ 3.5 on the author's manual rubric. Author can articulate at least one of those themes as something they would actually put in the deck.

**Validation-prototype success** (the 4–6-week deliverable as a whole, not any single run): three things land together —
1. Per-run success on **at least two** distinct real conferences (i.e. the agent is not over-fit to one author + one event).
2. **`golden-v0` dataset is real**: ≥ 20 hand-scored theme rows in `quality_labels` across the two conferences, with both passing and failing examples.
3. **LLM-judge agreement**: an LLM-judge prompt that, against the 20 golden rows, achieves Cohen's κ ≥ 0.6 vs. the author's labels per dimension. This is what makes the eval loop self-sustaining beyond the prototype — we can score new themes without burning author hours every time.

If all three land, we have proof-of-concept for both the product (themes are insightful) and the eval moat (we can measure insight at scale).

**Soft failure (interesting)**: Themes are coherent but score 2.5–3.5 — feels like good summary, not insight. Indicates the orchestration works but the prompts / theme-discovery sub-agent need iteration. Iterate, don't abandon.

**LLM-judge soft failure**: Themes score well on the rubric but the LLM-judge cannot agree with the author (κ < 0.4). Indicates the rubric is in the author's head, not in writing — refine the rubric language and the judge prompt together.

**Hard failure**: Themes are incoherent, contradictory, ungrounded in the evidence, or the pipeline crashes. Indicates a structural problem — sub-agent boundaries are wrong, evidence-checker isn't doing its job, or context is exploding. Re-architect before continuing.

## What we will learn — and what we will not

**Will learn**:
- Whether the multi-source synthesis approach (own-photos + own-audio + external-recap + speaker-social) actually produces insight.
- Whether sub-agent orchestration runs cleanly at the size of one real conference.
- Whether Tavily + Exa + Jina return useful conference signal (concrete examples; not generic noise).
- Whether the theme-confirmation interrupt UX feels natural in chat.
- Whether the `decision_snapshots.candidates` field captures useful counterfactuals (themes the agent generated but the user rejected — gold for the eval set later).
- Concrete cost-per-deck for one run (Anthropic + search + Whisper compute).

**Will not learn**:
- Whether the multi-tenant + security model holds (single user, single laptop).
- Whether the production deployment story works (no AWS yet).
- Whether the data flywheel produces useful aggregate patterns (needs many users).
- Whether the design/template system is differentiating (single hardcoded style).
- Whether the resumable-via-email UX is real (single session; tab stays open).

These are deferred to later phases. They are not load-bearing on the insight-quality question.

## Open decisions before scaffolding

1. **Video keyframe sampling rate**: every 10s default; OCR only when perceptual hash changes by > 8 bits. Acceptable?
2. **External search budget per run**: hard cap of 15 Tavily + 8 Exa + 30 Jina-extraction calls per run for the prototype. Anything higher feels like a real bug, not a prompt fix.
3. **Theme-discovery clustering**: scikit-learn HDBSCAN over embeddings as the first impl. Falls back to LLM-only clustering if HDBSCAN produces < 2 clusters. Acceptable?
4. **Whisper model size**: `large-v3` (high quality, slow on CPU) vs. `distil-large-v3` (3× faster, slight quality drop). Default to `distil-large-v3` for prototype iteration speed; flip to `large-v3` when scoring the final pass.
5. **Conference metadata.yaml fields**: minimum is `name`, `year`, `dates`, `audience_profile`. Optional: `sessions_attended[]`, `glossary[]`, `prior_decks[]`. Suggest minimum for now.
6. **Where does the scoring UI live**: a tiny route in the Next.js app (`/admin/score-themes/[run_id]`) vs. a Python `confitt score` CLI. Suggest Next.js route — the user is already in the browser after the run.

## Next steps (post-spec-approval)

1. Scaffold the monorepo: Nx + pnpm + uv + Python 3.13 + Next.js + FastAPI + LangGraph OSS local setup. Single `docker-compose.yml` brings up Postgres + pgvector + the LangGraph OSS server (fully local; no LangGraph Cloud).
2. Write Alembic migration `0001_prototype.sql` with the minimum table set actually used at runtime: `projects`, `artifacts`, `agent_runs`, `interrupts`, `themes`, `decks`, `user_memories`, `quality_labels`, `agent_run_transcripts`, `decision_snapshots`, `feedback_events`. Defer the rest.
3. Implement the orchestrator skeleton + the seven sub-agents listed in scope, each as small files calling Anthropic + the search providers.
4. Wire the Next.js chat UI with SSE + interrupt cards + the deck preview + the scoring page.
5. Build the LLM-judge: a single prompt that takes `(project_state, theme, evidence_refs)` and returns per-dimension scores. Calibrate against the author's first 10 scored themes; iterate the judge prompt until κ ≥ 0.6.
6. Author runs against **conference #1**. Iterate prompts + sub-agent boundaries until per-run success criterion is hit on conference #1.
7. Author runs against **conference #2** (different field / different audience). Confirms the agent generalizes, not over-fits.
8. Once both runs pass and `golden-v0` has ≥ 20 rows, write the LLM-judge calibration report and the first eval-runner CLI invocation. Validation-prototype success criterion satisfied.

The expected delivery shape: **one PR per layer** (scaffolding, DB + migration, agent skeleton + sub-agents, frontend, scoring UI, LLM-judge + eval-runner) so each is reviewable in isolation. Total: ~6–8 PRs to get from empty repo to validation-prototype success.
