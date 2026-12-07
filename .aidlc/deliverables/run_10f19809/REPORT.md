# Implement part A of the design "建好的 Brain 怎样吸收一份新文档：文档提炼入口" (r1, accepted by th… · Audit through DELIVER

Delivered: Implement part A of the design "建好的 Brain 怎样吸收一份新文档：文档提炼入口" (r1, accepted by the person): Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-07-ready-brain-document-intake.md in the SwarmAI Br. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 26m 45s wall · 26m 45s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/6 findings closed (7 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 577k comparable · 465k input · 111k output · 19.2M cache reads, not counted · 19.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Rewrite or refuse a unit whose scope is not the command's project? → The command refuses a unit whose scope is not project:&lt;P&gt; (world for General) instead of rewriting the scope; the judge's project\_outside\_brain check stays as the second line for units queued past the command. Why: the task lists what is overwritten (evidence) and dropped; scope is not in it, and silently re-scoping an agent's unit would hide a wrong declaration (BUILD report · swarmai, agent)
- D2 · How do a relative --source and an unknown --project resolve? → A relative --source resolves against the workspace root, not the shell cwd; the --project must be an existing Projects/&lt;P&gt; folder (or General). Why: deterministic, and an unknown project would otherwise route to the General Brain under that name (BUILD report · swarmai, agent)
- D3 · Guard the unit's evidence twice (drop + overwrite) or once? → Evidence is guarded by one overwrite at enqueue (not also dropped), so each guard is mutation-checkable. Why: a doubly guarded field survives every single mutation (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a57346eb5dfc: 11 pass, 0 fail, 0 not run
- test · swarmai @ 93dedee94e61: 10 pass, 0 fail, 1 not run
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
- changed paths under no target: AGENTS.md, docs/SwarmAI-Architecture-Design.md
- changed paths the targets ignore: backend/tests/test\_cdf\_document\_intake.py, backend/tests/test\_cdf\_engine\_core.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 backend-import-smoke --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 backend-problem-values --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 backend-security-scan --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 skills-lint --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 experts-lint --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 version-check --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 lint-terms-diff --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 docs-frontmatter-diff --run run\_10f19809 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_10f198097b52 backend-bvt --run run\_10f19809 → pass (exit 0 on the run's worktree)
- perl -e 'alarm 100; exec @ARGV or die' /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_10f198097b52/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_cdf\_document\_intake.py -q -p no:cacheprovider → pass (the change's own tests (20 cases), run by no check)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_10f19809: environment: 22 reached walks not run, runtime unavailable (the replay sandbox's IMDS network rule, swarmai-replay-imds.service, is not active on this Elastic Worker microVM); the change is backend CDF only and reaches no UI path
