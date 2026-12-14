# Implement the settled design docs/design/2026-12-14-build-workspace-provider.md… · Audit through DELIVER

Delivered: Implement the settled design docs/design/2026-12-14-build-workspace-provider.md in this repository (SwarmAI), both parts in this one run: - P0 (§4.2): the worktree root moves out of hidden folders. A. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 25m wall · 1h 25m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 11/11 findings closed (12 reported; within 10 lines of one file they count once) (8 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 883k input · 255k output · 55.7M cache reads, not counted · 56.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 23 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where the settings page shows the worktree base (§4.2 names no tab) → A section of the General tab next to the repository workspace, fed by a new GET /api/settings/worktree-base (core/worktree\_base.status). Why: repos\_dir, the closest setting, lives there; the status needs a live read of the pointer and the old roots, not a stored value (BUILD report · swarmai, agent)
- D2 · How next shows a build dir that a mutating call's own worktree creation would need → Only the pre-lock ensure (§4.3 literally); a worktree made by create, resume or restore gets its build dir on the next pipeline command. Why: ensure must never run under the run lock; the next command retries automatically, which test 3 covers (BUILD report · swarmai, agent)
- D3 · Which check owns 'build\_dir must not be the worktree itself' → Kept islink, realpath and location checks as §4.1 lists; islink overlaps the other two (mutation-checked together). Why: the design names every rule; no input reaches the islink check alone (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 12/27 tool calls
- correctness · review r1: read 100% of its prompt · 12/27 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 85d8c699e984: 5 pass, 0 fail, 0 not run
- test · swarmai @ eca3557cab18: 18 pass, 0 fail, 1 not run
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
- changed paths under no target: AGENTS.md
- changed paths the targets ignore: backend/tests/fixtures/fake\_build\_workspace\_provider.py, backend/tests/test\_build\_workspace.py, backend/tests/test\_canvas\_surface\_session\_worktree.py, backend/tests/test\_pipeline\_agent\_mode.py, backend/tests/test\_sandbox\_defaults.py, backend/tests/test\_settings\_router.py, backend/tests/test\_worktree\_base.py, desktop/src/components/settings/\_\_tests\_\_/GeneralTab.reposDir.test.tsx, desktop/src/components/settings/\_\_tests\_\_/WorktreeBaseSection.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 backend-import-smoke --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 backend-problem-values --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 backend-security-scan --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 skills-lint --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 experts-lint --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 desktop-typecheck --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 desktop-contract-lint --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 desktop-build --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 version-check --run run\_66327ce4 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_66327ce4bb23 backend-bvt --run run\_66327ce4 → pass
- 9 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_66327ce4: 22 reached walks not run: the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this Hive, an environment reason
