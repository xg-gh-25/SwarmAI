# Implement the settled design docs/design/2026-12-14-session-worktree-sweep.md i… · Audit through DELIVER

Delivered: Implement the settled design docs/design/2026-12-14-session-worktree-sweep.md in this repository (SwarmAI): the hourly worktree sweep (jobs/handlers/worktree\_sweep.py) also clears session worktrees (s. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 58m 43s wall · 58m 43s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/9 findings closed (14 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 745k comparable · 564k input · 181k output · 25.3M cache reads, not counted · 26.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 1

## Decisions

- D1 · Write a preserved ref before removing an ancestor (already merged) tip? → Yes, for every removal (sweep and remove). Why: §3.3 says archive first, then remove; one removal path (retire) for both callers; the ref costs nothing and expires after 30 days (BUILD report · swarmai, agent)
- D2 · Where do preserved refs get expired once every worktree of a repo is gone? → preserve() records the main checkout in &lt;app data&gt;/session-worktree-sweep/repos/list (under a file lock); the sweep purges refs in those repos plus the ones it saw, and drops repos with no refs left. Why: After the last worktree is removed nothing else names that repo (BUILD report · swarmai, agent)
- D3 · A worktree with a rebase/merge in progress → Kept, never snapshotted or removed. Why: An in-progress git operation holds state (rebase-merge, MERGE\_HEAD) that neither the snapshot nor the preserved ref carries (BUILD report · swarmai, agent)
- D4 · Activity of a dirty worktree → index and HEAD reflog mtimes plus the mtimes of the files git status lists; status runs with GIT\_OPTIONAL\_LOCKS=0 after those mtimes are read. Why: Editing without staging touches neither index nor reflog; a status refresh would otherwise rewrite the index and look like activity (BUILD report · swarmai, agent)
- D5 · Layout of non-worktree entries → A root entry with no worktree child goes to .quarantine whole; stray entries next to a worktree go one by one as &lt;name&gt;-&lt;entry&gt;; an old empty folder is removed instead. Why: A 616 MB venv must move as one entry, not as its bin/ and lib/ (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 12/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a8c4cc2b6499: 3 pass, 0 fail, 0 not run
- test · swarmai @ f84a9986a68e: 10 pass, 0 fail, 1 not run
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
- – canvas-feature-checks-w3nq · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_session\_worktree\_sweep.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c backend-import-smoke --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c backend-problem-values --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c backend-security-scan --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c skills-lint --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c experts-lint --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c version-check --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c backend-bvt --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c lint-terms-diff --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f95cce28e89c docs-frontmatter-diff --run run\_f95cce28 → pass (work-order check, exit 0 on this run's worktree)
- perl -e 'alarm 200; exec @ARGV' .venv/bin/python -m pytest tests/test\_run\_worktree.py tests/test\_session\_worktree\_sweep.py -q --timeout=120 --maxfail=1000 -p no:cacheprovider → pass (run\_worktree (purge\_quarantine changed in the last visit) and the new sweep tests on the final tree: 133 passed; the wider touched-module set (244 tests) passed on the previous tree, which differs onl)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f95cce28: environment: runtime unavailable on this Hive (swarmai-replay-imds.service is not active, so the replay sandbox cannot start); all 22 reached walks not\_run for that reason, none failed
