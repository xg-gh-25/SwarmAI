# Rename the built backend executable python-backend to SwarmAI-Agent everywhere … · Audit through DELIVER

Delivered: Rename the built backend executable python-backend to SwarmAI-Agent everywhere it is produced, and make every reader and recogniser accept both names through one helper per language, keeping directory. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 45m 2s wall · 45m 2s active · 15.6% budget |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 0/2 findings closed (3 reported; within 10 lines of one file they count once) · a requirement not covered by the design |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 740k comparable · 594k input · 146k output · 44.1M cache reads, not counted · 44.8M billed · $16.48 book cost · host-session responses in the run window · 18.2% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which name wins when a directory holds both executables? → SwarmAI-Agent. Why: it is the newer build; rsync --delete and the Rust copy into a fresh staging dir never leave both, so this only orders a hand-made state (DESIGN\_SPEC, agent)
- D2 · Rename the dev shim backend/bin/python-backend? → no; it stays and is recognised as an old name. Why: it is a launcher script, not the built executable macOS lists, and AGENTS.md and .swarmai/pipeline.toml (untouchable here) name it (DESIGN\_SPEC, agent)
- D3 · Compare program basenames case-sensitively? → case-insensitive, .exe optional. Why: macOS and Windows file systems are case-insensitive, so swarmai-agent runs the same file; a miss would let a pipeline command escape the gates (DESIGN\_SPEC, agent)
- D4 · Standalone shell scripts (launchd wrapper, verify\_installer.sh) cannot source daemon-lib.sh → each carries the same small function \_swarm\_backend\_exe, pinned equal by a test. Why: the wrapper is copied alone to \~/.swarm-ai and verify\_installer.sh must run standalone (test\_verify\_installer\_standalone) (DESIGN\_SPEC, agent)
- D5 · Keep the dev shim backend/bin/python-backend? → kept, recognised as the old name. Why: AGENTS.md and .swarmai/pipeline.toml name it and may not be touched here; it is not the built executable macOS lists (BUILD report · swarmai, agent)
- D6 · daemon-lib.sh force-kill pattern → one \_kill\_backend\_processes covering daemon/ and runtime/&lt;slot&gt;/ under both names. Why: the old pattern matched only \~/.swarm-ai/daemon/python-backend, which nothing runs from since the runtime layout (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Rename the executable and keep a python-backend symlink or hard link next to it for old readers. Not taken: TCC attributes by the real path, a link adds a second name the manifest and codesign checks must special-case, and the Windows layout cannot symlink without privilege
- A3 · Rename the executable and every directory (python-backend/ resource dir, binaries/python-backend-&lt;target&gt;). Not taken: the decision says directories stay: they are not shown to users and renaming them only adds churn across the bundle config, manifest and workflows

Requirements analysis:

- missing\_edge (R2.1): rsync --delete from a new bundle into a stage cloned from an active/ holding python-backend removes the old name; a manual copy could leave both names in one dir; handled: the helper prefers SwarmAI-Agent when both exist, so the newer build wins → confirmed
- missing\_edge (R2.3): the dev shim backend/bin/python-backend is a launcher script named in AGENTS.md and .swarmai/pipeline.toml, which this task may not touch; it is not the built executable macOS lists; handled: kept under its name; recognisers accept it as before → confirmed
- missing\_edge (R3.2): the daemon-lib.sh pkill pattern only matched \~/.swarm-ai/daemon/python-backend, never runtime/active/; handled: one reaper pattern covering both names in daemon/ and runtime/&lt;slot&gt;/ → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 13/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/27 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d3f2ce2b1d02: 7 pass, 0 fail, 0 not run
- test · swarmai @ c1630d6188b5: 12 pass, 0 fail, 1 not run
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
  - backend-bvt: pass
  - frontend-run-frontend-tests: pass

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
- changed paths under no target: .kiro/steering/debugging-methodology.md, dev.sh, docs/design/2026-11-30-macos-backend-identity.md, prod.sh, scripts/daemon-lib.sh, scripts/verify\_installer.sh
- changed paths the targets ignore: backend/tests/test\_backend\_exe\_name.py, backend/tests/test\_backend\_program.py, backend/tests/test\_bundle\_paths\_resource\_fallback.py, backend/tests/test\_daemon\_deploy\_resources.py, backend/tests/test\_deploy\_hardening.py, backend/tests/test\_installer\_bundles\_backend.py, backend/tests/test\_macos\_signing\_identity.py, backend/tests/test\_runtime\_paths.py, backend/tests/test\_verify\_installer\_standalone.py, desktop/src-tauri/src/lib.rs


TEST · swarmai:
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass
- 4 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · python -m pytest tests/test\_backend\_exe\_name.py tests/test\_runtime\_paths.py tests/test\_installer\_bundles\_backend.py tests/test\_macos\_signing\_identity.py tests/test\_daemon\_deploy\_resources.py tests/tes: 201 of 202 pass; test\_invalid\_rendered\_plist\_never\_replaces\_the\_live\_one needs macOS plutil and fails the same way on the base tree on this Linux host

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7777a97f: environment: all 18 reached walks report 'needs uv' (uv is not on the replay sandbox's PATH on this Hive); no walk ran, none failed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_backend\_exe\_name.py
