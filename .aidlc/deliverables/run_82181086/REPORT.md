# # Bots: an open-loop reminder goes in the wake's one message, not a second DM · Audit through DELIVER

Delivered: # Bots: an open-loop reminder goes in the wake's one message, not a second DM Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §8.3 (one message per wake) and §16 (open l. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 20m 9s wall · 20m 9s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 3 not run · 1/2 findings closed (1 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 443k comparable · 349k input · 94k output · 17.3M cache reads, not counted · 17.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 2 · searched the DDD 2×

## Decisions

- D1 · Where in the message do the reminder lines go? → Right after the digest lines, before the automatic replies and the threads to know. Why: The task says after the digest and before the threads; automatic replies are threads to know (told by thread) (DESIGN\_SPEC, agent)
- D2 · What counts as a reminder delivered? → The wake message's dm entry has delivered true (its delivery result starts with 'sent', the delivery contract) and the reminder is among the lines the message carried in full; anything else is written as 'not done: &lt;why&gt;'. Why: loops.failed\_result is prefix-based, so an undelivered result must never be copied as-is (Gate-0's LOW finding) (DESIGN\_SPEC, agent)
- D3 · A reminder folded into the '+N more' line (dm.MAX\_ITEMS)? → Recorded not done ('not done: the message had no room for it'), so a later wake reminds it in full. Why: It was not shown; the reminder lines now share the ten lines with up to five digest lines (DESIGN\_SPEC, agent)
- D4 · When is the follow-up draft made? → In settle\_reminders, after the wake's message, as before relative to the reminder's own DM. Why: The line says a draft is ready and carries no reply\_item; the draft rules are out of scope (DESIGN\_SPEC, agent)
- D5 · Does a failed wake still carry its reminders? → Yes: failed() sends the message with the digest and the reminders (no model needed) and settles them before its record. Why: Before this change the reminder went out before research, so a later failure never stopped it; a side step never fails the wake (DDD d757f944) (DESIGN\_SPEC, agent)
- D6 · Loop-only wake outcome when the message carries only reminders? → done when a reminder settled (loops.changed) or the message carried a digest, as before; a message that was not delivered leaves the wake quiet. Why: Keeps the hosted wake quiet (U2) and the existing outcome rules (DESIGN\_SPEC, agent)
- D7 · Localise the reminder line? → Yes, its fixed words through core.ui\_language (English unchanged). Why: It now sits in the same message as the localised digest and automatic-reply lines (DESIGN\_SPEC, agent)
- D8 · Is remind\_loops still async? → No: it only decides and plans; the runner, its only caller, calls it without await. Why: Nothing in it awaits any more; settle\_reminders is the async step (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · send\_wake\_message writes the remind records itself at its end. Not taken: It would also have to make the follow-up drafts (or leave them before the message), and the runner's loop rows would have to be fished out of the context; one message function would own a second ledger kind and a model-backed draft call.
- A3 · Keep remind\_loops as is but have it write its lines into ctx and record 'in this wake's message' (like NOTIFY\_PENDING), then patch the remind record afterwards. Not taken: The ledger is append-only: a remind record written before the message is a reminder recorded as done before the message went out, which the requirement forbids.

Requirements analysis:

- missing\_edge (R2.1): Today \_notify\_loops counts any delivery result except 'nothing was sent' as done, so a real 'not sent: ...' from deliver\_to\_owner (Slack timeout, wrong source) settles the reminder although nothing went out. Following send\_wake\_message's delivered flag (result starts with 'sent', the delivery contract) fixes it. → rewritten
- missing\_edge (R2.4): The reminder lines now share dm.MAX\_ITEMS with up to five digest lines; a reminder folded into '+N more' was not shown, so it is left not done. → confirmed
- missing\_edge (R1.1, R2.3): A wake that fails after the reminders were planned (reader or research failure) still sends the message with the digest and the reminders (they need no model) and writes the remind records from its outcome. → confirmed
- missing\_edge (R2.2): The test fakes in test\_bots\_loops.py return 'delivered', which send\_wake\_message does not count as delivered (the real delivery returns 'sent ...'); the fakes are changed to the delivery contract. → confirmed
- missing\_edge (R2.1, R2.3): loops.failed\_result is prefix-based (error: / not done). The settle step therefore never copies an undelivered delivery result as-is: a message that was not delivered (built false, or a result not starting with sent) is always written as not done: &lt;why&gt;, so the prefix test cannot settle it. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/26 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2fd80da7181b: 4 pass, 0 fail, 0 not run
- test · swarmai @ 82928cbefa65: 8 pass, 0 fail, 3 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not run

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
- changed paths the targets ignore: backend/tests/test\_bots\_hosting.py, backend/tests/test\_bots\_inbox\_delivery.py, backend/tests/test\_bots\_loops.py


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV' ./.venv/bin/python -m pytest tests/test\_bots\_inbox\_delivery.py::test\_a\_due\_reminder\_rides\_in\_the\_digest\_message tests/test\_bots\_inbox\_delivery.py::test\_a\_reminder\_whose → pass
- ls tests/test\_bots\_\*.py \| head -12 \| xargs perl -e 'alarm 115; exec @ARGV' ./.venv/bin/python -m pytest -q --timeout=60 --maxfail=1000 → pass (98 tests)
- { ls tests/test\_bots\_\*.py \| tail -n +13; echo tests/test\_inbox\_slack\_button.py; } \| xargs perl -e 'alarm 115; exec @ARGV' ./.venv/bin/python -m pytest -q --timeout=60 --maxfail=1000 → pass (149 tests)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/run\_bvt.sh → not\_run (the CI allowlist (95 files, 2 of them Bots); run once through the task's recorded checks (scripts.task\_checks) on the landed commit instead of twice)
- npx tsc --noEmit &amp;&amp; npm run lint:contract &amp;&amp; npm run build &amp;&amp; npx vitest run → not\_run (no desktop file changed; run through the task's recorded checks on the landed commit)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: the CI allowlist (95 files, 2 of them Bots); run once through the task's recorded checks (scripts.task\_checks) on the landed commit instead of twice
- swarmai · npx tsc --noEmit &amp;&amp; npm run lint:contract &amp;&amp; npm run build &amp;&amp; npx vitest run: no desktop file changed; run through the task's recorded checks on the landed commit
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_82181086: environment: all 16 reached walks not\_run, runtime unavailable on this Hive (the pinned Chromium cannot load libnspr4/libnss3; the replay IMDS network rule swarmai-replay-imds.service is not active)
