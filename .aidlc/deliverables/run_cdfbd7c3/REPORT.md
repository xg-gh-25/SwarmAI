# Internal Brains' copies of the internal toolkit's skills and gates go stale: re… · Audit through DELIVER

Delivered: Internal Brains' copies of the internal toolkit's skills and gates go stale: refresh unmodified copies, keep modified ones. Problem (observed on a real install): \`backend/core/swarm\_workspace\_manager. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 24m 17s wall · 24m 17s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/5 findings closed (7 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 508k comparable · 409k input · 98k output · 12.8M cache reads, not counted · 13.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where does a replaced copy go? → Projects/&lt;P&gt;/.artifacts/internal-provisioning/replaced/&lt;id&gt;/ (moved, never deleted). Why: core.preserve's store prunes entries after 30 days; .artifacts/ stays with the Brain, never travels to a Hive, and the packager excludes it (BUILD report · swarmai, agent)
- D2 · What does a copy that already equals the toolkit need? → Up to date whatever its record says; it is (re)recorded. Why: recovers a sync that stopped before writing the record, and a person who took the toolkit's version by hand, without ever overwriting anything (BUILD report · swarmai, agent)
- D3 · Which dropped skills are reported? → Only those the record names. Why: only a recorded copy is known to have come from the toolkit; a Brain's own private-prefixed skill would otherwise be misreported (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a2f9725783ff: 3 pass, 0 fail, 0 not run
- test · swarmai @ 3fec32f66321: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_bind\_code\_host\_profiles.py, backend/tests/test\_internal\_provisioning\_refresh.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 backend-import-smoke --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 backend-problem-values --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 backend-security-scan --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 skills-lint --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 experts-lint --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 version-check --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 lint-terms-diff --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 docs-frontmatter-diff --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_cdfbd7c32ed1 backend-bvt --run run\_cdfbd7c3 → pass (task\_checks exit 0)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_cdfbd7c32ed1/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_internal\_provisioning\_refresh.py -q --timeout=60 -p no:cacheprovider → pass (the change's own 24 tests (no work-order check runs this file))
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_cdfbd7c3: environment: all 22 reached UI walks not run, runtime unavailable (the replay sandbox's metadata-service network rule is not active on this microVM); the change is backend provisioning with no UI surface
