# Confitt

**A chat-driven agent that turns conference photos, audio, and external coverage into an insight-first slide deck.**

You drop slide photos and talk recordings into a project. The agent OCRs each photo, transcribes each talk, gathers external coverage of the conference (via web search), and walks you through deck composition in chat — proposing themes, accepting your edits, building slides one at a time. Slides render in the right pane as the agent writes them.

> **Status: research prototype, BYOK.** Single-user, runs on your laptop (or in a pod). Anthropic-first by default; OpenAI / Google / Bedrock / Ollama swap-in is one env var + one extras-install. See [docs/prototype-scope.md](docs/prototype-scope.md) for what this prototype is and isn't trying to prove.

---

## Architecture at a glance

Three local processes plus Postgres:

```
┌─────────────┐   SSE / REST    ┌──────────────┐   HTTP    ┌──────────────────┐
│  Next.js    │ ◀────────────── │  FastAPI     │ ◀──────── │ langgraph dev    │
│  (apps/web) │ ─── HTTP ─────▶ │  (apps/api)  │ ────────▶ │ (apps/agent)     │
│  :3000      │                 │  :8000       │           │ :2024            │
└─────────────┘                 └──────┬───────┘           └────────┬─────────┘
                                       │                            │
                                       ▼                            ▼
                                ┌──────────────┐            ┌──────────────┐
                                │ Postgres 16  │            │  Anthropic   │
                                │ + pgvector   │            │  (default)   │
                                └──────────────┘            │  + fallbacks │
                                                            └──────────────┘
```

- **Frontend** (`apps/web`) — Next.js 16 / Tailwind / shadcn. Chat pane + slide grid + photo uploader.
- **API** (`apps/api`) — FastAPI + SQLAlchemy + Alembic. Owns Postgres, the VFS (filesystem store for uploads + slides), Claude vision OCR, and local Whisper transcription.
- **Agent** (`apps/agent`) — `langgraph dev` running a [deepagents](https://github.com/langchain-ai/deepagents) orchestrator with sub-agents for external search, theme discovery, evidence checking, insight synthesis, and deck composition.

Full architecture in [`docs/plan.md`](docs/plan.md). Coding conventions + agent-specific contracts in [`AGENTS.md`](AGENTS.md) (load-bearing for every PR).

---

## Prerequisites

| Tool | Version | Install |
|---|---|---|
| Python | 3.13 | <https://www.python.org/downloads/> or `uv python install 3.13` |
| uv | 0.5+ | `pip install uv` or `brew install uv` |
| pnpm | 9+ | `corepack enable && corepack prepare pnpm@latest --activate` |
| Node | 20+ | (bundled with pnpm/corepack on most systems) |
| Docker | 24+ | for Postgres via docker-compose |
| ffmpeg | any recent | `brew install ffmpeg` (macOS) / `apt install ffmpeg` (Linux) — used for video → audio extraction |

First-run also downloads a ~1.5 GB Whisper model from Hugging Face (`distil-large-v3`) the first time you upload audio. Cached for subsequent runs.

---

## Quick start

```bash
# 1. Clone + install
git clone https://github.com/Vkadel/conference-assistant.git && cd conference-assistant
pnpm install                       # frontend deps
uv sync --all-groups               # python deps (API + agent)

# 2. Copy env templates + fill in at least ANTHROPIC_API_KEY
cp apps/api/.env.example   apps/api/.env
cp apps/agent/.env.example apps/agent/.env
cp apps/web/.env.local.example apps/web/.env.local
$EDITOR apps/api/.env apps/agent/.env   # set ANTHROPIC_API_KEY

# 3. Postgres + design-style catalog + embedding model
docker-compose up -d               # postgres + pgvector on :5432
make sync-design-styles            # one-time: ~2 MB of brand specs into ./design-styles/
make sync-embedding-model          # one-time: ~420 MB bge-base into ./models/
cd apps/api && uv run alembic upgrade head && cd ../..

# 4. Three terminals
make dev-api      # FastAPI on :8000
make dev-agent    # langgraph dev on :2024 (LangSmith opens in browser)
make dev-web      # Next.js on :3000
# ... or run them in the background: `make dev-up` / `make dev-down`

# 5. Open http://localhost:3000 and create a project
```

---

## Bring Your Own Key (BYOK)

Confitt requires **one** API key to function: **Anthropic**. Everything else is optional and gracefully degrades.

| Key | Where | Required? | What it powers |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | both `apps/api/.env` + `apps/agent/.env` | **Yes** | Image OCR, agent orchestrator, sub-agents, judge. Without this, image upload returns 500 and the agent can't run. |
| `OPENAI_API_KEY` | `apps/agent/.env` | optional | LLM fallback (`ModelFallbackMiddleware` retries here when Anthropic 429s / outages). Skipped silently if unset. |
| `GOOGLE_API_KEY` | `apps/agent/.env` | optional | Same — Gemini fallback. |
| `TAVILY_API_KEY` | `apps/agent/.env` | optional | Lateral web search in `external-search-agent`. Free tier: 1000 req/mo at <https://tavily.com>. Without it, the sub-agent surfaces fewer external themes. |
| `EXA_API_KEY` | `apps/agent/.env` | optional | Semantic / adjacent search. Free tier at <https://exa.ai>. |
| `JINA_API_KEY` | `apps/agent/.env` | optional | URL → Markdown extraction. Free tier at <https://jina.ai/reader>. |
| `LANGSMITH_API_KEY` | `apps/agent/.env` | optional | Tracing UI (very useful for debugging the agent's tool calls). Free tier covers ~5k traces/mo. |
| `YOUTUBE_API_KEY` | `apps/api/.env` | optional | Enriches YouTube-sourced video artifacts with title/channel/duration. Audio download (yt-dlp) works without it. |
| `LANGGRAPH_AES_KEY` | both `apps/api/.env` + `apps/agent/.env` | optional | At-rest encryption for chat transcripts + LangGraph checkpoints. 32 raw bytes. Generate: `python -c "import secrets; print(secrets.token_urlsafe(32)[:32])"`. **Don't lose it after writing encrypted data.** |

**No keys land in the frontend bundle.** `apps/web` only knows `NEXT_PUBLIC_API_URL` (the FastAPI endpoint). All secret-bearing calls go through the API.

---

## Configuring a new model (no code changes)

Every model the agent uses is selectable via an env var in `apps/agent/.env`. Defaults are the Anthropic Claude family; override any one with a single line.

### The model-ID format

LangChain's [`init_chat_model`](https://python.langchain.com/docs/how_to/chat_models_universal_init/) string: `<provider>:<model>`. Examples:

```
anthropic:claude-haiku-4-5
anthropic:claude-sonnet-4-6
anthropic:claude-opus-4-7
openai:gpt-4o
openai:gpt-4o-mini
google_genai:gemini-2.5-flash
google_genai:gemini-2.5-pro
bedrock_converse:anthropic.claude-3-5-sonnet-20241022-v2:0
azure_openai:gpt-4o
ollama:llama3.2-vision
```

### The overridable variables

```bash
# In apps/agent/.env:
CONFITT_DEFAULT_MODEL_ID=anthropic:claude-sonnet-4-6              # orchestrator + most sub-agents
CONFITT_EVIDENCE_CHECKER_MODEL_ID=anthropic:claude-haiku-4-5      # cheap fact-check pass
CONFITT_INSIGHT_SYNTHESIZER_MODEL_ID=anthropic:claude-opus-4-7    # strongest — synthesis quality matters
CONFITT_OCR_MODEL_ID=anthropic:claude-haiku-4-5                   # agent-side `analyze_image` tool
CONFITT_SUMMARIZATION_MODEL_ID=anthropic:claude-haiku-4-5         # chat-history compression

# In apps/api/.env (Anthropic-only — see caveat below):
CONFITT_VISION_MODEL=claude-haiku-4-5                             # API-side per-image OCR; no `anthropic:` prefix
```

### Recipe — switch the orchestrator to GPT-4o

```bash
# 1. Install the extras for the new provider:
uv add --package confitt-agent langchain-openai

# 2. Add the key:
echo 'OPENAI_API_KEY=sk-...' >> apps/agent/.env

# 3. Set the model ID:
echo 'CONFITT_DEFAULT_MODEL_ID=openai:gpt-4o' >> apps/agent/.env

# 4. Restart the agent
make dev-agent   # (or `make dev-down && make dev-up` if running in background)
```

That's it. The agent now runs the orchestrator on GPT-4o. Sub-agents and OCR keep using their per-purpose models unless you override those too.

### Recipe — switch everything to Gemini 2.5 Flash for cost savings

```bash
uv add --package confitt-agent langchain-google-genai

cat >> apps/agent/.env <<EOF
GOOGLE_API_KEY=AIza...
CONFITT_DEFAULT_MODEL_ID=google_genai:gemini-2.5-flash
CONFITT_EVIDENCE_CHECKER_MODEL_ID=google_genai:gemini-2.5-flash-lite
CONFITT_INSIGHT_SYNTHESIZER_MODEL_ID=google_genai:gemini-2.5-pro
CONFITT_OCR_MODEL_ID=google_genai:gemini-2.5-flash
CONFITT_SUMMARIZATION_MODEL_ID=google_genai:gemini-2.5-flash-lite
EOF
```

Approximate per-run cost on a 50-photo deck:
- Default (Anthropic Claude family): ~$3–5
- Gemini 2.5 Flash for everything: ~$0.50–1
- Anthropic Sonnet + Haiku, Opus for synthesis: ~$3–5 (baseline)

### Caveat: API-side vision model is currently Anthropic-only

The `apps/api/image_analysis.py` module calls `AsyncAnthropic` directly (not through `init_chat_model`) for the per-image OCR endpoint. `CONFITT_VISION_MODEL` only accepts bare Anthropic model IDs. To use a non-Anthropic provider for image OCR, the file needs to be refactored to use the agent's LLM provider abstraction — tracked as a follow-up. Until then, the agent-side `CONFITT_OCR_MODEL_ID` is flexible but the API-side fallback path is Anthropic-bound.

### Local / offline with Ollama

```bash
# 1. Install + run Ollama
brew install ollama
ollama serve &
ollama pull llama3.2-vision:11b

# 2. Install the extras
uv add --package confitt-agent langchain-ollama

# 3. Set the env vars
cat >> apps/agent/.env <<EOF
CONFITT_DEFAULT_MODEL_ID=ollama:llama3.2-vision:11b
CONFITT_OCR_MODEL_ID=ollama:llama3.2-vision:11b
EOF
```

Quality drops vs Claude on chart/diagram reading, but every token is free. Useful for offline / privacy-strict deployments.

---

## Project layout

```
conference-assistant/
├── apps/
│   ├── web/                    Next.js 16 frontend
│   ├── api/                    FastAPI backend + Alembic migrations
│   └── agent/                  deepagents orchestrator + sub-agents
│       ├── src/confitt_agent/
│       │   ├── graph.py        compiled LangGraph graph (entry point)
│       │   ├── llm/            provider abstraction + pinned model IDs
│       │   ├── tools/          host tools the agent calls
│       │   ├── subagents/      specialized sub-agents (search, theme-discovery, …)
│       │   └── middleware/     ETL + summarization + fallback + cost cap
│       └── skills/             SKILL.md packages (deepagents skills system)
├── design-styles/              ⤺ generated by `make sync-design-styles` (gitignored)
├── models/                     ⤺ generated by `make sync-embedding-model` (gitignored)
├── docs/
│   ├── plan.md                 production-tier architecture (North Star)
│   ├── prototype-scope.md      what this prototype is/isn't proving
│   ├── data-posture-and-eval.md  eval harness + dataset schema
│   └── handoff-*.md            session-fresh state for next agent
├── infra/terraform/            production deploy (Tier 2; ignore in dev)
├── AGENTS.md                   coding conventions + agent contracts (READ FIRST)
└── docker-compose.yml          postgres:16 + pgvector
```

---

## Running tests + lint

```bash
make test              # pytest (per-app, avoiding cross-app collision)
make lint              # ruff + prettier + tsc
make check             # lint + test in one shot
```

Per-app:

```bash
uv run --group test pytest apps/api/tests/unit_tests
uv run --group test pytest apps/agent/tests/unit_tests
pnpm --filter web test
pnpm --filter web test:e2e          # Playwright (excludes the slow agent spec)
pnpm --filter web test:e2e:agent    # the full agent E2E (~5 min, ~$0.50)
```

---

## Documentation map

| Doc | Read it when |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Before opening any PR. Defines conventions, the agent-building patterns, security invariants. |
| [`docs/prototype-scope.md`](docs/prototype-scope.md) | Before suggesting infra. Says explicitly what's *out* of scope for the prototype. |
| [`docs/plan.md`](docs/plan.md) | Before designing anything big. Production-tier architecture. |
| [`docs/data-posture-and-eval.md`](docs/data-posture-and-eval.md) | When touching the eval/scoring system. |
| `docs/handoff-*.md` | Latest handoff has session-fresh state — env, known workarounds, queued work. Read newest first. |

---

## Status, license, contributing

**License:** *(TBD — pick before public release: MIT / Apache-2.0 / AGPL-3.0)*

**Status:** This is a research prototype, not a multi-tenant SaaS. Single-user mode hardcodes `user_id="dev-user"`. Multi-tenant isolation (WorkOS, RLS, KMS) is production-tier work tracked in `docs/plan.md`. If you want to deploy this for a team, expect to layer auth + tenant isolation yourself.

**Contributing:** PRs welcome. Required reading before opening one: [`AGENTS.md`](AGENTS.md), most recent `docs/handoff-*.md`. Tests + lint must pass per-app. Conventional Commits format (see `git log` for examples).

**Issues:** [github.com/Vkadel/conference-assistant/issues](https://github.com/Vkadel/conference-assistant/issues)
