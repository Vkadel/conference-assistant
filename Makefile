# Confitt — local automation. Run `make` with no args for help.
#
# Scope: this Makefile only contains targets that work TODAY against the
# current repo state (docs + config files; no `apps/`, no docker-compose,
# no uv/pnpm workspace yet). New targets land alongside the code they
# automate — see AGENTS.md § "Canonical commands" for the full target list
# we're working toward.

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

.PHONY: help
help: ## Show this help.
	@printf "$(BOLD)Confitt — local automation$(RESET)\n\n"
	@printf "Usage: $(CYAN)make <target>$(RESET)\n\n"
	@awk 'BEGIN {FS = ":.*?## "} \
	      /^## / {printf "\n$(BOLD)%s$(RESET)\n", substr($$0,4); next} \
	      /^[a-zA-Z0-9_.-]+:.*?## / {printf "  $(CYAN)%-18s$(RESET) %s\n", $$1, $$2}' \
	      $(MAKEFILE_LIST)
	@printf "\n"

## Docs
.PHONY: lint-md format-md
lint-md: ## Lint all markdown against .markdownlint.jsonc.
	npx --yes markdownlint-cli2 "**/*.md" "#node_modules" "#.venv" "#prototype-corpus"

format-md: ## Format all markdown with prettier (in-place).
	npx --yes prettier --write "**/*.md" --ignore-path .gitignore

## Secrets hygiene
.PHONY: scan-secrets
scan-secrets: ## Scan repo for committed secrets.
	npx --yes gitleaks detect --source . --redact --no-banner

## Pre-commit hooks
.PHONY: hooks hooks-run hooks-update
hooks: ## Install the git pre-commit hook (run once per clone).
	@command -v pre-commit >/dev/null 2>&1 || { \
	  printf "$(RED)pre-commit not installed.$(RESET) Install: brew install pre-commit  (or: uv tool install pre-commit)\n"; \
	  exit 1; \
	}
	pre-commit install
	@printf "$(GREEN)✓ pre-commit hook installed.$(RESET)\n"

hooks-run: ## Run all pre-commit hooks against every file in the repo.
	pre-commit run --all-files

hooks-update: ## Bump pinned hook revs in .pre-commit-config.yaml.
	pre-commit autoupdate

## Composite
.PHONY: check
check: lint-md scan-secrets ## Run all read-only checks currently wired up.
	@printf "$(GREEN)✓ Checks passed.$(RESET)\n"
