# # Fix: Bots treat a thread with an outside CC as internal, and nearby gaps · Audit through DELIVER

Delivered: # Fix: Bots treat a thread with an outside CC as internal, and nearby gaps ## Background Bots (backend/core/bots/, backend/core/inbox/bot\_input.py, backend/routers/bots.py, desktop/src/components/layo. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 28m 42s wall · 28m 42s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/9 findings closed (5 test-closed, confirmed by review) · 1 fail-to-pass · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 623k comparable · 491k input · 132k output · 23.7M cache reads, not counted · 24.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 4 · searched the DDD 2×

## Decisions

- D1 · Slack and GitHub have no per-message recipients: are they unknown (external)? → No: their audience is the channel or the repository, already marked (Slack shared channel / other team in meta.external, GitHub public); only mail rows need recorded recipients. Why: design 2026-11-27-bots §15.10 decides Slack externality from the shared/other-team marks; making every Slack thread external would disable research on Slack (DESIGN\_SPEC, agent)
- D2 · Which messages count as 'automatic' for the loop guard? → meta.is\_bot or meta.automatic on the stored target item, and is\_bot or extra.automatic on the freshly fetched newest message by someone else; mail is\_bot also from X-Autoreply, X-Autorespond, Precedence auto\_reply and the Outlook out-of-office item class; extra.automatic also for Precedence bulk/list/junk. Why: deterministic source fields only; triage's is\_bulk lane rules stay as they are (DESIGN\_SPEC, agent)
- D3 · What does Accept refuse on? → any kind record\_hashes.changed() returns, or RecordsUnchecked; message names each record with record\_hashes.WORDS; route answers 409 records\_changed. Why: the person confirms through the existing confirm path first (DESIGN\_SPEC, agent)
- D4 · Accept while the record hashes cannot be read (database locked)? → refused with 'cannot be checked now: try again'. Why: fail closed: an acceptance that cannot be checked against outside edits could re-protect an unseen bot.yaml; the record\_hashes test that assumed Accept passes then was moved to set\_goal for its own point (a row that cannot be written is seen as changed) (BUILD report · swarmai, agent)
- D5 · Personal facts count as owner-only on which threads? → only when the thread or class reaches outside (external or public). Why: the template policy reads counterpart-history on every internal thread; counting them everywhere would hold every internal automatic send (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Add every outside recipient as a Participant of the BotThread. Not taken: participants feed facts\['who'\], the reader prompt, counterpart-history lookups and names; a CC list would change all of them, while only the external decision needs the recipients
- A3 · Count personal facts as owner-only on every thread. Not taken: the template policy reads counterpart-history on every internal thread, so every internal automatic send would be held; the task asks for the hold on external threads
- A4 · A per-thread or per-day cap on automatic sends. Not taken: the task forbids a cost or volume cap; a deterministic loop guard on automatic markers and earlier automatic sends breaks the loop without a number

Requirements analysis:

- missing\_edge (R1.2): mail items stored before this change have no recorded recipients; they now make their thread external until it ages out of the 20 newest rows → rewritten
- missing\_edge (R2.1): counting personal facts as owner-only on every thread would hold every internal automatic send of the template Bot (its policy reads counterpart-history); they count only when the thread or class is external or public → rewritten
- missing\_edge (R4.2): two SwarmAI Bots replying as their people's own accounts carry no automatic marker on Slack or Outlook MCP; this guard cannot see that loop → rewritten
- missing\_edge (R1.5): older mail drafts without recorded recipients now class as external, so their evidence counts toward the external class, not an internal one → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a9420fb8f660: 6 pass, 0 fail, 0 not run
- test · swarmai @ 46cac6f98495: 10 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_bots\_record\_hashes.py, backend/tests/test\_bots\_review\_gaps.py


TEST · swarmai:
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 backend-import-smoke --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 backend-problem-values --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 backend-security-scan --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 skills-lint --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 experts-lint --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 version-check --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 lint-terms-diff --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 docs-frontmatter-diff --run run\_f980fd79 → pass (exit 0)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f980fd792cd6 backend-bvt --run run\_f980fd79 → pass (exit 0)
- .venv/bin/python -m pytest tests/test\_bots\_review\_gaps.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (the change's 20 new tests (no work-order check runs this file alone; backend-bvt is the wider suite))
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f980fd79: environment: 18 reached walks not run, the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive; the change touches no desktop file

## Doc-class files changed after REVIEW, not sent to a review

- swarmai: docs/design/2026-11-27-bots.md
