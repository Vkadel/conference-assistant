# Contributing

Confitt is a research prototype, so the bar for contribution is **does it move the
prototype's goal forward?** The goal is documented in
[`docs/prototype-scope.md`](docs/prototype-scope.md): can the agent extract insightful
themes from a real conference corpus? Code that helps answer that question is welcome.
Code that doesn't — production hardening, multi-tenant features, large refactors — is
better held until we exit prototype phase.

If you're not sure whether a change fits, open a draft issue describing the change
and the prototype slice it serves before investing time.

## Prerequisites

| Tool | Why | How |
|---|---|---|
| **Python 3.13** | Backend runtime, pinned via `requires-python = ">=3.13,<3.14"`. | `pyenv install 3.13` or your OS package manager. |
| **`uv`** | Python workspace + dep management. | `brew install uv` (or `pipx install uv`). |
| **Node 22+** | Next.js 16 runtime. | `nvm install 22` or your OS package manager. |
| **`pnpm` 11.1.2** | Pinned in `packageManager`. | `corepack enable && corepack prepare pnpm@11.1.2 --activate`. |
| **Docker + docker-compose** | Postgres 16 + pgvector. | Docker Desktop, OrbStack, colima, etc. |
| **`pre-commit`** | Runs `gitleaks`, `ruff`, `prettier`, `markdownlint` on every commit. | `brew install pre-commit` or `uv tool install pre-commit`. |

## One-shot bootstrap

```bash
git clone https://github.com/Vkadel/conference-assistant.git
cd conference-assistant
make bootstrap        # uv sync + pnpm install + .env scaffolding + pre-commit install
```

`make bootstrap` runs:

- `make install` — `uv sync --all-groups` and `pnpm install`.
- `make env` — copies `.env.example` → `.env` for every app that ships one. **Fill in
  the API keys you need before running the dev stack.** At minimum you need an
  `ANTHROPIC_API_KEY` in `apps/api/.env` and `apps/agent/.env`. See each `.env.example`
  for the full inventory and which providers are optional.
- `make hooks` — installs the `.git/hooks/pre-commit` chain.

Verify the hooks against the full tree once:

```bash
make hooks-run
```

## Running the dev stack

```bash
make up               # postgres + pgvector on :5432
make dev-up           # FastAPI :8000, langgraph dev :2024, Next.js :3000 — backgrounded
make dev-tail         # tail logs/{api,agent,web}.log

# foreground equivalents if you'd rather see logs inline:
make dev-api
make dev-agent        # optional — required for the LangGraph Studio UI only
make dev-web
```

Note that since [PR #73](../../pull/73) the chat flow is served by the embedded agent
inside FastAPI (so `langgraph dev` is only needed for Studio / graph debugging — see
[`docs/architecture.html`](docs/architecture.html) for the full layout).

## Common commands

```bash
# Python
uv run --group test pytest                    # all unit tests
uv run --group test pytest apps/agent/tests/unit_tests/test_specific.py
uv run --group lint ruff check .              # lint
uv run --group lint ruff format .             # format
uv run --group lint mypy .                    # types

# TypeScript
pnpm lint
pnpm format
pnpm test                                     # vitest unit
pnpm test:int                                 # integration (network OK)
pnpm typecheck

# Database
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "..."
```

A full command reference and decision-tree for "where does this code go?" lives in
[`AGENTS.md`](AGENTS.md).

## Code style and conventions

The full style guide is in [`AGENTS.md`](AGENTS.md) § *Code style*. The short version:

- **Python:** type hints + return types on every signature; Google-style docstrings;
  ESM-friendly module layout; `msg = "..."; raise ValueError(msg)` over inline strings;
  prefer inline `# noqa: <rule>  # reason` over per-file ignores.
- **TypeScript:** ESM only with `.js` extensions in relative imports; named exports;
  no raw `process.env` outside test files; `snake_case.ts` for libraries and
  Next.js conventions for `apps/web/app/**`.
- **Default to no comments.** Add one only when the *why* is non-obvious. Don't restate
  *what* the code does.

## Tests

The repo mirrors the LangChain layout:

```
tests/
├── unit_tests/                   no network, in-memory DB only, fast
└── integration_tests/            real Postgres, real LangGraph, mock LLM OK
```

- A new sub-agent or skill ships with at least one unit test.
- A new host-side tool ships with at least one integration test that hits the real
  provider in a recorded fixture.
- Do **not** decorate async tests with `@pytest.mark.asyncio` — auto-discovery is
  configured at the workspace level.

## Commit and PR conventions

We follow Conventional Commits with a Confitt-specific scope vocabulary documented in
[`AGENTS.md`](AGENTS.md) § *Commit & PR conventions*:

```
feat(agent): add evidence-checker-agent
fix(api): tighten thread_id propagation in /runs/{id}/events
chore(infra): bump pgvector to 0.7
docs(prototype-scope): tighten audience-profile guidance
```

Scopes: `agent`, `api`, `web`, `infra`, `skills`, `evals`, `docs`, `db`.

PR body conventions:

- Start with `Closes #N` if it resolves an issue.
- The body is the summary — no `# Summary` header.
- Reference symbols by name; don't cite full paths or line numbers.
- Prefer one PR per layer (scaffolding, DB+migration, agent skeleton, frontend, eval
  runner) over a single multi-layer PR.

## Reporting bugs and security issues

- **Bugs and feature requests:** open a GitHub issue. Please include reproduction steps,
  the commit SHA you're on, and the relevant log excerpts (with secrets redacted).
- **Security issues:** see [`SECURITY.md`](SECURITY.md) — please use a private channel,
  not a public issue.

## Open questions to surface, not silently choose

A handful of decisions are large enough that we'd rather discuss them in an issue or
draft PR before code lands. From [`AGENTS.md`](AGENTS.md):

1. Adding a new LLM provider or model family.
2. Changing the sub-agent dispatch protocol (sync vs async, depth).
3. Anything that touches the security invariants (untrusted-content tagging,
   capability gating, interrupt enforcement).
4. Changing the eval rubric or the golden-v0 dataset construction.
5. Adding a new top-level package or app to the monorepo.
6. Changes to the Postgres schema in `feedback_events`, `agent_run_transcripts`,
   `decision_snapshots`, `quality_labels`, or `conference_corpus`.

Everything else: read the relevant `docs/*.md` section, make the call, and note the
rationale in the PR body.

## Code of Conduct

This project follows the [Contributor Covenant](https://www.contributor-covenant.org/).
Be kind, assume good intent, and engage substantively with feedback. Disagreements
about technical direction are welcome; personal attacks are not.
