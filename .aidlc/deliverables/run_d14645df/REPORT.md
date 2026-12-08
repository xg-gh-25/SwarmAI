# Round 3. Your base has no §9.1, so the measured shapes are pasted here (measure… · Audit through DELIVER

Delivered: Round 3. Your base has no §9.1, so the measured shapes are pasted here (measured on a signed-in builder-mcp; ids are made up). Add them to docs/design/2026-12-08-bots-review.md as §9.1 "Measured 2026-. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 50m 31s wall · 50m 31s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/6 findings closed (16 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 785k input · 232k output · 23.5M cache reads, not counted · 24.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 1

## Decisions

- D1 · Keep get-revisions-by-review? → Dropped from the calls and from the allowlist. Why: It carries no diff, files or tip commit (§9.1); get-cr-info already gives latestRevision, merged and lastUpdatedAt, so keeping it would only widen the allowed calls (BUILD report · swarmai, agent)
- D2 · Pin the review page to a revision? → No pinning; content.revision must equal the reviewed revision, else RevisionMoved (fetch writes nothing; pending leaves the change for a later read). Why: No evidence the page honours a revision query (BUILD report · swarmai, agent)
- D3 · How to read a blob's text → The tool result's text items exactly as sent, before result\_text/parse\_tool\_result. Why: result\_text strips trailing whitespace and parse\_tool\_result would parse a JSON file's content, losing the header and the raw text (BUILD report · swarmai, agent)
- D4 · Earlier-revision standards edits (round 1's ever\_touched) → Removed; a standards file is the author's when packageDiffs (the reviewed revision against the base, diffConfig=all) lists it. Why: The page has no per-revision file lists, and the person stated changed files = packageDiffs\[pkg\]\[\].filePath (BUILD report · swarmai, agent)
- D5 · A page without allComments → Raises SourceUnavailable. Why: Missing comments must not read as no comments, like the queue's unknown table (BUILD report · swarmai, agent)
- D6 · Deleted files → A diff with a '+++ /dev/null' line before its first hunk marks the file deleted; it is not read. Why: The page entries carry no status field; that is the unified-diff convention (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 6/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f0484b7bbdda: 3 pass, 0 fail, 0 not run
- test · swarmai @ eff5faa49a75: 10 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

## Feature checks

**swarmai**:
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-12-08-bots-review.md
- changed paths the targets ignore: backend/tests/test\_bots\_review\_crux.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-import-smoke --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-problem-values --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-security-scan --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 skills-lint --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 experts-lint --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 version-check --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 lint-terms-diff --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 docs-frontmatter-diff --run run\_d14645df → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-bvt --run run\_d14645df → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_f60379a29626/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_bots\_review\_crux.py -q -x --timeout=60 -p no:cacheprovider → pass
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_d14645df: environment: the one reached walk (bots-inbox-bot-goal-r4wk) needs the replay host's IMDS network rule (swarmai-replay-imds.service), which this microVM does not run; the change adds a backend adapter no UI path calls yet
