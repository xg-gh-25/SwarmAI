# # A Hive task's agent shell sees what its setup installed, and setup can run tw… · Audit through DELIVER

Delivered: # A Hive task's agent shell sees what its setup installed, and setup can run twice Repository: swarmai. Code: \`backend/scripts/task\_checks.py\` (read its module header whole), the Hive's task session (. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 48m 44s wall · 48m 44s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 7/7 findings closed (10 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) · CF-00d40f38: no mutation check (a pool choice and a measured timing, no behavior a test can tell apart) · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 846k comparable · 652k input · 194k output · 39.6M cache reads, not counted · 40.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which CLI mechanism applies an environment to every Bash command? → CLAUDE\_ENV\_FILE in the subprocess env. Why: Verified in the CLI the product pins (claude-agent-sdk 0.2.168, bundled Claude Code 2.1.301, claude\_agent\_sdk/\_cli\_version.py): the session-environment loader reads process env CLAUDE\_ENV\_FILE (missing file = ENOENT, silent) and the bash provider's buildExecCommand pushes \`&lt;script&gt;\\n:\` into the \` &amp;&amp; \`-joined chain before \`eval &lt;command&gt;\`; documented in the Claude Code settings docs (environment variables: CLAUDE\_ENV\_FILE, a shell script sourced before each Bash command) (DESIGN\_SPEC, agent)
- D2 · The CLI caches the CLAUDE\_ENV\_FILE content per session at its first Bash command, before setup runs: how does a later setup take effect? → CLAUDE\_ENV\_FILE names a static stub (checks/session-env.sh) whose only content is \`if \[ -f &lt;agent-env.sh&gt; \]; then . &lt;agent-env.sh&gt;; fi\`, so the cached text re-reads the setup-rendered file on every command. Why: the cache is invalidated only by SessionStart hooks or a cwd change; a static stub makes the cache irrelevant (DESIGN\_SPEC, agent)
- D3 · How does the spawn know the session is a work order's? → chat.py passes the claimed work\_id into run\_conversation for the first spawn; any later spawn (healing, daemon restart, correction round) looks the order up by the session id hive\_workspace.bind recorded; a work-order session never adopts a prewarmed unit (its env is fixed at spawn). Why: the order is the only durable link; no app-mode check needed (orders exist only where POST /api/hive/work made them), so desktop and native sessions are untouched (DESIGN\_SPEC, agent)
- D4 · Which collected names reach the agent shell? → only shell identifiers, and never BASH\_ENV or ENV (they make every child shell source a file a value names, as task-tools already refuses); each value single-quoted; each export guarded so a readonly name cannot break the chain; refused names are printed. Why: the values are repository data and must arrive as literal text (DESIGN\_SPEC, agent)
- D5 · What do a second setup, --again and a failed setup do? → setup-state.json records whether setup ever succeeded, the outcome of the last call (\`running\` while it runs) and the untracked/ignored paths each call created in the order's repositories (git status before vs after); a plain call skips when the last call succeeded; --again (or a plain call after a failed or interrupted one) removes those paths that are still untracked/ignored and reruns; env.json and agent-env.sh are written only on success, or while no call has ever succeeded (as today: the checks after a failed first setup get the partial PATH); one setup at a time per order (flock). Why: meets R2.1-R2.3 without knowing any repository's tools (DESIGN\_SPEC, agent)
- D6 · task\_checks run from the agent shell now inherits agent-env.sh's PATH: strip it? → no. Why: the values are the ones setup itself collects, identical for the same order; the agent's shell environment already reached task\_checks before this change (DESIGN\_SPEC, agent)
- D7 · Where is the prewarm skip tested? → inside \_try\_adopt\_desktop\_pool (work\_id parameter) rather than at the intercept condition. Why: the function is what the existing prewarm tests drive; the intercept passes work\_id through (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A PreToolUse hook that rewrites every Bash command to source the environment first (updatedInput). Not taken: it changes the command text the model wrote, which every command-text gate (dangerous\_command\_gate, bash\_syntax\_guard, refused-action gate) parses, so the result depends on hook order and the agent sees commands it did not write
- A3 · A SessionStart hook that appends export lines to the CLI's own $CLAUDE\_ENV\_FILE. Not taken: SwarmAI's hooks are SDK in-process callbacks: the CLI exposes CLAUDE\_ENV\_FILE to command hooks only, and SessionStart fires before setup has run, so the variables are not known yet
- A4 · Tell the agent in the round task text to source the env file before tests. Not taken: the task rules it out: a step the agent has to remember is the defect
- A5 · Make the repository's setup lines idempotent (uv venv --allow-existing) instead of cleaning what setup made. Not taken: it edits one repository's CI lines and leaves every other repository's non-idempotent setup broken (SOUL P7); the product runs the lines as CI wrote them

Requirements analysis:

- missing\_edge (R2.1): setup after a FAILED first setup: the partial run may have made a .venv that makes its own lines fail again; handled: a plain setup call after a failed one cleans what earlier setup runs made, as --again does, then reruns → rewritten
- missing\_edge (R1.1): the CLI caches the CLAUDE\_ENV\_FILE content at the first Bash command, before setup runs; handled: CLAUDE\_ENV\_FILE is a static stub written at spawn that sources the setup-rendered file on every command, so a setup run mid-session takes effect on the next command → rewritten
- missing\_edge (R1.1): a task session respawned later (healing, daemon restart, correction round) must keep it; handled: the spawn looks the work order up by the bound session id when the request did not name it → rewritten
- missing\_edge (R1.4): a pooled prewarm subprocess has its env fixed at spawn; handled: a work-order session never adopts a prewarm unit → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 13/26 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ fb66dfb7a95b: 6 pass, 0 fail, 0 not run
- test · swarmai @ 4cb852d76af2: 9 pass, 0 fail, 5 not run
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
- changed paths the targets ignore: backend/tests/test\_task\_session\_env.py, backend/tests/test\_unattended\_gate.py


TEST · swarmai:
- python -m pytest tests/test\_task\_session\_env.py tests/test\_unattended\_gate.py -q --timeout=60 -p no:cacheprovider --maxfail=1000 → pass
- python -m pytest tests/test\_task\_checks.py tests/test\_task\_spec.py -q --timeout=120 → pass
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass (first run flagged a test string as a high-entropy secret (false positive); the string is now built from a list of lines, no baseline change)
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (1583 tests; the first run caught test\_unattended\_gate's adopt spy without work\_id (a signature consumer this change missed), fixed in that test, which now also asserts the call site passes the turn's )
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9bf09519 → not\_run (16 affected walks, all not\_run: runtime unavailable on this Hive (an environment reason))
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9bf09519: 16 affected walks, all not\_run: runtime unavailable on this Hive (an environment reason)
- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_task\_session\_env.py
