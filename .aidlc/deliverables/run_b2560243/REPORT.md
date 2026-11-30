# Step 2 of the trust boundary: the daemon refuses keyless writes, person-only de… · Audit through DELIVER

Delivered: Step 2 of the trust boundary: the daemon refuses keyless writes, person-only decisions check request.state.caller inside the deciding function, identity fields come from the caller, jobs are held to t. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | WARN | 4h 48m wall · 4h 48m active · 178.9% budget |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 2/2 findings closed (3 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) · review coverage: security r1 read 1% of its prompt; correctness r1 read 2% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 4.1M comparable · 3.2M input · 823k output · 241.1M cache reads, not counted · 245.1M billed · $90.65 book cost · host-session responses in the run window · 184.2% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+7 found on demand) · searched the DDD 4×

## Decisions

- D1 · Where are keyless writes refused? → In CallerIdentityMiddleware (pure ASGI, innermost), right after the caller is resolved and before routing: method in POST/PUT/PATCH/DELETE, caller none, path not POST /api/caller/claim and not under /bedrock-gw/ -&gt; 401 JSON. GET, HEAD, OPTIONS and WebSocket upgrades pass. Why: One place covers every route of the table, including ones added later; it runs before any body is read, adds no I/O to the hot path (one comparison), and the exemptions are the two the inventory names (DESIGN\_SPEC, agent)
- D2 · How does a person-only function check the caller? → caller\_identity.require\_person(caller, what): a TypeError when caller is not a Caller (not passing one is an error), NotThePerson (PermissionError, 403 via one exception handler in main.py) unless speaks\_for\_person(caller): kind person, or kind hive on a Hive (SWARMAI\_MODE=hive). Why: The check travels with the function, whichever route reaches it; one handler turns it into 403 without each route catching it (DESIGN\_SPEC, agent)
- D3 · Why does the Host (caller hive) count as the person on a Hive? → On a Hive the Host forwards only what its own person-only routes accepted (the remote proxy's writes are person-only rows of swarm\_out\_ops) and it manages the Hive's settings for the person (PUT /api/settings from core/swarm\_out\_model). The chat answer and permission routes on a Hive therefore record a hive caller's decision as the person's. A Host agent's own answers to HOST\_CLASSES waits arrive through the S3 bridge, in code, labelled host. Why: A strict person check would break Hive approvals in a Hive tab and the Host's setup of a Hive (the person's rule: SwarmAI sets every Hive setting); the distinction person vs host is kept where it is decided, on the Host (DESIGN\_SPEC, agent)
- D4 · How do in-process callers that are not HTTP (bridge, channel gateway, hooks) record a decision? → Each caller-checked entry has an in-code sibling that takes an explicit, validated decider label and no default: session\_router.continue\_with\_answer(caller=) / answer\_in\_code(answered\_by= person\|host\|auto), continue\_with\_cmd\_permission(caller=) / permission\_in\_code(by= person\|host), pipeline\_human.answer\_from\_dashboard(caller=) / answer\_from\_host(by=), context\_staging.adopt(caller=) / \_adopt(decided\_by=) used by the card path after it checked the record. The lower layers (session\_unit, ask\_question\_manager.set\_answer, permission\_manager.set\_permission\_decision, permission\_prompt.record\_decision, question\_prompt.record\_answer, engine.answer\_decision, decision.answer, landing.approve\_from\_event, record\_land\_approval) take a required label and refuse an unknown one. Why: An HTTP request can produce the person only through require\_person; the S3 bridge (written by the Host) and the channel gateway's unattended pick keep their own labels; a missing label is an error everywhere (DESIGN\_SPEC, agent)
- D5 · How are the Swarm Out, Hive and AWS-account person-only operations checked? → One router dependency, caller\_policy.ops\_guard, on the swarm\_out, swarm\_out\_remote, hive, hive\_brains, hive\_bots and aws\_account routers, reads core/swarm\_out\_ops.match(method, path): an unsafe-method row without the owner agent requires the person; a hive.serve.\* row requires caller hive; a GET row without the owner agent refuses an agent or job key; aws\_account.credentials requires a credential (any kind but none, not restricted). person\_only\_match and its regexes are deleted. Why: The table is the existing declaration of who may call each of these routes, and tests/test\_swarm\_out\_ops.py already fails when a route has no row; reading it at the route replaces the command-text gate without a second list (DESIGN\_SPEC, agent)
- D6 · What replaces owner\_command\_denial for a non-owner channel session? → Its caller key is issued restricted (prompt\_builder.with\_caller\_key, from the same \_channel\_sender\_dir decision that sets the knowledge CLI's RESTRICTED\_ENV); the middleware answers 403 to a restricted agent on /api/swarm-out, /api/hive, /api/aws-account and /api/system/auth-method; the knowledge command keeps its own CLI refusal and knowledge\_command\_denial (it reads files, no route exists to check). Why: The daemon decides from its own registry (Brain lead e20e118a), not from command text that indirection evades (DESIGN\_SPEC, agent)
- D7 · Session ids and who-did-it in request bodies → From an agent caller the session is caller.id; a different session in the body is refused 403; only the person (or the Host on a Hive) may name one. by / answered\_by / decided\_by / resolved\_by / changed\_by / actor / source come from the caller (journal actor: the person is 'user', the governed-edit vocabulary withdraw() checks; everyone else caller.label). Chat origin: person -&gt; person; hive -&gt; host if the body says host else person; agent and job -&gt; system. Why: The task's rule: identity fields equal request.state.caller; the governed-edit journal keeps the vocabulary its readers use (DESIGN\_SPEC, agent)
- D8 · How do the Feature Map replay's setup commands, page and spec requests carry a key? → The Sandbox makes one random key per replay, writes it into the sandbox HOME's .curlrc as a header (curl reads it; never on a command line) and into the services' environment as FEATURE\_MAP\_PERSON\_KEY and SWARM\_CALLER\_KEY; the generated Playwright config adds it to every request (use.extraHTTPHeaders, read from process.env). The backend adopts it as its person key only when resource\_monitor's replay-backend predicate holds (FEATURE\_MAP\_SANDBOX names an existing folder, HOME is its home, the data dir is inside it). Why: .swarmai/features (the target's curl setup lines and the specs' request fixture) may not be edited here; this keeps them working and keeps a normal daemon without a person key from its environment (DESIGN\_SPEC, agent)
- D9 · The webview's key can be stale after a daemon restart → callerKey.ts: on a 401 from the daemon for a write it sent, refresh the key once (invoke get\_caller\_key with refresh) and retry the request once; the axios interceptor and the fetch wrapper share it. Why: Every write in the window between a restart and the shell's re-claim would otherwise fail (DESIGN\_SPEC, agent)
- D10 · Legacy shared login of an EC2 Hive not yet on the access list → Caller hive (it is the Host's dispatch credential); the next update moves the Hive to the access list, where that password becomes the person's 'admin' entry. Why: Host-only routes now require hive, so classifying the Host's own credential as person would break dispatch to such a Hive; on a Hive hive also counts as the person (D3), so its web login loses nothing (DESIGN\_SPEC, agent)
- D11 · Landing a run without tests → land\_skip\_tests leaves AGENT\_AUTHORIZED\_ACTIONS: it goes through the approval prompt, decided by the person, or on a Hive by the dispatching session for an approval class in HOST\_CLASSES; the run's own session never approves it. Why: The task names this as one of the two exceptions that stay; today the run's own agent authorizes it (DESIGN\_SPEC, agent)
- D12 · Skill snippets that curl the daemon → A new backend subcommand "$SWARM\_BACKEND\_BIN" api &lt;METHOD&gt; &lt;path&gt; \[--json BODY \| --json-file F\]: loopback only, path under /api/, port from SWARM\_BACKEND\_PORT / SWARMAI\_PORT / backend.json, key from SWARM\_CALLER\_KEY via client\_headers. s\_project-manager, s\_job-manager and s\_feature-map use it. Why: The key never appears on a command line, and the skill text stays one command per call (DESIGN\_SPEC, agent)
- D1 · Where do person-only checks live → inside each deciding function (require\_person) plus the existing swarm\_out\_ops table through ops\_guard; no per-route allowlist in the middleware. Why: Brain decision rejects route allowlists; a check in the function also covers in-process callers (BUILD report · swarmai, agent)
- D2 · Paths that decide without an HTTP request (channel gateway's unattended pick, the Hive bridge, the wait card, context staging cards) → separate in-code entries with an explicit, validated decider label (answer\_in\_code, permission\_in\_code, answer\_from\_host, \_adopt/\_discard). Why: the person-only entry takes only a Caller; a label path cannot be reached from a request (BUILD report · swarmai, agent)
- D3 · Feature Map replay backend needs to write as the person → the replay backend is started with its own person key (resource\_monitor.replay\_person\_key, honoured only in the replay backend), delivered by .curlrc, env and Playwright headers. Why: turning enforcement off in the sandbox would add a switch every daemon carries (BUILD report · swarmai, agent)
- D4 · GET routes → identified, not refused (a keyless GET still passes; ops\_guard refuses an agent or job key on person-only reads). Why: the brief asks 401 for writes only; the webview sends the key on writes only (no CORS preflight on GETs) (BUILD report · swarmai, agent)
- D5 · GET /api/inbox/sources/available starts MCP servers → made it POST (frontend, tests, contract doc updated). Why: a side effect must carry what every write carries (credential, app Origin) (BUILD report · swarmai, agent)
- D6 · agent\_limited\_match and knowledge\_command\_denial → kept. Why: they redirect the agent to the CLI that checks run preconditions the route does not; they are not person-only gates (BUILD report · swarmai, agent)
- D7 · jwt / slowapi dependencies → code removed, the packages stay in pyproject/uv.lock. Why: avoid a lockfile change in a security run; nothing imports them (BUILD report · swarmai, agent)
- D8 · The liveReload fixture → regenerated (it now carries decided\_by/answered\_by), desktop consumer green. Why: the change alters what the history records; the fixture test stays red for a pre-existing wall-clock timestamp in the generator (BUILD report · swarmai, agent)
- D9 · Permission prompt in-flight decision → note\_decision carries who decided, so a reload in the decision window reads the same block as after the record lands. Why: record\_decision now always writes decided\_by (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A per-route allowlist in the middleware (route template -&gt; allowed caller kinds) for every person-only route. Not taken: The Brain's decision c99fa8a3 rejects allowlists of routes: a list drifts from the code (a new route that reaches a person-only function through another path is missed). The check has to sit in the function so every route that reaches it is covered.
- A3 · Keep the person/user defaults and add the caller check only at the routes the inventory names. Not taken: The task requires that not passing a caller is an error; a default keeps the failure mode (a forgotten argument becomes the person's decision) and a route-only check misses in-process callers such as POST /api/tasks/{id}/message reaching continue\_with\_answer.
- A4 · Turn enforcement off in a Feature Map sandbox backend instead of giving the replay a key. Not taken: The replay would then stop exercising the credential path it is meant to check, and an environment variable that disables enforcement is a switch on every daemon; a key the replay makes, honoured only when the process is provably the replay's own backend (the resource\_monitor sandbox predicate), adds no switch to a normal daemon.

Requirements analysis:

- missing\_edge (R3.2, R5.1): On a Hive the person's answers arrive as caller hive through the Host's proxy, and the Host sets the Hive's settings with its key; a strict person-only check would break Hive approvals and setup. → rewritten
- missing\_edge (R2.3): The Feature Map replay drives the web UI in a plain browser against a throwaway backend; nothing there can claim the person key, and the target file and specs under .swarmai/ may not be edited. → rewritten
- missing\_edge (R2.4): After a daemon restart the webview holds an old key until the shell re-claims; every write in that window would be 401. → rewritten
- missing\_edge (R9.2): owner\_command\_denial was the only thing keeping a non-owner channel session off Swarm Out routes; deleting it needs a credential-based replacement. → rewritten
- missing\_edge (R3.1): \_staging\_decision\_denial was already deleted by an earlier commit (a86dec6d8); nothing to remove there. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 1% of its prompt · 25/64 tool calls
- correctness · review r1: read 2% of its prompt · 25/64 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 691bac368666: 4 pass, 0 fail, 0 not run
- test · swarmai @ f9112219256c: 12 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-18-feature-map.md, docs/design/2026-11-30-caller-inventory.md, prod.sh, scripts/smoke\_e2e.py
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/caller\_helpers.py, backend/tests/conftest.py, backend/tests/inbox\_fakes.py, backend/tests/pipeline\_v1\_rig.py, backend/tests/test\_agent\_lands\_its\_run.py, backend/tests/test\_approval\_cache\_cwd.py, backend/tests/test\_approval\_prompt\_false\_positives.py, backend/tests/test\_ask\_question\_manager.py, backend/tests/test\_assistant\_client\_id\_correlation.py


TEST · swarmai:
- PATH="$PWD/backend/.venv/bin:$PATH" python scripts/smoke\_import.py → pass
- PATH="$PWD/backend/.venv/bin:$PATH" python scripts/lint\_problem\_values.py → pass
- PATH="$PWD/backend/.venv/bin:$PATH" python scripts/security\_scan.py → pass
- PATH="$PWD/backend/.venv/bin:$PATH" python scripts/lint\_skills.py → pass
- PATH="$PWD/backend/.venv/bin:$PATH" python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass
- 4 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · SWARMAI\_SUITE=1 perl -e 'alarm 560; exec @ARGV' .venv/bin/python -m pytest $(cat /home/swarm/.swarm-ai/SwarmWS/Outputs/so\_b2560243a5ef/test\_batches/client\_users.txt) -q --timeout=25 --timeout-method=s: the 34 test files that use the shared conftest client: the only failure left is test\_context\_staging::test\_the\_running\_installs\_templates\_are\_denied\_and\_not\_adoptable (identity.md vs IDENTITY.md), red on the base tree too

## Not run (the agent's reason, not checked)

- swarmai · PATH="$HOME/.local/bin:$PATH" "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b2560243: environment: all 17 reached features report 'needs uv: uv is not on PATH' inside the replay sandbox (uv is at \~/.local/bin, which the sandbox PATH does not carry); the replay could not be run on this machine

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/caller\_policy.py
- swarmai: backend/core/daemon\_api.py
- swarmai: backend/tests/caller\_helpers.py
- swarmai: backend/tests/test\_brain\_setup\_resume\_inprocess.py
- swarmai: backend/tests/test\_caller\_enforcement.py
- swarmai: backend/tests/test\_daemon\_api\_cli.py
- swarmai: backend/tests/test\_newuser\_smoke\_caller\_key.py
- swarmai: backend/tests/test\_no\_person\_default.py
- swarmai: backend/tests/test\_person\_only\_decisions.py
