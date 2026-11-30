# # Pollinate revisions: an agent's out-of-scope edit is never kept as the person… · Audit through DELIVER

Delivered: # Pollinate revisions: an agent's out-of-scope edit is never kept as the person's Repository: swarmai. Skill: \`backend/skills/s\_pollinate\` (\`scripts/work.py\`: \`open\` / \`cut\` / \`render\`, the revision g. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 53m 30s wall · 53m 30s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 5/5 findings closed (6 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 803k comparable · 595k input · 208k output · 37.3M cache reads, not counted · 38.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 6 (+3 found on demand) · searched the DDD 2×

## Decisions

- D1 · Refuse or revert an agent-written out-of-scope unit at cut → revert: the unit counts as unchanged on the person's side (its content before the agent's write chain), so a passing cut writes it back into the source; the agent's bytes are kept in the version snapshot (agent-writes/) and named in cut's output; an in-scope unit the draft does not change is refused. Why: the out-of-scope change is never the person's and the source must lose it; refusing would leave the agent to hand-restore the person's file; the snapshot keeps the bytes if the record ever named a person's concurrent save (DESIGN\_SPEC, agent)
- D2 · Where the record lives → &lt;work&gt;/.pollinate-writes/ (log.jsonl + content-addressed blobs, a .gitignore of '\*'), written by the backend hook. Why: work.py cannot import backend config to find the app data dir; the work folder moves with the work and the folder ignores itself in git (DESIGN\_SPEC, agent)
- D3 · Which Bash writes are recorded → files the command names: parsed write targets (parse\_bash\_write\_targets, incl. sed -i), and path tokens or globs that resolve into a work folder; a parsed target that is a folder snapshots its direct files. Why: snapshotting every work file around every Bash call would record a person's save during a long render as the agent's; naming the file narrows that window to commands that touch it (DESIGN\_SPEC, agent)
- D4 · Record only while a revision is open, or in any work folder → any work folder (a folder with a schema-1 work.json). Why: open needs the writes made before it (between revisions) to keep the agent's edits out of the person's -user version (R3) (DESIGN\_SPEC, agent)
- D5 · Time window of entries used → cut: entries at or after open.at; open: entries at or after the current version's at. Why: older writes are already inside the reference state; equality with the current content makes extra same-second entries harmless (DESIGN\_SPEC, agent)
- D6 · Cut exit code for the new refusals → exit 1 with a JSON status agent\_write (like a conflict), not exit 2. Why: it is a revision-content stop the agent resolves, not a usage error; open's refusal stays exit 2 like the --mine refusal (BUILD report · swarmai, agent)
- D7 · Opaque entries (content too large to keep) → refuse only while the file still holds exactly what that write left and the file has changes since the reference. Why: a later person edit on top is folded as theirs, as today; no guess about parts (BUILD report · swarmai, agent)
- D8 · Two BVT failures the change caused, found in TEST → fixed in TEST: the bash\_paths parse fallback now logs (silent-except baseline), and backend/generated/apps\_index.json was regenerated (the Pollinate package digest moved with its docs). Why: both are this change's; the run goes back to REVIEW for the incremental change; REVIEW's incremental round found nothing, and every command here ran on this tree (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Read the existing per-session Canvas record (core/session\_outputs, canvas\_sessions/&lt;sid&gt;.json) for rows naming the work's source files after open. Not taken: it is per file with no content, so it cannot say which slide the agent wrote when the person edited another slide of the same deck.html; its rows are filtered by display kind (a gitignored work folder or a css file is not recorded); and it lives under the app data dir, which work.py cannot resolve
- A3 · Read the transcript's tool\_use blocks (Edit old/new strings, Write content, Bash commands) from the messages database. Not taken: an Edit's and a Bash command's effect on the file is not in the transcript: there is no before state, so per-slide attribution would be guessing from strings, the content-guessing the revision design rejected; and work.py would have to open the app's database
- A4 · A PreToolUse gate that denies an agent write to the source of a work with an open revision. Not taken: the task asks for the record first and a per-write gate only if the record cannot answer; it can, and a deny would also refuse legitimate first-round and pre-open edits the skill allows
- A5 · Use the turn\_changes card (per-turn changed files). Not taken: it covers only code trees (bound repos and run worktrees) and is computed when the turn ends, after cut has run

Requirements analysis:

- missing\_edge (R1.2): a Bash command that writes the source without naming the file (a script file, a path built at runtime, a recursive copy into a folder) is not seen by the record; handling: stated as a gap in the docs and the result; such a change stays the person's, as today → confirmed
- missing\_edge (R1.2, R2.1): a person's save landing while an agent Bash command that names the same file is running is recorded as the agent's; handling: the removed content is kept in the version snapshot and named in cut's output, so nothing is lost; stated as a limit → confirmed
- missing\_edge (R2.1): an agent adds a section without an id directly to the source; handling: matched against the record by the section's exact text before ids are assigned, so it is removed like any agent-written unit → rewritten
- missing\_edge (R1.1): the record grows without bound; handling: the hook keeps the newest entries and drops blobs no entry refers to → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 10/26 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ ea6d6e0da32e: 5 pass, 0 fail, 0 not run
- test · swarmai @ ef4628365523: 9 pass, 0 fail, 1 not run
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
  - backend-bvt: pre_existing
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
- changed paths under no target: docs/Pollinate-Content-Engine.md
- changed paths the targets ignore: backend/tests/test\_native\_not\_blocked.py, backend/tests/test\_work\_write\_record.py


TEST · swarmai:
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_work\_write\_record.py skills/s\_pollinate/tests/test\_work\_agent\_writes.py tests/test\_a → pass (77 tests: the change's own tests plus the generated app index and the silent-except baseline after the TEST fixes)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/generate\_app\_registry.py --check → pass (the generated app index is fresh after the last skill edit)
- LD\_LIBRARY\_PATH=/tmp/so\_c3f4/libs/usr/lib64 /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python -m pytest skills/s\_pollinate/tests -q -p no:cacheprovider --m → pass (283 Pollinate tests with the real Chromium: 282 passed, 1 skipped as on base (test\_html\_deck\_track: playwright not in this interpreter); Chromium's nss/nspr come from the signed Amazon Linux rpms extr)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_work\_write\_record.py tests/test\_hook\_builder.py tests/test\_hook\_timing.py tests/test → pass (505 tests of the hook roster, hook timing, executor pools and the hooks that share build\_hooks)
- PYTEST\_ADDOPTS=--maxfail=1000 PATH=$VENV/bin:$PATH bash scripts/run\_bvt.sh → pre\_existing (1568 tests; the only failures are the 3 tests of test\_precommit\_uv\_lock.py (TypeError: a None path, uv not found on this Hive), which fail the same way on the run's base tree; the two failures this ch)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/smoke\_import.py → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/security\_scan.py → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/lint\_skills.py → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_c3f432fc8356/repos/swarmai/backend/.venv/bin/python scripts/lint\_experts.py → pass
- 1 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · PYTEST\_ADDOPTS=--maxfail=1000 PATH=$VENV/bin:$PATH bash scripts/run\_bvt.sh: 1568 tests; the only failures are the 3 tests of test\_precommit\_uv\_lock.py (TypeError: a None path, uv not found on this Hive), which fail the same way on the run's base tree; the two failures this change first caused (silent-except baseline, stale generated apps\_index.json) were fixed in TEST

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_c3f432fc: 16 reached walks (app) were not run for an environment reason: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive and loading it needs root, which is refused for this task

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/work\_write\_record.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_agent\_writes.py
- swarmai: backend/tests/test\_work\_write\_record.py
