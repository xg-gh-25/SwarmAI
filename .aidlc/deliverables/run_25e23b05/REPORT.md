# # Swarm Out：run 长时间没有动静时，叫醒派发它的 session · Audit through DELIVER

Delivered: # Swarm Out：run 长时间没有动静时，叫醒派发它的 session ## 背景 本仓库 main 已有（commit 0da9a92d9，"swarm-out: wake the dispatching session when a run's Hive stays silent"）：run 处于 \`unknown\` 连续 15 分钟时，叫醒派发它的空闲 session 去 \`diag. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 49m 45s wall · 49m 45s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/5 findings closed (6 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 836k comparable · 659k input · 177k output · 36.8M cache reads, not counted · 37.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 18 policies

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which time is the last event → the Hive's time.time() at SessionEventHub.publish of any envelope whose type is not heartbeat, still\_working, reconnecting, session\_state or session\_activity. Why: publish is the single path of every SSE event of a turn (assistant blocks, tool\_use start and tool\_result end, text/thinking deltas, turn\_start/turn\_end, errors) and of background\_agents progress; the excluded types are keep-alives, a retry notice and the state snapshots that the probe and the push themselves cause, so counting them would let the probe move its own clock (DESIGN\_SPEC, agent)
- D2 · Threshold → QUIET\_AFTER\_S = 75 minutes. Why: a foreground tool publishes nothing between its start and its result; the Hive's tool watchdog force-ends any tool open past TOOL\_HANG\_HARD\_CEILING\_S (1 h) + TOOL\_HANG\_INTERRUPT\_GRACE\_S (1 min) + one read timeout (STREAMING\_TIMEOUT\_SECONDS 5 min base), and that end publishes events. 75 minutes is above that bound with a refresh and margin to spare, so healthy work the watchdog bounds never trips it, while a session past it is one whose own watchdog did not act. 60 minutes would wake on a healthy tool in its last minutes before the ceiling. Foreground Bash is capped at 10 minutes by the CLI and a foreground Agent's own frames are events, so ordinary long builds and sub-agents never come near it. A test pins QUIET\_AFTER\_S above the watchdog bound (DESIGN\_SPEC, agent)
- D3 · Long tool calls → the tool's start event is the last event; no periodic tick while a tool is open. Why: see A2 and D2 (DESIGN\_SPEC, agent)
- D4 · Background state (turn ended, background work) → counted like running. Why: the request includes it; a background sub-agent's frames publish background\_agents envelopes and so move the time; only a background command publishes nothing, and a turn waiting on one for 75 minutes is worth one look (the text says background work may still be going and the run must not be stopped) (DESIGN\_SPEC, agent)
- D5 · Clock skew between Hive and Host → age = Host now - Hive last\_event\_at; a time in the future gives no age (no wake). Why: EC2 (chrony), AgentCore and the Host are NTP-synced: seconds of skew against a 75-minute threshold; the existing heartbeat\_lost rule already compares Hive and Host clocks the same way (DESIGN\_SPEC, agent)
- D6 · Sleep / daemon gaps → a quiet read clock with the silence rules: quiet\_since.json keeps since/last/from per counted run; after a gap over READ\_GAP\_S the run must be read so for CONFIRM\_S more, and a snapshot whose last read is older than READ\_GAP\_S is no evidence. Why: the request asks to reuse swarm\_out\_silence's rules; the silence module's stamp becomes a generic clock used for both (DESIGN\_SPEC, agent)
- D7 · Once per change → the follow fingerprint gains quiet=&lt;int last\_event\_at&gt; only while the run is quiet. Why: one stall keeps one value, so it wakes once and then follows the re-wake rule; a later separate stall has a different last event, so it is a new change; no other run's fingerprint changes (the key is absent otherwise) (DESIGN\_SPEC, agent)
- D8 · Elastic heartbeat freshness → the Host takes last\_event\_at from heartbeat.json only when the heartbeat is no older than 2 cadences + END\_MARGIN\_S. Why: a heartbeat that stopped being rewritten (S3 writes failing) carries an old time; unknown is no wake, and heartbeat\_lost already handles a gone round (DESIGN\_SPEC, agent)
- D9 · Kind name and wake text → kind run\_quiet; text starts with the existing MARKER, names each run with 'no new event for N minutes', asks for swarm\_out diagnose first and says not to stop, interrupt or discard on this alone; QUIET\_NOTE when the wake is also about other runs. Why: is\_wake\_text recognises the marker; a kind of its own lets WakeLine say the right thing (DESIGN\_SPEC, agent)
- D10 · Extract and extend in one change (R4) → the silence clock's stamp became a parameterised \_stamp in the same change that adds the quiet clock. Why: the extraction is one function's parameters; the unchanged silence tests (test\_swarm\_out\_wake\_silent, all green) pin its behaviour, and the pipeline lands one commit (BUILD report · swarmai, agent)
- D11 · Heartbeat body test → test\_elastic\_round\_liveness checks at/every and allows last\_event\_at. Why: the hub is process-wide: whether a session in the test process published an event depends on test order; the field itself is tested in test\_hive\_last\_event with a fresh hub (BUILD report · swarmai, agent)
- D12 · The R2 finding that the watchdog stops checking a tool after a warm interrupt (session\_unit) → the threshold doc claims only the bound of healthy work; session\_unit's hang tier is left as it is. Why: the gap is pre-existing behaviour of the session lifecycle's watchdog, outside this change; the quiet wake added here is exactly what catches a session left in that state, so the fix here is that the doc states it truthfully. Changing the watchdog belongs in its own change with its own review (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Have the Hive report periodically during a long tool call (a progress tick every few minutes while a tool is open). Not taken: a tick while a tool is open is liveness, not progress: a wedged tool would keep the clock moving and never wake anyone, which is the case this exists for; the Hive's own tool watchdog already bounds a foreground tool at TOOL\_HANG\_HARD\_CEILING\_S, so the tool's start event plus a threshold above that bound tells a stuck session from a long tool without a tick
- A3 · Measure no-progress on the Host only: the time the Host first read the same activity\_seq / state. Not taken: activity\_seq moves only on a phase change, so a healthy turn that streams for hours keeps one value (fa724b74); the Host cannot see events at all
- A4 · Put last\_event\_at into the elastic state.json instead of heartbeat.json. Not taken: state.json is rewritten only when its state word changes, so a time in it would either go stale or force a rewrite on every event; heartbeat.json is rewritten every HEARTBEAT\_S while busy, exactly when the time matters
- A5 · A new module swarm\_out\_quiet with its own copy of the read clock. Not taken: the request asks to reuse swarm\_out\_silence's clock rules; one generic clock in that module used by both keeps the sleep/daemon-gap rules from drifting apart

Requirements analysis:

- missing\_edge (R2.1): a single long foreground tool call (a build, a test run, a sub-agent) publishes nothing between its start and its result. The tool start is an event, so the time stays at the start; the Hive's own tool watchdog force-ends any tool open longer than TOOL\_HANG\_HARD\_CEILING\_S (1 h) plus its interrupt grace and one read timeout, which publishes an error/turn end. QUIET\_AFTER\_S is therefore 75 minutes, above that bound, so healthy work bounded by the watchdog never trips it; a foreground Agent sub-agent's own frames are events too. → rewritten
- missing\_edge (R2.1): background state: a turn ended with background work (a background sub-agent or command). A background sub-agent's progress publishes background\_agents envelopes, which move the time; a background command publishes nothing, so a turn waiting more than 75 minutes on one is woken once to look (the text says background work may still be going). → confirmed
- missing\_edge (R2.4): one quiet episode must wake once, a later separate episode again: the fingerprint gains quiet=&lt;last\_event\_at&gt; only while quiet, so a new stall (a different last event) is a new change and one stall's fingerprint never moves. → rewritten
- missing\_edge (R1.5): an elastic heartbeat that stopped being rewritten (S3 writes failing) carries an old last\_event\_at; the Host takes the time only when the heartbeat is no older than two cadences plus END\_MARGIN\_S, else unknown (no wake; heartbeat\_lost handles a gone round). → rewritten
- missing\_edge (R2.1): Hive clock ahead of the Host: a last\_event\_at in the future gives no age, so no wake; clocks on EC2, AgentCore and the Host are NTP-synced, a skew of seconds against a 75-minute threshold. → confirmed
- missing\_edge (R2.1): a run both silent (unknown) and quiet cannot happen: quiet requires state running, silent requires unknown. A wake about silent and quiet runs together uses the general text with both notes. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 22/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 1/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 470bc23a3877: 7 pass, 0 fail, 0 not run
- test · swarmai @ 2e23178c1c7f: 14 pass, 0 fail, 1 not run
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
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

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
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_elastic\_round\_liveness.py, backend/tests/test\_hive\_last\_event.py, backend/tests/test\_streaming\_state\_contract.py, backend/tests/test\_swarm\_out\_live\_dashboard.py, backend/tests/test\_swarm\_out\_wake\_quiet.py, desktop/src/pages/chat/components/\_\_tests\_\_/WakeLine.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 backend-import-smoke --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 backend-problem-values --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 backend-security-scan --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 skills-lint --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 experts-lint --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 desktop-typecheck --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 desktop-contract-lint --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 desktop-build --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 version-check --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_25e23b059d09 backend-bvt --run run\_25e23b05 → pass (exit 0 on this run's worktree)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_25e23b05: all 21 reached walks not run, runtime unavailable: this Elastic Worker has no replay sandbox; an environment reason, not a failed walk
