# Add an Origin-rejecting pure-ASGI middleware for unsafe methods (active in ever… · Audit through DELIVER

Delivered: Add an Origin-rejecting pure-ASGI middleware for unsafe methods (active in every mode, sharing one allowlist with CORS), move localhost:1420 out of production CORS into dev mode only, and delete the s. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 33m 16s wall · 33m 16s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 4/4 findings closed (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 562k comparable · 438k input · 124k output · 26.8M cache reads, not counted · 27.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · What is the Hive's own origin when HIVE\_DOMAIN is not set (always, today)? → In hive mode an Origin whose host\[:port\] equals the Host header (http or https) passes; in local mode it does not. Why: A browser cannot set Host; CloudFront AllViewer and Caddy pass it through; local mode must refuse the daemon's own origin because agent pages are served there (DESIGN\_SPEC, agent)
- D2 · What turns dev mode on? → settings.debug (env DEBUG) or SWARMAI\_MODE=dev; desktop/scripts/dev-with-backend.sh (npm run dev:full / tauri dev) starts the backend with DEBUG=true; dev.sh already sets SWARMAI\_MODE=dev. Why: Narrowest switch that keeps both dev flows working; DEBUG only widens error detail besides this (DESIGN\_SPEC, agent)
- D3 · Which methods are unsafe? → Every method other than GET, HEAD and OPTIONS. Why: Covers POST/PUT/PATCH/DELETE as required and any other method a route may declare; preflight and reads keep passing (DESIGN\_SPEC, agent)
- D4 · What if CORS\_ORIGINS configures 'null' or '\*'? → 'null' is refused regardless; '\*' matches nothing in the guard (no wildcard). Why: Origin null comes from sandboxed frames and file:// pages, the agent-content attack path; a wildcard would reopen the hole (DESIGN\_SPEC, agent)
- D5 · What leaves with the script branch? → TaskManager.create\_script\_task, \_run\_script\_task, the script semaphore, executor, PID table and the cancel branch using it, the script-only GET /api/tasks/{id}/logs, TaskCreate's command/cwd/timeout and type 'script', TaskResponse's pid/exit\_code/log\_path, and test\_task\_runner\_script.py. DB columns stay. Why: No caller found; dropping columns would be a destructive migration with no gain (DESIGN\_SPEC, agent)
- D6 · WebSocket handshakes? → Not checked in this step. Why: They are GET; the task leaves GET to later steps (DESIGN\_SPEC, agent)
- D7 · The task expects 404/422 for {type: script}; the app answers request validation errors with 400 VALIDATION\_FAILED (middleware/error\_handler.py). → Accept 400 with code VALIDATION\_FAILED on field body.type (and 404/422). Why: Changing the app-wide validation status is out of scope; the refusal is a validation refusal before the handler either way (BUILD report · swarmai, agent)
- D8 · Parametrizing route x mode gave 953 test ids, over the repo conftest's 800-test guard. → Parametrize over the route table; loop over the two modes inside each test. Why: Same coverage, every route still its own test id, under the guard without SWARMAI\_SUITE=1 (BUILD report · swarmai, agent)
- D9 · test\_config\_data\_dir tested core.task\_manager.\_tasks\_dir, the script-log directory. → Removed with \_tasks\_dir (only script tasks wrote there). Why: Its subject no longer exists (BUILD report · swarmai, agent)
- D10 · Docs for a behaviour change visible to integrators. → CHANGELOG \[Unreleased\] upgrade note and one AGENTS.md paragraph on the HTTP middleware order. Why: A tool driving the API from a web page now needs CORS\_ORIGINS; the dev origin needs dev mode (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Require a non-safelisted header (X-Swarm-User-Action) on every unsafe request, so a cross-site page needs a preflight CORS refuses. Not taken: Every CLI, job, Hive dispatch and desktop call would have to send it; it is a caller declaration, which the task puts in a later step; and it would still trust any process on port 1420.
- A3 · A per-route FastAPI dependency, or a BaseHTTPMiddleware, checking Origin. Not taken: A dependency misses every route that forgets it (the task wants new routes covered automatically); BaseHTTPMiddleware buffers StreamingResponse and breaks /api/chat/stream (middleware/hive\_auth.py header).
- A4 · Decide by Sec-Fetch-Site instead of Origin. Not taken: Fetch metadata is not sent by every webview the app runs in (older WebKit and WebKitGTK), while every browser sends Origin on a cross-site POST; Origin is also what the task specifies.
- A5 · On a Hive allow only https://$HIVE\_DOMAIN and have provisioning set HIVE\_DOMAIN. Not taken: HIVE\_DOMAIN is set nowhere today; the CloudFront domain exists only after the distribution is created, after user\_data, and SSH Hives have none. CloudFront (AllViewer) and Caddy forward the browser's Host, which a page cannot forge, so Origin == Host identifies the Hive's own page with no provisioning change. HIVE\_DOMAIN stays honoured when set.

Requirements analysis:

- missing\_edge (R1.8, R1.3): The task names https://$HIVE\_DOMAIN as the Hive's own origin, but HIVE\_DOMAIN is read only in backend/main.py and set nowhere (no provisioner, unit file or env file sets it). An EC2 Hive's UI is served at https://&lt;distribution&gt;.cloudfront.net; CloudFront forwards the viewer Host (OriginRequestPolicy AllViewer, backend/hive/provisioner.py) and Caddy passes it through, so the backend sees Host = that domain. An SSH Hive opened through a tunnel sees the tunnel's Host. A browser cannot set Host, so on a Hive an Origin whose host:port equals Host is the Hive's own page. Taking HIVE\_DOMAIN literally would 403 every write of every Hive UI. → rewritten
- missing\_edge (R1.5, R1.9): The Feature Map replay target (.swarmai/features/targets/app.yaml) runs the UI on http://127.0.0.1:&lt;port&gt; and sets CORS\_ORIGINS to it. Building the allowlist from settings.cors\_origins (the same source as CORS) keeps it working; a configured '\*' is not treated as a wildcard by the guard. → rewritten
- missing\_edge (R2.1, R2.3): CI and the build workflows cp .env.example to backend/.env, and .env.example sets CORS\_ORIGINS with localhost:1420, which replaces the class default. The PyInstaller spec does not bundle .env and hive/release.sh excludes ignored files, but a source checkout run from .env.example would still carry 1420; the example drops the line. → rewritten
- missing\_edge (R3.2): Caller search for the script branch (git grep over backend, desktop/src, backend/skills, scripts, hive, jobs; and the installed skills): no caller. jobs/system\_jobs.py and JobsRunsOverlay use the unrelated Job type 'script' of the scheduler, not /api/tasks. Only backend/tests/test\_task\_runner\_script.py exercises it; it is deleted with the code. DB columns (type, pid, exit\_code, log\_path) stay: dropping them is a destructive migration with no benefit. → confirmed
- vague (R1.6): WebSocket handshakes are GET and stay out of this step, with all GET routes, as the task's out-of-scope section says. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 94246e8c7536: 6 pass, 0 fail, 0 not run
- test · swarmai @ ea249b1fdee8: 9 pass, 0 fail, 5 not run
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
- changed paths under no target: AGENTS.md, CHANGELOG.md
- changed paths the targets ignore: backend/tests/test\_config\_data\_dir.py, backend/tests/test\_cors\_origins\_prod\_default.py, backend/tests/test\_origin\_guard.py, backend/tests/test\_task\_runner\_script.py, backend/tests/test\_tasks\_no\_script.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_origin\_guard.py tests/test\_tasks\_no\_script.py tests/test\_cors\_origins\_prod\_default.py tests/test\_config\_data\_dir.py -q -p no:cacheprovider --maxfail=1000 → pass
- .venv/bin/python -m pytest tests/test\_hive\_auth.py tests/test\_loopback\_host.py tests/test\_content\_origin.py tests/test\_property\_policy\_enforcement.py tests/test\_property\_task\_status\_compat.py tests/te → pass
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (run with the task setup's tool PATH (uv from the task's python); without it test\_precommit\_uv\_lock cannot find uv)
- npx tsc --noEmit → not\_run (no TypeScript changed; the run worktree has no node\_modules. Run through task\_checks in the task checkout after landing)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no TypeScript changed; the run worktree has no node\_modules. Run through task\_checks in the task checkout after landing
- swarmai · npm run lint:contract: no desktop source changed; run through task\_checks after landing
- swarmai · npm run build: no desktop source changed; run through task\_checks after landing
- swarmai · npx vitest run --reporter=verbose: no desktop source changed; run through task\_checks after landing
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b9486896: 16 reached walks not run: runtime unavailable, the pinned Chromium cannot load libnspr4/libnss3/libnssutil3 on this machine (system packages; needs root)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/app\_origins.py
- swarmai: backend/middleware/origin\_guard.py
- swarmai: backend/tests/test\_origin\_guard.py
- swarmai: backend/tests/test\_tasks\_no\_script.py
