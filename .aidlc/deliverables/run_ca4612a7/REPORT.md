# # 重要存储的本地定时版本备份 · Audit through DELIVER

Delivered: # 重要存储的本地定时版本备份 ## 背景 用户已选定：工作区里不可替代的存储另外做后台定时备份，按版本保留。这样即使某次删除或覆盖被误批准，也能找回来，而且不依赖 gate 判断得准不准。这是本机备份，不出机器。远端备份（\`core/backup\_manager.py\`，推到 GitHub）按用户的决定保持关闭，本任务不碰它。 要备份的目录（工作区根目录下）：\`.context/\`、\`Proje. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 55m 14s wall · 55m 14s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 11/11 findings closed (16 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 978k comparable · 761k input · 217k output · 23.7M cache reads, not counted · 24.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 1

## Decisions

- D1 · Which backend forms run the hourly snapshot → Every form that owns backend.json (daemon, subprocess, hive, dev); not the Elastic Workers (agentcore) microVM. Why: The microVM holds a one-task copy of the workspace whose results return as commits, on a disk sized for the task; a second backend on one data dir must not write snapshots twice (BUILD report · swarmai, agent)
- D2 · What a file that keeps changing while copied (or a database the backup API cannot read) does to the snapshot → It is left out and named in the manifest's not\_captured; the snapshot still completes. Why: A completed snapshot never holds a torn copy, and one busy file cannot block every snapshot forever (BUILD report · swarmai, agent)
- D3 · Which day the 14 daily snapshots are counted in → UTC days, matching the UTC snapshot names. Why: Deterministic and independent of the machine's timezone (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 19fe6e2ddfd5: 5 pass, 0 fail, 0 not run
- test · swarmai @ 7c218cfd5846: 11 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_store\_backup.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b backend-import-smoke --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b backend-problem-values --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b backend-security-scan --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b skills-lint --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b experts-lint --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b version-check --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b backend-bvt --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b lint-terms-diff --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ca4612a7430b docs-frontmatter-diff --run run\_ca4612a7 → pass (exit 0 on the run's worktree)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_ca4612a7430b/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_store\_backup.py -q --timeout=60 -p no:cacheprovider → pass (53 tests of the new module)
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_ca4612a7: environment: the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this machine, so all 22 reached walks report not\_run 'runtime unavailable'; the change adds a backend background loop and a CLI and touches no UI
