# # Trust boundary step 2 follow-ups (landed as db33bc344) · Audit through DELIVER

Delivered: # Trust boundary step 2 follow-ups (landed as db33bc344) Step 2 made writes without a caller credential return 401 and person-only decisions check the caller. Its run report listed what it did not fin. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 51m 31s wall · 51m 31s active · 24.2% budget |
| Quality | WARN | 1/1 verification · 1 not run · 3/4 findings closed (5 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) · 2 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 705k comparable · 552k input · 154k output · 39.0M cache reads, not counted · 39.7M billed · $15.29 book cost · host-session responses in the run window · 36.9% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · What credential does a managed service get? → A job-kind key per process start, id service:&lt;name&gt;, set after the service.json env merge, revoked when the process is stopped or found exited. Why: The job kind already carries the limits an unattended user automation should have; one key per process start means a restarted service never keeps a key its previous process held (DESIGN\_SPEC, agent)
- D2 · Which curl setup lines get the sandbox key? → Only an argv whose program is curl, whose options are all from a small known set (no -L/--location, -K/--config, -x/--proxy, --next, or any unknown option), and whose every URL is http(s) to 127.0.0.1, localhost or \[::1\] on a port this sandbox chose; the key goes in a 0644 header file read with -H @file, plus --noproxy '\*'. Why: curl sends a -H header to every redirect target and to a proxy, and an argv it cannot fully parse could name a URL in an unexpected place; failing closed (no key) costs at most a 401 in a setup line, which the replay reports (DESIGN\_SPEC, agent)
- D3 · Which port does the debug shell claim from? → person\_key\_port(state\_port, debug): DEV\_BACKEND\_PORT (8000) when debug, the backend state port otherwise; called with cfg\!(debug\_assertions). Why: In a debug build the webview loads the vite dev server and talks to 8000 (tauri.ts getBackendPort); the daemon still decides by caller\_claim rule c, which accepts the debug shell only from a source-run daemon (DESIGN\_SPEC, agent)
- D4 · How is the normal-browser dev UI handled? → Shown not to write: off the shell with no VITE\_API\_URL its API base is the page's own origin (the vite server), which proxies nothing to the daemon, and it holds no key; a test pins both. Why: A normal browser can prove nothing about itself, so it is entitled to no credential (DESIGN\_SPEC, agent)
- D5 · The smoke scripts and prod.sh? → No change: smoke\_e2e sends SWARM\_CALLER\_KEY from its environment or skips its writes, newuser\_smoke\_e2e gives its own sandbox backend a person key from a 0600 file, prod.sh pipes the key to curl on stdin; the existing tests are the evidence. Why: Step 2 already migrated them (read in this run); rebuilding them would add risk without changing behaviour (DESIGN\_SPEC, agent)
- D6 · Can the Rust changes be checked here? → No crate build on this Hive (no gtk/webkit2gtk); the new helpers and their tests are compiled and run standalone with rustc --test, and the crate's cargo check --all-targets is left to a machine that builds the shell. Why: Saying what was not run is better than claiming a check (DESIGN\_SPEC, agent)
- D1 · uv lock bumped the lock revision 3 -&gt; 5 → kept revision 3 by removing the four packages and the two root references by hand; the result is byte-identical to uv's output apart from that line and uv lock --check accepts it. Why: an older uv on a developer machine may refuse a newer lock revision (BUILD report · swarmai, agent)
- D2 · The Inbox already showed the 403 sentence (detail string -&gt; message) → reason now carries the server's code (not\_the\_person / caller\_refused); the UI text is unchanged. Why: the task's 'shows no reason' was half right: the sentence showed, the code was dropped (BUILD report · swarmai, agent)
- D3 · Where the sandbox adds the key → in Sandbox.popen, so setup lines and command features alike go through curl\_with\_key. Why: one place for every argv the sandbox starts (BUILD report · swarmai, agent)
- D4 · The vite config check in the browser test → reads vite.config.ts as text (no proxy entry). Why: the config module cannot load in the jsdom test environment (esbuild TextEncoder invariant) (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A new caller kind 'service' with its own policy rows. Not taken: Every policy that limits jobs (refuse\_job, refuse\_job\_path, the feed and skill routers) would need a twin; a managed service is unattended user automation exactly like a job, so the job kind and its limits fit without a second list to keep in step.
- A3 · A curl wrapper script on the sandbox PATH that decides per invocation. Not taken: It must run on macOS, Linux and Windows without a known interpreter in an arbitrary target repo, and a shell script is not runnable on Windows; the sandbox already runs every setup argv itself (Sandbox.\_run), so it can decide there with no extra program.
- A4 · Delete the source-text order tests and leave the order unpinned. Not taken: A seam exists without a big refactor: both call sites already run the two steps in sequence, so a two-closure helper carries the order and can be tested in isolation.
- A5 · Let the webview pass the port it talks to into get\_caller\_key. Not taken: The webview would then choose which daemon the shell claims a person key from; a compile-time choice (debug build -&gt; the dev backend port) gives the webview no say and needs no setting or environment variable (Brain decision: the dev claim path is never switched by config or env).

Requirements analysis:

- missing\_edge (R4.1, R4.2): The smoke scripts were already migrated by step 2 (smoke\_e2e skips its writes without a key; newuser\_smoke\_e2e starts a replay-style backend with its own person key); tests/test\_smoke\_e2e\_taxonomy.py and tests/test\_newuser\_smoke\_caller\_key.py pin it. prod.sh's eval canary pipes SWARM\_CALLER\_KEY to curl on stdin. These need no code change; they are verified, not rebuilt. → rewritten
- missing\_edge (R1.1): A managed service is unattended user automation like a job, so it gets a job-kind key (job:service:&lt;name&gt;) and the job limits (no skill/MCP/plugin install, protected paths), not a new caller kind. → rewritten
- missing\_edge (R5.1, R5.2): curl sends a -H header on every redirect and to a proxy, so the header is added only without redirect following and with --noproxy '\*'; an argv the sandbox cannot fully parse runs unchanged (fail closed: no key). → rewritten
- missing\_edge (R8.1, R9.1): This Hive cannot build the Tauri shell (no gtk/webkit2gtk), so cargo check of the crate cannot run here; the new helper and its tests are compiled and run standalone with rustc, and the crate check is left to a machine that builds the shell. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 14/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d5dabdd8b64d: 7 pass, 0 fail, 1 not run
- test · swarmai @ ea702e4ededb: 14 pass, 0 fail, 1 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9e363e1d/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-11-18-feature-map.md, docs/design/2026-11-30-caller-inventory.md
- changed paths the targets ignore: backend/tests/test\_feature\_map\_sandbox.py, backend/tests/test\_no\_unused\_auth\_deps.py, backend/tests/test\_replay\_tab\_limit.py, backend/tests/test\_runtime\_paths.py, backend/tests/test\_sandbox\_curl\_key.py, backend/tests/test\_service\_manager\_caller\_key.py, desktop/src-tauri/src/lib.rs, desktop/src-tauri/src/terminal.rs, desktop/src/services/\_\_tests\_\_/devBrowserNoWrites.test.ts, desktop/src/services/\_\_tests\_\_/inbox.test.ts


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 backend-import-smoke --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 backend-problem-values --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 backend-security-scan --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 skills-lint --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 experts-lint --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 desktop-typecheck --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 desktop-contract-lint --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 desktop-build --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 version-check --run run\_9e363e1d → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e363e1da031 backend-bvt --run run\_9e363e1d → pass (exit 0)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · cargo check --all-targets: environment: no gtk-3 / webkit2gtk-4.1 / libsoup-3 on this Hive, the Tauri crate cannot build; the new Rust helpers and tests were compiled and run standalone with rustc --test (3 pass, 2 mutants caught)
