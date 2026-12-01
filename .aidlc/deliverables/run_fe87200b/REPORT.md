# Fix the twelve Bots K defect groups in backend/core/bots and the named Inbox mo… · Audit through DELIVER

Delivered: Fix the twelve Bots K defect groups in backend/core/bots and the named Inbox modules, each reproduced by a red test against the real modules first. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 22m wall · 1h 22m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 10/11 findings closed (12 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · review coverage: security r1 read 32% of its prompt; correctness r1 read 71% of its prompt · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.4M comparable · 1.1M input · 342k output · 108.7M cache reads, not counted · 110.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · How is owner-only use decided for an automatic send? → Each proposal's context record carries the group's Brains with their visibility and the files research read; \_owner\_only\_used is true when any unit, Brain or read is owner-only (a read path under an owner-only Brain's folder). Why: research can read every file of its group's Brains, and a note citing an unknown unit keeps its text: only what research could reach bounds what a draft may hold (DESIGN\_SPEC, agent)
- D2 · Where is the thread counterpart checked? → InboxAdapter.auto\_send, before send\_prepared, for a thread-kind class: the thread is fetched fresh and the newest message not by the person must be by the class counterpart; otherwise it returns held and the executor records hold. Why: only the Inbox knows who wrote what; the executor stays channel-blind (DESIGN\_SPEC, agent)
- D3 · How are the new protected records keyed? → record\_hashes.KINDS gains state, watch, definition and visibility; visibility is one global row under the reserved id '\*', definition is checked only once the Bot has an acceptance; schema v32 records a baseline of the files as they are for Bots that exist (definition only for accepted ones). Why: a draft's bot.yaml is not a running Bot's; an install upgraded without a baseline would stop every Bot (DESIGN\_SPEC, agent)
- D4 · What runs a measure script? → core/bots/sandbox.py builds sandbox-exec (macOS) or bwrap (Linux) argv: no network, reads of the Bot folder, the interpreter and system libraries only, writes to a fresh temp dir; without one the script runs as before and measure\_sandbox() states why, shown in draft\_view. Why: the product's sandbox primitives; no second implementation (DESIGN\_SPEC, agent)
- D5 · Where does a follow-up draft go? → InboxAdapter.follow\_up\_draft: the thread's newest item by (source\_id, thread\_key) in any state; a replied or done item is reopened so the person can send it; a dismissed one is not; maker bots:&lt;bot&gt;:follow-up:&lt;loop item&gt;, once per loop. Why: the person's own reply closed the REPLY item, and send refuses an item that is not open (DESIGN\_SPEC, agent)
- D6 · What happens to open loops recorded with the old &lt;source&gt;:&lt;thread&gt; id? → loops.normalize\_items maps a loop's thread through its input adapter's optional loop\_thread\_id(loop); the Inbox adapter answers bot\_input.thread\_id from the loop's ref. Why: thread activity must still close loops opened before the change (DESIGN\_SPEC, agent)
- D7 · How is a due tracked item handled? → It joins the open-loop reminders (once a day, settled after the wake's message) and no longer starts research; executor.close\_tracked closes a non-loop item (the route is the router package's). Why: the same once-a-day machinery already exists and is settled from the message's real outcome (DESIGN\_SPEC, agent)
- D8 · How is the ledger read incrementally? → A per-Bot cache of parsed records keyed on (st\_dev, st\_ino) with the byte offset parsed up to and a digest of the 4 KiB before it; a grown file parses only its tail up to the last newline; anything else reparses whole. summary() results are cached per (generation, since) and returned as copies. Why: the ledger is append-only through one writer; a rewrite or truncation is still caught by the digest and size (DESIGN\_SPEC, agent)
- D9 · How does a crashed or cancelled wake leave a trace? → runner.wake keeps a per-wake holder; an Exception writes a best-effort failed wake record on the bots pool, a CancelledError writes it synchronously and re-raises; escalation ids hash the action, thread and text, and an open one is not written again. Why: the failure streak counts failed records only (DESIGN\_SPEC, agent)
- D10 · Where does the follow-up draft land when the person's reply closed the thread's item? → On the thread's newest item, reopened so the person can send it from the app; a dismissed item is left alone. Why: send refuses an item that is not open; a draft no one can send does not do what the reminder line promises (BUILD report · swarmai, agent)
- D11 · Which of two non-timer triggers queued during a wake leads? → The newest; the older goes into also (a timer always leads). Why: keeps the existing behaviour for inputs (test\_bots\_triggers) while never losing a timer (BUILD report · swarmai, agent)
- D12 · When is a missing state.json a change? → Only for an accepted Bot with a non-empty row; every acceptance writes state.json when there is none. Why: stale rows of a removed Bot must not stop its successor, while a removed state.json must not resume a paused Bot (BUILD report · swarmai, agent)
- D13 · Is a Slack channel target public? → Yes, every non-DM channel: Slack does not say on every backend whether it is private. Why: the safe side, as an unknown recipient counts as outside; it changes channel class ids and old drafts' target\_sha, so earlier approvals of channel classes are held for the person (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Deny research any owner-only Brain whenever the policy has auto classes, and leave the context record as it is. Not taken: it takes Brain knowledge away from every draft the person sends by hand, to protect only the few that could go automatically; recording what the group could read keeps research whole and holds just the automatic send
- A3 · Move the ledger to SQLite to make reads incremental. Not taken: a new store, a migration of every ledger and a new writer; an append-only JSONL with a parsed cache gives the same read cost without changing the format the Host, the hosted outbox and the tests rely on
- A4 · A custom unshare-based sandbox for measure scripts on Linux machines without bubblewrap. Not taken: a second sandbox implementation the product does not have elsewhere; the product's sandbox is bubblewrap on Linux and sandbox-exec on macOS (as for jobs), and where neither exists the limit is stated at acceptance

Requirements analysis:

- missing\_edge (R7.2): open loops recorded before the id change carry the old &lt;source&gt;:&lt;thread&gt; id; they are normalized through the Inbox adapter so thread activity still closes them → rewritten
- missing\_edge (R3.1): existing installs have no rows for the new kinds; a schema migration v32 records a baseline for Bots enabled at upgrade time, drafts get none → rewritten
- missing\_edge (R4.2): this Hive has no bubblewrap and is not macOS: the sandbox is verified by command construction here, and its absence path end to end → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 32% of its prompt · 27/28 tool calls
- correctness · review r1: read 71% of its prompt · 27/28 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r2: read 100% of its prompt · 14/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a5e264347ce1: 7 pass, 0 fail, 0 not run
- test · swarmai @ 065bfe520d68: 11 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not_run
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
- changed paths under no target: docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/test\_bots\_calendar\_input.py, backend/tests/test\_bots\_drafts.py, backend/tests/test\_bots\_hosting.py, backend/tests/test\_bots\_inbox\_digest.py, backend/tests/test\_bots\_k\_leaks.py, backend/tests/test\_bots\_k\_ledger.py, backend/tests/test\_bots\_k\_records.py, backend/tests/test\_bots\_k\_sandbox.py, backend/tests/test\_bots\_k\_wake.py, backend/tests/test\_bots\_ladder.py


TEST · swarmai:
- bash scripts/run\_bvt.sh → pass (95 curated files, 1631 tests, exit 0, on the final reviewed tree)
- .venv/bin/python -m pytest tests/test\_bots\_k\_leaks.py tests/test\_bots\_k\_records.py tests/test\_bots\_k\_sandbox.py tests/test\_bots\_k\_wake.py tests/test\_bots\_k\_ledger.py -x -q -p no:cacheprovider --timeou → pass (the change's tests on the final tree)
- .venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_inbox\_slack\_button.py tests/test\_inbox\_source\_slack.py tests/test\_inbox\_send.py tests/test\_inbox\_parallel\_migrations.py tests/test\_inbox\_draf → pass (the existing tests of every touched module: 210 + 241 passed)
- python scripts/smoke\_import.py → pass (779 modules)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (no new HIGH)
- python scripts/lint\_skills.py → pass (exit 0)
- python scripts/lint\_experts.py → pass (exit 0)
- bash scripts/sync-version.sh check → pass (all versions match)
- python scripts/lint\_terms.py &lt;every changed file&gt; → pass (the --diff form sees only committed changes; the changed files were linted directly, exit 0)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file is changed by this run (the frontend belongs to another package)
- swarmai · npm run lint:contract: no desktop file is changed by this run (the frontend belongs to another package)
- swarmai · npm run build: no desktop file is changed by this run (the frontend belongs to another package)
- swarmai · npx vitest run --reporter=verbose: no desktop file is changed by this run (the frontend belongs to another package)
- swarmai · py -m scripts.feature\_map replay --affected --run run\_fe87200b: all 18 reached features not run for environment reasons on this Hive: the pinned Chromium lacks libnspr4/libnss3, and the replay's IMDS network rule is not in force (no root)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/definition\_io.py
- swarmai: backend/core/bots/sandbox.py
- swarmai: backend/scripts/bench\_bot\_ledger.py
- swarmai: backend/tests/test\_bots\_k\_leaks.py
- swarmai: backend/tests/test\_bots\_k\_ledger.py
- swarmai: backend/tests/test\_bots\_k\_records.py
- swarmai: backend/tests/test\_bots\_k\_sandbox.py
- swarmai: backend/tests/test\_bots\_k\_wake.py
