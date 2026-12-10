# Correction for W2 (do not change anything else you did; the rest is accepted): · Audit through DELIVER

Delivered: Correction for W2 (do not change anything else you did; the rest is accepted): The new default isolates every internal build-workspace repository in a run worktree unless the repository commits \`.swar. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 39m 27s wall · 39m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 7/8 findings closed (15 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 738k comparable · 591k input · 148k output · 19.7M cache reads, not counted · 20.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · When a configured marker matches but git cannot read the committed pipeline.toml in time, edit in place or isolate? → Isolate. Why: a committed isolate = true might win over the marker, so unknown stays fail-closed as in round 1; the read is cached per commit, so this is rare (BUILD report · swarmai, agent)
- D2 · May the person set the markers through PUT /api/settings as well as config.json by hand? → Yes, with shape validation (422 on a malformed entry). Why: PUT is person\_only like the other person-set lists (swarm\_out\_private\_hosts); validation refuses a typo instead of storing it (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 3/26 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 8/26 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f718ceaab6b6: 3 pass, 0 fail, 0 not run
- test · swarmai @ 7a9f473e238d: 10 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/pipeline-run-worktree.md
- changed paths the targets ignore: backend/tests/test\_run\_worktree.py, backend/tests/test\_settings\_router.py, backend/tests/test\_worktree\_gates.py, backend/tests/test\_worktree\_signed\_authority.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-import-smoke --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-problem-values --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-security-scan --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf skills-lint --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf experts-lint --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf version-check --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf lint-terms-diff --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf docs-frontmatter-diff --run run\_efd6ac2f → pass (work-order check, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-bvt --run run\_efd6ac2f → pass (work-order check, exit 0)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_6328b964e3cf/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_run\_worktree.py tests/test\_settings\_router.py tests/test\_repo\_pipeline\_config.py tes → pass (358 tests: the touched modules plus round 1's binding/profile/teardown suites)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_efd6ac2f: runtime unavailable on this Hive: the replay network rule (swarmai-replay-imds.service) is not active, so every reached walk reports not\_run for an environment reason
