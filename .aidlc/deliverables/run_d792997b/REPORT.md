# # A Brain that names internal toolchain skills can be dispatched to an SSH mach… · Audit through DELIVER

Delivered: # A Brain that names internal toolchain skills can be dispatched to an SSH machine ## What happened (2026-12-14, measured) A Brain whose repositories are all internal, and whose Project Agent modes na. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 25m 13s wall · 25m 13s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/4 findings closed (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 576k comparable · 473k input · 103k output · 20.8M cache reads, not counted · 21.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Carry internal skills per target Hive, or per Brain? → Per Brain: included when a Project Agent mode names one, pushed only to SSH machines that reach the private network. Why: A per-target package would give one Brain state two digests, which the Swarm Run freeze, the batch's one package and held\_hives cannot represent; a Brain that names none keeps its internal skills home everywhere, as before (BUILD report · swarmai, agent)
- D2 · How does the Hive know it may keep them? → SWARMAI\_CARRIER=ssh in its environment (hive\_ssh\_mode.active), which the Host's installer writes; the Host never asks the Hive. Why: The Host decides from its own hive\_instances record; the Hive's rule is a second, independent side, so a cloud Hive drops them even if sent (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4287d35d34d5: 6 pass, 0 fail, 0 not run
- test · swarmai @ d1acc5f95726: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_brain\_sync.py, backend/tests/test\_internal\_skills\_ssh\_hive.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 backend-import-smoke --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 backend-problem-values --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 backend-security-scan --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 skills-lint --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 experts-lint --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 version-check --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 lint-terms-diff --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 docs-frontmatter-diff --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d792997b7b17 backend-bvt --run run\_d792997b → pass (exit 0, recorded by task\_checks)
- .venv/bin/python -m pytest tests/test\_internal\_skills\_ssh\_hive.py -q --timeout=60 -x -p no:cacheprovider → pass (the change's own 40 tests (no check runs them))
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_d792997b: all 22 reached walks not\_run: runtime unavailable on this machine (the swarm-replay IMDS network rule is not in force in this microVM); desktop checks reported not affected
