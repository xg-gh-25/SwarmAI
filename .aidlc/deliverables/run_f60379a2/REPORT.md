# Build the "crux" code-review source adapter of docs/design/2026-12-08-bots-revi… · Audit through DELIVER

Delivered: Build the "crux" code-review source adapter of docs/design/2026-12-08-bots-review.md in the swarmai repo (read §3.1, §3.7, §4, §8 contract and §9 tool shapes), as backend/core/bots/review\_sources/crux. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 52m 58s wall · 52m 58s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/9 findings closed (13 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 815k comparable · 642k input · 173k output · 15.8M cache reads, not counted · 16.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · How is the unmeasured get-revisions-by-review answer read? → get-revisions-by-review is read in one function (\_revision\_record) as data:\[{revision, diff, packages:\[{name, snapshot:{commit}, files:\[{path,status}\]}\]}\]; any other shape raises SourceUnavailable. Why: §9 does not measure this call; failing closed beats reading files from a branch name (BUILD report · swarmai, agent)
- D2 · How are the create-comment and TaskeiGetTask argument names chosen? → create-comment and TaskeiGetTask argument names are read from the server's tools/list; a missing importance argument refuses blocking drafts before any write. Why: §9: check the call shape against tools/list, never guess (BUILD report · swarmai, agent)
- D3 · How is the first run capped at 24 hours when the runner's cursor stops being None? → The 24-hour first-run cap is a floor stored in poll state (first read time minus 24h), applied on every read. Why: the runner's cursor stops being None after the first review, so a cursor-None-only cap would let week-old changes in on the second wake (BUILD report · swarmai, agent)
- D4 · How much of .kiro/steering is read, and when is a table-less page an empty queue? → Only files listed directly in .kiro/steering are read (no subfolders); a page with no table is an empty queue only when cr\_count says 0. Why: no directory-listing call is in the allowlist; an explicit zero count is evidence, a missing table is not (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 5/26 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 11/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 737e62d8ced4: 2 pass, 0 fail, 0 not run
- test · swarmai @ a29668aa9ef3: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/p7\_exceptions.txt, backend/tests/test\_bots\_review\_crux.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-import-smoke --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-problem-values --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-security-scan --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 skills-lint --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 experts-lint --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 version-check --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 lint-terms-diff --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 docs-frontmatter-diff --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f60379a29626 backend-bvt --run run\_f60379a2 → pass (exit 0 on this run's worktree)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_f60379a29626/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_bots\_review\_crux.py -q --timeout=60 -p no:cacheprovider -x → pass (61 crux tests pass; scripts.mutation\_check 55 of 55 mutations caught (spec and result in Outputs/so\_f60379a29626/))
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f60379a2: environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this microVM, so the reached walk bots-inbox-bot-goal-r4wk was recorded not\_run 'runtime unavailable'; the change to inputs.py is append-only
