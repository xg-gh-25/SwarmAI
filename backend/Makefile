# SwarmAI Backend — Test & Dev Shortcuts
#
# Usage:
#   make test          → the suite without PBT and slow tests
#   make test-all      → full suite
#   make test-pbt      → property-based tests only
#   make test-lf       → re-run last failures only
#   make test-file F=  → run a single test file
#   make test-grep K=  → run tests matching keyword (-k)           (varies)
#   make test-ci       → CI mode: full suite, 100 Hypothesis examples
#   make dev           → start backend in dev mode (port 8000)
#
# Everything runs serially (pyproject.toml addopts). The suite targets (test, test-all,
# test-pbt, test-ci) are wide runs asked for by name, so they set SWARMAI_SUITE=1:
# tests/conftest.py refuses a run wider than one change's tests without it.
# pytest-timeout available: pass --timeout=60 for hang protection.
# conftest.py enforces memory-adaptive xdist clamping.

SHELL := /bin/bash
PYTHON := .venv/bin/python
PYTEST := $(PYTHON) -m pytest
SUITE := SWARMAI_SUITE=1 $(PYTEST)

# Hypothesis profile
PROFILE ?= default

# ── Test targets ─────────────────────────────────────────────

.PHONY: test test-all test-pbt test-lf test-file test-grep test-ci dev help

## The suite without PBT and slow tests
test:
	$(SUITE) --timeout=120 -m "not pbt and not slow"

## Full suite: all tests, serial.
test-all:
	HYPOTHESIS_PROFILE=$(PROFILE) $(SUITE) --timeout=120

## Property-based tests only
test-pbt:
	HYPOTHESIS_PROFILE=$(PROFILE) $(SUITE) --timeout=120 -m pbt

## Re-run only last failures (fastest iteration loop)
test-lf:
	$(PYTEST) --timeout=60 --lf

## Single file: make test-file F=tests/test_foo.py
test-file:
	$(PYTEST) --timeout=60 $(F)

## Keyword filter: make test-grep K=session_unit
test-grep:
	$(PYTEST) --timeout=60 -k "$(K)"

## CI mode: full suite with 100 Hypothesis examples per property
test-ci:
	HYPOTHESIS_PROFILE=ci $(SUITE) --timeout=120 --tb=long

## Start backend in dev mode
dev:
	$(PYTHON) scripts/generate_app_registry.py --index-only
	$(PYTHON) -m uvicorn main:app --reload --port 8000

## Show this help
help:
	@echo "SwarmAI Backend — Test & Dev Shortcuts"
	@echo ""
	@echo "  make test          The suite without PBT and slow tests"
	@echo "  make test-all      Full suite"
	@echo "  make test-pbt      Property-based tests only"
	@echo "  make test-lf       Re-run last failures"
	@echo "  make test-file F=  Single file"
	@echo "  make test-grep K=  Keyword filter"
	@echo "  make test-ci       CI mode (100 examples)"
	@echo "  make dev           Dev server (port 8000)"
