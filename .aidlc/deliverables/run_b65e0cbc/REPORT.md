# # Part B — CDF parks units for a Brain that is still being set up, and releases… · Audit through DELIVER

Delivered: # Part B — CDF parks units for a Brain that is still being set up, and releases them when it is ready (design §3.2) Goal: while a Brain's \`.artifacts/setup.json\` says \`setting-up\`, CDF units routed to. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 47m 27s wall · 47m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 3/3 findings closed (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 762k comparable · 615k input · 147k output · 40.6M cache reads, not counted · 41.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · where in run\_unit\_v2 to park → after the final destination (after the every-turn admission and its reroute), only for store DDD of a Brain holds\_cdf holds. Why: a unit first bound for MEMORY can be rerouted into the Brain's DDD; a todo, a reference or an event is not written into the Brain's documents (BUILD report · swarmai, agent)
- D2 · how a released unit avoids being parked again while the Brain still reads setting-up → one predicate ddd\_setup\_state.holds\_cdf (setting-up, resumes not spent, unit younger than 7 days by its inbox created\_at) decides both parking and release. Why: no marker to keep in sync; a unit whose arrival is unknown is not held (written as before) (BUILD report · swarmai, agent)
- D3 · what 'resume budget spent' means → MAX\_RESUMES made and the last at least RESUME\_GAP\_S old. Why: the third automatic resume is a running setup; releasing at its start would write beside it (BUILD report · swarmai, agent)
- D4 · which job releases on spent resumes and age → CDF's own maintenance pass (worker \_maintain, at startup and daily), not the brain-setup-resume job. Why: the job runs only where jobs run (macOS daemon, Hive); CDF runs on every desktop. It also catches a ready written by the P6 off-host fallback and the race where a unit parks just after the ready release (BUILD report · swarmai, agent)
- D5 · how the hub texts count repositories once local-root notices are one per Brain → count-free texts (Reads new repositories; chip counts Brains). Why: pendingBySource counts items, so the old texts would say '1 new repository' for 11 (BUILD report · swarmai, agent)
- D6 · backlog age in queries.health → exclude every PARKED\_DEFER\_REASONS reason, not only missing\_section. Why: the design said parked units are already outside health; this lane-age query hard-coded missing\_section (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 11/26 tool calls
- correctness · review r1: read 100% of its prompt · 23/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ cac3a06b1079: 9 pass, 0 fail, 0 not run
- test · swarmai @ eae0b4c27585: 14 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_cdf\_brain\_setup\_parking.py, backend/tests/test\_cdf\_timeline\_entry.py, backend/tests/test\_code\_intel\_auto\_ownership.py, desktop/src/components/layout/BrainHub.test.tsx, desktop/src/components/layout/BrainMapView.test.tsx, desktop/src/components/layout/brainMapModel.test.ts


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 backend-import-smoke --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 backend-problem-values --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 backend-security-scan --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 skills-lint --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 experts-lint --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 version-check --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 lint-terms-diff --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 docs-frontmatter-diff --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 desktop-typecheck --run run\_b65e0cbc → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b65e0cbc0c99 desktop-contract-lint --run run\_b65e0cbc → pass
- 6 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · python -m pytest tests/test\_cdf\_\*.py tests/test\_ingest\_reroute\_hint.py tests/test\_ingestion\_hygiene.py -q --timeout=90 --maxfail=1000 (four groups): all pass but 3 that fail the same way on the run's base and touch none of this change: test\_cdf\_agent\_decides\_review\_fixes::test\_corrections\_are\_read\_from\_the\_window (its three units share one session and title, so the one-per-(session,title) rule returns none in the window), test\_cdf\_chat\_coexisten

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b65e0cbc: runtime unavailable on this Hive: the swarm-replay metadata-service network rule (swarmai-replay-imds.service) is not active on this microVM; all 22 reached features not\_run for that environment reason
