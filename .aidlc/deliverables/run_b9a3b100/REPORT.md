# # Swarm Out shows a stack of "could not read the questions" warnings when nothi… · Audit through DELIVER

Delivered: # Swarm Out shows a stack of "could not read the questions" warnings when nothing is wrong ## Evidence (owner's Mac, 2026-12-01 14:11) - The Runs tab showed six orange lines at once: \`Can't read Hive. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 49m wall · 1h 49m active · 51.5% budget |
| Quality | WARN | 1/1 verification · 4/6 findings closed (9 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · 2 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 668k comparable · 512k input · 156k output · 31.4M cache reads, not counted · 32.0M billed · $13.49 book cost · host-session responses in the run window · 34.9% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 1 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which pool runs the question reads? → A new 'swarm\_out\_waits' pool of 4 threads, not 'elastic\_s3'. Why: elastic\_s3 guards the round-end check before every request to a round; a refresh's reads (one per Hive plus up to ROUND\_READS\_AT\_ONCE rounds) must not queue ahead of it. 4 matches ROUND\_READS\_AT\_ONCE (DESIGN\_SPEC, agent)
- D2 · How long may a read wait for a thread? → QUESTIONS\_QUEUE\_MAX\_S = 20 s, then a read that has not started is cancelled and reported as a failure. Why: The wait is within the own pool only (self-inflicted), so it is normally under one read; a bound keeps a refresh from hanging if the pool's threads are stuck (DESIGN\_SPEC, agent)
- D3 · How is a cached client kept from outliving an account change? → Key = (account row id, auth method, account id, sha256 of auth\_config, connected SwarmAI account id, region, purpose); entries resolved again after SESSION\_CACHE\_S (900 s). Why: Any change of credentials or of the connected account is a new key, so hive.accounts.session\_for runs and its refusals still apply; the TTL matches the elastic carrier's session cache (DESIGN\_SPEC, agent)
- D4 · Which errors are debounced? → Only question and decision read failures (exceptions and timeouts); account errors (SwarmOutError) and other errors stay shown at once. Why: An account error is a configuration fact, not a slow poll (U2) (DESIGN\_SPEC, agent)
- D5 · What does the combined line look like on the wire? → 'could not read the questions of: Hive a; Hive b; elastic's run so\_x' (and the same for decisions), errors stays list\[str\]. Why: The only reader is the desktop's errorLabel, which translates it; Hive names cannot contain ';' (NAME\_RE), so the list splits safely (DESIGN\_SPEC, agent)
- D6 · Do the read clients get timeouts? → The 'read' purpose client gets connect\_timeout 5 s, read\_timeout QUESTIONS\_TIMEOUT\_S and 3 standard attempts; 'manage' keeps botocore's defaults. Why: A read that timed out keeps its thread; without client timeouts it could hold a pool thread for minutes. Answer writes keep their present retry behaviour (DESIGN\_SPEC, agent)
- D7 · Run the s\_chat-brain-check quick check? → Not run. Why: The change touches none of its probe targets (useChatStreamingLifecycle, TabView, ChatPage, turnControls, services/chat) nor any chat-path backend module; its tests would answer no question about this change (BUILD report · swarmai, agent)
- D8 · The task said carrier.bridge builds a new client per call; does it? → No change to the client cache there. Why: AgentCoreCarrier.\_s3 already keeps one client per (location, purpose, region) and boto3 session (cached SESSION\_CACHE\_S); only its resolution ran on the default executor, now moved to aws\_account / elastic\_s3 (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Raise QUESTIONS\_TIMEOUT\_S (e.g. 30 s) and keep everything else. Not taken: Hides the cause (a 21-33 s client build under GIL contention and a queue on the shared pool) and makes each refresh up to 30 s slower; AGENT/SOUL P4: a wider timeout is not a fix.
- A3 · Debounce only the warning in the desktop (hide the first error per string). Not taken: Leaves every read timing out under load (the Runs tab's Waiting-for-you really is incomplete then) and keeps the default executor contention; the person's view would still lose real questions.

Requirements analysis:

- missing\_edge (R3.2): A cached client could keep reading through an account that was disconnected or switched. The cache key holds the account row's id, auth method, account id, a hash of its credentials and the connected SwarmAI account, and entries are resolved again after a TTL equal to the elastic carrier's SESSION\_CACHE\_S. → rewritten
- missing\_edge (R2.2): A read that times out keeps its thread; the read clients get connect/read timeouts and bounded retries, so a stuck read cannot hold the pool for minutes. The thread wait has its own bound, after which a read that has not started is cancelled. → rewritten
- missing\_edge (R4.1): Account errors (another account, not connected) are configuration facts, not slow polls; they stay shown at once. Only read failures (exceptions, timeouts) of questions and decisions are counted per source. → rewritten
- missing\_edge (R4.2): Decision-list failures get the same rule and their own one line, since their message differs (pipeline decisions). → rewritten
- missing\_edge (R2.4): Gate-0: the same refresh reads each elastic round's state (car.state: the ended check's local marker, the S3 state.json) partly on the default executor under a 20 s bound; those reads move to the carrier's own elastic\_s3 pool and the session resolution to the aws\_account pool. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/26 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 37f8a1feecdb: 6 pass, 0 fail, 0 not run
- test · swarmai @ 59b15200203c: 13 pass, 0 fail, 0 not run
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
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_b9a3b100/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/conftest.py, backend/tests/test\_swarm\_out\_hive\_decisions.py, backend/tests/test\_swarm\_out\_live\_dashboard.py, backend/tests/test\_swarm\_out\_question\_reads.py, desktop/src/components/swarm-out/SwarmOutDashboard.test.tsx, desktop/src/components/swarm-out/swarmOutI18n.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 backend-import-smoke --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 backend-problem-values --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 backend-security-scan --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 skills-lint --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 experts-lint --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 desktop-typecheck --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 desktop-contract-lint --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 desktop-build --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 version-check --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b9a3b100e631 backend-bvt --run run\_b9a3b100 → pass (exit 0 on the run's worktree)
- 3 more in run_audit.json
