# Part B of the design (section 9, row B): run evidence leaves the workspace's gi… · Audit through DELIVER

Delivered: Part B of the design (section 9, row B): run evidence leaves the workspace's git (section 4). - \`core/swarm\_workspace\_manager.py\`: add \`Projects/\*/.artifacts/runs/\*/artifacts/feature-checks/\` to \`GITI. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 22m 6s wall · 22m 6s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 2/2 findings closed (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 350k comparable · 276k input · 74k output · 10.3M cache reads, not counted · 10.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 19 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Which pathspec untracks the evidence? → :(glob)Projects/\*/.artifacts/runs/\*/artifacts/feature-checks/\*\*. Why: a plain pathspec \* crosses /, the gitignore \* does not; a deeper path would be untracked then re-added by git add -A with the marker already written (review round 1, reproduced in a scratch repo) (BUILD report · swarmai, agent)
- D2 · When may the untrack run? → only while every tracked file under the pathspec is git check-ignore'd (all or nothing). Why: without the rule the next auto-commit re-adds the files and the marker would stop retries; a partial untrack cannot tell a missing rule from a person's \! exception (review round 2 LOW, kept deliberately and documented) (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5529a1b2e744: 2 pass, 0 fail, 0 not run
- test · swarmai @ a72f39aeb963: 10 pass, 0 fail, 1 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_swarm\_workspace\_manager.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 backend-import-smoke --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 backend-problem-values --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 backend-security-scan --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 skills-lint --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 experts-lint --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 version-check --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 lint-terms-diff --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 docs-frontmatter-diff --run run\_1147f948 → pass (task\_checks exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1147f948f971 backend-bvt --run run\_1147f948 → pass (task\_checks exit 0)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_1147f948f971/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_swarm\_workspace\_manager.py tests/test\_cdf\_materializer\_static.py tests/test\_projecti → pass (148 passed, incl. T7 class TestFeatureCheckEvidenceLeavesGit (8 tests), red before the change)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_1147f948: all 21 reached walks not\_run: runtime unavailable on this Hive (swarmai-replay-imds.service, the replay sandbox's IMDS network rule, is not active; loading it needs root). The change is a backend workspace migration with no UI surface.
