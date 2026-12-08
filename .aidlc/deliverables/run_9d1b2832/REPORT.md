# Implement the core of the Bots "review" work in the swarmai repo, as designed i… · Audit through DELIVER

Delivered: Implement the core of the Bots "review" work in the swarmai repo, as designed in docs/design/2026-12-08-bots-review.md (reviewed and accepted; read it whole, then the docstrings of backend/core/bots/{. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 29m wall · 1h 29m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 15/15 findings closed (16 reported; within 10 lines of one file they count once) (12 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.6M comparable · 1.3M input · 317k output · 104.9M cache reads, not counted · 106.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where is the per-change cursor kept? → In the ledger's new \`review\` records (stage drafted / publishing / done); review.cursor() reads the last done revision per &lt;source&gt;:&lt;change&gt;. Why: The cursor must advance per thread after that thread's record is written; one record per change does exactly that and also carries the refs that deduplicate drafts after a crash (BUILD report · swarmai, agent)
- D2 · What counts as already tried for publishing? → A \`publishing\` stage record is written right before the one publish call; any earlier one means never again. Why: A crash during the call is an unknown outcome, which the design says is never retried (BUILD report · swarmai, agent)
- D3 · Where does the review scope come from? → The repositories bound (bindings\[\].repo, a GitHub clone's owner/name, governed\_assets code-repo names) by the Brains the policy reads, computed at acceptance (and at the Bot page's add of code\_review); a change is reviewed only when every package it names is in it. Why: §3.6: Brain bindings decide, a newly bound package waits for the person's acceptance (BUILD report · swarmai, agent)
- D4 · Images pointing to the change itself? → Every image is taken out; only links to the change or its packages (an optional package\_links(thread) of the source) stay. Why: An image loads by itself and could carry data in its query; a review comment needs none (BUILD report · swarmai, agent)
- D5 · A hosted wake of a review Bot? → Reviews nothing; recorded as an input that could not be read (reviews run only on the Bot's own machine). Why: The Host does not take \`review\` records from a hosted machine, so a hosted review would draft again on every wake (BUILD report · swarmai, agent)
- D6 · Does the Inputs map list code\_review? → Only when its adapter is installed here or a Bot uses it. Why: Keeps the map of a machine without review sources as before (BUILD report · swarmai, agent)
- D7 · Per-Bot spend of a review session → No new attribution: each review record names its session id, which the usage ledger's rows carry. Why: The same join research uses today; a second mechanism would add nothing (BUILD report · swarmai, agent)
- D8 · Accept and enable with the method the page showed → Optional method\_sha on AcceptIn / EnableIn, checked when given. Why: §8 does not name it; optional keeps the parallel Bots page working while letting it pin the text it showed (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 11/27 tool calls
- correctness · review r1: read 100% of its prompt · 12/28 tool calls
- security · review r1: read 100% of its prompt · 9/27 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 14/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r1: read 100% of its prompt · 10/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 2/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5db9122e31a5: 11 pass, 0 fail, 0 not run
- test · swarmai @ 05d2c39dbbdf: 15 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_bots\_hosting.py, backend/tests/test\_bots\_review.py, backend/tests/test\_bots\_runtime.py, backend/tests/test\_knowledge\_md\_retired.py, desktop/src/components/layout/BotKeptComments.test.tsx, desktop/src/components/layout/BotsDrafts.test.tsx, desktop/src/components/layout/BotsPageFixes.test.tsx, desktop/src/components/layout/botsText.test.ts


TEST · swarmai:
- py -m scripts.task\_checks run so\_9d1b28321a42 backend-import-smoke --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 backend-problem-values --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 backend-security-scan --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 skills-lint --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 experts-lint --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 desktop-typecheck --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 desktop-contract-lint --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 desktop-build --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 version-check --run run\_9d1b2832 → pass
- py -m scripts.task\_checks run so\_9d1b28321a42 backend-bvt --run run\_9d1b2832 → pass
- 7 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · .venv/bin/python -m pytest -q --timeout=60 tests/test\_context\_directory\_loader.py -k test\_steering\_carveout\_has\_real\_consumer: fails the same way on the run's base: the STEERING template has no Slack Bot section; unrelated to Bots

## Not run (the agent's reason, not checked)

- swarmai · py -m scripts.feature\_map replay --affected --run run\_9d1b2832: all 22 reached walks not run: the replay sandbox's network rule (swarmai-replay-imds) is not in force on this Elastic Workers microVM (environment, not code)
