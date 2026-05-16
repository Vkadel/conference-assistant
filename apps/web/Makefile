# Per-app Makefile dispatched from .pre-commit-config.yaml and Nx targets.

SHELL := /usr/bin/env bash

.PHONY: format lint typecheck test build

format:
	pnpm exec prettier --write .

lint:
	pnpm exec prettier --check .

typecheck:
	pnpm exec tsc --noEmit

test:
	pnpm exec vitest run

build:
	pnpm exec next build
