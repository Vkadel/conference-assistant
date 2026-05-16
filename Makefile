# Confitt — local automation. Run `make` with no args for help.
#
# Conventions (see AGENTS.md):
#   - Python via `uv`; TypeScript via `pnpm` (Nx orchestrates task graph).
#   - Per-app `format`/`lint`/`typecheck`/`test` live in apps/<name>/Makefile.
#     The root Makefile dispatches via Nx so we get the affected-graph for free.
#   - Composite targets (`check`, `ci`) chain primitives — keep primitives fast.

SHELL          := /usr/bin/env bash
.SHELLFLAGS    := -euo pipefail -c
.DEFAULT_GOAL  := help

ifneq (,$(findstring xterm,$(TERM)))
  BOLD  := \033[1m
  DIM   := \033[2m
  CYAN  := \033[36m
  GREEN := \033[32m
  RED   := \033[31m
  RESET := \033[0m
else
  BOLD  :=
  DIM   :=
  CYAN  :=
  GREEN :=
  RED   :=
  RESET :=
endif

COMPOSE := docker compose
UV      := uv
PNPM    := pnpm
NX      := pnpm exec nx

DATABASE_URL ?= postgresql+asyncpg://confitt:confitt@localhost:5432/confitt

# ─── Help ──────────────────────────────────────────────────────────────────
.PHONY: help
help: ## Show this help.
	@printf "$(BOLD)Confitt — local automation$(RESET)\n\n"
	@printf "Usage: $(CYAN)make <target>$(RESET)\n\n"
	@awk 'BEGIN {FS = ":.*?## "} \
	      /^## / {printf "\n$(BOLD)%s$(RESET)\n", substr($$0,4); next} \
	      /^[a-zA-Z0-9_.-]+:.*?## / {printf "  $(CYAN)%-20s$(RESET) %s\n", $$1, $$2}' \
	      $(MAKEFILE_LIST)
	@printf "\n"

## Setup
.PHONY: install bootstrap env
install: ## Install Python + TS deps (uv sync + pnpm install).
	$(UV) sync --all-groups
	$(PNPM) install --frozen-lockfile

bootstrap: install env hooks ## First-time setup: deps + .env files + git hooks.
	@printf "$(GREEN)✓ Bootstrap complete. Next: make up && make dev$(RESET)\n"

env: ## Copy .env.example → .env for every app that ships one.
	@for app in apps/*/; do \
	  for ex in $$app.env.example $$app.env.local.example; do \
	    [ -f "$$ex" ] || continue; \
	    target="$${ex%.example}"; \
	    if [ -f "$$target" ]; then \
	      printf "$(DIM)  • $$target already exists, skipping$(RESET)\n"; \
	    else \
	      cp "$$ex" "$$target"; \
	      printf "$(GREEN)  ✓ created $$target$(RESET)\n"; \
	    fi; \
	  done; \
	done

## Dev (run each in its own terminal)
.PHONY: up down restart logs ps dev dev-web dev-api dev-agent
up: ## Start docker-compose (postgres + pgvector).
	$(COMPOSE) up -d
	@printf "$(GREEN)✓ Postgres up on :5432$(RESET)\n"

down: ## Stop docker-compose (keeps volumes).
	$(COMPOSE) down

restart: down up ## Restart the stack.

logs: ## Tail docker-compose logs.
	$(COMPOSE) logs -f --tail=100

ps: ## Show docker-compose container status.
	$(COMPOSE) ps

dev-web: ## Run Next.js on :3000.
	$(NX) run web:dev

dev-api: ## Run FastAPI on :8000 with reload.
	$(UV) run --package confitt-api uvicorn confitt_api.main:app --reload --host 0.0.0.0 --port 8000

dev-agent: ## Run `langgraph dev` on :2024.
	$(NX) run agent:dev

dev: ## Print the dev runbook.
	@printf "$(BOLD)Start each in its own terminal:$(RESET)\n"
	@printf "  $(CYAN)make up$(RESET)         # postgres + pgvector\n"
	@printf "  $(CYAN)make dev-api$(RESET)    # FastAPI on :8000\n"
	@printf "  $(CYAN)make dev-agent$(RESET)  # langgraph dev on :2024\n"
	@printf "  $(CYAN)make dev-web$(RESET)    # Next.js on :3000\n"

## Lint / format / typecheck (Nx-orchestrated)
.PHONY: lint format typecheck check fix
lint: ## Lint all apps (Nx run-many).
	$(NX) run-many -t lint
	npx --yes markdownlint-cli2 "**/*.md" "#node_modules" "#.venv" "#prototype-corpus" "#.next"

format: ## Format all apps (Nx run-many) + markdown.
	$(NX) run-many -t format
	npx --yes prettier --write "**/*.md" --ignore-path .gitignore

typecheck: ## Typecheck all apps.
	$(NX) run-many -t typecheck

fix: format ## Alias for format (auto-fixes ruff + prettier).

check: lint typecheck ## Read-only quality gates.

## Tests
.PHONY: test test-unit test-int
test-unit: ## All unit tests, both stacks.
	$(NX) run-many -t test

test-int: ## Integration tests (require `make up` + .env keys).
	$(NX) run-many -t test:int

test: test-unit ## Alias for test-unit.

## Pre-commit hooks
.PHONY: hooks hooks-run hooks-update
hooks: ## Install the git pre-commit hook (run once per clone).
	@command -v pre-commit >/dev/null 2>&1 || { \
	  printf "$(RED)pre-commit not installed.$(RESET) brew install pre-commit\n"; exit 1; }
	pre-commit install
	@printf "$(GREEN)✓ pre-commit hook installed$(RESET)\n"

hooks-run: ## Run all pre-commit hooks against every file.
	pre-commit run --all-files

hooks-update: ## Bump pinned hook revs.
	pre-commit autoupdate

## Secrets
.PHONY: scan-secrets
scan-secrets: ## Scan repo for committed secrets.
	npx --yes gitleaks detect --source . --redact --no-banner

## Database
.PHONY: db-migrate db-revision db-downgrade db-reset db-psql
db-migrate: ## Apply Alembic migrations to head.
	cd apps/api && $(UV) run alembic upgrade head

db-revision: ## Autogenerate a migration. Usage: make db-revision m="add themes"
	@[ -n "$(m)" ] || (printf "$(RED)error:$(RESET) pass m=\"description\"\n" && exit 1)
	cd apps/api && $(UV) run alembic revision --autogenerate -m "$(m)"

db-downgrade: ## Roll back one migration.
	cd apps/api && $(UV) run alembic downgrade -1

db-reset: ## DESTRUCTIVE: drop the local DB volume and re-migrate.
	@printf "$(RED)Destroys the local Postgres volume. Ctrl-C to abort. $(RESET)"
	@read -r _
	$(COMPOSE) down -v
	$(COMPOSE) up -d postgres
	@until $(COMPOSE) exec -T postgres pg_isready -U confitt >/dev/null 2>&1; do sleep 1; done
	$(MAKE) db-migrate

db-psql: ## Open a psql shell against the local DB.
	$(COMPOSE) exec postgres psql -U confitt -d confitt

## CI parity
.PHONY: ci
ci: install check test ## Mirror CI locally.
	@printf "$(GREEN)✓ CI parity run passed$(RESET)\n"

## Clean
.PHONY: clean clean-py clean-ts clean-all
clean-py: ## Remove Python caches.
	find . -type d \( -name "__pycache__" -o -name ".pytest_cache" -o -name ".mypy_cache" -o -name ".ruff_cache" \) -prune -exec rm -rf {} + 2>/dev/null || true
	rm -rf .coverage htmlcov

clean-ts: ## Remove TS / Next.js / Nx caches.
	rm -rf node_modules/.cache .next .turbo .nx out coverage
	find . -name "*.tsbuildinfo" -not -path "*/node_modules/*" -delete 2>/dev/null || true

clean: clean-py clean-ts ## Remove build/test caches (keeps node_modules + .venv).

clean-all: clean ## Also wipe node_modules and .venv.
	rm -rf node_modules .venv apps/*/node_modules apps/*/.venv
