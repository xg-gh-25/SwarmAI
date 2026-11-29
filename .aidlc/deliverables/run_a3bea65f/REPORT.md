# # Open loops for Bots: what you promised, what you wait for (B3c of docs/design… · Audit through DELIVER

Delivered: # Open loops for Bots: what you promised, what you wait for (B3c of docs/design/2026-11-27-bots.md) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §8.2 C and §14 (point. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 3m wall · 1h 3m active · 63.2% budget |
| Quality | WARN | 1/1 verification · 2 not run · 5/7 findings closed (12 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 865k comparable · 662k input · 204k output · 36.4M cache reads, not counted · 37.3M billed · $16.65 book cost · host-session responses in the run window · 61.3% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 · searched the DDD 3×

## Decisions

- D1 · How does an owner message reach a Bot when the Inbox never stores it? → core.bots.loops.note\_activity keeps it in a bounded in-process queue (1000 entries); each Bot marks the entries it processed per thread, so a wake that fails part-way retries only the threads not yet done. Why: no text is written anywhere; a restart loses at most what was not yet read, the same as any unstored message (DESIGN\_SPEC, agent)
- D2 · What counts as 'more than 2 working days'? → elapsed Monday-Friday time over 48 hours, in the backend's local time zone (the one the timers use). Why: satisfies both 'more than 2 working days' and 'unanswered for 2 working days'; holidays are unknown to the product (DESIGN\_SPEC, agent)
- D3 · Who decides the reminder actions? → the executor builds notify\_self and draft\_reply actions itself and passes each through policy.decide with an empty research context; a held or refused action is recorded, nothing else runs. Why: keeps the policy the one authority over what a Bot does; no model proposes reminders (DESIGN\_SPEC, agent)
- D4 · Can research close a loop with close\_item? → no: close\_item refuses an item with a 'loop' field. Why: the task names the two ways a loop closes (its thread, the Bot page); an injected thread must not clear the person's list (DESIGN\_SPEC, agent)
- D5 · Due loops and research → the runner's due-item pre-check ignores loop items; loop reminders run without a research session. Why: otherwise a past-due loop would start a research session on every wake until closed (DESIGN\_SPEC, agent)
- D6 · Thread id and adapter handle of an Inbox loop → thread id '&lt;source id&gt;:&lt;thread key&gt;' and ref {source\_id, thread\_key, thread\_ref} (the stored thread\_ref JSON), documented for B3's adapter. Why: the Inbox's own address of a thread, enough for draft\_reply to fetch the thread fresh (DESIGN\_SPEC, agent)
- D7 · Due 'past due' boundary → due date today or earlier (local), as the runner already treats a tracked item's due. Why: one meaning of 'due' across the ledger (DESIGN\_SPEC, agent)
- D8 · Someone else's message in a thread with no loop: wake work or not? → marked read in the pre-check without a model call (loops.relevant), unless the same batch holds one of the person's own messages in that thread. Why: otherwise every Inbox pull made a 'done' wake with nothing in it (BUILD report · swarmai, agent)
- D9 · A source handing a naive time → treated as UTC in note\_activity. Why: a naive/aware comparison would raise outside the wake's recorded steps (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A separate SQLite table of loops written straight from Inbox ingest. Not taken: a second writer outside the executor breaks the ledger's single-writer rule and the protected-store placement; ingest would run model calls on the pull path and outside the Bot's status (paused / failing Bots would still act)
- A3 · Store owner messages in inbox\_items so the Inbox adapter's pending() returns them like other threads. Not taken: the Inbox design keeps the person's own messages out of storage; the task says the text is not stored beyond what Inbox already keeps; and B3 owns the adapter

Requirements analysis:

- missing\_edge (R2.1): the counterpart of an owner message is not on the Message (no recipients): taken from mail 'to', other authors of the thread in the same pull, else the newest stored item's author; none found leaves it empty and any other author closes the loop → rewritten
- missing\_edge (R3.1): 'more than 2 working days' is counted as elapsed weekday time (48 working hours, Saturday and Sunday not counted) in the backend's local time zone; public holidays are not known → rewritten
- missing\_edge (R1.1): owner messages are not stored by the Inbox, so they are handed to the Bots in process memory (a bounded queue per input); a restart before the wake loses them, like any unstored message → rewritten
- missing\_edge (R3.3): 'past due' read as due date today or earlier, the same meaning the runner already gives a tracked item's due → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 8fb6d334ece4: 7 pass, 0 fail, 0 not run
- test · swarmai @ 098bb0e344b1: 9 pass, 0 fail, 2 not run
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
  - backend-bvt: not_run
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
- changed paths the targets ignore: backend/tests/fixtures/bots/ledger.jsonl, backend/tests/test\_bots\_loops.py, desktop/src/components/layout/BotOpenLoops.test.tsx


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_unattended\_core.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (88 tests: the open-loop tests (every acceptance) and the existing Bots suites)
- .venv/bin/python -m pytest tests/test\_inbox\_\*.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (429 tests, the existing Inbox suites)
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass
- npx vitest run → pass (496 files, 5486 tests)
- bash scripts/run\_bvt.sh → not\_run (on this shared Hive (load \~9 on 4 cores from other sessions' suites) the curated BVT reached 33% in 280 s, past what one command may run here; its files this change reaches (test\_inbox\_runner.py, test)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: on this shared Hive (load \~9 on 4 cores from other sessions' suites) the curated BVT reached 33% in 280 s, past what one command may run here; its files this change reaches (test\_inbox\_runner.py, test\_bots\_policy.py) ran green above
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_a3bea65f: environment: all 16 reached walks not\_run, 'uv is not on PATH' for the replay user (its PATH excludes home folders; uv is only in \~/.local/bin on this Hive)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/loops.py
- swarmai: backend/core/inbox/open\_loops.py
- swarmai: backend/tests/test\_bots\_loops.py
- swarmai: desktop/src/components/layout/BotOpenLoops.test.tsx
- swarmai: desktop/src/components/layout/BotOpenLoops.tsx
