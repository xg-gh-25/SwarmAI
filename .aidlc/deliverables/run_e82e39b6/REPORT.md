# # Bots permission ladder (B5 of docs/design/2026-11-27-bots.md) · Audit through DELIVER

Delivered: # Bots permission ladder (B5 of docs/design/2026-11-27-bots.md) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §6.3 and §14-§16, backend/core/bots/ (policy.py decide, e. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 7m wall · 1h 7m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 11/14 findings closed (16 reported; within 10 lines of one file they count once) (10 test-closed, confirmed by review) · CF-c1c08606: no mutation check (no code change for this finding: test\_a\_stored\_class\_of\_an\_older\_shape\_is\_dropped\_not\_the\_policy covers the drop itself; the finding's scenario needs a stored o) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 876k input · 277k output · 57.4M cache reads, not counted · 58.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 0 (+2 found on demand) · searched the DDD 2×

## Decisions

- D1 · What identifies a counterpart? → The Inbox source id together with the item author id. Why: an author id only means something within its source; adding the source can only narrow a class (DESIGN\_SPEC, agent)
- D2 · How does ask\_kind narrow? → An approved entry carries the ask\_kinds seen in its evidence; a draft matches only when its deterministic class matches and its ask\_kind is listed; correction never matches. Why: ask\_kind comes from external text, so it may only remove drafts from a class (DESIGN\_SPEC, agent)
- D3 · How does the owner report a recall or an edit made in Slack? → A demote button per automatic send and per class on the Bot page (caller-checked route). Why: the source contract has no delete or edit observation; a click is deterministic (DESIGN\_SPEC, agent)
- D4 · Does a proposal respect the policy's escalate list? → Yes: only when policy-change-request is escalated. Why: the person chose which escalations reach Needs You (DESIGN\_SPEC, agent)
- D5 · Which drafts count as evidence? → Bot drafts created after the class's last approval, demotion or dismissed proposal, settled (a send exists or the item is closed), not sent automatically. Why: the next proposal needs N fresh sends, and automatic sends are not the owner's judgment (DESIGN\_SPEC, agent)
- D1 · Where does the owner report a recall or an edit made in Slack? → A demote route with why recalled / edited per automatic reply on the Bot page. Why: the source contract has no delete or edit observation; find\_sent polling compares only the start of the text and needs repeated thread fetches (BUILD report · swarmai, agent)
- D2 · Does a policy edit keep the approved classes? → PUT policy keeps the stored auto\_classes when the body omits them and refuses (422) a body that names different ones. Why: the JSON policy editor round-trips the policy; only approve adds and only demote removes (BUILD report · swarmai, agent)
- D3 · Follow-up drafts for waiting open loops → never sent automatically. Why: the ladder covers the research draft path the evidence was earned on (BUILD report · swarmai, agent)
- D4 · Schema version literal in test\_bots\_inbox\_measures → assert CURRENT\_SCHEMA\_VERSION instead of the literal 26. Why: the DDD records that a pinned version literal breaks on every migration (BUILD report · swarmai, agent)
- D5 · Does a Slack channel class cover every thread of the channel? → Yes: the audience of a Slack thread reply is its channel id; the thread itself stays bound by the draft's target sha. Why: the channel's members are who a reply reaches; per-thread audiences meant a channel class could never earn a proposal (TEST report · swarmai, agent)
- D6 · s\_chat-brain-check → not run. Why: the change touches no chat streaming, tab or MessageStore code (Bots, Inbox send and the Bot page only) (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Let research propose send\_reply and open the NEVER\_RUN floor in policy.decide for classes in auto\_classes. Not taken: The proposal would come from a model that read external text; the class must be decided by the executor from deterministic fields, and send\_reply stays refused for research as the floor says.
- A3 · Call the HTTP send route from the executor with a synthetic caller. Not taken: The route's caller check exists to refuse exactly the backend's own processes; bypassing it is a second, weaker send path. An in-process function that shares the checks keeps one path.
- A4 · Keep the draft's target sha only in the wake's memory instead of a draft column. Not taken: A draft whose wake ended could never be bound to its target, and the class of an unsent draft would lose target.public; an additive column keeps the binding on the row that is sent.

Requirements analysis:

- missing\_edge (R5.1): The Inbox source contract has no delete or edit observation, so a recall or edit made in Slack is reported by the owner's one click on the Bot page. → rewritten
- missing\_edge (R5.2): The reader's ask\_kind enum has no value for a correction; one is added (correction). It can only remove automation, never add it. → rewritten
- missing\_edge (R4.1): A draft does not record the target it was made for; inbox\_drafts gains target and target\_sha (schema v27, additive). → rewritten
- missing\_edge (R2.1): Automatic sends never count as evidence, and the sent-unedited measure counts only the owner's clicks. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/27 tool calls
- correctness · review r1: read 100% of its prompt · 20/27 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 14/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 512c862084ee: 10 pass, 0 fail, 0 not run
- test · swarmai @ 43869572fb4b: 13 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: not run
  - backend-problem-values: not run
  - backend-security-scan: not run
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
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
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/test\_bots\_inbox\_measures.py, backend/tests/test\_bots\_ladder.py, desktop/src/components/layout/BotReplyClasses.test.tsx


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest tests/test\_bots\_ladder.py -q --timeout=60 -p no:cacheprovider --maxfail=1000 → pass
- perl -e 'alarm 280; exec @ARGV' .venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_inbox\_send.py tests/test\_inbox\_drafts.py tests/test\_inbox\_api.py tests/test\_inbox\_store.py -q --timeout=120 - → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.mutation\_check /tmp/so\_run/mut/T.json --timeout 120 --cwd . -- .venv/bin/python -m pytest tests/test\_bots\_ladder.py -q -x --timeout=60 -p no:cacheprovider → pass (4 of 4 mutations of the TEST-stage fixes caught)
- PYTEST\_ADDOPTS=--maxfail=1000 bash scripts/run\_bvt.sh → pre\_existing (1538 tests; the only failures are the 3 tests of tests/test\_precommit\_uv\_lock.py: no uv binary on this machine (TypeError on a None executable); the same 3 fail the same way on the run's base tree)
- npx vitest run → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- 5 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · PYTEST\_ADDOPTS=--maxfail=1000 bash scripts/run\_bvt.sh: 1538 tests; the only failures are the 3 tests of tests/test\_precommit\_uv\_lock.py: no uv binary on this machine (TypeError on a None executable); the same 3 fail the same way on the run's base tree

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_e82e39b6 --repo-root . --project SwarmAI: all 16 reached features not\_run: runtime unavailable on this Hive (the pinned Chromium cannot load libnspr4/libnss3, and the swarm-replay IMDS network rule is not active); none of them is about Bots or the Inbox send path (they are reached through backend/core/bots/executor.py being under no feature

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/ladder.py
- swarmai: backend/tests/test\_bots\_ladder.py
- swarmai: desktop/src/components/layout/BotReplyClasses.test.tsx
- swarmai: desktop/src/components/layout/BotReplyClasses.tsx
