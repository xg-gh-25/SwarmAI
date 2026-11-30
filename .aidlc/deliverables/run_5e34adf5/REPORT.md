# runtime\_deploy moves each verified version into runtime/active/ (old copy to pr… · Audit through DELIVER

Delivered: runtime\_deploy moves each verified version into runtime/active/ (old copy to previous/) on macOS, the launcher, Python path lookup, dev deploys and installer checks follow that one path, and both macO. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 59m 29s wall · 59m 29s active · 36.9% budget |
| Quality | WARN | 1/1 verification · 5 not run · 1 red at base · 3/6 findings closed (7 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 828k comparable · 632k input · 196k output · 41.6M cache reads, not counted · 42.4M billed · $17.30 book cost · host-session responses in the run window · 37.5% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+1 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which platforms use runtime/active/? → macOS only (FIXED\_PATH = cfg\!(target\_os = "macos")); the swap code is platform-neutral and its tests run everywhere. Why: TCC is macOS-only; Windows refuses renaming a directory with a running image; Linux gains nothing (DESIGN\_SPEC, agent)
- D2 · Where is the version of previous/ recorded? → previous/.slot inside the slot; \`current\` stays the root file naming active/. Why: the root name previous is the directory now; the name travels with the files in the same rename (DESIGN\_SPEC, agent)
- D3 · When does an old-layout install migrate? → migrate\_to\_active runs inside runtime\_deploy::install (before deploy) and at a macOS cold start where no daemon may be alive and no deploy is needed. Why: renaming the directory a live daemon runs from breaks it (it re-opens its files by path); the new wrapper falls back to runtime/&lt;current&gt;/ until then (DESIGN\_SPEC, agent)
- D4 · What does the upgrade path do when it cannot see the old daemon exit? → it refuses for every version (replaces\_running = FIXED\_PATH \|\| same\_version). Why: every switch now replaces the files at the running path; the same-version guard already encoded this rule (DESIGN\_SPEC, agent)
- D5 · How is D3 (both copies signed) made a checked fact? → build-backend.sh signs dist/python-backend once, both copies are cp of it, then swarmai\_verify\_backend\_signature checks each copy's signature and identifier. Why: signing once is correct because a Mach-O signature lives in the file bytes; the check catches a later step that drops or changes it (DESIGN\_SPEC, agent)
- D6 · Do the dev deploys move to the fixed path? → yes: daemon-lib.sh DAEMON\_DIR=runtime/active (no root previous pointer write), install\_backend\_daemon defaults to runtime/active seeded from the dir the wrapper ran. Why: a dev build must keep the same grant as a release on the same Mac (DESIGN\_SPEC, agent)
- D7 · Where does the version layout's .app-prev keep apply? → only when runtime/active/ does not exist. Why: with the slots the running copy is in active/, and writing the previous pointer file over the previous/ dir fails (BUILD report · swarmai, agent)
- D8 · Does the dev deploy (daemon-lib.sh) on an old-layout install start active/ empty? → no: the stage clones runtime/&lt;current&gt;/ when active/ is missing. Why: the first active/ then has resources/ and .version before a launchd restart can start it (BUILD report · swarmai, agent)
- D9 · Does verify\_installer C6 also check the identifier? → yes, when SWARMAI\_SIGNING\_IDENTITY names a real identity: com.swarmai.backend is required besides a non-cdhash requirement. Why: the Done criteria name the picked identity and the fixed identifier; a re-sign by a later step would keep a real requirement but change the identifier (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Symlink runtime/active -&gt; runtime/&lt;version&gt;/. Not taken: TCC keys the grant on the real path (design r2 D1), so a symlink changes nothing for the grant
- A3 · Fixed path on every platform. Not taken: Windows cannot rename a directory that holds a running exe or loaded DLLs (the subprocess layout redeploys on every spawn), and Windows/Linux have no TCC, so it adds a failure mode for no benefit
- A4 · Keep the previous pointer as the root file \`previous\`. Not taken: the root name \`previous\` is the rollback directory in the new layout; a file and a directory cannot share it, and a name stored inside the slot moves atomically with its files
- A5 · Copy the new build over active/ in place (rsync). Not taken: a half-synced copy would be what launchd restarts, and there would be no intact rollback copy; rename-swap is what daemon-lib.sh already uses

Requirements analysis:

- missing\_edge (R2.1): The upgrade path (sync\_daemon\_version) never copies the wrapper today: after a swap into active/ the old wrapper would look for runtime/&lt;new&gt;/ (gone) and fail, and so would the rollback. The wrapper copy is added before the switch on both paths. → rewritten
- missing\_edge (R2.3): Before, only a same-version rebuild replaced the running directory; with one fixed path every switch replaces it, so the existing same-version guard (no PID / not reaped -&gt; do not deploy) now applies to every macOS upgrade. → rewritten
- missing\_edge (R1.4): Migrating while a daemon still runs from runtime/&lt;version&gt;/ would break it (it re-opens its files by path). Migration runs only where a deploy may run: cold start with no daemon alive, and the upgrade path after the old process exited; otherwise the wrapper's runtime/&lt;current&gt;/ fallback keeps the old install starting. → rewritten
- missing\_edge (R1.3): Rolling back to the legacy daemon/ (no previous current) must also move active/ aside, otherwise the wrapper keeps starting the failed build from active/. → rewritten
- conflict (R1.6): Windows cannot rename a directory holding a running exe/loaded DLLs, and Windows/Linux have no TCC, so the fixed path brings no benefit there; the call site is gated to macOS and the swap stays platform-neutral and tested everywhere. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2aa6d87ed442: 4 pass, 0 fail, 2 not run
- test · swarmai @ bd5fbcda3149: 10 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: pass
  - desktop-build: not_run
  - version-check: pass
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
- changed paths under no target: scripts/daemon-lib.sh, scripts/verify\_installer.sh
- changed paths the targets ignore: backend/tests/test\_bundle\_paths\_resource\_fallback.py, backend/tests/test\_daemon\_deploy\_resources.py, backend/tests/test\_deploy\_hardening.py, backend/tests/test\_macos\_signing\_identity.py, backend/tests/test\_runtime\_paths.py, backend/tests/test\_verify\_installer\_standalone.py, desktop/src-tauri/src/lib.rs, desktop/src-tauri/src/runtime\_deploy.rs, desktop/src-tauri/src/screen\_capture.rs


TEST · swarmai:
- cargo test (scratch crate compiling desktop/src-tauri/src/runtime\_deploy.rs via #\[path\]; 14 tests) → pass
- perl -e 'alarm 110; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_5e34adf5/swarmai/backend/.venv/bin/python -m pytest tests/test\_runtime\_paths.py tests/test\_bundle\_paths\_resource\_fallback.py tests/t → pass
- python -m pytest tests/test\_installer\_bundles\_backend.py::test\_manifest\_matches\_what\_verify\_installer\_checks tests/test\_deploy\_hardening.py::TestShellDeployFailures::test\_invalid\_rendered\_plist\_never\_ → pre\_existing (fail the same way on the base tree on this Linux host: they need the macOS tools shasum and plutil)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- npm run lint:contract → pass
- 6 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · python -m pytest tests/test\_installer\_bundles\_backend.py::test\_manifest\_matches\_what\_verify\_installer\_checks tests/test\_deploy\_hardening.py::TestShellDeployFailures::test\_invalid\_rendered\_plist\_never\_: fail the same way on the base tree on this Linux host: they need the macOS tools shasum and plutil

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no TypeScript file changed; run through task\_checks after landing
- swarmai · npm run build: no frontend file changed; run through task\_checks after landing
- swarmai · npx vitest run --reporter=verbose: no frontend file changed; run through task\_checks after landing
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_5e34adf5: all 17 reached walks not run for an environment reason: the replay sandbox has no uv on PATH (uv is in the task venv only); the change has no UI file
- swarmai · cargo check --all-targets (desktop/src-tauri): needs webkit2gtk on Linux or the macOS SDK; a cross check for aarch64-apple-darwin stops in objc2-exception-helper's ObjC build script; the host runs it on the Mac
