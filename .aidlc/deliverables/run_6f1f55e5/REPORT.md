# Part C of the ship loop: a CI watch in the ledger pass, a red/infra wake source… · Audit through DELIVER

Delivered: Part C of the ship loop: a CI watch in the ledger pass, a red/infra wake source in swarm\_out\_wake with owners/steward/Needs You routing, the CI log as a file path, and ship status/rerun/fixed/reverted. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 45m 38s wall · 45m 38s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 5/7 findings closed (5 test-closed, confirmed by review) · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 858k comparable · 656k input · 202k output · 36.0M cache reads, not counted · 36.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 3×

## Decisions

- D1 · What makes a red 'one change' for waking? → fingerprint = sha256(repo key, red sha, sorted failed workflow names, conclusion, red round); the round counts how often the sha concluded red/infra. Why: the task's fields plus the round: a rerun that fails again keeps the same sha and workflows, and must wake the owner about the new failure (DESIGN\_SPEC, agent)
- D2 · How long before a red line re-wakes its recipients? → SHIP\_REWAKE\_AFTER\_S = 30 min, MAX\_REWAKES (3) as for runs, then one Needs You item. Why: a red line stops every landing behind it (stop the line); REWAKE\_AFTER\_S x MAX\_REWAKES is about 9 h, a working day of a stopped line; CI takes 4-8 min, so 30 min idle after a wake means the owner did not start (DESIGN\_SPEC, agent)
- D3 · Who is woken when owners in the range exist but none is live? → steward\_for is given only the live range owners, so the steward is the newest live owned landing's owner in the range, else the newest live landing owner of the repo; none -&gt; one Needs You item naming the original owners. Why: steward\_for's first loop does not check liveness; a dead owner cannot be woken, and the design's steward rule is the funnel step before the person (DESIGN\_SPEC, agent)
- D4 · Is the person allowed to give the owner commands? → yes: the person's caller key passes the owner check; agents must own a landing in the red's range or be its steward; jobs and keyless callers are refused. Why: every Swarm Out command on a run is the dispatching agent's as well as the person's; a Needs You item for an orphaned red must leave the person a way (DESIGN\_SPEC, agent)
- D5 · Which counter bounds a rerun? → ship\_ledger.count(kind=rerun) on the red's tip landing (the newest landing in the range); a red with no landing in the ledger counts in its own record; at most 1. Why: the tip landing is the one the red sha belongs to, so the count is per red run; ship\_ledger.count is the ledger's counter the task names (DESIGN\_SPEC, agent)
- D6 · Does a red wake while a newer push is waiting on CI? → no: a red with a newer pending pushed sha that contains it (or itself pending after a rerun) is in flight and wakes nobody; a recorded fix/revert/rerun also restarts the re-wake clock. Why: the fix is already on its way; waking then is noise and spends the re-wake budget (DESIGN\_SPEC, agent)
- D7 · Which strings reach the wake text? → only Host values: repo dir name, branch, shas, landing ids, owner kinds and keys, workflow names from the \[ship\] settings committed on origin, run URLs that match a strict http(s) URL shape (else withheld), and log file paths labelled CI output. Why: design 4.3 and AGENT R32 B-class: CI-written text reaches an agent only as a file path (DESIGN\_SPEC, agent)
- D8 · How does a sha that never gets CI (a branch with no workflow) cost? → after WAIT\_SLOW\_AFTER\_S (1 h) waiting it is read every WAIT\_SLOW\_EVERY\_S (10 min), not every pass. Why: otherwise a repo without CI costs up to 5 gh calls a minute forever (BUILD report · swarmai, agent)
- D9 · How does --repo pick a repository? → by the real path of the bound checkout only; git is never run in a path the caller gives. Why: an agent-given path is untrusted input (BUILD report · swarmai, agent)
- D10 · Where does Needs You read the reds from? → ship\_wake.json, written by the wake pass with the fields the item shows. Why: attention collect runs on the nav pool; it must not run git per bound repo (BUILD report · swarmai, agent)
- D11 · Test isolation → conftest pins ship\_ci.\_bound to \[\] (as it does session\_landings), since every wake pass now reads reds. Why: tests must not run git in the person's real bound repos (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Store red routing and actions inside the ledger file itself. Not taken: the task says use ship\_ledger as it is; its schema is the contract for parts D and E, and a second writer of new fields would widen that contract
- A3 · A standalone \`scripts/ship.py\` that runs the commands in-process with SWARM\_APP\_SESSION\_ID as identity. Not taken: an environment variable is not an identity the daemon can check; the Swarm Out commands' identity is the caller key resolved by the daemon (core/caller\_identity), and the ledger's one writer is the daemon
- A4 · Key the wake on landing rows in state red and re-derive ranges in the wake pass. Not taken: the wake pass would run git per pass on every red; the watch already computes the range once per red on its own pool, so the wake reads a small record

Requirements analysis:

- missing\_edge (R2.1, R3.2): a rerun that fails again keeps the same sha and failed workflows, so a fingerprint of only those would never wake the owner about the new failure; handled: the fingerprint adds the red round (times the sha concluded red/infra); a rerun sets the sha back to wait so it is read again → rewritten
- missing\_edge (R2.3): owned landings whose owner session no longer exists: steward\_for would return the dead owner; handled: steward\_for is given only the live owners of the range, so a dead owner falls to the newest live owner of the repo; with none it is one Needs You item naming the original owners → rewritten
- missing\_edge (R2.6): a red whose fix push is already waiting on CI would be re-woken while the fix runs; handled: a red with a newer pending pushed sha containing it is in flight and wakes nobody → rewritten
- missing\_edge (R3.5): the person is the authority every Swarm Out command accepts; a Needs You item for an orphaned red must be actionable; handled: the person's caller key is accepted too; agents must be an owner or the steward; jobs and anyone else refused → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r1: read 100% of its prompt · 6/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 8286b9b6ff78: 5 pass, 0 fail, 0 not run
- test · swarmai @ 700cae6ff044: 8 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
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
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-12-01-ship-loop.md
- changed paths the targets ignore: backend/tests/conftest.py, backend/tests/test\_ship\_ci.py, backend/tests/test\_swarm\_out\_ops.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_ship\_ci.py tests/test\_ship\_ledger.py tests/test\_swarm\_out\_wake.py tests/test\_swarm\_out\_wake\_metadata.py tests/test\_swarm\_out\_ops.py tests/test\_executors.py tests/ → pass (370 passed: the plan's final set (invariants 2-4, routes, counters, refusals) and every changed module's tests)
- python scripts/smoke\_import.py → pass (769 modules import)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (no new HIGH, secrets or wildcard CORS)
- python scripts/lint\_skills.py → pass (clean)
- python scripts/lint\_experts.py → pass (clean)
- bash scripts/sync-version.sh check → pass (versions match)
- bash scripts/run\_bvt.sh → pass (1596 BVT tests passed)
- npx tsc --noEmit → not\_run (the change touches no file under desktop/)
- npm run lint:contract → not\_run (the change touches no file under desktop/)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no file under desktop/
- swarmai · npm run lint:contract: the change touches no file under desktop/
- swarmai · npm run build: the change touches no file under desktop/
- swarmai · npx vitest run --reporter=verbose: the change touches no file under desktop/
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_6f1f55e5: all 18 reached walks not\_run for environment reasons on this Hive: the pinned Chromium cannot load libnspr4/libnss3, and the replay IMDS network rule is not active

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ship\_ci.py
- swarmai: backend/routers/ship.py
- swarmai: backend/tests/test\_ship\_ci.py
