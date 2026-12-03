# Part A of the design (section 9, row A): the retention rule and the ledger lock. · Audit through DELIVER

Delivered: Part A of the design (section 9, row A): the retention rule and the ledger lock. Implement exactly sections 3.1, 3.2, 3.3, 3.4, 3.5 and 5.1 of the design: - \`core/feature\_map/ledger.py\`: an exclusive. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 48m 8s wall · 48m 8s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 2/2 findings closed (2 test-closed, confirmed by review) · CF-3cdffa04: no mutation check (the fix is the test's own inventory data (tests/cdf\_materializer\_allowlist.txt), not product code; the reported test was red before it (unlisted=\[\_locked,\_remov) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 735k comparable · 562k input · 173k output · 25.3M cache reads, not counted · 26.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 19 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Does the sweep delete a kept line's evidence after 7 days, given §3.5's wording? → Evidence of a kept line is deleted by the 7-day rule; the line itself is never edited. Why: §3.1 (7 days) and §3.5 ('folders named by the lines it drops') contradicted; lines live 30 days, so the literal §3.5 reading would keep evidence 30 days. Design §3.5 text fixed in the same change (BUILD report · swarmai, agent)
- D2 · Are evidence folders deleted while holding the ledger lock? → Folders are deleted after the ledger lock is released. Why: concurrency review: rmtree under the lock blocked other appends; a new line only ever names a new folder (BUILD report · swarmai, agent)
- D3 · Where does T8's run\_owner\_gate test go? → T8's gate test lives in test\_session\_worktree\_rewrite.py; there is no test\_run\_owner\_gate.py. Why: that file holds the gate's export tests; design §7 updated (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 14/26 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5a4e79be997d: 5 pass, 0 fail, 0 not run
- test · swarmai @ 160740152556: 14 pass, 0 fail, 1 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-11-18-feature-map.md, docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_feature\_map\_cli.py, backend/tests/test\_feature\_map\_ledger.py, backend/tests/test\_feature\_map\_pipeline.py, backend/tests/test\_session\_worktree\_rewrite.py, desktop/src/components/layout/\_\_tests\_\_/PipelineRunCard.featureChecks.test.tsx, desktop/src/services/pipelines.test.ts


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b backend-import-smoke --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b backend-problem-values --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b backend-security-scan --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b skills-lint --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b experts-lint --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b desktop-typecheck --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b desktop-contract-lint --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b desktop-build --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b version-check --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_319b9b9f303b backend-bvt --run run\_319b9b9f → pass (task\_checks: exit 0 on the run's worktree)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_319b9b9f: all 21 reached walks not\_run: runtime unavailable on this machine (the replay user's instance-metadata network rule, swarmai-replay-imds.service, is not active here); an environment reason, listed
