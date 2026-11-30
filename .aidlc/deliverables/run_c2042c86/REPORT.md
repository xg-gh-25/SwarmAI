# Add in-memory caller credentials (person via a peer-checked claim endpoint, age… · Audit through DELIVER

Delivered: Add in-memory caller credentials (person via a peer-checked claim endpoint, agent per CLI session, job per run, hive from the Host's Basic user), an identity middleware that records request.state.call. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 24m wall · 1h 24m active · 76.7% budget |
| Quality | WARN | 1/1 verification · 3 not run · 2 red at base · 7/9 findings closed (13 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.6M comparable · 1.2M input · 355k output · 84.6M cache reads, not counted · 86.1M billed · $33.71 book cost · host-session responses in the run window · 92.9% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+6 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which peer may claim the person key? → a peer outside the daemon's process tree whose resolved executable is (a) the daemon's launch parent when that parent's executable is named swarmai (Windows/Linux subprocess mode, the app spawns the daemon), or (b) the main executable of a .app bundle whose Info.plist CFBundleIdentifier is com.swarmai.desktop (macOS, the launchd daemon), or (c) only in a source run of the daemon (not frozen), the same checkout's desktop/src-tauri/target/debug/swarmai shell. Why: every rule is derived from the running program or the peer's own binary, never from config or env the agent can edit; a source run is a property of the daemon build (DESIGN\_SPEC, agent)
- D2 · Does the webview send the key on GETs? → only on POST/PUT/PATCH/DELETE to the daemon's own origin. Why: the header is not CORS-safelisted and the webview is cross-origin to the daemon: a GET with it adds a preflight round trip to every poll and read; enforcement starts with writes (DESIGN\_SPEC, agent)
- D3 · How is the Hive dispatch credential told from a web login? → HiveAuth records the verified user in scope state; host/host-b -&gt; hive, any other access-list user -&gt; person; with only the environment pair, SSH and AgentCore carriers -&gt; hive, an EC2 Hive the access list has not reached -&gt; person. Why: the access list already separates them; the environment pair on SSH/AgentCore is the Host's key and is never shown to a person (DESIGN\_SPEC, agent)
- D4 · Where do counts go? → in memory, written every 60 s and at shutdown off the event loop (core.executors 'io' pool) to &lt;data dir&gt;/state/caller\_counts.json, merged with the previous file at start; scripts/caller\_report.py prints it. Why: O(1) per request on the loop, a file a later step and the CLI can read, no key material in it (DESIGN\_SPEC, agent)
- D5 · What happens to a prewarmed unit's key? → issued under the prewarm id and re-bound to the real session in adopt\_prewarmed\_unit. Why: the prewarm subprocess env is fixed at spawn and survives adoption (DESIGN\_SPEC, agent)
- D6 · Does a daemon-internal HTTP self-call become system? → no: system is not an HTTP credential; in-daemon jobs that call the daemon over HTTP stay caller none and are listed in the inventory. Why: the task defines system as a value passed in code (DESIGN\_SPEC, agent)
- D7 · Commit each part on the run branch as the task's working rule asks? → no: the worktree gate forbids hand commits in a run worktree; each part was checkpointed as a patch under Outputs/so\_c2042c866896/checkpoints/ instead. Why: the run's landing makes the one commit (BUILD report · swarmai, agent)
- D8 · Should verify\_build.py and the skills' curl snippets send the key? → no: verify\_build probes a build under test (another daemon); a curl snippet would put the key on a command line. Both are listed in the inventory for step 2. Why: the key must never sit on a command line (BUILD report · swarmai, agent)
- D9 · How to bound agent keys without breaking retries? → no revocation on DEAD; revoke on session delete; LRU cap of 4096 session keys. Why: session\_unit retries reuse options built once (their env carries the key), so a revoke on DEAD left the retried CLI with a dead key (TEST report · swarmai, agent)
- D10 · How are agent keys bounded and kept true after the incremental review? → rebind drops the real session's earlier key; resolve() refreshes LRU recency; an unadopted prewarm unit's key is revoked on DEAD. Why: incremental review findings; each proven by a mutation-checked test (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Write the person key to a 0600 file the app reads at start. Not taken: a misled agent runs as the same OS user and can cat it; the brain records this exact failure (a secret in a file the agent can read gives no protection)
- A3 · Identify every request by its peer process (socket owner lookup) instead of keys. Not taken: psutil walks every socket of the machine (on macOS every process) per request: tens of ms on the chat hot path, and the webview's requests come from the WebKit/WebView2 network process, not the app binary
- A4 · A second Host-only dispatch credential provisioned next to the Hive web login. Not taken: the access list already gives the Host's key (host/host-b) and each person their own user; classifying the verified Basic user splits them with no provisioning change
- A5 · BaseHTTPMiddleware for identity. Not taken: buffers StreamingResponse and breaks SSE token streaming (the reason HiveAuth is pure ASGI)

Requirements analysis:

- missing\_edge (R2.3): macOS dev (tauri dev): the debug Rust shell is not the installed app binary and the daemon runs under launchd, so the dev webview gets no person key. Nothing is refused in this step, so dev keeps working as caller none; no dev hand-off switched by config or env is built. → rewritten
- missing\_edge (R4.1): a prewarmed unit's subprocess env is fixed at spawn under a temporary prewarm id; adoption re-keys the unit, so the key is re-bound to the real session in adopt\_prewarmed\_unit. → rewritten
- missing\_edge (R6.1): SSH machines and AgentCore Hives have only the HIVE\_USER pair (the Host's key, never shown to a person), so every accepted credential there is hive; an EC2 Hive's access list carries the person keys. → rewritten
- missing\_edge (R3.3): unmatched paths (404s, static files) are counted under one bucket so the counts stay bounded. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/27 tool calls
- correctness · review r1: read 100% of its prompt · 21/27 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 17/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 10/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a0a681c433c5: 8 pass, 0 fail, 1 not run
- test · swarmai @ 3b09039854a1: 11 pass, 0 fail, 3 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: pre_existing
  - desktop-build: pass
  - version-check: pass
  - backend-bvt: pre_existing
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
- changed paths under no target: AGENTS.md, docs/design/2026-11-30-caller-inventory.md
- changed paths the targets ignore: backend/tests/test\_caller\_claim.py, backend/tests/test\_caller\_env.py, backend/tests/test\_caller\_identity.py, backend/tests/test\_caller\_inventory\_doc.py, backend/tests/test\_caller\_key\_static.py, backend/tests/test\_hive\_auth\_caller.py, desktop/src-tauri/src/lib.rs, desktop/src/services/\_\_tests\_\_/callerKey.test.ts


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_caller\_identity.py tests/test\_caller\_claim.py tests/test\_caller\_env.py tests/test\_hive\_auth\_caller.py tests/test\_caller\_key\_static.py tests/test\_caller\_inventory\_ → pass (148 tests on the final tree: every caller test (incl. the incremental-review fixes: rebind drops the session's old key, LRU refresh on use, prewarm DEAD revoke, retry-safe DEAD) and the session-state )
- .venv/bin/python -m pytest tests/test\_chat.py -k delete → pass (the chat delete route that now revokes the session key)
- python scripts/smoke\_import.py → pass (756 modules import)
- python scripts/lint\_problem\_values.py → pass (ok)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- python scripts/lint\_skills.py → pass (ok)
- python scripts/lint\_experts.py → pass (ok)
- bash scripts/sync-version.sh check → pass (ok)
- npx tsc --noEmit → pass (ok)
- npm run build → pass (built; bundle within caps)
- 6 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · npm run lint:contract: 2 hardcoded-UI-text errors in src/components/swarm-out/RunOverlay.tsx (not touched by this change); the same 2 errors on the base tree
- swarmai · bash scripts/run\_bvt.sh: 1573 tests; the only failures are tests/test\_silent\_except\_baseline.py (core/ingestion/pipeline\_v2.py has 1 silent broad except over its baseline of 0), a file this change does not touch; the same 2 failures on the base tree

## Not run (the agent's reason, not checked)

- swarmai · npx vitest run --reporter=verbose: the full frontend suite did not finish within a 580 s cap on this shared Hive (load average about 10 on 4 cores, another session's vitest running at the same time); it is run once more through task\_checks on the landed tree
- swarmai · python-backend py -m scripts.feature\_map replay --affected --run run\_c2042c86: 16 reached walks not run for an environment reason: the replay sandbox reports 'uv is not on PATH' (uv is in \~/.local/bin, not on the sandbox PATH)
- swarmai · cargo check (desktop/src-tauri): no Rust toolchain on this Hive; lib.rs is covered by the static checks in tests/test\_caller\_key\_static.py only
