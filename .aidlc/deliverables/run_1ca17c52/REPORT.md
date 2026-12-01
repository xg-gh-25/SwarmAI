# Finish the Bots entry closeout: working swarmai:// deep links through Tauri plu… · Audit through DELIVER

Delivered: Finish the Bots entry closeout: working swarmai:// deep links through Tauri plugins and one parser, card summaries, weekly-report snapshots with a 12-week picker, a build-in-chat exit on the Add page,. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-build pass, version-check pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 13m wall · 1h 13m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/3 findings closed (3 test-closed, confirmed by review) · review coverage: security r1 read 48% of its prompt; correctness r1 read 63% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.3M comparable · 990k input · 321k output · 115.2M cache reads, not counted · 116.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · How does attention\_count count an SOP proposal and the escalation that asks for it? → Once, as proposal:&lt;id&gt;; escalation:&lt;id&gt; counts only open escalations that do not ask for a waiting proposal. Why: the Bot page shows them as one row and one decision (BotsOverlay waitingOf); counting both would show 2 for one action (DESIGN\_SPEC, agent)
- D2 · What does the ledger cache keep of an old wake? → Every field except context, research\_at, measure\_notes, loops, brains, notes and reason; facts reduced to each thread's ask\_kind; short repeated strings interned; the newest LAST\_WAKES wakes and everything after the oldest of them stay whole. Why: no reader of an old wake reads those fields (checked by grep and pinned by an equivalence test over summary, report, ladder, loops, hosting and proposals); the page shows the newest wakes whole (DESIGN\_SPEC, agent)
- D3 · How does a URL reach React when the app starts from the link? → Rust keeps one pending URL (the last), emits swarm://deep-link; the lazy handler subscribes first, then calls take\_deep\_link (take-once) on start and on every event. Why: no URL is lost before the listener exists, and a duplicate event takes nothing (DESIGN\_SPEC, agent)
- D4 · Which item link opens for a Bot that is not the Inbox Bot? → Its work page; the item is used only on the Inbox Bot, whose lanes are the Inbox. Why: Inbox items are shown only under the Inbox Bot (DESIGN\_SPEC, agent)
- D5 · What does the report snapshot store? → The rows the delivered message carried (report rows that have a number), with since = until - 7 days and until = delivery time. Why: those are the numbers the person was sent (DESIGN\_SPEC, agent)
- D6 · How is cargo check run on this Hive without GTK/WebKit development files? → Against pkg-config stub files outside the repo (check only, nothing linked); CI's Windows cargo check covers MSVC. Why: no root to install system packages; build scripts of the -sys crates only probe versions (DESIGN\_SPEC, agent)
- D7 · How does GET /api/bots keep its budget with many Bots? → ledger.derived: what a card needs (summary fields, weekly rows, proposal-escalation map) is computed once per ledger file state and kept while the file does not change, also after the Bot's records left the cache. Why: measured: with more Bots than MAX\_CACHED (4) every list read re-parsed every ledger (126 ms at 5 Bots, 532 ms at 20 on base); now 10.5 / 37 ms (BUILD report · swarmai, agent)
- D8 · How does the lazily loaded Bots service stay testable? → overlayQueries loads services/bots once and keeps the module promise (reset on a failed load). Why: vitest returned the real module to a second dynamic import of a vi.mock'ed one in a rendered test; one load also avoids repeated imports in production (BUILD report · swarmai, agent)
- D9 · What else does the ledger cache drop? → an old wake's cursors when a later wake the summary takes cursors from covers every input it has; trigger dicts shared. Why: the summary keeps only the newest cursor per input; 83.9 -&gt; 59.6 MB (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Use the deep-link plugin's JavaScript package (onOpenUrl/getCurrent) in the frontend instead of a Rust pending URL and a command. Not taken: adds an npm dependency and its code to the startup bundle that has about 1 kB of headroom; a URL that arrives before React listens is lost unless the Rust side keeps it anyway
- A3 · Fold every ledger reader (summary, report rows, ladder, loops, hosting) into incremental aggregates and keep no records in memory. Not taken: rewrites six modules' readers and duplicates their logic for hosted Bots (whose records come from packages); the slim projection keeps every reader unchanged, verified by one equivalence test, and halves the memory
- A4 · Recompute history weeks from today's ledger instead of storing snapshots. Not taken: a recomputed old week changes when records are added or direction constants change; the closeout §5.4 decides on stored snapshots
- A5 · Raise the main chunk cap for the new code. Not taken: the task forbids it; the Bots service can load on demand with the Bots page

Requirements analysis:

- conflict (R4.2): Closeout §5.3 counts escalation:&lt;id&gt; and proposal:&lt;id&gt; separately, but an SOP proposal's escalation is the same row and decision as the proposal on the Bot page (BotsOverlay waitingOf). Counting both would show 2 for one decision. → rewritten
- missing\_edge (R11.2): Some readers use heavy fields of old records (ladder.draft\_ask\_kinds reads facts\[thread\].ask\_kind; the page shows the last 20 wakes whole). The slim projection keeps those fields and the last wakes whole; an equivalence test covers every reader. → rewritten
- missing\_edge (R3.1): This Hive has no GTK/WebKit development files and no root. cargo check runs against pkg-config stubs of the system libraries (only the Rust code is checked; nothing is linked); CI's Windows job runs cargo check on MSVC. → confirmed
- missing\_edge (R8.1): .swarmai/\*\* is a person-only path on a Hive return: the dispatching session lands these walk files only by naming them reviewed. → confirmed
- vague (R3.2): The closeout's installed-bundle smoke on three OS runners cannot run here (no macOS/Windows runner, no GUI). Verification here: parser and link-writer tests, cargo check; the bundle smoke stays an open item. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 48% of its prompt · 16/28 tool calls
- correctness · review r1: read 63% of its prompt · 23/28 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 061d2914256e: 13 pass, 0 fail, 1 not run
- test · swarmai @ 31809854fe57: 15 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-27-bots.md, docs/design/2026-12-01-bot-weekly-report.md, docs/design/2026-12-01-bots-entry-closeout.md, docs/design/2026-12-01-bots-entry.md
- changed paths the targets ignore: backend/tests/test\_bots\_calendar\_input.py, backend/tests/test\_bots\_dm.py, backend/tests/test\_bots\_inbox\_delivery.py, backend/tests/test\_bots\_inbox\_digest.py, backend/tests/test\_bots\_inbox\_e2e.py, backend/tests/test\_bots\_l\_cards.py, backend/tests/test\_bots\_l\_handoff.py, backend/tests/test\_bots\_l\_history.py, backend/tests/test\_bots\_l\_ledger.py, backend/tests/test\_bots\_l\_links.py
- expected results changed by this run:
  - .swarmai/features/features.yaml: + reach: Click Bots in the left nav; the Inbox Bot says Not started; Write the goal, save it
  - .swarmai/features/features.yaml: + expect: The goal box in Settings is focused; once the goal is saved the Bot is Working and its status line is gone
  - .swarmai/features/features.yaml: + reach: Click Bots in the left nav while the Bots endpoints do not answer yet
  - .swarmai/features/features.yaml: + expect: The Inbox and its lanes show at once; the left list says the Bots are loading, then lists them
  - .swarmai/features/features.yaml: + reach: In Bots, start editing a reply's draft, open Sources, come back to the reply lane
  - .swarmai/features/features.yaml: + expect: The draft box holds the half-written text
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(bots).toBeVisible();
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(bots).toBeInViewport({ ratio: 1 });
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(strip).toContainText('Not started');
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(goal).toBeFocused();
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(page.getByTestId('bot-goal-current')).toHaveText('Everyone who waits on my reply gets one.');
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(page.getByTestId('bot-status')).toBeHidden();
  - .swarmai/features/specs/bots-inbox-bot-goal-r4wk.spec.ts: + await expect(page.getByTestId('bots-item-inbox')).toContainText('Working');
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(inbox).toBeVisible();
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(inbox).toBeInViewport({ ratio: 1 });
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(page.getByTestId('inbox-lane')).toBeVisible();
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(page.getByTestId('bots-list-loading')).toBeVisible();
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(page.getByTestId('bots-list-loading')).toBeHidden();
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(page.getByTestId('bots-empty')).toBeVisible();
  - .swarmai/features/specs/bots-inbox-while-slow-m8qd.spec.ts: + await expect(inbox).toBeVisible();


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d backend-import-smoke --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d backend-problem-values --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d backend-security-scan --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d skills-lint --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d experts-lint --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d version-check --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d lint-terms-diff --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d docs-frontmatter-diff --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d desktop-typecheck --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_1ca17c52482d desktop-contract-lint --run run\_1ca17c52 → pass (exit 0 on this run's worktree)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_1ca17c52: all 21 reached walks not\_run: runtime unavailable (the replay sandbox's IMDS network rule is not in force on this Hive, no root)
