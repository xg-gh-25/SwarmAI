# # Ship loop part B: the CI reader · Audit through DELIVER

Delivered: # Ship loop part B: the CI reader Implement part B of the design \`docs/design/2026-12-01-ship-loop.md\` in the swarmai repository. Read §4.2, §5.1 (the \`\[ship\]\` settings) and §8 (row B and invariants 2. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 26m 34s wall · 26m 34s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 7 not run · 5/6 findings closed (8 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 515k comparable · 402k input · 113k output · 13.5M cache reads, not counted · 14.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 0 · searched the DDD 2×

## Decisions

- D1 · How do conclusions §4.2 does not name map (neutral, skipped, action\_required, stale, unknown)? → infra. Why: never green without success and never red without failure; infra reaches the steward who looks (DESIGN\_SPEC, agent)
- D2 · Precedence when required workflows disagree → red &gt; infra &gt; wait &gt; superseded &gt; success. Why: a failure always reaches owners; a still-running workflow may yet fail so it waits before the sha is called superseded (DESIGN\_SPEC, agent)
- D3 · What does read do with a short or malformed sha → raise ValueError. Why: the reader is keyed by full sha; a caller bug must be loud, not an endless wait, and a sha starting with '-' never reaches gh or the command (DESIGN\_SPEC, agent)
- D4 · Which runs are listed in CiResult.runs → the newest run of each workflow on the sha (required or not), sorted by workflow. Why: one row per workflow is what decides and what part C reads for failed\_log; superseded attempts carry no decision (DESIGN\_SPEC, agent)
- D5 · Shape of the \[ship\] problems list → ship\_settings returns (ShipSettings, problems); a bad field drops the whole \[ship\] table to defaults; unknown keys are ignored. Why: the task asks for a returned list; whole-table fallback matches how \[landing\] is treated; ignoring unknown keys lets part D add fields (DESIGN\_SPEC, agent)
- D6 · Command reader contract → argv = shlex.split(ci) + \[sha\], run in the repo root, no shell, 60 s hang guard; exit 0 with exactly one line 'pass\|fail\|wait \[url\]'; anything else is wait with a problem. Why: no shell injection (R32 A3); a non-zero exit never turns green or red (DESIGN\_SPEC, agent)
- D7 · Shape of ShipSettings.ci\_workflows → tuple\[str, ...\] (default ('CI',)) instead of list. Why: ShipSettings is a frozen dataclass like RepoPipelineConfig; iteration and membership behave as for a list (BUILD report · swarmai, agent)
- D8 · Shape of CiResult → frozen dataclasses CiResult/CiRun with attribute access, a problems list added, and as\_dict() giving the {state, runs, required, problems} JSON shape. Why: the task asks for a problem on garbage command output; attribute access is typed for parts C and E (BUILD report · swarmai, agent)
- D9 · Command reader's required list → required = \[the ci command\]; its one answer is a CiRun with id None and workflow = the command. Why: one mapping path (conclude) for both readers (BUILD report · swarmai, agent)
- D10 · Add test\_ci\_reader.py to backend/tests/bvt\_manifest.txt? → no. Why: the manifest admits only tests that need no tmp\_path, subprocess or git; these tests use real git repos and subprocesses, like test\_repo\_pipeline\_config.py, which is not listed either (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Generalize scripts/artifact\_cli.py cmd\_release\_gate into the reader. Not taken: the task and design §4.2 keep release-gate's own job; it writes a marker (a side effect), reads HEAD from the cwd and only 'CI', so reusing it would break the no-side-effects, full-sha and repo-from-origin contract
- A3 · Map with the GitHub check-runs REST API instead of gh run list. Not taken: needs its own auth and pagination; the design names gh run list and the host already has gh

Requirements analysis:

- missing\_edge (R1.3): GitHub has no 'runner error' conclusion; neutral, skipped, action\_required, stale and unknown values are not named by §4.2; handled: every completed conclusion other than success, failure and cancelled maps to infra: never green without success, never red without failure → rewritten
- missing\_edge (R1.4, R1.5): precedence when required workflows disagree (one cancelled, one running; one timed\_out, one running); handled: red &gt; infra &gt; wait &gt; superseded &gt; success, documented in the module → rewritten
- missing\_edge (R1.10): a short or non-hex sha would match by prefix or be read as a gh flag; handled: read raises ValueError unless sha is 40 or 64 hex chars; a caller bug is never hidden as an endless wait → rewritten
- missing\_edge (R4.3): the task says a returned problems list, while \[landing\] only logs; handled: ship\_settings returns (ShipSettings, problems); unknown \[ship\] keys are ignored so part D can add fields → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 16/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 2/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 97e4cea59db3: 2 pass, 0 fail, 0 not run
- test · swarmai @ dede29bff279: 5 pass, 0 fail, 7 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not_run
  - experts-lint: not_run
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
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
- changed paths the targets ignore: backend/tests/test\_ci\_reader.py


TEST · swarmai:
- perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_ci\_reader.py tests/test\_repo\_pipeline\_config.py --timeout=60 -q --maxfail=1000 → pass
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- bash scripts/run\_bvt.sh → pass
- python scripts/lint\_skills.py → not\_run (no skill file changed)
- python scripts/lint\_experts.py → not\_run (no expert file changed)
- npx tsc --noEmit → not\_run (no desktop file changed)
- npm run lint:contract → not\_run (no desktop file changed)
- npm run build → not\_run (no desktop file changed)
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · python scripts/lint\_skills.py: no skill file changed
- swarmai · python scripts/lint\_experts.py: no expert file changed
- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · bash scripts/sync-version.sh check: no version file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ci\_reader.py
- swarmai: backend/tests/test\_ci\_reader.py
