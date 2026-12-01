# Fix four Swarm Out defects together: a re-run starts from the newest sealed bun… · Audit through DELIVER

Delivered: Fix four Swarm Out defects together: a re-run starts from the newest sealed bundle of earlier rounds (D2), a commits task with nothing back is stopped/nothing\_to\_land in every reader (D3), the agent c. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 15m wall · 1h 15m active · 26.0% budget |
| Quality | WARN | 1/1 verification · 3 not run · 7/8 findings closed (5 test-closed, confirmed by review) · CF-3679f443: no mutation check (no behaviour changed (the docstring and an assertion of where the ref ends up after a refusal)) · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.0M comparable · 823k input · 218k output · 68.1M cache reads, not counted · 69.2M billed · $24.57 book cost · host-session responses in the run window · 25.6% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 3 (+3 found on demand) · searched the DDD 2×

## Decisions

- D1 · Does the re-run route return once the correction is recorded, or block while the UI shows progress? → It blocks as now; the backend publishes each step in memory as it starts and ends, the card closes the box at once and polls GET /runs/{id}/sending every second while it sends. Why: the route's answer carries the round and run\_id the agent's CLI prints and decides the re-send reservation (released on 400/403/422, kept on 504); the in-memory feed costs no git, disk or network call, so the runs poll and derive stay as they are (DESIGN\_SPEC, agent)
- D2 · Which bundle does the next round start from when a take-back state exists? → The newest kept bundle of the earlier rounds, unless a take-back state already took that bundle or a descendant of it (its hive\_tip or tip equals the bundle tip or descends from it): then the state's ref, as before. Why: a prepared or landed state of an older turn while a newer bundle was sealed would start the next round without the newer work; the state records no bundle id, so its taken commit is compared with the bundle's one ref (DESIGN\_SPEC, agent)
- D3 · land\_blocker on the earlier-round hand-landing record → Not applied when the current result brought nothing back: its checks are of a round whose commits are not the ones recorded. Why: the blocker refuses landing a change whose own check errored; the earlier round left no result and so no check of that change; the agent tested its own landing, and git still checks the commits (DESIGN\_SPEC, agent)
- D4 · Which round's bundle does landed-by-hand check against? → The newest kept bundle of each repository across the rounds, or the newest one of the round --round names. Why: the newest one holds every earlier round's commits not landed (a round counts from the run's start); --round covers a person who landed an earlier round's change while a later round's bundle differs (DESIGN\_SPEC, agent)
- D5 · Where do the earlier rounds' record directories come from? → core/hive\_records owns the layout (ROUND\_MARK, ROUNDS\_DIR, round\_dirs); core/carriers/agentcore imports those names. Why: both the mover (agentcore) and the readers (hive\_return) then use one definition (DESIGN\_SPEC, agent)
- D6 · test\_swarm\_out\_settle asserted the old awaiting stage for a commits task whose commits never came → updated to stopped/nothing\_to\_land with the same actions. Why: it pinned the D3 defect itself (BUILD report · swarmai, agent)
- D7 · the dispatch\_layer fake carrier's next\_round → takes deadline=None as the carrier interface (core/carriers/base) already documents. Why: rerun now passes the correction's deadline so the new round's steps are published (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · D5: the rerun route records the correction and returns 202 at once; the new round opens in a background task that writes its steps and failure to the run's record. Not taken: the route's answer is what the dispatching agent's CLI reads (round, run\_id, a maybe-sent error) and what decides whether the agent's re-send reservation is released (a 400/403/422 releases it, a 504 keeps it): a background task moves those outcomes where nobody answers to them, and the card would still need the same progress feed
- A3 · D3: a new stage (nothing\_back) next to running/awaiting/stopped. Not taken: every reader (CLI runs, plan card, wake text, attention, actionable, track, taskTag) already knows stopped with a why, and stopped offers exactly re-run and discard; a new stage would have to be taught to each of them
- A4 · D4: delete the person's manual-landed route. Not taken: it is reached: the run card's Landed by hand confirmation (accept variant manual for unsealed commits, and the landing panel's by-hand button) posts to it (desktop services/swarmOut.manualLanded); deleting it would remove the person's way to settle unsealed commits

Requirements analysis:

- missing\_edge (R1.3): a landed or prepared take-back of an older turn while a newer bundle was sealed: the newer bundle is the start, the older state's ref is not → rewritten
- missing\_edge (R3.1): land\_blocker reads the current result's checks, which are of a round whose commits are not the ones named; for the earlier-round path the blocker would judge the wrong change → rewritten
- missing\_edge (R2.3): a discarded or expired commits task with nothing landed: the done track marked every station passed → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 14/27 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 15/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f925efdd3661: 12 pass, 0 fail, 0 not run
- test · swarmai @ 193f30557711: 11 pass, 0 fail, 3 not run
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
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not_run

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
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: needs uv
- – plan-card-dag-p4c8 · \* [\*] not\_run: needs uv
- changed paths the targets ignore: backend/tests/test\_carriers\_agentcore.py, backend/tests/test\_carriers\_dispatch\_layer.py, backend/tests/test\_elastic\_round\_liveness.py, backend/tests/test\_swarm\_out\_landed\_by\_hand.py, backend/tests/test\_swarm\_out\_nothing\_to\_land.py, backend/tests/test\_swarm\_out\_rerun\_progress.py, backend/tests/test\_swarm\_out\_settle.py, desktop/src/components/swarm-out/nothingToLand.test.tsx, desktop/src/components/swarm-out/rerunProgress.test.tsx


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_elastic\_round\_liveness.py tests/test\_swarm\_out\_nothing\_to\_land.py tests/test\_swarm\_out\_landed\_by\_hand.py tests/test\_swarm\_out\_rerun\_progress.py tests/test\_carrier → pass (201 tests: D2-D5 and the review fixes on the final tree)
- npx vitest run src/components/swarm-out src/services → pass (83 files, 708 tests)
- python scripts/smoke\_import.py → pass (761 modules import)
- python scripts/lint\_problem\_values.py → pass (problem values kept)
- python scripts/security\_scan.py → pass (no new HIGH findings)
- python scripts/lint\_skills.py → pass (SKILL.md corpus clean)
- python scripts/lint\_experts.py → pass (13 expert files pass)
- npx tsc --noEmit → pass (typecheck)
- npm run lint:contract → pass (contract lint)
- npm run build → pass (build, bundle within its cap)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: stopped by its 590 s wall-clock cap at 92% with no failure on a loaded machine (load 7.6 on 4 cores); run whole after landing through task\_checks
- swarmai · npx vitest run --reporter=verbose: the whole frontend suite runs after landing through task\_checks; the touched folders (swarm-out, services) ran whole here
- swarmai · scripts.feature\_map replay --affected --run run\_76c0e748: environment: the replay sandbox reports uv is not on PATH for all 18 reached features (none of them owns the Swarm Out run card)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_swarm\_out\_nothing\_to\_land.py
- swarmai: backend/tests/test\_swarm\_out\_rerun\_progress.py
- swarmai: desktop/src/components/swarm-out/nothingToLand.test.tsx
- swarmai: desktop/src/components/swarm-out/rerunProgress.test.tsx
