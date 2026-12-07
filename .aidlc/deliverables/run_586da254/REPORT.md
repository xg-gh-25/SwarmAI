# # Part C — a deterministic reading plan for a new Brain's first knowledge (desi… · Audit through DELIVER

Delivered: # Part C — a deterministic reading plan for a new Brain's first knowledge (design §3.3) Goal: a new Brain with many repositories gets its first entries from several readers without duplicates, because. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 26m 0s wall · 26m 0s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/5 findings closed (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 559k comparable · 454k input · 106k output · 14.8M cache reads, not counted · 15.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · How is one-owner-per-section kept when a shard exceeds the budget? → Ownership is a (doc, section, subject) slot; a split shard's part k owns its sections with subject '&lt;subject&gt;#k', for the facts its own inputs state. Why: keeps one owner per slot when a shard exceeds the budget without cutting a document; a single input over the budget is its own part marked over\_budget (BUILD report · swarmai, agent)
- D2 · Who writes IMPROVEMENT What to Watch For gaps? → IMPROVEMENT What to Watch For has no owner: any reader writes gaps about its own inputs; a '&lt;Section&gt;: no evidence yet' gap only for a section it owns with subject 'brain', else P2d writes it from need\_gap after the apply. Why: per-repo sections are shared by several repo shards, so their 'no evidence' gap would be written once per reader (BUILD report · swarmai, agent)
- D3 · How do DISTILL files enter the plan? → DISTILL files enter the plan as --material PATH (absolute, existing, non-secret, sorted). Why: they are not in survey.json; sorting keeps the same input giving the same plan (BUILD report · swarmai, agent)
- D4 · Regenerate the eval golden cases that quote the skill's P2b section? → Regenerated templates/eval/golden\_set.yaml (outside the listed files). Why: the eval cases quote the skill's P2b section verbatim and their drift test requires regeneration after any edit of it; no other part edits that section (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 73afa3b94687: 3 pass, 0 fail, 0 not run
- test · swarmai @ 93e2b5448df0: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_brain\_bootstrap\_apply.py, backend/tests/test\_brain\_bootstrap\_plan.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 backend-import-smoke --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 backend-problem-values --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 backend-security-scan --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 skills-lint --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 experts-lint --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 version-check --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 backend-bvt --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 lint-terms-diff --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_586da254e2c2 docs-frontmatter-diff --run run\_586da254 → pass (exit 0 on the run's worktree (task\_checks record))
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_586da254e2c2/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_brain\_bootstrap\_plan.py tests/test\_brain\_bootstrap\_apply.py -q -x --timeout=60 -p no → pass (96 tests: the change's own tests (invariants 9, 10, single --entries file), not run by any work-order check)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_586da254: environment: all 22 reached walks not\_run, runtime unavailable: the replay sandbox's metadata-service network rule (swarmai-replay-imds.service) is not active on this worker microVM; no walk failed. The change has no UI and no endpoint change: the walks are reached only because they own SKILL.md / a
