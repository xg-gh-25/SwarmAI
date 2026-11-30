# # Bugfix: Elastic Workers (AgentCore) runs end with no result while their work … · Audit through DELIVER

Delivered: # Bugfix: Elastic Workers (AgentCore) runs end with no result while their work is still going; diagnose shows no log lines ## Defects, with the evidence gathered so far An investigation run already re. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 41m wall · 1h 41m active · 47.6% budget |
| Quality | WARN | 1/1 verification · 2 red at base · 8/10 findings closed (23 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · 3 fail-to-pass · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.1M comparable · 800k input · 255k output · 55.1M cache reads, not counted · 56.1M billed · $22.51 book cost · host-session responses in the run window · 55.1% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 4 (+5 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where does the background-work check go? → In \_fire\_idle\_hooks for every unit, desktop and Hive alike. Why: A session with live background work has not gone quiet on any carrier; its hooks fire at the first sweep after the work ends, exactly as for a quiet unit (P7: no carrier branch) (DESIGN\_SPEC, agent)
- D2 · How is the pending CLI-initiated turn seen? → CliStreamReader.turn\_pending: alive, no error, and a finished-task count different from the one at its last idle report; SessionUnit.has\_background\_work ORs it in. Why: The same signal cli\_quiescent already gates sends on, so no new state; a dead reader or one with an error reports none, as background\_tasks does (DESIGN\_SPEC, agent)
- D3 · Which access lines are dropped while pages are read? → Messages matching the existing access regex with status 1xx-4xx, moved to the carrier as ACCESS\_LINE\_RE and imported by hive\_diagnostics; counted once per event key. Why: One definition for both readers; a 5xx answer is a finding and is kept (DESIGN\_SPEC, agent)
- D4 · How does diagnose get state.json? → A new AgentCoreCarrier.round\_state(handle) read with the existing \_get\_json and SMALL\_OBJECT\_MAX; hive\_diagnostics shows state, exit, restarting, rescue and at, and the log tail as its last 40 lines within 4000 bytes, control characters dropped. Why: Read through the same account session and bucket as the carrier's state(); a failed read leaves the rest of diagnose unchanged (the field is null) (DESIGN\_SPEC, agent)
- D5 · What does a crashed round's end read? → \_END\_REASONS crashed -&gt; crashed; check\_due accepts crashed; \_END\_WORDS crashed -&gt; crashed; end\_of gives crashed for a lost result of a round whose state\_reason is crashed. Why: The desktop already knows the end reason crashed (stage.ts END\_REASONS and its i18n), so no frontend change (DESIGN\_SPEC, agent)
- D6 · Must the reader's pending-turn signal hold TTL/RSS reclaim too? → Yes: has\_background\_work is the one flag every reclaim path reads. Why: A kill between a task's end and the CLI's own turn loses that turn; the window ends at the CLI's next idle report or the reader's death, so nothing is held forever (BUILD report · swarmai, agent)
- D7 · How does the supervisor follower avoid reading a path changed after it started (tests) and never block the backend? → The follower binds backend.log's path at start and reads the file the backend writes as before (no pipe); a stop event exists for tests only. Why: A follower started in one test kept reading the module's restored real path after monkeypatch undid it (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Check background work only in the Hive review path (hive\_review.review\_wanted / SessionExtractionHook) so only the review and its closed are held. Not taken: The other idle hooks (DailyActivity, the desktop review request) would still fire while the session is not quiet, the hook context carries no unit, and the gap between task\_notification and the CLI's own init would still let the sweep fire and close the record while that turn runs.
- A3 · Make hive\_agentcore.\_state\_value never write ended and let the Host decide by the heartbeat only. Not taken: It hides the symptom: the review still seals closed under a running session, and the Host reads the closed manifest entry as the end; the supervisor's own end words are the decided design (Brain decision 9026e642).
- A4 · Tee the backend's stdout through a pipe read by the supervisor to put its lines in CloudWatch. Not taken: A pipe makes the backend block on every log write when the supervisor's reader stalls (a new hang on a hot path); a follower that reads backend.log after it was written never makes the backend wait.

Requirements analysis:

- missing\_edge (R1.2, R1.3): Once background work ends, last\_used is already past the grace, so the sweep in the gap between the task\_notification and the init of the CLI's own turn would fire the hooks and close the record while that turn runs. has\_background\_work therefore also counts a finished-task notification seen since the last idle report (the same signal cli\_quiescent already gates sends on). → rewritten
- missing\_edge (R1.3): A dead reader or a reader with an error reports no pending turn, as it reports no background work today, so a dead CLI never holds a session forever. → rewritten
- missing\_edge (R2.6): A pipe tee would make the backend block on the supervisor's stdout; the copy is a follower thread that reads backend.log from its end, so the backend writes its file exactly as today. → rewritten
- missing\_edge (R2.1): Access lines answered 500 or above are real failures and are kept as lines. → rewritten
- vague (R3.3): The desktop already knows the end reason crashed (stage.ts END\_REASONS and its i18n), so no frontend change is needed. → confirmed

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 11/26 tool calls
- correctness · review r1: read 100% of its prompt · 17/26 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 97ce4868d9cd: 5 pass, 0 fail, 0 not run
- test · swarmai @ dab345807848: 9 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: needs uv
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- – pipeline-view-vmna · \* [\*] not\_run: needs uv
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- – todo-view-55s5 · \* [\*] not\_run: needs uv
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- – jobs-view-k98s · \* [\*] not\_run: needs uv
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- – settings-view-ze9a · \* [\*] not\_run: needs uv
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- – brain-hub-bvcc · \* [\*] not\_run: needs uv
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- – capabilities-view-6qa4 · \* [\*] not\_run: needs uv
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/19/0-0-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/19/1-1-trace.zip
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/19/2-2-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/19/3-3-trace.zip
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/20/0-0-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/20/1-1-trace.zip
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/20/2-2-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/20/3-3-trace.zip
- – chat-tab-draft-nfu9 · \* [\*] not\_run: needs uv
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- – no-account-banner-6atk · \* [\*] not\_run: needs uv
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/27/0-0-app-walk-api-health-q56c.log
- – chat-send-stream-h4kw · \* [\*] not\_run: needs uv
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- – chat-tool-card-m2rp · \* [\*] not\_run: needs uv
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- – chat-tabs-apart-x7tn · \* [\*] not\_run: needs uv
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/35/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/36/0-0-test-finished-1.png
- – chat-stop-p9ds · \* [\*] not\_run: needs uv
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/38/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/39/0-0-test-finished-1.png
- – chat-model-error-b3qz · \* [\*] not\_run: needs uv
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/41/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/42/0-0-test-finished-1.png
- – chat-thinking-t5wq · \* [\*] not\_run: needs uv
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/44/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9789daab/artifacts/feature-checks/swarmai/45/0-0-test-finished-1.png
- changed paths under no target: hive/agentcore/supervisor.py
- changed paths the targets ignore: backend/tests/test\_agentcore\_crashed\_end.py, backend/tests/test\_agentcore\_supervisor.py, backend/tests/test\_diagnose\_ping\_flood.py, backend/tests/test\_elastic\_round\_liveness.py, backend/tests/test\_hive\_diagnostics\_agentcore.py, backend/tests/test\_idle\_hook\_background\_work.py, backend/tests/test\_session\_injected\_turn.py


TEST · swarmai:
- perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_idle\_hook\_background\_work.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (the main defect's reproduction (red on base))
- perl -e 'alarm 290; exec @ARGV' .venv/bin/python -m pytest tests/test\_idle\_hook\_background\_work.py tests/test\_diagnose\_ping\_flood.py tests/test\_agentcore\_crashed\_end.py tests/test\_agentcore\_supervisor → pass (the change's tests and the existing tests of every changed function and its callers: 622 tests on the reviewed tree)
- perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_agentcore\_supervisor.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (supervisor tests on the reviewed tree (part of the 622 above as well))
- python scripts/smoke\_import.py → pass (all modules import)
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass (no new findings (the test's fake credentials are made at run time))
- bash scripts/run\_bvt.sh → pass (1583 tests on the reviewed tree)
- perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_hive\_agentcore\_mode.py tests/test\_project\_agent\_records.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pre\_existing (test\_auth\_header\_required, test\_auth\_outside\_the\_mode\_is\_unchanged and test\_the\_fetch\_summarises\_with\_the\_rows\_agent fail the same way on the run's base tree)
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- 1 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_hive\_agentcore\_mode.py tests/test\_project\_agent\_records.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider: test\_auth\_header\_required, test\_auth\_outside\_the\_mode\_is\_unchanged and test\_the\_fetch\_summarises\_with\_the\_rows\_agent fail the same way on the run's base tree
- swarmai · PATH=/var/lib/swarmai/replay/work/so\_9789daab1e84/python/bin:$PATH "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9789daab: 29 of 31 walks pass; capabilities-view-6qa4 (both projects: the cap-app-frontend-design card is not visible) fails the same way on the run's base (the replay's own base re-run), untouched by this change

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_agentcore\_crashed\_end.py
- swarmai: backend/tests/test\_diagnose\_ping\_flood.py
- swarmai: backend/tests/test\_idle\_hook\_background\_work.py
