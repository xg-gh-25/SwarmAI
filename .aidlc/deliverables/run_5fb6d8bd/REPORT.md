# # Feature Map replays must not depend on how much free memory the host has · Audit through DELIVER

Delivered: # Feature Map replays must not depend on how much free memory the host has Repository: swarmai. Feature Map replays (\`backend/core/feature\_map/\`, walks in \`.swarmai/features/specs/\`) start a sandboxed. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 25m 9s wall · 25m 9s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/6 findings closed (1 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 427k comparable · 335k input · 92k output · 15.6M cache reads, not counted · 16.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which fixed value does a replay get? → 5 (the ceiling: 3 normal chat tabs + Swarm Out + channel), clamped by the backend to \[floor, ceiling\]. Why: It is what a quiet machine gives, so the walks see the product's full UX, and it equals the frontend's MAX\_TABS\_HARD\_CEILING (DESIGN\_SPEC, agent)
- D2 · May a target's own env change the replay value? → No: the launcher sets it after the target's env. Why: The requirement is a limit set only by the launcher, the same on every machine (DESIGN\_SPEC, agent)
- D3 · How is a normal daemon kept out? → Require FEATURE\_MAP\_SANDBOX to exist, HOME to resolve to &lt;sandbox&gt;/home and the data dir (get\_app\_data\_dir) to resolve inside the sandbox (resolve()+relative\_to containment). Why: A daemon holding the person's data can never meet the data-dir condition, so no env variable or setting switches the override on for it; no setting is read (DESIGN\_SPEC, agent)
- D4 · Where does the check live? → A module-level function core.resource\_monitor.replay\_max\_tabs(), not a method. Why: The /max-tabs fallback must use it even when the singleton is what failed (and tests patch the singleton) (DESIGN\_SPEC, agent)
- D5 · Where does the replay value come from, given .swarmai/ (app.yaml) may not be edited? → The product launcher (allowed\_env) sets it for every replay; apps that do not read it ignore it. Why: The task names the launcher as the only setter; a launcher-wide variable is harmless to other repos' apps (BUILD report · swarmai, agent)
- D6 · Fix the LOW docs finding R2 raised (the replay 'verdict' overclaim left in routers/system.py and the resource\_monitor header)? → Yes, in TEST: both now say only the tab limit is host-independent; session start still follows spawn\_budget. Why: A comment that overstates the mechanism is fixed in the same change (it is in the code this change wrote); it reopens an incremental review of two docstrings (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Add FEATURE\_MAP\_MAX\_TABS to the app target's env in .swarmai/features/targets/app.yaml. Not taken: The task forbids editing .swarmai/ (agent configuration does not land from an agent), and a target value would be the repo's choice rather than a fixed launcher value.
- A3 · Honour a plain SWARMAI\_MAX\_TABS env variable in compute\_max\_tabs. Not taken: A person's launchd/systemd environment could switch it on for the real daemon, defeating the RAM-derived limit; the requirement says it must never be active in a normal daemon.
- A4 · Change the walks to tolerate a 3-tab limit. Not taken: chat-tabs-apart-x7tn's purpose needs two normal chat tabs; the floor 3 never allows that, and the walk files are not editable here.

Requirements analysis:

- missing\_edge (R2.1): An env variable alone can be set in a person's launchd/systemd environment. The override is therefore honoured only when the process is verifiably the replay's own throwaway backend: FEATURE\_MAP\_SANDBOX exists, HOME is its home folder and the data dir resolves inside it. A daemon holding the person's data dir can never meet that. → rewritten
- missing\_edge (R1.1): The target file (.swarmai/features/targets/app.yaml) cannot be edited by an agent, so the value comes from the launcher's allowed\_env, applied after the target's env so the replay value is fixed. → rewritten
- missing\_edge (R2.3): chat-tabs-apart-x7tn spawns two CLI sessions; on a host short of memory spawn\_budget may still queue the second. That is real memory protection of the host and stays unchanged; it is reported, not overridden. → rewritten
- missing\_edge (R2.1): No setting is read by the override at all (it reads only the process environment and the process's own data dir path), so settings cannot switch it on; the env-outside-sandbox tests cover the daemon side. → rewritten
- missing\_edge (R1.4): Gate-0: routers/system.py get\_max\_tabs's except path returned \_MIN\_TABS\_FLOOR whatever the override said. The override is read first and used in the fallback too. The frontend fallback (MAX\_OPEN\_TABS\_FALLBACK) applies only when the endpoint is unreachable, which no walk reaches; left unchanged. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 1/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 263e18123387: 4 pass, 0 fail, 1 not run
- test · swarmai @ ee06f0dc395f: 6 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: pass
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
- changed paths the targets ignore: backend/tests/test\_replay\_tab\_limit.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_replay\_tab\_limit.py tests/test\_dynamic\_tab\_scaling.py tests/test\_r6a\_ceiling\_decouple.py tests/test\_feature\_map\_sandbox.py tests/test\_feature\_map\_sandbox\_links.py → pass (61 tests, exit 0 (the planned final set))
- .venv/bin/python -m pytest tests/test\_replay\_tab\_limit.py -q --timeout=60 -p no:cacheprovider → pass (13 tests; fail-to-pass: ImportError on the base (no REPLAY\_MAX\_TABS / replay\_max\_tabs))
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- bash scripts/run\_bvt.sh → pass (1568 tests, exit 0 (uv on PATH from the task setup's tool folder))
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_5fb6d8bd → not\_run (all 16 reached walks not\_run, 'runtime unavailable': this Hive's pinned Chromium cannot load libnspr4/libnss3/libnssutil3, and the swarm-replay metadata-service network rule is not in force (environme)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_5fb6d8bd: all 16 reached walks not\_run, 'runtime unavailable': this Hive's pinned Chromium cannot load libnspr4/libnss3/libnssutil3, and the swarm-replay metadata-service network rule is not in force (environment, same on any tree)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_replay\_tab\_limit.py
