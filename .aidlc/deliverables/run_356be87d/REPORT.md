# # Inbox Bot (B3 of docs/design/2026-11-27-bots.md) · Audit through DELIVER

Delivered: # Inbox Bot (B3 of docs/design/2026-11-27-bots.md) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md whole, especially §8 (Inbox Bot) and §14 (what B0+B1 built and how it. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | WARN | 1h 50m wall · 1h 50m active · 108.9% budget |
| Quality | WARN | 1/1 verification · 1 not run · 15/16 findings closed (24 reported; within 10 lines of one file they count once) (11 test-closed, confirmed by review) · 1 HIGH finding open · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 1.7M comparable · 1.3M input · 387k output · 118.9M cache reads, not counted · 120.6M billed · $41.92 book cost · host-session responses in the run window · 119.5% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 6 (+4 found on demand) · searched the DDD 4×

## Decisions

- D1 · Where do owner actions go, given inbox\_feedback's CHECK? → A new table inbox\_owner\_feedback (id, item\_id, source\_id, thread\_key, action in replied/dismissed/ignored/edited, facts JSON, created\_at; unique per item and action), created by the Inbox DDL and by migration v26; inbox\_feedback keeps feeding triage examples. Why: Additive, no rebuild; removed with its source like the other inbox rows; never backed up (inbox\_ prefix) (DESIGN\_SPEC, agent)
- D2 · How is a draft marked as Bot-prepared and how are its research notes kept? → inbox\_drafts.model = 'bots:&lt;bot id&gt;' and a new column evidence (JSON list of {text, brain, unit}, default '\[\]', added by v26 with a column check); DraftOut gains evidence and ReplyLane lists it under the draft. Why: The overlay's GET draft returns the latest row, so a draft made ahead is what the person opens; the send path reads draft text only and is unchanged (DESIGN\_SPEC, agent)
- D3 · How does build\_owner\_dm, whose resolver is synchronous, read the owner's id from the async database? → The executor builds the DM on the bots pool; the resolver does one read-only sqlite3 query of inbox\_sources there. Why: Keeps the B1 builder signature (no recipient argument) and keeps file I/O off the event loop (DESIGN\_SPEC, agent)
- D4 · Which channel does the self-DM go to? → SlackSource.post\_to\_self(text) posts to the source's own whoami user id; delivery refuses when the built DM's recipient is not one of that identity's ids. Why: The recipient is fixed twice: by the stored identity at build time and by the live identity at send time; no argument names a channel (DESIGN\_SPEC, agent)
- D5 · What is 'one message per thing to know'? → A thread is told once per distinct set of its facts (sha of needs\_reply, ask\_kind, due, projects, lane); the told map is read from earlier wake records. Why: New messages that change the facts are told again; repeats are not (DESIGN\_SPEC, agent)
- D6 · How is the digest ranked and when is it sent? → Open reply items, and open aware items that need an action, one per thread across sources, ordered by triage priority, then due date (dated first, earliest first), then reply lane first, then oldest first; up to 5. Every timer wake sends it (the template's one timer is 08:30); after the day's digest, a wake whose set of thread ids differs sends an update. Why: Deterministic, no model call, reuses what triage stored (DESIGN\_SPEC, agent)
- D7 · What does pending return the first time (no cursor)? → Threads with items created in the last 24 hours, at most 30 threads per wake; the cursor is the (created\_at, id) of the last item taken. Why: A Bot started on a full Inbox does not draft weeks of old items at once (DESIGN\_SPEC, agent)
- D8 · What is a whole-word alias match for CJK names? → Case-insensitive; an alias edge that is an ASCII letter or digit must not touch another ASCII letter or digit; a non-ASCII edge matches as a substring. Aliases of 2-60 characters, at most 30 per Brain. Why: CJK text has no word separators (DESIGN\_SPEC, agent)
- D9 · Where do Bot delivery and timers run? → Only on the backend that runs the Inbox runner (owner of backend.json, not a Hive): the adapter, resolver and delivery are installed there and the timer loop starts there. Why: A second backend must not act as the person (b6551c0c) (DESIGN\_SPEC, agent)
- D10 · May seeding accept the SOP? → Seeding writes the template folder only when Bots/inbox does not exist, sets the default policy only when none is stored, and accepts only when SOP.md's bytes equal the shipped template's. Why: The acceptance records product text, never text a session wrote (DESIGN\_SPEC, agent)
- D11 · execute\_actions used to deliver on each notify\_self; where does the one message per wake go? → At the end of execute\_actions (send\_wake\_message), and from the runner on a wake that ends at the pre-check with a digest due. Why: Keeps B1's execute\_actions contract (its test expects the notify\_self row to carry the delivery result) while batching (BUILD report · swarmai, agent)
- D12 · When are the Inbox measures read? → At the pre-check, like the script measures (design 14.8), so a wake's reading is the state before its own actions. Why: The pre-check compares measures to decide quiet vs done (BUILD report · swarmai, agent)
- D13 · Should make\_draft get research\_notes when there are none? → Only when notes exist; otherwise the call is exactly as before. Why: Existing fakes of make\_draft take three arguments; the no-notes contract is unchanged (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Inbox-specific branches inside core/bots (runner and executor checking input == 'inbox' and querying inbox tables). Not taken: The runner, reader, research and executor never know which channel a thread came from (inputs.py contract); a second input would copy every branch.
- A3 · The Inbox measures as Bots/inbox/scripts/\*.py run by hash through run\_measures. Not taken: Scripts run with python -I in an allowlisted environment from the workspace; they would have to open data.db themselves (the person's messages) with no data-dir path given, and product measures are product code, not person-written scripts.
- A4 · Owner actions as new action values in inbox\_feedback, widening its CHECK by a table rebuild. Not taken: A CHECK change in SQLite is a drop-and-copy of the table on every install, which the product's destructive-migration rule ties to a verified backup; a precedent rejected the same rebuild for the ingestion inbox lane CHECK (f0288ca6). A new additive table carries the same rows with no risk.
- A5 · The morning digest ranked by a research model call on the timer wake. Not taken: The timer wake has no new thread; a model call there breaks the no-model pre-check (design 11.6) and the ranking would not be reproducible. Triage already stores priority, due and reason per item.

Requirements analysis:

- conflict (R7.1): inbox\_feedback's action CHECK admits only relane, dismiss and edit\_sent; widening it needs a table rebuild on every install. A precedent (ingestion\_inbox lane CHECK) rejected such a rebuild. The owner actions go into a new additive table inbox\_owner\_feedback (v26), next to inbox\_feedback, which keeps feeding triage examples. → rewritten
- missing\_edge (R3.1, R8.2): The design says one message per thing to know and at most one batch per wake; the digest and per-thread notices may fall in the same wake. Both go into the wake's single DM. → rewritten
- missing\_edge (R9.2): The Bots timer loop runs on any non-Hive backend, so a dev backend would send self-DMs as the person. Delivery and the timer follow the backend.json ownership check that gates the Inbox runner. → rewritten
- undefined\_term (R6.1): Measures in bot.yaml are person-written scripts run by hash; the Inbox measures read data.db and are product code, so they come from the input adapter (an optional measures method) and are recorded next to the script measures. → rewritten
- missing\_edge (R3.1): The swarmai:// link scheme is not registered with the OS by the desktop app; the link format of B1 is kept and registering the scheme is a separate desktop change. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/27 tool calls
- correctness · review r1: read 100% of its prompt · 16/28 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 15/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls
- security · review r1: read 100% of its prompt · 12/25 tool calls
- correctness · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ daa87fa44c83: 7 pass, 0 fail, 0 not run
- test · swarmai @ e19b9c07b36c: 12 pass, 0 fail, 1 not run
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

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: needs uv
- – pipeline-view-vmna · \* [\*] not\_run: needs uv
- – todo-view-55s5 · \* [\*] not\_run: needs uv
- – jobs-view-k98s · \* [\*] not\_run: needs uv
- – settings-view-ze9a · \* [\*] not\_run: needs uv
- – brain-hub-bvcc · \* [\*] not\_run: needs uv
- – capabilities-view-6qa4 · \* [\*] not\_run: needs uv
- – chat-tab-draft-nfu9 · \* [\*] not\_run: needs uv
- – no-account-banner-6atk · \* [\*] not\_run: needs uv
- – api-health-q56c · The backend answers health checks [command] not\_run: needs uv
- – chat-send-stream-h4kw · \* [\*] not\_run: needs uv
- – chat-tool-card-m2rp · \* [\*] not\_run: needs uv
- – chat-tabs-apart-x7tn · \* [\*] not\_run: needs uv
- – chat-stop-p9ds · \* [\*] not\_run: needs uv
- – chat-model-error-b3qz · \* [\*] not\_run: needs uv
- – chat-thinking-t5wq · \* [\*] not\_run: needs uv
- changed paths under no target: docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/inbox\_bot\_fixtures.py, backend/tests/inbox\_fakes.py, backend/tests/test\_bots\_inbox\_adapter.py, backend/tests/test\_bots\_inbox\_delivery.py, backend/tests/test\_bots\_inbox\_digest.py, backend/tests/test\_bots\_inbox\_e2e.py, backend/tests/test\_bots\_inbox\_measures.py, backend/tests/test\_bots\_inbox\_template.py, backend/tests/test\_bots\_routes.py, backend/tests/test\_bots\_triggers.py


TEST · swarmai:
- SWARMAI\_SUITE=1 .venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_inbox\_\*.py -q -p no:cacheprovider --maxfail=1000 --timeout=120 → pass (526 tests: the existing Bots and Inbox suites (481 at the base) and the 45 B3 tests)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass (bundle size within its caps)
- bash scripts/sync-version.sh check → pass
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · py -m scripts.feature\_map replay --affected --run run\_356be87d: environment: the 16 reached walks need uv, which on this Hive is only in the Hive user's \~/.local/bin, a folder the replay user's PATH never holds by design (core/feature\_map/sandbox.py); the owner's machine replays them

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/report.py
- swarmai: backend/core/bots/templates.py
- swarmai: backend/core/inbox/bot\_input.py
- swarmai: backend/core/inbox/drafting.py
- swarmai: backend/core/inbox/feedback.py
- swarmai: backend/templates/bots/inbox/SOP.md
- swarmai: backend/templates/bots/inbox/bot.yaml
- swarmai: backend/tests/inbox\_bot\_fixtures.py
- swarmai: backend/tests/test\_bots\_inbox\_adapter.py
- swarmai: backend/tests/test\_bots\_inbox\_delivery.py
- swarmai: backend/tests/test\_bots\_inbox\_digest.py
- swarmai: backend/tests/test\_bots\_inbox\_e2e.py
- swarmai: backend/tests/test\_bots\_inbox\_measures.py
- swarmai: backend/tests/test\_bots\_inbox\_template.py
