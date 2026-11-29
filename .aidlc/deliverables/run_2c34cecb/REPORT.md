# # Calendar as a Bot input for the Inbox Bot's day (Bots §8.2 A follow-up) · Audit through DELIVER

Delivered: # Calendar as a Bot input for the Inbox Bot's day (Bots §8.2 A follow-up) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §8.2 and §15, backend/core/bots/inputs.py (Inpu. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 50m 14s wall · 50m 14s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 9/9 findings closed (11 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 841k comparable · 649k input · 192k output · 36.8M cache reads, not counted · 37.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · How are digest items from several inputs ordered? → DigestItem gains rank (priority 0..3, 0 dated / 1 undated, the due date or local start 'YYYY-MM-DDTHH:MM', then the input's tie-breakers); the runner sorts by (rank\[:3\], input order, position) and then keeps DIGEST\_ITEMS. Why: today runner.\_digest concatenates and cuts, so a second input's urgent item never shows; comparing only the shared first three positions avoids comparing one input's tie-breakers with another's (DESIGN\_SPEC, agent)
- D2 · What ranks a calendar item? → a meeting starting within 2 hours with a waiting attendee: priority 0; today's unanswered invitation: priority 1; tomorrow's: priority 2; both dated by their local start. Why: the meeting is the most time-bound; tomorrow's invitation can still be answered later today (DESIGN\_SPEC, agent)
- D3 · What counts as 'an attendee waits on a reply'? → an open Inbox REPLY item whose author id (case-folded) is an attendee or the organiser other than the owner, or whose thread key is the event's mail conversation id. Why: both are Inbox facts already stored; Slack ids cannot be matched to mail addresses, so only mail and the linked thread match (DESIGN\_SPEC, agent)
- D4 · How does the connector know the calendar tool's argument names, which cannot be checked against a live server here? → it reads calendar\_view's inputSchema from tools/list and sends only a start and end date under the names the schema has (startDate/start\_date/start, endDate/end\_date/end, view when listed), as MM-DD-YYYY when the schema's text says so, else YYYY-MM-DD; no calendar\_view tool means CalendarUnavailable. Why: deterministic, fail-closed, and the gate's argument list is still fixed (DESIGN\_SPEC, agent)
- D5 · How does an existing Bot get calendar without rewriting it? → acceptance records the definition's inputs; a record without them counts as inbox only; POST /api/bots/{id}/inputs/calendar (desktop UI only) adds calendar to bot.yaml and to the accepted inputs, leaving the accepted SOP and scripts as they are. Why: bot.yaml is session-writable, so the acceptance is what makes the Bot page the only path; re-accepting the SOP on that click would accept a SOP a session changed meanwhile (DESIGN\_SPEC, agent)
- D6 · Where is the event title kept? → only in BotThread.title in memory and in DigestItem.title for the person's own DM; thread facts and the ledger hold ids, times, organiser, attendees, response, location kind and the conversation id, never the title. Why: event text then cannot reach research, the reader or the ledger by any path that reads facts (DESIGN\_SPEC, agent)
- D7 · What happens when Outlook cannot be read for the calendar? → the calendar input has nothing that wake and logs why; it is not an input error, so the Bot never becomes failing (Needs You) because of it. Why: the mail source on the same access already shows the person the fix on its card; the person asked not to overuse Needs You. F1's expected outcome changes accordingly: the wake is done, not failed (BUILD report · swarmai, agent)
- D8 · What does the Bot page show and how does an existing Bot get calendar? → GET detail carries offers \['calendar'\] when calendar is not accepted and an Outlook mail source exists, and accepted.inputs; the button posts /api/bots/{id}/inputs/calendar, which edits only the inputs line of bot.yaml (comments kept) and refuses with 422 without an Outlook source. Why: one click, no SOP re-acceptance, nothing else in the person's file changes (BUILD report · swarmai, agent)
- D9 · Does the Inbox Bot SOP change? → one line in A says calendar events are in the list as time and title only and research never sees them; existing Bots keep their accepted SOP. Why: the person reads what the Bot does; research is told not to act on what it cannot see (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Add the calendar tools to the mail source itself (OutlookMcpSource READ\_TOOLS) and turn events into Inbox items triaged like mail. Not taken: events would go through triage (a model reading their text) and into inbox\_items, the reader and research; the task forbids event text reaching them, and an event is not a message the person replies to
- A3 · Let the research session load the Outlook MCP and look at the calendar itself. Not taken: unattended sessions load no MCP by design (attention\_auto), research must never get event text, and it would give a model a live mailbox tool

Requirements analysis:

- missing\_edge (R2.4): runner.\_digest concatenates each adapter's list and cuts at 5, so calendar items after five Inbox items would never show → rewritten
- missing\_edge (R4.3): bot.yaml is in the workspace and writable by sessions, and accepted.json does not record inputs, so a written-in calendar input would bypass the Bot page → rewritten
- missing\_edge (R1.1): the aws-outlook-mcp calendar tool's argument names and answer shape are not verifiable here; the connector reads argument names from the tool's input schema and parses the answer loosely, as the mail mapping does → rewritten
- missing\_edge (R2.2): cancelled events and meetings already started are not must-handle; tomorrow's unanswered invitation ranks after today's → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f6ce06f1c83d: 6 pass, 0 fail, 0 not run
- test · swarmai @ d1b13cc5c171: 8 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
  - version-check: not run
  - backend-bvt: pre_existing
  - frontend-run-frontend-tests: pass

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
- changed paths under no target: docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/test\_bots\_calendar\_input.py, backend/tests/test\_inbox\_calendar\_connector.py, desktop/src/components/layout/BotsOverlay.test.tsx


TEST · swarmai:
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_2c34cecbb735/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_inbox\_source\_mail.py tests/test\_inbox\_connect\*.py tests/test\_in → pass (221 tests: the change's 22 calendar tests, the silent-except baseline and the existing Bots, Inbox digest/template/routes, mail and connect suites)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_2c34cecbb735/repos/swarmai/backend/.venv/bin/python scripts/smoke\_import.py → pass (737 modules import)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_2c34cecbb735/repos/swarmai/backend/.venv/bin/python scripts/lint\_problem\_values.py → pass (green)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_2c34cecbb735/repos/swarmai/backend/.venv/bin/python scripts/security\_scan.py → pass (no new HIGH, secrets or CORS)
- bash scripts/run\_bvt.sh → pre\_existing (only tests/test\_precommit\_uv\_lock.py fails (TypeError: a None path in this environment); it fails the same way on the run's base tree; every other BVT test passes, incl. test\_silent\_except\_baseline af)
- npx tsc --noEmit → pass (clean; run on this run's tree before the TEST-stage backend-only fixes (templates.py, calendar.py, tests): no desktop file changed since)
- npm run lint:contract → pass (clean; run on this run's tree before the TEST-stage backend-only fixes (templates.py, calendar.py, tests): no desktop file changed since)
- npm run build → pass (built; bundle size under its caps; run on this run's tree before the TEST-stage backend-only fixes (templates.py, calendar.py, tests): no desktop file changed since)
- npx vitest run → pass (496 files, 5490 tests; run on this run's tree before the TEST-stage backend-only fixes (templates.py, calendar.py, tests): no desktop file changed since)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_2c34cecb → not\_run (all 16 reached walks not run for an environment reason: this Hive's Chromium lacks libnspr4/libnss3 and the replay IMDS network rule is not in force)

## Red at the run's base too (the agent's report, not checked)

- swarmai · bash scripts/run\_bvt.sh: only tests/test\_precommit\_uv\_lock.py fails (TypeError: a None path in this environment); it fails the same way on the run's base tree; every other BVT test passes, incl. test\_silent\_except\_baseline after the fix

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_2c34cecb: all 16 reached walks not run for an environment reason: this Hive's Chromium lacks libnspr4/libnss3 and the replay IMDS network rule is not in force

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/inbox/calendar\_input.py
- swarmai: backend/core/inbox/sources/calendar.py
- swarmai: backend/tests/test\_bots\_calendar\_input.py
- swarmai: backend/tests/test\_inbox\_calendar\_connector.py
