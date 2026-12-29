# SwarmAI Backend — Test & Dev Shortcuts
#
# Usage:
#   make test          → the BVT (scripts/run_bvt.sh), the widest run there is
#   make test-lf       → re-run last failures only
#   make test-file F=  → run a single test file
#   make test-grep K=  → run tests matching keyword (-k)           (varies)
#   make dev           → start backend in dev mode (port 8000)
#
# The whole suite is never run: tests/conftest.py refuses a run wider than one change's
# tests that is not the BVT.
# pytest-timeout available: pass --timeout=60 for hang protection.
# conftest.py enforces memory-adaptive xdist clamping.

SHELL := /bin/bash
PYTHON := .venv/bin/python
PYTEST := $(PYTHON) -m pytest

# ── Test targets ─────────────────────────────────────────────

.PHONY: test test-lf test-file test-grep dev help

## The BVT: every file of tests/bvt_manifest.txt
test:
	bash ../scripts/run_bvt.sh

## Re-run only last failures (fastest iteration loop)
test-lf:
	$(PYTEST) --timeout=60 --lf

## Single file: make test-file F=tests/test_foo.py
test-file:
	$(PYTEST) --timeout=60 $(F)

## Keyword filter: make test-grep K=session_unit
test-grep:
	$(PYTEST) --timeout=60 -k "$(K)"

## Start backend in dev mode
dev:
	$(PYTHON) scripts/generate_app_registry.py --index-only
	$(PYTHON) -m uvicorn main:app --reload --port 8000

## Show this help
help:
	@echo "SwarmAI Backend — Test & Dev Shortcuts"
	@echo ""
	@echo "  make test          The BVT"
	@echo "  make test-lf       Re-run last failures"
	@echo "  make test-file F=  Single file"
	@echo "  make test-grep K=  Keyword filter"
	@echo "  make dev           Dev server (port 8000)"
