# # A dispatched task runs only the work-order checks its change can affect · Audit through DELIVER

Delivered: # A dispatched task runs only the work-order checks its change can affect ## The problem (measured on the Host on 2026-11-30) Every dispatched code task runs all of its work order's checks (for the Sw. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 28m 25s wall · 28m 25s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1/3 findings closed (1 test-closed, confirmed by review) · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 457k comparable · 366k input · 91k output · 18.4M cache reads, not counted · 18.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 3×

## Decisions

- D1 · what the not\_affected record line holds → {id, not\_affected: {dir, base}, started\_at, ended\_at, trees, command\_sha, env\_sha, run\_id?} and no exit. Why: no exit keeps it from ever reading as a pass (an older Host reads it as unknown, which does not refuse a landing; the reuse requires exit 0) (DESIGN\_SPEC, agent)
- D2 · does not\_affected take precedence over the reuse of an earlier pass → yes: decided before the reuse, every call. Why: it is the truer statement of this tree and costs one git read per side; the decision is a pure function of the tree and the base (DESIGN\_SPEC, agent)
- D3 · does an explicitly named id get skipped too → yes, there is no override flag. Why: the agent calls every check and the program decides (the task); a repo that wants a check always run declares it at its root (DESIGN\_SPEC, agent)
- D4 · does a not\_affected check make the card's checks line amber → no: checksIncomplete and machineChecks treat it like ran, with its own word. Why: it is a decided, correct outcome, not a missing one (DESIGN\_SPEC, agent)
- D5 · how the review strip words a run where every check was not affected → only the not-affected line, without 'Checks ran'. Why: saying the checks ran would be false when none ran (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Decide at the TEST call from the pipeline run's own diff (run\_protocol changed files) and pass the affected ids to task\_checks. Not taken: the closing call after the landing runs without --run and without a pipeline run (a native task has none), so the decision must live where every call goes; it would also make the agent or next\_step pick ids, which the task forbids
- A3 · List changed paths (git diff --name-only &lt;base&gt; plus ls-files --others --exclude-standard) and prefix-match them against cwd. Not taken: two git reads per repository and a string prefix match (a prefix bug of this kind already made feature\_map count backend/ files as desktop/, DDD 0e18d598); the subtree id comparison is one read per side, has no string matching, and uses exactly the files the once-per-tree reuse counts as code (untracked-not-ignored included, the landing REPORT left out), so the tested and the landed tree always get the same answer

Requirements analysis:

- missing\_edge (R1.1): the check's directory does not exist at the base (added by the change) → rewritten
- missing\_edge (R1.1): the change only touches the pipeline REPORT under .aidlc/deliverables, which \_code\_tree leaves out → rewritten
- missing\_edge (R2.2): an older Host reading a new Hive's record line (no exit) → rewritten
- missing\_edge (R1.1): a check in a subdirectory whose command reads files outside it (this repository's desktop vitest reads three backend files) → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 18/26 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 13a6961f6283: 5 pass, 0 fail, 0 not run
- test · swarmai @ 361012ceeb0b: 13 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: pass

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: runtime unavailable
- – pipeline-view-vmna · \* [\*] not\_run: runtime unavailable
- – todo-view-55s5 · \* [\*] not\_run: runtime unavailable
- – jobs-view-k98s · \* [\*] not\_run: runtime unavailable
- – settings-view-ze9a · \* [\*] not\_run: runtime unavailable
- – brain-hub-bvcc · \* [\*] not\_run: runtime unavailable
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – no-account-banner-6atk · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_task\_checks\_affected.py, desktop/src/components/swarm-out/brain.test.tsx


TEST · swarmai:
- python scripts/smoke\_import.py → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- python scripts/lint\_problem\_values.py → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- python scripts/security\_scan.py → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- python scripts/lint\_skills.py → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- python scripts/lint\_experts.py → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- npx tsc --noEmit → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- npm run lint:contract → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- npm run build → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- bash scripts/sync-version.sh check → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- bash scripts/run\_bvt.sh → pass (run by hand in the run's worktree: this Hive's deployed task\_checks has no --run; the closing task\_checks call on the clone records it after the landing)
- 3 more in run_audit.json

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_task\_checks\_affected.py
