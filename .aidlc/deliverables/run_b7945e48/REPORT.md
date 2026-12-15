# Implement the design "A review Bot's Work page: what needs the person, shown at… · Audit through DELIVER

Delivered: Implement the design "A review Bot's Work page: what needs the person, shown at once" in the SwarmAI repo. The design is accepted by the person: read the SwarmAI Brain's 2-understanding/knowledge/desi. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 25m wall · 1h 25m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 10/10 findings closed (13 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) · review coverage: correctness r1 read 87% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 899k input · 211k output · 56.6M cache reads, not counted · 57.7M billed · $22.74 book cost · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · How does 发到 CR send a kept comment, given no kept-comment publish path exists in the code? → 发到 CR copies the comment (file:line and text) and opens the change in the review system, then records a 'sent' choice; it does not write on the change. Why: The design names 'the existing kept-comment publish path', but none exists: kept comments are only read (GET /kept-comments) and post\_drafts/publish\_drafts run only inside an unattended review. A new route writing drafts in the person's name is a new off-machine write path the design did not specify; copying keeps it the person's click (BUILD report · swarmai, agent)
- D2 · Where do open changes not offered for approval (stale, waiting for the author, direction flagged) show? → A 4th collapsed part 还在审查中 lists open changes not offered for approval (waiting for the author, a direction the Bot flags, a state not read lately, already approved), each with why. Why: Otherwise a stale 'approve' row and rows waiting for the author would be on no part of the page while the top line counts their blocking comments (BUILD report · swarmai, agent)
- D3 · What does 建 ToDo 跟进 leave behind so the row does not come back? → 建 ToDo 跟进 records a 'todo' choice with the ToDo id; the row leaves the group like 不跟进. Why: Without a record the row comes back on the next read and invites a duplicate ToDo (BUILD report · swarmai, agent)
- D4 · Which Bots does the background refresh cover? → The background refresh covers every review Bot of the workspace, paused ones too, and none on a Hive. Why: The page shows a paused Bot's changes all the same and the calls are read-only; the store is kept where the person's logins and page are (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 11/27 tool calls
- correctness · review r1: read 87% of its prompt · 16/28 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 2/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 1/25 tool calls
- correctness · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 945a7de5a815: 8 pass, 0 fail, 0 not run
- test · swarmai @ 8a3ac83aba3d: 11 pass, 0 fail, 0 not run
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
- changed paths the targets ignore: backend/tests/test\_bots\_review\_table.py, desktop/src/components/layout/BotReviewTable.test.tsx
- expected results changed by this run:
  - .swarmai/features/features.yaml: + reach: Click Bots in the left nav, then the review Bot in the list; its Work page opens
  - .swarmai/features/features.yaml: + expect: Within 2 s the three groups show (ready to approve, merged without the fix, only for you) with "4 things need you"; the change whose state is stale is not offered for approval
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(page.getByTestId('bots-overlay')).toBeVisible();
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(row).toBeVisible();
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work).toHaveAttribute('data-page', 'work', { timeout: 2000 });
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId(\`bot-reviews-group-${group}\`)).toBeVisible({ timeout: 2000 });
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + expect(Date.now() - clicked).toBeLessThan(2000);
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId('bot-reviews-answer')).toHaveText('4 things need you');
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId('bot-reviews-approve-CR-1001')).toBeVisible();
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId('bot-reviews-approve-CR-1002')).toHaveCount(0);
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId('bot-reviews-merged-CR-1003')).toContainText('Cache never evicts');
  - .swarmai/features/specs/bots-review-work-page-t6vn.spec.ts: + await expect(work.getByTestId('bot-reviews-for-you-CR-1006')).toContainText('confidence 6');


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-import-smoke --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-problem-values --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-security-scan --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae skills-lint --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae experts-lint --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae version-check --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae lint-terms-diff --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae docs-frontmatter-diff --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-bvt --run run\_61dba574 → pass (exit 0 on the run's worktree)
- .venv/bin/python -m pytest tests/test\_hive\_work\_root.py -x -q --timeout=60 -p no:cacheprovider → pass (the change's own tests (11); no work order check runs them; fail on the base commit)
- 1 more in run_audit.json
