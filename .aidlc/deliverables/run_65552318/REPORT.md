# # A Hive task's checks miss every CI step that diffs against a base commit · Audit through DELIVER

Delivered: # A Hive task's checks miss every CI step that diffs against a base commit ## The defect A repository's CI can run checks that compare the change against a base commit. In the swarmai repo, \`.github/w. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | BLOCK | 45m 46s wall · 45m 46s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 8 not run · 9/11 findings closed (18 reported; within 10 lines of one file they count once) (8 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 831k comparable · 637k input · 194k output · 38.4M cache reads, not counted · 39.2M billed · $16.64 book cost · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0 (+4 found on demand) · searched the DDD 2×

## Decisions

- D1 · how is the variable bound → \`export NAME="$SWARM\_TASK\_BASE" &amp;&amp; &lt;cmd&gt;\`. Why: the task's example \`BASE="$SWARM\_TASK\_BASE" cmd --diff "$BASE"\` expands $BASE before the prefix assignment applies, so --diff would get an empty string; export also matches CI, where env reaches the process (DESIGN\_SPEC, agent)
- D2 · what of the block is kept → drop comment lines, git fetch lines and multi-line if/case/loop statements that mention a base variable; join continuation lines; any other multi-line statement, heredoc, inline comment or unparseable quoting makes the step unmappable. Why: a guard on the base is moot once it is bound, the task clone already holds its base and a fetch reaching off the machine can only turn into a silent skip; the rest is kept verbatim (DESIGN\_SPEC, agent)
- D3 · where does a check with no base skip → in the drafted command itself (\`if \[ -z "${SWARM\_TASK\_BASE:-}" \]; then echo skipped...; else ...; fi\`). Why: every runner gets the same clear skip, exit 0, never a failure (DESIGN\_SPEC, agent)
- D4 · is a pass reused across a changed task base → only for a check whose command names SWARM\_TASK\_BASE: its end line records task\_base and a pass is reused only for the same one. Why: other checks keep reusing old passes unchanged (DESIGN\_SPEC, agent)
- D5 · which base expressions bind → GitHub: github.event.before, github.event.pull\_request.base.sha, github.event.merge\_group.base\_sha (alone or joined by \|\|) in workflow, job or step env; GitLab: CI\_COMMIT\_BEFORE\_SHA, CI\_MERGE\_REQUEST\_DIFF\_BASE\_SHA referenced in a script line. Why: these are the CI-provided push/PR base commits; a branch name (github.base\_ref) is not a commit (DESIGN\_SPEC, agent)
- D6 · the task's example \`BASE="$SWARM\_TASK\_BASE" python ... --diff "$BASE"\` → \`export BASE="$SWARM\_TASK\_BASE" &amp;&amp; python ... --diff "$BASE"\`. Why: in bash the prefix assignment does not apply to the command's own arguments: --diff would get an empty string (BUILD report · swarmai, agent)
- D7 · role of the swarmai steps named 'Lint ...' → left as the drafter's existing case-sensitive \_CHECK\_RE decides (other, so not in the default draft; selectable by id). Why: changing the check-name heuristic changes default drafts of every repo and is outside this defect (BUILD report · swarmai, agent)
- D8 · fixes found after REVIEW closed → two were made in TEST (new review visits); the third, after the reopen cap, is a native commit after landing. Why: each is the same fail-open class (a drafted check that never fails); an unreviewed change cannot land in the run (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · task\_checks fakes the GitHub context (sets BASE and the github.event.\* values) and the drafter cites the raw run block unchanged. Not taken: the raw block's \`git fetch origin $BASE \|\| exit 0\` passes without checking whenever the base is not on the remote (an unpushed base); and a check's env is not part of the definition, so every other runner (pipeline TEST, by hand) would run it with no base
- A3 · a new structured \`skipped\` status in the check record when a base check has no base. Not taken: a new record status crosses the Host reader (swarm\_out\_results), both carriers and the desktop; the task\_checks door always has a base (an order names a sha), and the in-command skip gives the same clear skip to every runner
- A4 · the bound command as several lines (binding line, then the block). Not taken: every definition command is one\_line()d into prompts and the pipeline's mode\_checks, which would join \`export BASE=...\` and the next command into one broken line

Requirements analysis:

- conflict (R2.1): the task's example BASE="$SWARM\_TASK\_BASE" cmd --diff "$BASE" does not work in bash: $BASE expands before the prefix assignment applies, so --diff gets an empty string → rewritten
- missing\_edge (R2.1): the CI block's git fetch of $BASE with \`\|\| exit 0\` would make the check pass without verifying anything when the base is not on the remote (a local, unpushed base); the task clone already holds its base → rewritten
- missing\_edge (R2.1): every definition text is one\_line()d into prompts and pipeline mode\_checks, so a multi-line command breaks there; the bound command is a single shell line → rewritten
- missing\_edge (R1.4): a pass reused across a changed base would hide a base-diff failure → rewritten
- missing\_edge (R3.2): skipping is done by the command itself so every runner (task\_checks, a pipeline TEST, a run by hand) gets the same clear skip and no new record status is needed → rewritten
- conflict (R3.2): Gate-0: a local pipeline run (no work order) lists the Brain's checks for the agent to run by hand without SWARM\_TASK\_BASE, so a base check skips there. The task specifies exactly this (a local run with no work order leaves it unset; a check with no base is skipped with a clear reason, never failed); the skip prints that it was skipped and why, and the TEST card already lists Brain checks as advisory (result or not run, never blocking). On a Hive the TEST stage runs them through task\_checks --run, which sets the base. Giving local pipeline runs a base is left as a follow-up named in the REPORT → confirmed

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ aaf572dff8c1: 5 pass, 0 fail, 0 not run
- test · swarmai @ 9ec8b2ce968f: 5 pass, 0 fail, 8 not run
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
- changed paths the targets ignore: backend/tests/test\_task\_base\_checks.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_task\_base\_checks.py -q --timeout=60 -p no:cacheprovider → pass (38 tests on the final reviewed tree)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- bash scripts/run\_bvt.sh → pass
- python scripts/lint\_skills.py → not\_run (the change touches no file under backend/skills)
- python scripts/lint\_experts.py → not\_run (the change touches no expert file)
- npx tsc --noEmit → not\_run (the change touches no file under desktop)
- npm run lint:contract → not\_run (the change touches no file under desktop)
- npm run build → not\_run (the change touches no file under desktop)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · python scripts/lint\_skills.py: the change touches no file under backend/skills
- swarmai · python scripts/lint\_experts.py: the change touches no expert file
- swarmai · npx tsc --noEmit: the change touches no file under desktop
- swarmai · npm run lint:contract: the change touches no file under desktop
- swarmai · npm run build: the change touches no file under desktop
- swarmai · bash scripts/sync-version.sh check: no version file changed
- swarmai · npx vitest run --reporter=verbose: the change touches no file under desktop
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_65552318: all 18 reached walks not run for an environment reason: the pinned Chromium lacks libnspr4/libnss3 on this Hive and the replay IMDS network rule is not active

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_task\_base\_checks.py
