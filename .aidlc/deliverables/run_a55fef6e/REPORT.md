# # Swarm Out: a task names the repositories it needs; a Brain with many reposito… · Audit through DELIVER

Delivered: # Swarm Out: a task names the repositories it needs; a Brain with many repositories can dispatch at all ## What happened (2026-12-14) A Brain binds 22 internal repositories. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 45m 4s wall · 45m 4s active · no baseline yet (0/5 runs) |
| Quality | PASS | 1/1 verification · 4/4 findings closed (6 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 794k comparable · 653k input · 142k output · 42.4M cache reads, not counted · 43.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · What a task carries when it names no repositories → every bound repository, as today. Why: task\_spec.\_brain\_repos already sends every bound repository whatever the mode, and the task requires the default unchanged; the task text's 'the mode's repositories' does not describe today's behaviour (BUILD report · swarmai, agent)
- D2 · The new MAX\_REPOS → 32. Why: the largest Brain seen binds 22; each carried repository puts up to 50 paths of 300 chars and 20 commits (\~19 kB) in the turn record, so 32 stays near 600 kB under hive\_records MAX\_BYTES turn (1 MiB) and 64 would not (BUILD report · swarmai, agent)
- D3 · An empty repos list → refused, naming the choice to leave it out. Why: keeps 'no list' (every bound one) and 'a list' unambiguous (BUILD report · swarmai, agent)
- D4 · Where an older Hive's 10-repository limit is enforced → at round open (failover to another Hive, not remembered as out of date) and again in dispatch() before the work order. Why: refused on the Host with the reason and nothing sent, whichever carrier opened the round (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 11/27 tool calls
- security · review r1: read 100% of its prompt · 8/27 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 1487492e496b: 5 pass, 0 fail, 0 not run
- test · swarmai @ 7f25ebc52bb3: 13 pass, 0 fail, 0 not run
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
- changed paths the targets ignore: backend/tests/test\_carriers\_agentcore.py, backend/tests/test\_hive\_records.py, backend/tests/test\_task\_spec\_named\_repos.py, desktop/src/components/swarm-out/brain.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 backend-import-smoke --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 backend-problem-values --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 backend-security-scan --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 skills-lint --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 experts-lint --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 desktop-typecheck --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 desktop-contract-lint --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 desktop-build --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 version-check --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_a55fef6ed951 backend-bvt --run run\_a55fef6e → pass (exit 0 on the run's worktree (recorded by task\_checks))
- 3 more in run_audit.json
