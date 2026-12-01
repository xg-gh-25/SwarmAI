# # Agents scan the whole disk: macOS then asks for Photos, Media Library, Networ… · Audit through DELIVER

Delivered: # Agents scan the whole disk: macOS then asks for Photos, Media Library, Network Volumes and App Data in SwarmAI's name ## Evidence (measured on the owner's Mac, 2026-11-30) - macOS asked the backend. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 51m 45s wall · 51m 45s active · 24.3% budget |
| Quality | WARN | 1/1 verification · 6 not run · 3/5 findings closed (6 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 583k comparable · 465k input · 118k output · 22.0M cache reads, not counted · 22.6M billed · $10.49 book cost · host-session responses in the run window · 30.5% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0 · searched the DDD 2×

## Decisions

- D1 · Where in the prompt does the block live? → Between the EXPERT-ID/PIPELINE-HANDOUT header and the expert instructions, built by build\_prompt; review\_input\_of strips it when reading a prompt back. Why: one fixed place every expert prompt has, read first; a re-ask regenerates it instead of duplicating it (DESIGN\_SPEC, agent)
- D2 · What does Gate-0 name before worktrees exist? → The main checkout path from the contract's repo\_roots for each expected repo without a worktree. Why: it is where the code is at EVALUATE; the block header says worktree or main checkout (DESIGN\_SPEC, agent)
- D3 · How wide is the guard's matcher? → Only find, grep/egrep/fgrep with -r/-R/--recursive/-d recurse, rg, ag, ls -R, du, tree, after the shared shell segmenter and wrapper unwrapping; a start operand equal (after trailing-slash strip) to /, \~, $HOME, ${HOME}, /Users, /Users/&lt;one name&gt;, /Volumes, /System/Volumes/Data, or the backend's own home directory path; find -maxdepth 0/1 and tree -L 1 pass; the first positional of grep/rg/ag is the pattern unless -e/-f (or rg --files, ag -g) give it. Why: conservative: misses exotic forms (cd / &amp;&amp; find .) rather than blocking normal work; the home path covers Linux/Windows homes for every user (P7) (DESIGN\_SPEC, agent)
- D4 · Own module or security\_hooks.py? → New core/disk\_scan\_guard.py reusing security\_hooks.\_gate\_shell\_segments and \_unwrap\_program, like symlink\_target\_guard. Why: security\_hooks.py is over 6000 lines; the guard is independent (DESIGN\_SPEC, agent)
- D5 · Should the backend's own home folder count as a root beside /Users/&lt;name&gt;? → yes: the value of os.path.expanduser('\~') is a root too. Why: on Linux and Windows the home is not under /Users; the same whole-home walk should be caught for every user (P7); deeper paths still pass (BUILD report · swarmai, agent)
- D6 · Should bash\_misuse\_report classify the new denial? → yes, one GATE\_PATTERNS row and its sample in the existing test. Why: the report counts denials per gate; an unclassified deny would be miscounted (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Prepend the location to review\_input at each of the five engine call sites. Not taken: five copies of the same text; a re-ask rebuilds from the stored review input and would carry the block twice; a future handout site could forget it
- A3 · Only tell experts to run git worktree list (prompt text), no guard. Not taken: before EVALUATE completes there is no worktree; it does nothing for the same scan from main sessions (25+ observed); a sentence is not a structural fix

Requirements analysis:

- missing\_edge (R2.1): quoted roots ("$HOME", '/'), wrappers (timeout, sudo, xargs) and pipelines: the guard reuses the existing shell segmenter and wrapper unwrapping, so these are judged like the plain form → rewritten
- missing\_edge (R2.2): find / -maxdepth 1 and ls / are not recursive walks of the disk; find with -maxdepth 0 or 1 and ls without -R pass; du -s / -d 0 still reads every file under the root so it stays denied → rewritten
- missing\_edge (R1.1): R2 and incremental and re-ask handouts are composed through the same handout\_spec, so the block is added there once, from the orchestrator's repository roots → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 12/25 tool calls
- correctness · review r1: read 100% of its prompt · 17/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ c566da06d9c6: 3 pass, 0 fail, 0 not run
- test · swarmai @ 8563ccfde453: 8 pass, 0 fail, 6 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
  - backend-bvt: pass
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
- changed paths the targets ignore: backend/tests/test\_bash\_misuse\_report.py, backend/tests/test\_disk\_scan\_guard.py, backend/tests/test\_expert\_code\_location.py, backend/tests/test\_native\_not\_blocked.py


TEST · swarmai:
- timeout 280 .venv/bin/python -m pytest tests/test\_disk\_scan\_guard.py tests/test\_expert\_code\_location.py -q -p no:cacheprovider --maxfail=1000 → pass (fail-to-pass: both files fail on the base (no guard module, no CODE LOCATION) and pass here)
- timeout 590 .venv/bin/python -m pytest tests/test\_native\_not\_blocked.py tests/test\_background\_command\_guard.py tests/test\_symlink\_target\_guard.py tests/test\_hook\_builder.py tests/test\_bash\_misuse\_repo → pass (hook roster, guards, handout and context tests)
- timeout 280 python scripts/smoke\_import.py → pass
- timeout 280 python scripts/lint\_problem\_values.py → pass
- timeout 280 python scripts/security\_scan.py → pass
- timeout 280 python scripts/lint\_skills.py → pass
- timeout 280 python scripts/lint\_experts.py → pass
- timeout 590 bash scripts/run\_bvt.sh → pass (1591 tests)
- npx tsc --noEmit → not\_run (no desktop file changed; run on the landed branch by task\_checks)
- npm run lint:contract → not\_run (no desktop file changed; run on the landed branch by task\_checks)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file changed; run on the landed branch by task\_checks
- swarmai · npm run lint:contract: no desktop file changed; run on the landed branch by task\_checks
- swarmai · npm run build: no desktop file changed; run on the landed branch by task\_checks
- swarmai · npx vitest run --reporter=verbose: no desktop file changed; run on the landed branch by task\_checks
- swarmai · bash scripts/sync-version.sh check: no version file changed; run on the landed branch by task\_checks
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_818e26b6: environment: all 18 reached walks not\_run 'needs uv': the replay sandbox runs with PATH=/usr/bin:/bin and this Hive has uv only in \~/.local/bin and the venv
