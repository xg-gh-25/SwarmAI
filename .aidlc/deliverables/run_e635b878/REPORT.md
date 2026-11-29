# # Send from the Slack self-DM: an owner-only button path (Bots §8.3 follow-up) · Audit through DELIVER

Delivered: # Send from the Slack self-DM: an owner-only button path (Bots §8.3 follow-up) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §8.3 and §15 point 3, backend/core/bots/dm. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 40m 4s wall · 40m 4s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 10 not run · 8/11 findings closed (13 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 834k comparable · 641k input · 192k output · 29.9M cache reads, not counted · 30.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 4 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where does the message with buttons go? → When a Socket Mode Slack bot is ready and can open a DM with the owner, every wake message goes through that bot into its DM with the owner; otherwise the self-DM, link-only. Why: Only a message posted by the Socket Mode app routes its clicks back to SwarmAI; one destination per configuration keeps every Bot message in one place instead of splitting messages with and without a button between two conversations (DESIGN\_SPEC, agent)
- D2 · When is the token used up? → Atomically, by one UPDATE (consumed\_at IS NULL AND expires\_at &gt; now) right after the secret and the message binding match and before any other check; every outcome then settles it and updates the DM. Why: A double click cannot pass twice; a click by someone who is not the owner removes the button too (only the owner can see the bot's DM with them, and the app still sends) (DESIGN\_SPEC, agent)
- D3 · What decides that the clicker is the owner? → The Socket Mode payload's user.id (Slack-authenticated) must equal the token's recipient, the Slack id stored for the owner's Inbox Slack source (owner\_slack\_id), and be among the ids that source's live whoami reports. Why: The task: the identity of the owner's Slack source, never the payload's claim alone; the button value carries no user id (DESIGN\_SPEC, agent)
- D4 · Which draft is 'the prepared draft'? → The item's latest draft (inbox\_latest\_draft), the one the app opens; the click requires the same draft id and the same text sha256. Why: The app shows and sends the latest draft; a newer draft or a changed text means the DM no longer describes what would go out (DESIGN\_SPEC, agent)
- D5 · Loop reminder lines? → No button: the follow-up draft is made after that reminder message is sent, so there is no draft when the line is built. Why: Structural order of remind\_loops; documented in the design note (DESIGN\_SPEC, agent)
- D6 · swarmai:// scheme registration (task point 5)? → Left out and recorded why in the design doc. Why: desktop/src-tauri has no deep-link plugin: it needs tauri-plugin-deep-link plus Cargo.lock, per-OS registration, single-instance routing and frontend routing to the item; this host has no cargo to build or test it. Not small or contained (DESIGN\_SPEC, agent)
- D7 · How does the outcome update a message with several buttons without one update wiping another's? → Updates of one message are serialised by a per-message lock and start from the blocks last written for it (kept in memory, seeded at post), else the click payload's blocks; the clicked line's block (block\_id swarm\_send:&lt;token&gt; or swarm\_done:&lt;token&gt;) is replaced by a context block with the outcome and the open-in-SwarmAI link. Why: Two quick clicks on different lines would otherwise each update from a stale copy (DESIGN\_SPEC, agent)
- D8 · What if the post succeeds but binding its buttons to the message ts fails? → Still report sent; an unbound button is checked against its channel only. Why: The message is in Slack; reporting not sent would be false and the person can still use it (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep posting to the self-DM through the Inbox Slack source and attach Block Kit buttons there. Not taken: Slack sends a click to the app that posted the message. The self-DM is posted by slack-mcp or a user token of whatever app issued it, so the click never reaches SwarmAI's Socket Mode bot, and nothing in the user token says which app it belongs to. chat.update of that message would also need the user token, and slack-mcp has no update tool.
- A3 · Post a separate bot card per prepared draft, next to the link-only self-DM. Not taken: Two messages for one wake in two conversations; the design's 'one message per wake' (§15 point 3) breaks, and the person has to match a card to a line.
- A4 · Let the click call the existing POST /api/inbox/items/{id}/send route with a desktop-held secret. Not taken: The route refuses in-process callers by design (inbox §8) and the DDD rejects a secret-token guard on it (any process the backend starts can read the same secret). A second explicit path with its own owner check is what the task asks for.

Requirements analysis:

- missing\_edge (R1.1): Slack routes a block\_actions click to the app that posted the message. The self-DM is posted through the person's Inbox Slack source (slack-mcp or a user token of another app), so a button on it would never reach SwarmAI's Socket Mode bot. The button message is therefore posted by the Socket Mode bot itself into its DM with the owner (the slack\_approval pattern, send\_blocks\_to\_user), and chat.update on the outcome uses the same bot. → rewritten
- missing\_edge (R2.2): A double click can race: the token is consumed by one atomic UPDATE (consumed\_at IS NULL and not expired) before any check, so the second click finds it consumed; send.py's reservation index is the second guard against a concurrent click from the app. → rewritten
- missing\_edge (R2.4): Another user's click consumes the token (the DM is updated and its button removed); only the owner can see the bot's DM with the owner, and the owner can still send from the app. → rewritten
- missing\_edge (R4.1): db.inbox\_sends(origin='click') matches origin = 'click' exactly; a slack\_button send would drop out of the person's click list. The filter becomes every origin that is not auto. → rewritten
- missing\_edge (R5.1): desktop/src-tauri has no deep-link plugin; registering the scheme needs a new crate (tauri-plugin-deep-link) and Cargo.lock change, per-OS registration, single-instance routing into the running app and frontend routing to the item, and this host has no cargo to build it. Not small or contained. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 11/26 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 655004567e31: 4 pass, 0 fail, 0 not run
- test · swarmai @ 0f2231fd8ae3: 3 pass, 0 fail, 10 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: not_run
  - backend-security-scan: pass
  - skills-lint: not_run
  - experts-lint: not_run
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not_run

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
- changed paths under no target: docs/design/2026-11-20-inbox.md, docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/inbox\_fakes.py, backend/tests/test\_inbox\_slack\_button.py, backend/tests/test\_inbox\_store.py, backend/tests/test\_slack\_approval.py


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest tests/test\_inbox\_slack\_button.py tests/test\_silent\_except\_baseline.py tests/test\_slack\_approval.py tests/test\_bots\_inbox\_delivery.py -q --tim → pass (66 tests on the current tree)
- python scripts/smoke\_import.py → pass (736 modules import)
- python scripts/security\_scan.py → pass (no new findings)
- bash scripts/run\_bvt.sh → not\_run (green (1531 tests) on the previous tree 9beea62; the only change since is the \_lock\_free helper in slack\_button.py and its test, re-run above; the task's recorded backend-bvt check runs on the landed )
- python scripts/lint\_problem\_values.py → not\_run (green on the previous tree; the change since touches no loader)
- python scripts/lint\_skills.py → not\_run (no skill file changed; green on the previous tree)
- python scripts/lint\_experts.py → not\_run (no expert file changed; green on the previous tree)
- bash scripts/sync-version.sh check → not\_run (no version file changed; green on the previous tree)
- npx tsc --noEmit → not\_run (no desktop file changed)
- npm run lint:contract → not\_run (no desktop file changed)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: green (1531 tests) on the previous tree 9beea62; the only change since is the \_lock\_free helper in slack\_button.py and its test, re-run above; the task's recorded backend-bvt check runs on the landed tree
- swarmai · python scripts/lint\_problem\_values.py: green on the previous tree; the change since touches no loader
- swarmai · python scripts/lint\_skills.py: no skill file changed; green on the previous tree
- swarmai · python scripts/lint\_experts.py: no expert file changed; green on the previous tree
- swarmai · bash scripts/sync-version.sh check: no version file changed; green on the previous tree
- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed
- swarmai · scripts.feature\_map replay --affected --run run\_e635b878: 16 reached walks not run for an environment reason on this host: the pinned Chromium cannot load libnspr4/libnss3, and the replay IMDS network rule is not active

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/inbox/slack\_button.py
- swarmai: backend/tests/test\_inbox\_slack\_button.py
