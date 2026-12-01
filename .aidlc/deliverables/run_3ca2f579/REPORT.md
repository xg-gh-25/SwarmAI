# Fix the ten Bots-page defects a review found (goal in Settings, re-addable inpu… · Audit through DELIVER

Delivered: Fix the ten Bots-page defects a review found (goal in Settings, re-addable inputs with confirm, Inbox independent of Bots endpoints, kept reply drafts, SOP proposal decline, sha-checked accept, bot.ya. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 47m 43s wall · 47m 43s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/4 findings closed (5 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) · a requirement not covered by the design |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 815k input · 219k output · 64.2M cache reads, not counted · 65.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+1 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which input kinds may the add route re-add, given remove\_input takes the kind out of bot.yaml? → Any kind in INPUT\_KINDS whose source is ready (calendar: has\_outlook\_source; inbox: a conversation source), which includes every kind bot.yaml names but the acceptance lacks. Why: A removed kind is no longer in bot.yaml, so 'only what bot.yaml lists' could never undo a removal; readiness is the seed's own check (DESIGN\_SPEC, agent)
- D2 · Where does 'can't run now' live? → Status.code home\_unavailable (all unmet codes in runtime.TRANSIENT) with state not\_started; card/detail status cant\_run. Why: A2's why\_not (DESIGN\_SPEC, agent)
- D3 · Does the detail route also stop waiting on home checks? → Yes: list and detail both answer with the last known check and home\_checking; the page refetches every 3 s while a card is checking. Why: The Settings page and status bar would otherwise still wait up to CHECKS\_WAIT\_S on a machine that is off (DDD ac4202cc: show the last probe, never wait on one) (DESIGN\_SPEC, agent)
- D4 · Which proposals count as waiting? → Not accepted, not declined, and not one whose every naming escalation the person already closed. Why: Legacy Done clicks closed the escalation but left the proposal, which made resolvePage land on decide forever (DESIGN\_SPEC, agent)
- D5 · What is the draft's 'discard'? → Discard resets the form's goal and policy to the draft's values; Reload refetches the view (new shas and texts) keeping the edits. Why: No route deletes a draft's files; deleting them would be destructive and out of the owned files (DESIGN\_SPEC, agent)
- D6 · Is sop\_sha required on a plain accept? → Required (422 without it); a mismatch with the files answers 409; a proposal accept sends the script shas too. Why: Accept must accept only what the page showed; the desktop page is the only caller (DESIGN\_SPEC, agent)
- D7 · How are demote reasons coded when executor.py writes the text? → The router derives why\_code from the known texts (its \_DEMOTE\_WHY table and the executor's two fixed texts), leaving why as the fallback. Why: executor.py is another package's file (DESIGN\_SPEC, agent)
- D8 · Where does the one InboxContent live? → In BotsContent, beside the Bot page, mounted once the Inbox is first shown and hidden (never unmounted) while another page, Bot or Sources is shown. Why: Fixes R3 and R4 at one cause; the Bot page only adds its status strip above the lanes (BUILD report · swarmai, agent)
- D9 · Does a test encoding the old waiting/unknown-Bot/no-Pause behaviour change? → Yes: those tests now assert the requested behaviour (no wait, not found, Pause kept). Why: The task changes exactly those behaviours (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Add a new runner state CANT\_RUN for the can't-run case. Not taken: runner.wake (another package's code) blocks only NOT\_STARTED, PAUSED, FAILING and CHANGED, so a new state would let a Bot whose home cannot run it wake on this machine; the state is derived on the card from the status code instead.
- A3 · Keep the Inbox inside BotPage and lift only the draft edits into BotsContent state. Not taken: It keeps the Inbox waiting on GET /api/bots/inbox (R3) and still refetches the lanes on every return; one mounted InboxContent fixes R3 and R4 at their common cause.
- A4 · Translate backend English by matching status\_reason text in the frontend. Not taken: The text carries parameters (places, counts, problems) and drifts with every wording change; a code plus parameters is the contract the task asks for.

Requirements analysis:

- missing\_edge (R2.1): store.remove\_input takes the kind out of bot.yaml, so a removed kind is no longer listed there; re-adding it must therefore accept any INPUT\_KINDS kind whose source is ready, not only one bot.yaml still lists. Readiness uses the checks the seed and templates use (calendar.has\_outlook\_source; a conversation source for inbox). → rewritten
- missing\_edge (R8.1, R8.3): runner.wake (owned by another package) blocks only NOT\_STARTED, PAUSED, FAILING, CHANGED; a new runner state would let a can't-run Bot wake. The distinct state is therefore the card/detail status cant\_run derived from status code home\_unavailable, while the runner state stays not\_started. → rewritten
- missing\_edge (R10.3): 'a discard' is read as discarding the person's form edits back to the draft's values (no route deletes a draft's workspace files; deleting them is destructive). → rewritten
- missing\_edge (R5.4): Legacy data: a proposal whose escalation the person closed with Done before this change is treated as decided (not listed). → rewritten
- missing\_edge (R9.2): class\_change records are written by executor.py (another package's file); the router derives why\_code from the reason texts it and the executor write, falling back to the English text. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 13/27 tool calls
- correctness · review r1: read 100% of its prompt · 19/27 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 89af685030f4: 9 pass, 0 fail, 0 not run
- test · swarmai @ 790a46796822: 15 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_bots\_chat\_draft.py, backend/tests/test\_bots\_page\_fixes.py, backend/tests/test\_bots\_routes.py, desktop/src/components/layout/BotsInbox.test.tsx, desktop/src/components/layout/BotsOverlay.test.tsx, desktop/src/components/layout/BotsPageFixes.test.tsx


TEST · swarmai:
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass (main chunk 3,835 kB of a 3,836 kB cap (base 3,834 kB))
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (1631 tests)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_3ca2f579: environment: every affected walk not\_run (the pinned Chromium cannot load libnspr4/libnss3 on this Hive; the replay IMDS rule is not active), 0 pass 0 fail

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_bots\_page\_fixes.py
- swarmai: desktop/src/components/layout/BotsPageFixes.test.tsx
- swarmai: desktop/src/components/layout/botsText.ts
