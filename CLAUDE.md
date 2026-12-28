# CLAUDE.md

Short entry point for Claude Code / Cursor / other AI coding assistants working in this repo.

> **SwarmAI is a self-evolving Agent OS**, not a Claude wrapper. Cognition (how it judges —
> principles, rules, gates) is kept separate from knowledge (what it knows). The model
> proposes; a layer of gates + a staged pipeline + a validator dispose. Much of
> `backend/core/` is "guardrails around an LLM" — that *is* the product.

**Read [`AGENTS.md`](./AGENTS.md) before any non-trivial change.** It is the single source of
truth for this repo: architecture, dev commands, the test command form, the push gate
(build + tests), and commit rules. Coding anti-patterns and lifecycle invariants are
in `.kiro/steering/swarmai-dev-rules.md`.

The three rules people get wrong most often (full detail in AGENTS.md):

1. **No push unless build and tests are green, and done means CI green on the pushed
   commit** (fix, rerun once or revert a red). Where SHIP pushes, report the landing and
   end the turn: SHIP wakes you when CI is red; never watch or poll CI. Whoever pushes
   without SHIP checks CI themselves.
   Commits land on `main`; never push a branch. Edit in your own git worktree, never in
   the shared main checkout (AGENTS.md "Code changes outside a pipeline run").
2. **pytest needs a wall-clock cap:**
   `"$SWARM_BACKEND_BIN" py -m scripts.capped 90 -- python -m pytest tests/test_<module>.py -v --timeout=60`
   (from `backend/`; outside a SwarmAI session `$SWARM_BACKEND_BIN` is the checkout's
   `backend/bin/python-backend`). The cap ends the test run and every process it started.
   Keep it under the 120s Bash timeout, or the run is backgrounded.
   `addopts` stops at 3 failures (`--maxfail=3`): re-run a red scope with `--maxfail=1000`
   before reading its counts.
3. **Every commit ends with `Co-Authored-By: Swarm <swarm@swarmai.dev>`**, never a
   Claude/Anthropic identity. A SwarmAI session is told this line by the CLI itself
   (`SWARM_ATTRIBUTION` in `backend/core/prompt_builder.py`); any other assistant writes it.
