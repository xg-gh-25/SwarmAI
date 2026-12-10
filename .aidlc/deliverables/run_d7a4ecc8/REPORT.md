# # SHIP: an open red whose CI later turns green must close by itself · Audit through DELIVER

Delivered: # SHIP: an open red whose CI later turns green must close by itself ## What happened (2026-12-10, real incident) Commit 49a799b8a on main went red in CI run 48576236428: the frontend job failed on a f. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 22m 15s wall · 22m 15s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/3 findings closed (4 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 326k comparable · 263k input · 63k output · 8.2M cache reads, not counted · 8.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · When should rerun() read CI again instead of erroring? → whenever gh reran none of the failed runs, not only when gh's text says 'cannot be retried'. Why: the decision rests on a deterministic CI read, not on matching gh's stderr wording; a still-red read keeps the original error (BUILD report · swarmai, agent)
- D2 · Do red re-reads share the pending reads' per-pass bound? → no: their own MAX\_READS\_PER\_PASS bound. Why: sharing it would starve red re-reads while young pending shas fill every pass, which is when an unclosed red blocks other sessions (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 7ca9395dd308: 2 pass, 0 fail, 0 not run
- test · swarmai @ daf3c1f27d17: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_ship\_ci.py


TEST · swarmai:
- task\_checks run so\_d7a4ecc806cc backend-import-smoke --run run\_d7a4ecc8 (python scripts/smoke\_import.py) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc backend-problem-values --run run\_d7a4ecc8 (python scripts/lint\_problem\_values.py) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc backend-security-scan --run run\_d7a4ecc8 (python scripts/security\_scan.py) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc skills-lint --run run\_d7a4ecc8 (python scripts/lint\_skills.py) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc experts-lint --run run\_d7a4ecc8 (python scripts/lint\_experts.py) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc version-check --run run\_d7a4ecc8 (bash scripts/sync-version.sh check) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc backend-bvt --run run\_d7a4ecc8 (bash scripts/run\_bvt.sh) → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc lint-terms-diff --run run\_d7a4ecc8 (python scripts/lint\_terms.py --diff "$SWARM\_TASK\_BASE") → pass (exit 0, recorded by task\_checks)
- task\_checks run so\_d7a4ecc806cc docs-frontmatter-diff --run run\_d7a4ecc8 (python scripts/lint\_doc\_frontmatter.py --diff "$SWARM\_TASK\_BASE") → pass (exit 0, recorded by task\_checks)
- perl -e 'alarm 110; exec @ARGV' /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_d7a4ecc806cc/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_ship\_ci.py tests/test\_ship\_engine.py tests/test\_ship → pass (152 passed: ship\_ci (incl. 7 new tests), ship\_engine, ship\_e4)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · py -m scripts.feature\_map replay --affected --run run\_d7a4ecc8: environment: all 22 walks not\_run, 'runtime unavailable': the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive microVM; the change is backend-only (ship\_ci watch/rerun) with no UI surface
