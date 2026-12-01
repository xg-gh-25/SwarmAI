# # The rest of Swarm Out's off-default-executor work · Audit through DELIVER

Delivered: # The rest of Swarm Out's off-default-executor work The last two landed runs ("Swarm Out: question reads finish under load…", "The elastic carrier's remaining S3 reads run on elastic\_s3…") measured th. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 17m wall · 1h 17m active · 36.5% budget |
| Quality | WARN | 1/1 verification · 3/7 findings closed (2 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 736k comparable · 565k input · 171k output · 52.5M cache reads, not counted · 53.3M billed · $18.45 book cost · host-session responses in the run window · 38.5% budget |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 (+3 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which pool runs the readiness reads and the panel's live state? → A new elastic\_probe pool of 4 threads. Why: Up to BATCH\_CONCURRENCY (4) dispatches place at once, each reading the runtime once, plus the panel; apart from elastic\_s3 (round reads, round-end checks), elastic\_start (starts), nav (overlay reads) and the default executor (DESIGN\_SPEC, agent)
- D2 · How is a kept session kept from outliving an account change? → Key = (location id, swarm\_out.\_s3\_key fields: account row id, auth method, account id, sha256 of auth\_config, connected SwarmAI account id, region, purpose), SESSION\_CACHE\_S; superseded keys of the same location and purpose dropped; record-method rows never kept. Why: The same rule the question reads use (one key function, R25); any change makes session\_for decide again, its refusals included (DESIGN\_SPEC, agent)
- D3 · A kept session is shared across threads; how is that safe? → Every client made from a session of the cache is made under the cache's lock; the control-plane (15 s for offers/probe, 60 s for the panel) and service-quotas clients are kept per session; a start's and a release's clients (their own timeouts) are made under the same lock, not kept. Why: boto3 clients are thread-safe, sessions are not (DESIGN\_SPEC, agent)
- D4 · Do concurrent calls on a cold key each resolve a session? → No: one resolution per key at a time on the running loop; the others await it. Why: A batch of 4 dispatches places at once; four 21-33 s builds on a 2-thread pool would queue each other (DESIGN\_SPEC, agent)
- D5 · Where do open\_run's run credential and next attempt id get written? → In the start's own elastic\_start thread, right before InvokeAgentRuntime. Why: Gate-0: they were on the default executor; there nothing is written when too little time is left (DESIGN\_SPEC, agent)
- D6 · Which pools run the EC2 provisioner's session and start/stop calls? → hive\_session (2) for HiveProvisioner.\_session; hive\_lifecycle (4) for StartInstances/StopInstances with their waiters, the CloudFront enable and each SSM health check, the SSM client made in that thread. Why: A waiter holds its thread up to minutes; the session resolution can run ada; neither may hold or wait for the default executor or aws\_account (DESIGN\_SPEC, agent)
- D7 · Move item 2's local steps? → No (A5). Why: Measured numbers in A5; recorded in the report (DESIGN\_SPEC, agent)
- D8 · Does the panel share the carrier's cache? → No: ElasticHive keeps its own LocationSessions (the router keeps one ElasticHive). Why: Same class and rules; separate instances keep each caller's lifetime and tests apart (DESIGN\_SPEC, agent)
- D9 · Move item 2's local steps (result check, Runs refresh)? → No, kept on the default executor. Why: Their own work is 22 ms and 37 ms; with the default executor held 5 s they wait 5.0 s and never fail; under CPU-bound threads they take 1-1.3 s (one thread) and 4.5-11.6 s (two) on the base and the change alike, which another pool would not lift (the GIL); the refresh is a 60 s background loop whose snapshot GET /runs serves; no log available records a wait for the default executor (no such line in this Hive's logs of the last 7 days; the Host's are not here) (BUILD report · swarmai, agent)
- D10 · RunClient.send's get\_frozen\_credentials and the round-end marker writes still use asyncio.to\_thread; move them? → No, not in this change. Why: Per-request and local steps of a running round, not placement or the panel probe; named for a follow-up (BUILD report · swarmai, agent)
- D11 · Run the s\_chat-brain-check quick check? → Not run. Why: The change touches none of its probe targets (useChatStreamingLifecycle, TabView, ChatPage, turnControls, services/chat) nor any module on the send or streaming path; MessageStore and the per-token path are untouched. The 35 Feature Map walks, chat send/stream/tabs/stop among them, pass on this tree (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Move the calls to existing pools only (elastic\_session / elastic\_s3 / nav). Not taken: elastic\_s3 serves the round-end check before every request to a round and the Runs refresh's round reads; a 15 s GetAgentRuntime there queues them. nav is two threads for every Left Nav overlay read; placement is not an overlay. elastic\_start is sized to a batch's starts, which follow offers in the same dispatch.
- A3 · Keep resolving a fresh session per call, only off the default executor. Not taken: Measured: one offers call takes 28.4 s with one CPU-bound thread because it builds a session and two clients, past OFFERS\_TIMEOUT\_S (15 s): a dedicated pool alone still drops Elastic Workers under load.
- A4 · Reuse the carrier's existing (location, purpose) session cache (\_session) for offers, probe and open\_run. Not taken: It is keyed without the account row or the connected account, so for up to SESSION\_CACHE\_S a switched or disconnected account would still be offered and opened; the run-handle path re-reads the row only on a miss.
- A5 · Also move the result check's and the Runs refresh's local steps (load, summarise, save, usage write, the log reads) to a dedicated pool. Not taken: Measured on the base: their own work is 13 ms (result check) and 87 ms (Runs refresh); with the default executor held 5 s they wait 5.0 s and never fail; the refresh is a background loop every 60 s whose snapshot GET /runs serves. No log available here records a wait for the default executor (no line in this Hive's 7 days of logs), and the one observed incident was GIL contention, which a separate pool does not lift for Python work. About 25 call sites for a wait that never fails: not worth it now.

Requirements analysis:

- missing\_edge (R1.3): Keeping a session across calls could keep using an account the person disconnected or switched. The key holds the account row (id, auth method, account id, a hash of its credentials), the connected SwarmAI account, the region and the purpose (swarm\_out.\_s3\_key's fields, with the location id), so any change resolves again and session\_for's refusals still apply; record-method rows (temporary STS-checked credentials) are never kept, as in swarm\_out.\_s3. → rewritten
- missing\_edge (R1.2): A boto3 session is not thread-safe: once one session is shared by offers (elastic\_probe), open\_run's start (elastic\_start) and the panel, every client made from a kept session is made under one lock, and the control-plane and service-quotas clients are kept per session. → rewritten
- missing\_edge (R3.1, R3.2): Placement's cold tier (a stopped EC2 Hive) starts the Hive through hive\_idle.wake -&gt; HiveProvisioner.start: session resolution on run\_in\_executor(None), StartInstances plus its waiter (up to minutes) and each SSM health check (up to 30 s) on asyncio.to\_thread, and the SSM client built on the event loop. These are the EC2/SSM calls of placement; stop is the same lifecycle with the same waiter and moves with it. → rewritten
- missing\_edge (R1.1): The EC2 carrier's offers make no AWS call: its probes are HTTP (swarm\_out.\_admission, async), the rest are local reads of the dispatch log and the probe file (ms). They are local steps, measured with item 2's, not moved here. → rewritten
- missing\_edge (R4.1): The previous runs' saturation script is not on this Hive (their Outputs went back to the person's machine). The measurement reproduces their saturation as their tests did: the loop's default executor with every thread held for 5 s, and one or two CPU-bound Python threads for the client-build cost. → rewritten
- missing\_edge (R1.4): Gate-0: open\_run's run\_credential and \_next\_attempt (local files, ms) also ran on the default executor, so open\_run still waited for a held default executor after its session moved. They run in the start's own elastic\_start thread, right before InvokeAgentRuntime, which already runs there. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2d2733c57791: 7 pass, 0 fail, 0 not run
- test · swarmai @ 9429e9bf1c74: 11 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_d75723cf/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_aws\_account\_sdk\_helpers.py, backend/tests/test\_carriers\_agentcore.py, backend/tests/test\_hive\_provisioner.py, backend/tests/test\_placement\_probe\_pools.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 backend-import-smoke --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 backend-problem-values --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 backend-security-scan --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 skills-lint --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 experts-lint --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 version-check --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 lint-terms-diff --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 docs-frontmatter-diff --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d75723cfd1b8 backend-bvt --run run\_d75723cf → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_d75723cf → pass (35 walks pass, 0 fail)
- 1 more in run_audit.json
