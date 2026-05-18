# AGENTS.md

Guidance for coding agents (Claude Code, Codex, Cursor, etc.) and humans working in this repo. `CLAUDE.md` is a symlink to this file — keep both in lockstep by editing `AGENTS.md`.

> **Picking up mid-stream?** Read `docs/handoff-2026-05-18.md` (or the
> latest `docs/handoff-*.md`) before this file. It carries the
> session-fresh state — what shipped, what's queued, env state, and
> known workarounds — that goes stale faster than AGENTS.md.

## Orientation

**Confitt** (working name: `conference-assistant`) turns a conference attendee's raw artifacts — slide photos, voice memos, talk videos — plus agent-discovered external coverage into an **insight-first deck** organized around 2–3 themes the audience wouldn't reach from a single talk.

The product wedge is **insight, not summary**. A summary restates what happened; an insight synthesizes across sources and surfaces something non-obvious, specific, audience-relevant, and actionable. See `docs/prototype-scope.md` for the 5-dimension rubric (`Non-obvious / Synthesizing / Specific / Audience-relevant / Actionable`) and the success bar (≥ 2 of 3 themes score mean ≥ 3.5).

We are in **validation-prototype phase** — a walking skeleton on the author's laptop whose only job is to answer: *does the agent extract insightful themes from a real conference corpus?* Everything in this repo should be sized to that question first, production-readiness second.

### Source of truth

| Document | Purpose |
|---|---|
| `docs/prototype-scope.md` | What the 4–6 week prototype must prove and what is deferred. **Read first.** |
| `docs/plan.md` | Full production architecture (LangGraph Cloud, AWS landing zone, security model, observability, data flywheel). The North Star. |
| `docs/data-posture-and-eval.md` | Eval harness, dataset registry, training-grade capture schema. |
| `docs/cost-reduction-roadmap.md` | Year-2+ in-housing candidates and trigger conditions. |

When the prototype and the production plan disagree, the prototype wins for the **build choice** but the production plan wins for the **shape of code** — i.e. write the `S3VfsBackend` interface even if the prototype impl is `LocalVfsBackend`.

## Stack at a glance

- **Frontend** — Next.js 16 (App Router, TS), Tailwind, shadcn/ui, React Query, SSE-based chat.
- **API** — FastAPI (Python **3.13**), SQLAlchemy 2 async, Alembic, Pydantic v2.
- **Agent** — LangChain `deepagents` v0.6+ on **`langgraph dev`** locally (LangGraph Cloud Plus in prod). Sub-agents + `SkillsMiddleware` + `CodeInterpreterMiddleware` (QuickJS) + Modal sandbox (prod only).
- **LLM** — Anthropic direct in prototype; `LLMProvider` abstraction so Bedrock/OpenAI can slot in.
- **Search** — `SearchProvider` abstraction over Tavily (lateral), Exa (adjacent), Jina Reader (URL → markdown), with allowlist + 24h cache.
- **Storage** — Postgres 16 + pgvector (docker-compose in prototype, Aurora in prod). Local filesystem VFS in prototype; S3 prefix-scoped VFS in prod.
- **Observability** — LangSmith tracing on in every environment (free tier locally). PostHog / Sentry / Grafana / OTel are stubbed in prototype, real in prod.
- **Repo** — Monorepo: Nx + pnpm workspaces for TS, `uv` workspace for Python.

## Repository layout (planned)

```
conference-assistant/
├── apps/
│   ├── web/                          Next.js 16 (App Router) + TS
│   ├── api/                          FastAPI + SQLAlchemy + Alembic
│   └── agent/                        deepagents orchestrator + sub-agents + skills
│       ├── src/confitt_agent/
│       │   ├── graph.py              main orchestrator (create_deep_agent)
│       │   ├── llm/provider.py       LLMProvider abstraction
│       │   ├── search/provider.py    SearchProvider abstraction
│       │   ├── vfs/                  LocalVfsBackend (proto) / S3VfsBackend (prod)
│       │   ├── tools/                host-side tools + capability-gated router
│       │   ├── subagents/            dynamically dispatched specialists
│       │   └── memory/               per-user memory client (Postgres + pgvector)
│       └── skills/                   SKILL.md packages (progressive disclosure)
├── packages/
│   ├── shared-types/                 TS types generated from Pydantic
│   ├── ui/                           shared React components
│   └── eslint-config/
├── infra/terraform/                  (production deploy; ignore in prototype)
├── docs/                             plan, prototype-scope, data-posture, cost-reduction
└── docker-compose.yml                postgres:16 + pgvector + langgraph dev
```

Sub-agents currently in scope: `ocr-agent`, `transcribe-agent`, `session-summarizer-agent`, `external-search-agent`, `theme-discovery-agent`, `evidence-checker-agent`, `insight-synthesizer-agent`, `deck-composer-agent`, `deck-export-agent` (HTML only for prototype). See `docs/plan.md` § Sub-agent catalog for the full table.

## Running the prototype (three processes, two terminals)

```bash
docker-compose up                # postgres + pgvector + langgraph dev on :2024
pnpm install && uv sync          # one-time
pnpm --filter web dev            # Next.js on :3000
uv run uvicorn confitt_api.main:app --reload   # FastAPI on :8000
```

`.env` per app (`apps/api/.env`, `apps/agent/.env`, `apps/web/.env.local`) — copy from `.env.example`, fill in **Anthropic + Tavily + Exa + Jina + LangSmith** keys. Never commit `.env`.

Install the git pre-commit hooks once per clone — `gitleaks`, `markdownlint`, end-of-file/whitespace fixers, smart-quote stripping, and the per-app `format`/`lint` dispatcher all run from here:

```bash
brew install pre-commit         # or: uv tool install pre-commit
make hooks                      # installs .git/hooks/pre-commit
make hooks-run                  # one-shot run against every file
```

## Canonical commands

```bash
# Python (uv workspace)
uv sync --all-groups                          # install all deps
uv run --group test pytest                    # all unit tests
uv run --group test pytest apps/agent/tests/unit_tests/test_specific.py
uv run --group lint ruff check .              # lint
uv run --group lint ruff format .             # format
uv run --group lint mypy .                    # types

# TypeScript (pnpm + Nx)
pnpm lint                                     # eslint
pnpm format                                   # prettier
pnpm test                                     # vitest unit
pnpm test:int                                 # integration (network OK)
pnpm typecheck

# Database
uv run alembic upgrade head                   # apply migrations
uv run alembic revision --autogenerate -m "..."   # new migration

# Eval (once the harness lands)
uv run confitt eval run --dataset golden-v0
```

## How we build agents (LangChain / LangGraph conventions)

This section is load-bearing — these patterns appear in every PR that touches `apps/agent`.

### 1. `create_deep_agent` is the only entry point

New agents go through `from deepagents import create_deep_agent`. Do **not** hand-roll a supervisor loop when delegation will do — sub-agents already get free context isolation through the built-in `task` tool.

```python
from deepagents import create_deep_agent
from confitt_agent.subagents import SUBAGENTS
from confitt_agent.middleware import default_middleware

agent = create_deep_agent(
    model="anthropic:claude-opus-4-7",        # pin via llm/provider.py, never literal here
    tools=host_tools(),
    subagents=SUBAGENTS,
    middleware=default_middleware(),
    system_prompt=SYSTEM_PROMPT,
)
```

### 2. Compose behavior through middleware, never by editing the loop

Hook ladder: `before_model` → `wrap_model_call` → `after_model` → `before_tool` → `wrap_tool_call` → `after_tool`. Reach for the ladder before reaching for the prompt.

Adopt by default:

- `SummarizationMiddleware` — long conference threads will blow context otherwise.
- `HumanInTheLoopMiddleware` — wired to `propose_themes`, `confirm_audience_profile`, `flag_illegible_artifact` (the three interrupts).
- `ModelCallLimitMiddleware` — cost guardrail; per-run cap matches the search-budget cap in `docs/prototype-scope.md` (15 Tavily / 8 Exa / 30 Jina extractions).

Wrap every tool with `@wrap_tool_call` to convert exceptions into `ToolMessage(content=f"Error: {e}", tool_call_id=...)` — the agent recovers in-loop instead of crashing the run.

### 3. Sub-agents over supervisor sprawl

Each specialist has its own context window, a **bounded tool whitelist**, an optional pinned harness profile, and a structured return type. Declare `execution_mode: Literal["sync", "async", "either"]` on the base class:

- **Sync** for sub-agents whose result feeds the orchestrator's next decision (`session-summarizer-agent`, `theme-discovery-agent`, `evidence-checker-agent`).
- **Async** for tens-of-seconds to minutes work that parallelizes (`ocr-agent`, `transcribe-agent`, `external-search-agent`).

Three security invariants on sub-agents:

1. `evidence-checker-agent` has **no write or network tools** — F11 capability-gating depends on this. If you find yourself adding one, write a different sub-agent.
1. Sub-agents see the same VFS as the orchestrator but their write whitelist differs — enforce in `tools/router.py`, not in the prompt.
1. Sub-agent dispatch maxes at depth 2 (`max_depth = 2` config). Depth-2 dispatches are always sync.

### 4. Skills are `SKILL.md` directories with frontmatter

Layout: `apps/agent/skills/<skill_name>/SKILL.md` + optional `scripts/`, `references/`. Only the frontmatter (~100 tokens each) loads at startup; the body loads when the agent picks the skill.

```markdown
---
name: cluster-claims
description: Cluster theme-candidate claims into 2-5 groups using HDBSCAN over embeddings. Use when theme-discovery-agent has > 8 candidate claims to consolidate. Returns cluster labels + medoid claim per cluster.
allowed-tools: execute
---

# cluster-claims

[Instructions and content]
```

Rules:

- `description` must be **under 1024 chars** and written like a search query — the agent matches on description alone.
- A SKILL.md file is **under 10 MB**.
- One skill per workflow; don't merge.
- The `description` is the only thing the model sees until it picks the skill, so frame it as "when to use this and what you'll get back."

### 5. Pin model IDs in one config module

All model strings live in `apps/agent/src/confitt_agent/llm/provider.py`. Code outside that module never writes the literal `"anthropic:claude-opus-4-7"`. Follow the rule "always use the latest GA model" — verify against Anthropic's docs at release time rather than memorising.

Sub-agents may pin a smaller/cheaper model (e.g. `evidence-checker-agent` on Haiku, `insight-synthesizer-agent` on Opus) by declaring a v0.6 harness profile.

### 6. Structured output: `ProviderStrategy` over `ToolStrategy` for Claude

Anthropic supports native structured output — use `ProviderStrategy(MyPydantic)`. Reserve `ToolStrategy(MyPydantic)` for models without native support. Saves a tool roundtrip.

### 7. Persistence: `AsyncPostgresSaver`, always with a `thread_id`

```python
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
checkpointer = AsyncPostgresSaver.from_conn_string(DATABASE_URL)
await checkpointer.asetup()                    # once at FastAPI startup
result = await agent.ainvoke(input, config={"configurable": {"thread_id": thread_id}})
```

Without a `thread_id` there is no persistence. Even in the prototype, route every invocation through the same Postgres — we want real run history from day one for replay/eval later.

Once we deploy: wrap the checkpointer in `EncryptedSerializer.from_pycryptodome_aes()` and read `LANGGRAPH_AES_KEY` from Secrets Manager. Checkpoints contain attendee content.

### 8. Streaming: v2 `StreamPart` envelope, multi-mode

```python
async for part in agent.astream(input, config=cfg,
                                 stream_mode=["updates", "messages", "custom"],
                                 version="v2"):
    yield sse(part)                            # {type, ns, data}
```

Sub-agent nodes emit human-readable progress through `get_stream_writer()`:

```python
from langgraph.config import get_stream_writer
writer = get_stream_writer()
writer({"status": "searching Exa for adjacent conferences..."})
```

The Next.js client parses `StreamPart` directly — single parsing path on both sides. The four typed channels match the chat UI's render targets: `messages` → chat bubbles, `tool_calls` → tool-call cards, `subagent_events` (custom) → sub-agent dispatch tree, `custom` → progress strings.

### 9. Defer heavy imports

Cold start matters for serverless deploys and `--reload` cycles. Keep `langchain`, `langgraph`, `deepagents`, `modal`, `boto3` out of module-level imports in FastAPI request handlers — import inside the function. For version checks: `importlib.metadata.version("deepagents")`, not `import deepagents; deepagents.__version__`.

### 10. LangSmith tracing on in every environment

Set in every `.env`:

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=confitt-dev          # or -staging, -prod
```

Auto-trace fires once these are set — no decorators needed for LangChain/LangGraph code. Use `@traceable(run_type="tool", name="…")` on non-LangChain code (e.g. host tools written in plain Python). Pass `thread_id` on every invocation so traces group by user conversation.

Frontend Next.js: set `LANGCHAIN_CALLBACKS_BACKGROUND=false` on Edge/serverless routes; `true` otherwise.

### 11. Search providers go through the abstraction

Never call `tavily`, `exa`, or `jina` directly in a sub-agent — always `SearchProvider.execute()`. Three invariants:

- Every response is wrapped in `<untrusted_external source="search:<provider>:<query_hash>">` before entering the prompt (F4).
- The capability-gated router disables further `web_search` / `fetch_url` / `execute` in any turn that already contains `<untrusted_external>` (F11).
- Every call writes to `search_query_cache` (24h TTL) — replay re-hydrates from the cache row, so a 3-month-old run remains reproducible.

### 12. Evals: build the golden set as we go

Every theme the author scores during validation lands in `quality_labels` with `source = 'expert:vir'`. Target: 20 rows across ≥ 2 conferences by end of prototype phase. The LLM-judge writes its own rows with `source = 'llm_judge:v0'`; we calibrate to Cohen's κ ≥ 0.6 against the expert labels before claiming prototype success.

When the eval harness lands, add a new sub-agent or prompt change without an eval row is a yellow flag — the dataset is the only way to prevent regressions on "feels good." Aim for the LangSmith pattern: start with 10–20 high-quality examples covering common scenarios and edge cases, then grow.

## Security model (the short version)

The agent is **adversary-controllable** — uploaded photos contain text, fetched URLs contain HTML, transcripts contain speech. Treat all of it as prompt-injectable.

Mandatory invariants (full detail in `docs/plan.md` § Security model):

- **Tagged untrusted content.** External fetch + OCR + transcription results wrapped in `<untrusted_external>` before entering the prompt.
- **Capability gating** (F11). Tool router denies `fetch_url` / `web_search` / `execute` / external `write_*` in any turn that contains untrusted content, until the next user-mediated turn.
- **Action-binding interrupts.** Any side-effecting tool (deck export, email send) requires an interrupt for its first occurrence per run.
- **SSRF defense** in `safe_fetch`: pinned-DNS, IP allowlist denying RFC1918 + 169.254/16 + ::1, max 3 redirects, 5 MiB body cap, re-validate destination on every hop.
- **Per-tenant isolation** (production). Postgres RLS is the primary control; ORM filters are redundancy. STS scoping per `{user_id}/{project_id}/` with KMS encryption context.
- **No `eval()`, `exec()`, `pickle`** on user-controlled input. No bare `except:`.

The prototype skips multi-tenant enforcement (single user, single laptop) but **keeps the shape**: write the `<untrusted_external>` wrapper, write the capability-gated router, write the interrupt machinery. Retrofitting these later is painful.

## Code style

Python:

- **Type hints + return types on everything.** Types in signatures, not docstrings.
- **Google-style docstrings.** Single backticks for inline code; American English.
- Use `msg = "..."; raise ValueError(msg)` over inline error strings (ruff rule).
- Avoid mocks where a real fixture (in-memory Postgres, fake LLM) will do — closer to production behavior.
- Lint suppression: prefer inline `# noqa: <rule>  # reason` over `[tool.ruff.lint.per-file-ignores]`.

TypeScript:

- **ESM only.** `.js` extensions in relative imports (`import { x } from "./x.js"`). Named exports, no default exports.
- **No raw `process.env`** outside test files — funnel through a typed config module.
- File naming: `snake_case.ts` for libraries, Next.js conventions for `apps/web/app/**`.
- Tests: `vitest`, `*.test.ts` (unit), `*.int.test.ts` (integration). Type tests in `*.test-d.ts`.
- Typed errors: `throw new Error("...", { cause: { confitt_error_code: "MODEL_AUTHENTICATION" } });`

Both:

- **Preserve public function signatures.** Add new params as keyword-only with defaults: `*, new_param: str = "default"`. Mark experimental features in docstrings.
- **Default to no comments.** Add one only when the WHY is non-obvious (hidden constraint, subtle invariant, workaround). Don't restate WHAT the code does.

## Testing

Mirror the LangChain layout:

```
tests/
├── unit_tests/                   no network, no DB beyond in-memory, fast
└── integration_tests/            real Postgres, real LangGraph, mock LLM OK
```

Conventions:

- Do **not** add `@pytest.mark.asyncio` to async tests — auto-discovery is configured at the workspace level.
- Tests mirror source structure (`apps/agent/src/confitt_agent/subagents/ocr.py` → `apps/agent/tests/unit_tests/subagents/test_ocr.py`).
- A new sub-agent or skill ships with at least one unit test; a new tool ships with at least one integration test that hits the real provider in a recorded fixture.
- Eval is separate from tests — `confitt eval run` writes to `eval_runs`, doesn't gate CI yet (will gate merges once golden-v0 hits 20 rows).

## Commit & PR conventions

Conventional Commits with a Confitt-specific scope vocabulary:

```
feat(agent): add evidence-checker-agent
fix(api): tighten thread_id propagation in /runs/{id}/events
chore(infra): bump pgvector to 0.7
docs(prototype-scope): tighten audience-profile guidance
test(agent): add ocr-cleanup golden cases
refactor(web): collapse interrupt-card variants
```

Scopes: `agent`, `api`, `web`, `infra`, `skills`, `evals`, `docs`, `db`. Lowercase after the colon unless proper noun; backtick named entities.

PR body:

- Start with `Closes #N` if it resolves an issue.
- The body is the summary — no `# Summary` header.
- Don't cite line numbers or full paths; reference symbols by name.
- One PR per layer where possible: scaffolding, DB+migration, agent skeleton, frontend, scoring UI, eval-runner.

## What lives where (decision tree for "where do I put this?")

| You want to… | It goes in… |
|---|---|
| Add a new specialist (does one job, returns a structured result) | `apps/agent/src/confitt_agent/subagents/<name>.py` |
| Add reusable workflow knowledge (a how-to, optionally with helper scripts) | `apps/agent/skills/<skill_name>/SKILL.md` |
| Add a host-side tool the agent calls | `apps/agent/src/confitt_agent/tools/` + register in `router.py` |
| Add a new LLM provider | new impl in `apps/agent/src/confitt_agent/llm/` behind `LLMProvider` |
| Add a new search provider | new impl in `apps/agent/src/confitt_agent/search/` behind `SearchProvider` |
| Add a new event the UI should react to | extend the `custom` stream channel; don't invent a new channel |
| Add a long-running computation (clustering, image-match) | a skill that calls `execute` (sandbox in prod, subprocess in prototype) |
| Change agent behavior across the board | a middleware in `apps/agent/src/confitt_agent/middleware/` |
| Change a prompt | the sub-agent / skill file — never inline in `graph.py` |

If the answer is "I don't know," it usually means the work belongs in a sub-agent or skill, not in the orchestrator.

## Working with this codebase as an agent

A few hints that consistently save tokens and dead-ends:

- **Read `docs/prototype-scope.md` before suggesting infra.** The prototype deliberately skips Modal, S3, Bedrock, WorkOS, AWS — those are correct in prod, wrong in prototype. If a suggestion adds AWS, justify why it can't wait.
- **Don't import LangChain or LangGraph at module level** in code you write — defer.
- **Don't fabricate URLs** for the search providers in examples. Use real conference names from `docs/prototype-scope.md` (NeurIPS, ICML) or `<https://example.com>` placeholders.
- **The `LLMProvider` interface and the model id live in different files.** When changing models, edit `llm/provider.py` only. Hardcoded model strings elsewhere are a bug — fix them.
- **`thread_id` is non-optional** on `ainvoke` / `astream`. If you find code that omits it, that's a real bug worth flagging.
- **When in doubt about whether to add a sub-agent vs a skill**: a skill is "how to do X"; a sub-agent is "go do X and come back with a result." Skills are callable from any agent; sub-agents have their own context window.
- **Don't add detection/rate-limit/abuse infrastructure beyond what the prototype scope calls for.** The cost-cap envelope is in `docs/prototype-scope.md`; staying inside it is enough.

## Open questions to surface (don't silently choose)

If a task forces a decision in one of these, **ask before implementing**:

1. Adding a new LLM provider or model family.
1. Changing the sub-agent dispatch protocol (sync vs async, depth).
1. Anything that touches the security invariants (untrusted-content tagging, capability gating, interrupt enforcement).
1. Changing the eval rubric or the golden-v0 dataset construction.
1. Adding a new top-level package or app to the monorepo.
1. Changing the Postgres schema in a way that touches `feedback_events`, `agent_run_transcripts`, `decision_snapshots`, `quality_labels`, or `conference_corpus` — these tables compound across time and migrations are expensive.

Everything else: read the relevant `docs/*.md` section, make the call, note the rationale in the PR body.
