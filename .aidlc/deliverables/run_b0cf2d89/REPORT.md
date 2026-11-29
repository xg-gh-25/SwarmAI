# # Bots runtime: where a Bot runs, and delegating research (B4 of docs/design/20… · Audit through DELIVER

Delivered: # Bots runtime: where a Bot runs, and delegating research (B4 of docs/design/2026-11-27-bots.md) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §7 and §14, backend/core. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 16m wall · 1h 16m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 2 red at base · 11/11 findings closed (15 reported; within 10 lines of one file they count once) (10 test-closed, confirmed by review) · review coverage: correctness r1 read 73% of its prompt · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.4M comparable · 1.1M input · 325k output · 88.8M cache reads, not counted · 90.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 6 (+1 found on demand) · searched the DDD 3×

## Decisions

- D1 · How does the Host know a Cloud Desktop reads the Bot's inputs with its own sign-ins? → the machine's admission-state carries bot\_inputs: the input kinds whose adapter is registered there and says it is configured (core.bots.inputs.readable\_kinds). Why: an observation, not a claim; with no adapter registered the machine offers none and the reason says so (DESIGN\_SPEC, agent)
- D2 · Where is the private-context sync permission kept? → a per-machine key bot\_private\_context in the SSH machine's carrier\_config, off by default, changed by PATCH /api/hive/ssh/{id} and a switch in Swarm Out settings. Why: the task names a per-machine setting off by default; the SSH options route already carries per-machine switches (general\_tasks, reaches\_private) (DESIGN\_SPEC, agent)
- D3 · Can Elastic Workers be a Bot's home? → no: an elastic home is refused with the reason that Elastic Workers keep nothing between runs, after any unmet need; elastic is a delegation place. Why: a hosted loop needs a machine that stays; every input kind today reads as the owner, so no Bot could be accepted there anyway (DESIGN\_SPEC, agent)
- D4 · What travels in a delegated research task? → only the reader's structured facts (projects filtered to internal-ok Brains, people ids, ask\_kind, due, needs\_reply, commitments, external\_or\_public) and the recalled units of internal-ok Brains with fixed product instructions; never the thread title, message text, participant names, personal facts, goal, SOP or open items. Why: the owner's rule names only the structured facts and the internal-ok Brains (DESIGN\_SPEC, agent)
- D5 · Which Brain does a delegated research dispatch go under? → the first of the group's internal-ok Brains; a group without one falls back home. Why: a Swarm Out dispatch goes under one Brain; the other internal-ok Brains' recall travels in the task text (DESIGN\_SPEC, agent)
- D6 · What happens when a delegated run started but failed or ran out of time? → the wake fails as a failed local research does (ResearchFailed, recorded with where it ran); only a dispatch that could not be placed falls back home. Why: the owner rule covers a delegation that cannot be placed; a failed run is a failed research and the next wake sees the same threads (DESIGN\_SPEC, agent)
- D7 · How does a Bot moved away from a machine stop running there after a Host restart? → the Host records where it pushed (hosting.json in the Bot's protected store) and deletes the package there; the package also carries a lease (7 days) renewed by each sync. Why: memory alone is lost on restart (a recorded pitfall for session marks) (DESIGN\_SPEC, agent)
- D8 · Who settles the delegated run? → the Bot's executor gives its own answer run a pass verdict once it has read the result (swarm\_out\_settle.set\_verdict), so the Hive's workspace is released. Why: whoever dispatches answers for the work; the run is otherwise open forever and keeps its Hive busy (DESIGN\_SPEC, agent)
- D9 · Where are a Bot's private-network needs declared? → runtime.needs\_private in bot.yaml, the person's reason, as Swarm Out's needs\_private. Why: the task lists Needs.private among the Bot's needs; nothing in a Bot's inputs or policy names a private network today (BUILD report · swarmai, agent)
- D10 · What does this machine offer for private reach? → it reaches the person's private network (reaches\_private True). Why: it is where Swarm Out sends a private task back to (the do-it-here card); nothing measures it (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · The Host triggers every wake and calls the remote machine synchronously for each one (POST wake with the package, records in the response). Not taken: a Cloud Desktop is the place for always\_on Bots precisely because it runs while this machine is off; a Host-triggered wake stops when the Host sleeps, so the always\_on offer would be a false claim.
- A3 · Delegate research as a sealed unattended session started on the remote machine through a new Hive endpoint instead of a Swarm Out dispatch. Not taken: the owner decided delegation goes through Swarm Out dispatch; it also gives the run a card, placement, failover, settle and usage accounting that a new endpoint would have to rebuild.
- A4 · Keep a per-machine Inbox-sources flag the person sets in settings instead of the machine reporting what it reads. Not taken: a setting is a claim that drifts from the machine; the machine's own admission answer (bot\_inputs) is an observation, and the owner does not want to manage machine configuration by hand.

Requirements analysis:

- missing\_edge (R2.2): the request does not say how the Host knows a Cloud Desktop has its own Inbox sources. A setting the person types is a claim; the machine's own answer is an observation. Resolved: the machine reports the input kinds it reads with its own sign-ins in admission-state (bot\_inputs: kinds with a registered input adapter that says it is configured); a machine that does not answer cannot be accepted now and the reason says it cannot be reached → rewritten
- missing\_edge (R1.1): always\_on and the private network need have no field in bot.yaml today. Resolved: runtime.always\_on (bool) and runtime.needs\_private (the person's reason, as Swarm Out's needs\_private) join runtime.home; runtime.delegate holds the delegation → rewritten
- missing\_edge (R2.3, R3.1): Elastic Workers keep nothing between runs, so they cannot keep a Bot's loop; and every input kind today (inbox) reads with the owner's identity, so no Bot can be accepted there anyway. Resolved: an elastic home that meets every need is still refused, with that reason in words; elastic stays a delegation place → rewritten
- missing\_edge (R4.1): a Swarm Out dispatch goes under one Brain. Resolved: the research of a group is dispatched under the first of its internal-ok Brains; the recall of all its internal-ok Brains travels in the task text; a group with no internal-ok Brain falls back home → rewritten
- missing\_edge (R3.2): a hosted Bot keeps waking while this machine is off; a Bot moved away from a machine after a Host restart must not keep running there. Resolved: the package carries a lease renewed by each sync; the machine wakes a hosted Bot only within its lease → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/28 tool calls
- correctness · review r1: read 73% of its prompt · 19/28 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 15/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 135a06c37243: 6 pass, 0 fail, 0 not run
- test · swarmai @ 9e1d53401ebc: 14 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/bots\_fixtures.py, backend/tests/fixtures/bots/ledger.jsonl, backend/tests/test\_bots\_definition.py, backend/tests/test\_bots\_delegate.py, backend/tests/test\_bots\_hosting.py, backend/tests/test\_bots\_routes.py, backend/tests/test\_bots\_runner.py, backend/tests/test\_bots\_runtime.py, backend/tests/test\_bots\_triggers.py, backend/tests/test\_swarm\_out\_ops.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_bots\_\*.py tests/test\_silent\_except\_baseline.py -q --timeout=60 → pass (93 tests on the current tree (after the last test fix). The wider runs below ran on the tree before the TEST-stage router fixes, which change only backend/routers/bots.py and Bots test files that none)
- python scripts/smoke\_import.py &amp;&amp; python scripts/security\_scan.py → pass (on the current tree)
- SWARMAI\_SUITE=1 .venv/bin/python -m pytest &lt;every tests/test\_bots\_\*, test\_carriers\_\*, test\_ssh\_\* file&gt; tests/test\_hive\_build\_identity.py tests/test\_zero\_touch.py -q --timeout=120 → pass (306 tests: the design's final set for Bots, carriers and the admission-state readers)
- SWARMAI\_SUITE=1 .venv/bin/python -m pytest &lt;every tests/test\_swarm\_out\_\* file&gt; -q --timeout=120 → pre\_existing (1075 of 1076 pass; test\_swarm\_out\_states\_r3::test\_rows\_carry\_no\_running\_waiting\_or\_verdict fails the same way on the run's base (assert 'closed' == 'needs\_answer'))
- .venv/bin/python -m pytest tests/test\_bots\_routes.py -q --timeout=20 (mutation\_check /tmp/b4/m/routers.json) → pass (the TEST-stage fix of the two LOW router findings: 2 of 2 mutations caught)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- 7 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · SWARMAI\_SUITE=1 .venv/bin/python -m pytest &lt;every tests/test\_swarm\_out\_\* file&gt; -q --timeout=120: 1075 of 1076 pass; test\_swarm\_out\_states\_r3::test\_rows\_carry\_no\_running\_waiting\_or\_verdict fails the same way on the run's base (assert 'closed' == 'needs\_answer')
- swarmai · bash scripts/run\_bvt.sh: 519 of 522 pass; the 3 tests of test\_precommit\_uv\_lock.py fail the same way on the run's base (TypeError: a tool path is None in this environment). The silent-except baseline failure of the first run was this change's (an unlogged except in bots/inputs.py) and is fixed

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b0cf2d89: every reached walk not run for an environment reason: the pinned Chromium cannot load libnspr4/libnss3 here, and the replay network rule is not in force on this machine

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/delegate.py
- swarmai: backend/core/bots/hosted.py
- swarmai: backend/core/bots/hosting.py
- swarmai: backend/core/bots/runtime.py
- swarmai: backend/routers/hive\_bots.py
- swarmai: backend/tests/test\_bots\_delegate.py
- swarmai: backend/tests/test\_bots\_hosting.py
- swarmai: backend/tests/test\_bots\_runtime.py
