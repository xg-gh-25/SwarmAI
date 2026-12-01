# # The Feature Map replay browser sends the sandbox's caller key to loopback por… · Audit through DELIVER

Delivered: # The Feature Map replay browser sends the sandbox's caller key to loopback ports outside the sandbox Found by the step 2 follow-up run (landed): the curl path in the replay sandbox now adds the key o. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 29m wall · 1h 29m active · 42.1% budget |
| Quality | WARN | 1/1 verification · 1 red at base · 6/7 findings closed (9 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · 1 fail-to-pass · CF-eaece13c: no mutation check (a documented limit, not a code fix: there is no fix line to take out; the TLS tunnel test pins the documented outcome) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 690k comparable · 530k input · 160k output · 28.9M cache reads, not counted · 29.6M billed · $13.22 book cost · host-session responses in the run window · 36.0% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+1 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which ports get the key from the browser? → Every port of the sandbox's own services (sb.ports), the same set the curl path uses. Why: The task asks for the same rule as the curl path, through one predicate. The app target's UI and API are separate sandbox services, and the walks' writes go from the UI page to the API port (DESIGN\_SPEC, agent)
- D2 · All methods or only writes? → All methods to a sandbox port, as today. Why: This keeps every walk passing if reads are enforced later. The proxy adds the header after the browser, so it causes no CORS preflight; the context-wide header did (DESIGN\_SPEC, agent)
- D3 · How does a refused or failed upstream look to the page? → The proxy closes the connection without an answer, so the page sees a network error. Why: This matches the old behaviour: the 127.0.0.1:9 proxy refused the connection, and a closed loopback port refuses too. A 403 or 502 would turn a failed fetch into a resolved one (DESIGN\_SPEC, agent)
- D4 · Where does the proxy live and who owns its lifetime? → Sandbox.browser\_proxy() starts it on first use with the sandbox's key and ports. Sandbox.close\_proxy() stops it from close() and from replay()'s finally. Why: The sandbox owns the key, the ports and the curl predicate, so both paths take their decision from one owner. replay() keeps the sandbox directory, so it cannot rely on close() (DESIGN\_SPEC, agent)
- D5 · CONNECT (wss/https or a ws tunnel) to loopback → Tunnel it blindly to a loopback port other than the proxy's own, with no key. Why: The proxy cannot add a header inside TLS. No SwarmAI walk uses a websocket or https on loopback, and a tunnel with no key cannot leak it (DESIGN\_SPEC, agent)
- D6 · The request fixture's requests reached the sandbox without the key (Playwright's API client CONNECT-tunnels http through a proxy) → Judge the first request head inside a plain-HTTP CONNECT tunnel to loopback with the same predicate, for the tunnel's fixed origin, with Connection: close; TLS tunnels stay blind with no key. Why: Found by the red/green e2e test; without it first-run-setup's request.delete would lose the key (BUILD report · swarmai, agent)
- D7 · A request that already carries an X-Swarm-Caller-Key of its own → Leave it as sent and add nothing. Why: the curl path's rule (a line with its own key gets no sandbox key) (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A Playwright context.route that adds the key with route.continue({headers}) for sandbox URLs (fixture override through a wrapper @playwright/test). Not taken: Measured on the pinned 1.63 with a 302 from the sandbox port to another loopback port: the overridden header reaches the other port on navigation and on fetch, because the route handler is not called for the redirect hop. This fails R1.3.
- A3 · context.route with route.fetch({maxRedirects: 0, headers}) + route.fulfill, so redirects come back to the browser as new routed requests. Not taken: Measured: route.fetch reads the whole body before fulfilling. An event stream produced no response in 4 s, so the chat walks' SSE would hang. This fails R1.5.
- A4 · Raw CDP Fetch-domain interception per page. Not taken: It competes with Playwright's own Fetch interception (the walks use page.route). It must follow every page, worker and popup by hand, works on Chromium only, and still cannot tell a redirect hop apart without response-stage interception, which has the same buffering problem.

Requirements analysis:

- missing\_edge (R1.3): Measured with the pinned Playwright 1.63 on this host: route.continue({headers}) sends the overridden header on the redirected request too (navigation and fetch, the handler is not called for the redirect hop); route.fetch({maxRedirects:0}) + fulfill buffers the whole body, so an event stream never arrives (4 s, nothing). A Playwright route therefore cannot meet R1.3 and R1.5 together. Resolution: the browser and request fixture talk through a loopback proxy the replay runs; the proxy decides per request, each redirect hop being a new request, and adds the key with the curl path's predicate → rewritten
- missing\_edge (R1.4): Today a proxy at 127.0.0.1:9 refuses every non-loopback connection with loopback bypassed. The new proxy must keep refusing non-loopback hosts, including a name that resolves to a non-loopback address. Resolution: the proxy connects only to 127.0.0.1, ::1, or localhost resolved to a loopback address; anything else is closed without a response → rewritten
- missing\_edge (R1.2): A request to the proxy's own port through the proxy would loop. Resolution: the proxy's own port is not a sandbox port and is refused as a target → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 60de3b9f0a06: 4 pass, 0 fail, 0 not run
- test · swarmai @ 26c8b59ac078: 10 pass, 0 fail, 0 not run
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

## Feature checks

**swarmai**:
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/6/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9eb960eb/artifacts/feature-checks/swarmai/18/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-11-18-feature-map.md
- changed paths the targets ignore: backend/tests/test\_feature\_map\_replay.py, backend/tests/test\_replay\_browser\_key.py


TEST · swarmai:
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 backend-import-smoke --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 backend-problem-values --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 backend-security-scan --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 skills-lint --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 experts-lint --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 280; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 version-check --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 560; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9eb960eb9a30 backend-bvt --run run\_9eb960eb → pass (exit 0 on the run's worktree)
- perl -e 'alarm 400; exec @ARGV' .venv/bin/python -m pytest tests/test\_replay\_browser\_key.py tests/test\_feature\_map\_replay.py tests/test\_sandbox\_curl\_key.py tests/test\_feature\_map\_sandbox.py tests/test → pass (58 passed on the final tree; test\_replay\_browser\_key.py is the fail-to-pass set (red on the base: the other loopback port received the key directly and on every redirect))
- perl -e 'alarm 280; exec @ARGV' .venv/bin/python -m pytest tests/test\_feature\_map\_replay.py::test\_verify\_and\_results tests/test\_feature\_map\_replay.py::test\_exit\_codes\_flaky\_only\_and\_not\_run → pre\_existing (fail identically on the base commit: they drive scripts.feature\_map in a subprocess from the venv under the Hive user's home, which the replay user this Hive requires cannot execute; unrelated to the )
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9eb960eb → pass (19 reached walks pass on the final tree, 0 fail, 0 not\_run)
- 1 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · perl -e 'alarm 280; exec @ARGV' .venv/bin/python -m pytest tests/test\_feature\_map\_replay.py::test\_verify\_and\_results tests/test\_feature\_map\_replay.py::test\_exit\_codes\_flaky\_only\_and\_not\_run: fail identically on the base commit: they drive scripts.feature\_map in a subprocess from the venv under the Hive user's home, which the replay user this Hive requires cannot execute; unrelated to the key
