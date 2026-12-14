# Correction from the person, before you go further: the wake rule must not be re… · Audit through DELIVER

Delivered: Correction from the person, before you go further: the wake rule must not be review-specific. "你别只看CR, 我们还有Inbox bot 将来还有其它bots 你能系统化的做Bots 吗？" R1 of the design is replaced by the text below (the Brai. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 2h 10m wall · 2h 10m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 17/17 findings closed (20 reported; within 10 lines of one file they count once) (14 test-closed, confirmed by review) · review coverage: security r1 read 33% of its prompt; correctness r1 read 49% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.8M comparable · 1.4M input · 408k output · 133.6M cache reads, not counted · 135.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Gate wakes per input, not per Bot → A Bot is woken for an input only while that input answers; an unreadable input makes it offline with the fix but does not stop another input of the same Bot from waking it. Why: An Inbox Bot whose calendar is down must still handle its Inbox. Rejected: Never waking an offline Bot at all (BUILD report · swarmai, agent)
- D2 · Default goal is shown as data, not as the person's words → With no goal of the person's, the research and review prompts say it works to its definition's keeps line (fenced bot data) instead of inlining keeps as 'the person's words'. Why: bot.yaml is a workspace file; its text must not get the authority of the person's own goal. Rejected: Copying keeps into the goal slot of the prompt (BUILD report · swarmai, agent)
- D3 · No retry spacing → Work a failed wake left is outstanding and is woken at the next check of its input (POLL\_EVERY\_S, else CHECK\_EVERY\_S = 300 s); review tries still stop after REVIEW\_TRIES. Why: The task deletes \_failed\_on\_input and its spacing; the 300 s default check bounds repeated failures. Rejected: An exponential backoff on the failure streak (BUILD report · swarmai, agent)
- D4 · Calendar outages stay the mail source's to report → The calendar input answers 0 outstanding while Outlook cannot be read and never makes the Bot offline. Why: Its documented rule: the mail source on the same access shows the fix; one Needs You item per problem. Rejected: Reporting the calendar as an unhealthy input (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 33% of its prompt · 18/30 tool calls
- correctness · review r1: read 49% of its prompt · 20/30 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 16/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 12/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2c22aa63923e: 5 pass, 0 fail, 0 not run
- test · swarmai @ ca6ade3cb1c1: 15 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-14-bots-restart-reconcile.md
- changed paths the targets ignore: backend/tests/bots\_fixtures.py, backend/tests/test\_bots\_drafts.py, backend/tests/test\_bots\_hosting.py, backend/tests/test\_bots\_inbox\_e2e.py, backend/tests/test\_bots\_inbox\_measures.py, backend/tests/test\_bots\_inbox\_template.py, backend/tests/test\_bots\_k\_ledger.py, backend/tests/test\_bots\_k\_wake.py, backend/tests/test\_bots\_loops.py, backend/tests/test\_bots\_page\_fixes.py


TEST · swarmai:
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a backend-import-smoke --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a backend-problem-values --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a backend-security-scan --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a skills-lint --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a experts-lint --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a desktop-typecheck --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a desktop-contract-lint --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a desktop-build --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a version-check --run run\_1175dae1 → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_b0439e39d38a backend-bvt --run run\_1175dae1 → pass
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · $SWARM\_BACKEND\_BIN py -m scripts.feature\_map replay --affected --run run\_1175dae1: every reached walk was not run: runtime unavailable on this machine (the replay sandbox's network rule, swarmai-replay-imds.service, is not active here); nothing failed
