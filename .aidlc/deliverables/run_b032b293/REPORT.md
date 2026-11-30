# # SwarmWS on a machine with no git identity: the first commit is made, and fail… · Audit through DELIVER

Delivered: # SwarmWS on a machine with no git identity: the first commit is made, and failure is never logged as success Repository: swarmai. Code: \`backend/core/swarm\_workspace\_manager.py\` \`\_ensure\_git\_repo\` (a. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 28m 45s wall · 28m 45s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 3 not run · 3/7 findings closed (8 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) · 2 fail-to-pass · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 537k comparable · 414k input · 123k output · 16.7M cache reads, not counted · 17.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+1 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which fallback identity? → SWARM\_IDENTITY (Swarm &lt;swarm@swarmai.dev&gt;) from core/repo\_pipeline\_config.py. Why: The product already commits as this identity (hive\_workspace task clones, landing author, the Co-Authored-By trailer); the task says reuse it if it exists (DESIGN\_SPEC, agent)
- D2 · What counts as 'configured'? → \`git config --get\` for each key in cwd (system, global, local, includes) with a non-empty value, or the EMAIL env var for user.email; only missing keys get a -c fallback. Why: -c on the command line outranks every config file, so passing it for a configured key would override the user; GIT\_AUTHOR\_\*/GIT\_COMMITTER\_\* env vars outrank -c anyway and stay in force (DESIGN\_SPEC, agent)
- D3 · How does \_ensure\_git\_repo treat an existing .git? → Probe \`git --git-dir=&lt;ws&gt;/.git rev-parse --verify -q HEAD\`: 0 = born, return True; 1 = unborn, run add + commit; anything else = not a valid repo, log a warning and return False without init/add/commit. Why: An unborn HEAD must heal on the next startup, while a corrupt or foreign .git must be preserved, never re-initialised (P4 recovery preserves). The explicit --git-dir stops discovery climbing to a parent repo (DESIGN\_SPEC, agent)
- D4 · How is 'nothing to commit' kept apart from a failed commit in GitSyncEngine.git\_commit and the auto-commit hook? → Before committing, an empty \`git diff --cached\` (quiet / empty --stat) returns quietly; a non-zero commit after that is a failure logged with git's stderr. Why: git's messages are localised, so matching 'nothing to commit' text is unreliable; the staged-diff check is locale-free (DESIGN\_SPEC, agent)
- D5 · Does BackupManager's result change? → No: git\_commit still returns None on failure and now logs the failure; push\_status keeps its values. Why: Changing the backup result contract is outside this bugfix; the failure is no longer silent (DESIGN\_SPEC, agent)
- D6 · test\_skips\_if\_git\_already\_exists asserted True for an empty .git directory; keep it? → It now builds a real repo with a commit and asserts no new commit; the empty-.git case moved to test\_invalid\_git\_dir\_is\_left\_untouched (returns False, nothing run). Why: An empty .git is not a repository; reporting success there was the same false-success pattern this run removes. The return value has no caller that reads it (BUILD report · swarmai, agent)
- D7 · The auto-commit hook would now log a false failure when every change is excluded (git commit exits 1 with nothing staged) → Return quietly when git diff --cached --stat is empty, before committing. Why: Locale-free; keeps the new failure warning meaningful (BUILD report · swarmai, agent)
- D8 · Already-committed Hive/ content on a Hive that had an identity before (security R2 LOW) → Not untracked in this run; left as a residual risk and a follow-up. Why: The task keeps the privacy migration untouched, the run's review closed with it as a new R2 LOW, and this Hive (and every Hive without identity) has no commits, so nothing is tracked there yet (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Set GIT\_AUTHOR\_\*/GIT\_COMMITTER\_\* env vars on the commit subprocess when no identity is configured. Not taken: Same effect but env vars outrank a configured identity per key and a partial config (name set, email missing) would need four vars juggled; -c per missing key is what the task names and what earlier Hive commits used (d5eb8915).
- A3 · Write SWARM\_IDENTITY into SwarmWS/.git/config at init, as hive\_workspace does for task clones. Not taken: Forbidden by the task (never written into the user's global or the repository's config) and it would later outrank an identity the user configures globally.
- A4 · Use run\_worktree.RUN\_SNAPSHOT\_ID's fixed swarm-run identity. Not taken: That identity is always forced for internal snapshot objects; SwarmWS commits are user-visible history and must keep a configured identity, falling back only when none exists.

Requirements analysis:

- missing\_edge (R2.2): a .git that is not a valid repository (empty dir, corrupt) must not be re-initialised or committed over: probing with an explicit --git-dir tells unborn (exit 1) from broken (exit 128); broken is logged and left untouched, returning False → rewritten
- missing\_edge (R1.2): only the keys git has no value for get a fallback (-c on the command line outranks every config file, so passing it when configured would override the user); EMAIL and GIT\_AUTHOR\_\*/GIT\_COMMITTER\_\* env vars outrank config and stay in force → rewritten
- missing\_edge (R2.1): a git step that times out at startup raised TimeoutExpired out of \_ensure\_git\_repo; it is now caught and reported like any failure, leaving HEAD unborn for the next startup → rewritten
- missing\_edge (R1.3): hive\_workspace.py writes SWARM\_IDENTITY into writable task clones' config; those are task repos under Hive/work, not SwarmWS, and that decision (64315799) stays; this change only governs SwarmWS commits, where identity is passed per command → confirmed
- missing\_edge (R2.5): BackupManager's push to the user-configured private backup remote is an existing, opt-in path and is left as is; R2.5 is bounded to the init and auto-commit paths → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 678bfabde2dc: 3 pass, 0 fail, 0 not run
- test · swarmai @ e5ccf3493ed2: 5 pass, 0 fail, 3 not run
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
- changed paths the targets ignore: backend/tests/test\_swarm\_workspace\_manager.py, backend/tests/test\_workspace\_git\_identity.py


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV' /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_b032b2934d06/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_swarm\_workspace\_manager.py tests/test\_workspace\_git\_ → pass (191 passed: the final test set named in the plan (the invariants: identity fallback and configured identity, unborn-HEAD heal at startup, failure reporting, stale index on unborn HEAD, Hive/ ignore an)
- python scripts/smoke\_import.py → pass (752 modules import)
- python scripts/lint\_problem\_values.py → pass (no problem-value drift)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- bash scripts/run\_bvt.sh → pass (1583 tests, exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b032b293 → not\_run (environment: all 16 reached walks not\_run (pinned Chromium cannot load libnspr4/libnss3 on this Hive; the replay IMDS network rule is not active). The change is backend-only git plumbing owned by no f)
- npx tsc --noEmit; npm run lint:contract; npm run build; npx vitest run → not\_run (no desktop file changed; desktop-typecheck, desktop-contract-lint, desktop-build and frontend tests are not touched by this change)
- python scripts/lint\_skills.py; python scripts/lint\_experts.py; bash scripts/sync-version.sh check → not\_run (no skill, expert prompt or version file changed)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b032b293: environment: all 16 reached walks not\_run (pinned Chromium cannot load libnspr4/libnss3 on this Hive; the replay IMDS network rule is not active). The change is backend-only git plumbing owned by no feature.
- swarmai · npx tsc --noEmit; npm run lint:contract; npm run build; npx vitest run: no desktop file changed; desktop-typecheck, desktop-contract-lint, desktop-build and frontend tests are not touched by this change
- swarmai · python scripts/lint\_skills.py; python scripts/lint\_experts.py; bash scripts/sync-version.sh check: no skill, expert prompt or version file changed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/git\_identity.py
- swarmai: backend/tests/test\_workspace\_git\_identity.py
