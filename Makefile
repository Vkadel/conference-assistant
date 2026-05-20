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

## Dev (foreground per-terminal OR background via dev-up)
.PHONY: up down restart logs ps dev dev-web dev-api dev-agent dev-up dev-down dev-tail

# cd into apps/api so pydantic-settings finds apps/api/.env (which sets
# CONFITT_VFS_ROOT to an absolute path). Without the cd, vfs_root falls
# back to the relative default "./vfs" and writes land at the repo root
# instead of apps/api/vfs/, where the agent reads from.
DEV_API_CMD   := cd apps/api && $(UV) run uvicorn confitt_api.main:app --reload --host 0.0.0.0 --port 8000
DEV_AGENT_CMD := $(NX) run agent:dev
DEV_WEB_CMD   := $(NX) run web:dev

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

dev-api: ## Run FastAPI on :8000 (foreground; logs → logs/api.log, prior → .prev).
	@mkdir -p logs
	@[ -f logs/api.log ] && mv -f logs/api.log logs/api.log.prev || true
	$(DEV_API_CMD) 2>&1 | tee logs/api.log

dev-agent: ## Run `langgraph dev` on :2024 (foreground; logs → logs/agent.log).
	@mkdir -p logs
	@[ -f logs/agent.log ] && mv -f logs/agent.log logs/agent.log.prev || true
	$(DEV_AGENT_CMD) 2>&1 | tee logs/agent.log

dev-web: ## Run Next.js on :3000 (foreground; logs → logs/web.log).
	@mkdir -p logs
	@[ -f logs/web.log ] && mv -f logs/web.log logs/web.log.prev || true
	$(DEV_WEB_CMD) 2>&1 | tee logs/web.log

dev-up: ## Start API + agent + web in background. Logs → logs/*.log, PIDs → logs/*.pid.
	@mkdir -p logs
	@for svc in api agent web; do \
	  [ -f logs/$$svc.log ] && mv -f logs/$$svc.log logs/$$svc.log.prev || true; \
	done
	@nohup bash -c '$(DEV_API_CMD)'   > logs/api.log   2>&1 & echo $$! > logs/api.pid
	@nohup bash -c '$(DEV_AGENT_CMD)' > logs/agent.log 2>&1 & echo $$! > logs/agent.pid
	@nohup bash -c '$(DEV_WEB_CMD)'   > logs/web.log   2>&1 & echo $$! > logs/web.pid
	@printf "$(GREEN)✓ started:$(RESET) api $$(cat logs/api.pid)  agent $$(cat logs/agent.pid)  web $$(cat logs/web.pid)\n"
	@printf "$(DIM)  tail: make dev-tail [svc=api|agent|web]   stop: make dev-down$(RESET)\n"

dev-down: ## Stop background dev processes (api + agent + web). Postgres untouched.
	@for svc in api agent web; do \
	  port=8000; [ $$svc = agent ] && port=2024; [ $$svc = web ] && port=3000; \
	  if [ -f logs/$$svc.pid ]; then \
	    pid=$$(cat logs/$$svc.pid); \
	    if kill $$pid 2>/dev/null; then \
	      printf "$(GREEN)  ✓ killed $$svc (pid $$pid)$(RESET)\n"; \
	    else \
	      printf "$(DIM)  • $$svc pid $$pid not running$(RESET)\n"; \
	    fi; \
	    rm -f logs/$$svc.pid; \
	  fi; \
	  port_pids=$$(lsof -ti:$$port 2>/dev/null || true); \
	  if [ -n "$$port_pids" ]; then \
	    echo $$port_pids | xargs kill 2>/dev/null || true; \
	    printf "$(DIM)  • cleaned :$$port$(RESET)\n"; \
	  fi; \
	done

dev-tail: ## Tail dev logs. Usage: make dev-tail [svc=api|agent|web] (default: all 3).
	@svc=$${svc:-all}; \
	if [ "$$svc" = "all" ]; then \
	  tail -F logs/api.log logs/agent.log logs/web.log; \
	else \
	  tail -F logs/$$svc.log; \
	fi

dev: ## Print the dev runbook.
	@printf "$(BOLD)Foreground (each in its own terminal):$(RESET)\n"
	@printf "  $(CYAN)make up$(RESET)         # postgres + pgvector\n"
	@printf "  $(CYAN)make dev-api$(RESET)    # FastAPI on :8000   → logs/api.log\n"
	@printf "  $(CYAN)make dev-agent$(RESET)  # langgraph on :2024 → logs/agent.log\n"
	@printf "  $(CYAN)make dev-web$(RESET)    # Next.js on :3000   → logs/web.log\n"
	@printf "\n$(BOLD)Background (no terminals tied up):$(RESET)\n"
	@printf "  $(CYAN)make up dev-up$(RESET)  # start postgres + all 3 dev servers\n"
	@printf "  $(CYAN)make dev-tail$(RESET)   # tail logs/*.log (svc=api|agent|web for one)\n"
	@printf "  $(CYAN)make dev-down$(RESET)   # stop the 3 dev servers (postgres stays)\n"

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
.PHONY: db-migrate db-revision db-downgrade db-reset db-psql reset-data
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

reset-data: ## DESTRUCTIVE: delete every project (DB + VFS) but keep the schema.
	@printf "$(RED)Wipes ALL projects, artifacts, runs, and VFS files. Schema stays. Ctrl-C to abort. $(RESET)"
	@read -r _
	$(COMPOSE) exec -T postgres psql -U confitt -d confitt -c "DELETE FROM projects;"
	rm -rf apps/api/vfs/dev-user/*
	@printf "$(GREEN)✓ wiped DB rows + apps/api/vfs/dev-user/*$(RESET)\n"

## CI parity
.PHONY: sync-design-styles
sync-design-styles: ## Pull VoltAgent/awesome-design-md into ./design-styles (one-time; for container builds, the Dockerfile bakes the same path).
	@echo "Syncing design styles from VoltAgent/awesome-design-md..."
	@rm -rf design-styles
	@TMP=$$(mktemp -d) && \
		git clone --depth 1 --quiet https://github.com/VoltAgent/awesome-design-md.git "$$TMP" && \
		mv "$$TMP/design-md" ./design-styles && \
		rm -rf "$$TMP"
	@printf "$(GREEN)✓ synced %s design styles → ./design-styles/$(RESET)\n" "$$(find design-styles -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ')"

.PHONY: sync-embedding-model
sync-embedding-model: ## Download BAAI/bge-base-en-v1.5 to ./models (one-time; baked into the Docker image separately at build time).
	@echo "Syncing bge-base-en-v1.5 embedding model..."
	@uv run --package confitt-api python scripts/sync_embedding_model.py
	@printf "$(GREEN)✓ model ready at ./models/bge-base-en-v1.5/$(RESET)\n"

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
