# Per-app Makefile dispatched from .pre-commit-config.yaml and Nx targets.

SHELL := /usr/bin/env bash

.PHONY: format lint typecheck test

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
