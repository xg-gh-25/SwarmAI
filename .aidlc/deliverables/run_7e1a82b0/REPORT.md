# Implement docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md … · Audit through DELIVER

Delivered: Implement docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md (status settled; the owner decided §6: E2 is kept, Hive native tasks only record). Read the whole design first; it cites. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 28m wall · 1h 28m active · no baseline yet (1/5 runs) |
| Quality | PASS | 1/1 verification · 6/6 findings closed (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 841k input · 223k output · 59.9M cache reads, not counted · 61.0M billed · $23.16 book cost · host-session responses in the run window · no baseline yet (1/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Which checkout state lets a landing fetch and follow the upstream? → landing\_point requires follow\_refusal None (clean checkout), not only branch + no operation. Why: the design says 'follow\_refusal'; a dirty checkout then lands as before rather than risk git refusing the upstream fast-forward over the person's edits (BUILD report · swarmai, agent)
- D2 · Where does the LG-4 main-behind fix apply? → LG-4 main-behind fix applied to both the automatic land and the person's run-land. Why: same LG-4 rule; the task asks the new onto to follow the rule the main-behind path uses, which was failing (BUILD report · swarmai, agent)
- D3 · What does rebased\_past\_build compare? → rebased\_past\_build = origin delivered on is not an ancestor of the landed local tip. Why: the deterministic fact SHIP has; covers upstream-moved-after-landing and Hive native tasks; an E2-carried report is not visible to SHIP and is already marked in the run REPORT (BUILD report · swarmai, agent)
- D4 · When does the Host ask a Hive to reclaim, and what is recorded? → the Host asks reclaim on every disk\_full look, throttled to once per machine per 30 min by a timestamp; a Hive that did not answer leaves no record. Why: design 2.1 point 2; no recorded failure for a machine never reached keeps the words truthful (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 18/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4b7200efe143: 10 pass, 0 fail, 0 not run
- test · swarmai @ 06d881a88a7e: 14 pass, 0 fail, 0 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ canvas-feature-checks-w3nq · a native session's replay shows in its Canvas Changes tab [compact] pass
  - artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ canvas-feature-checks-w3nq · a native session's replay shows in its Canvas Changes tab [regular] pass
  - artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - artifacts/feature-checks/swarmai/35/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - artifacts/feature-checks/swarmai/36/0-0-test-finished-1.png
- ✓ bots-inbox-bot-goal-r4wk · the Inbox Bot runs to its default goal, and to the person's once written [compact] pass
  - artifacts/feature-checks/swarmai/37/0-0-test-finished-1.png
- ✓ bots-inbox-bot-goal-r4wk · the Inbox Bot runs to its default goal, and to the person's once written [regular] pass
  - artifacts/feature-checks/swarmai/38/0-0-test-finished-1.png
- ✓ bots-review-work-page-t6vn · a review Bot's Work page shows what needs the person at once [compact] pass
  - artifacts/feature-checks/swarmai/39/0-0-test-finished-1.png
- ✓ bots-review-work-page-t6vn · a review Bot's Work page shows what needs the person at once [regular] pass
  - artifacts/feature-checks/swarmai/40/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [compact] pass
  - artifacts/feature-checks/swarmai/41/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [regular] pass
  - artifacts/feature-checks/swarmai/42/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [compact] pass
  - artifacts/feature-checks/swarmai/43/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [regular] pass
  - artifacts/feature-checks/swarmai/44/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_build\_workspace\_reclaim.py, backend/tests/test\_pipeline\_v1\_land\_on\_latest.py, backend/tests/test\_ship\_delivery.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 backend-import-smoke --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 backend-problem-values --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 backend-security-scan --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 skills-lint --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 experts-lint --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 version-check --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 lint-terms-diff --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 docs-frontmatter-diff --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7e1a82b0f463 backend-bvt --run run\_7e1a82b0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7e1a82b0 → pass (45 walks pass, 0 fail)
- 4 more in run_audit.json
