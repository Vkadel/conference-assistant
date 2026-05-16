# Per-app Makefile dispatched from .pre-commit-config.yaml and Nx targets.
# See AGENTS.md § "Canonical commands" for the full target list.

SHELL := /usr/bin/env bash

.PHONY: format lint typecheck test test-int

format:
	uv run ruff format .
	uv run ruff check . --fix

lint:
	uv run ruff check .
	uv run ruff format . --check

typecheck:
	uv run mypy src

test:
	uv run pytest -q tests/unit_tests

test-int:
	uv run pytest -q -m integration tests/integration_tests
