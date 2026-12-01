# # The elastic carrier's remaining S3 reads still run on the shared default exec… · Audit through DELIVER

Delivered: # The elastic carrier's remaining S3 reads still run on the shared default executor The question-read fix (landed: "Swarm Out: question reads finish under load…") measured that building a boto3 client. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 48m 28s wall · 48m 28s active · 22.7% budget |
| Quality | WARN | 1/1 verification · 2/6 findings closed (2 test-closed, confirmed by review) · 2 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 563k comparable · 434k input · 129k output · 27.1M cache reads, not counted · 27.7M billed · $11.47 book cost · host-session responses in the run window · 29.4% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which pool runs the results, checks, usage and diagnose-state reads? → elastic\_s3, widened from 4 to 6 threads. Why: It is the carrier's pool for round reads; a refresh starts at most ROUND\_READS\_AT\_ONCE (4) state reads and MAX\_CONCURRENT\_CHECKS (2) result checks, each check making one read at a time, so with 6 each has a thread and the round-end check before a request waits at most for the shortest of them (DESIGN\_SPEC, agent)
- D2 · What bounds each read? → RESULTS\_READ\_S = 120 s for one record pull (PULL\_TIMEOUT\_S's value), ROUND\_READ\_S = 30 s for one object (the client's 10 s connect + 20 s read, no retry), both from the read's start; ROUND\_READ\_QUEUE\_MAX\_S = 20 s for the wait for a thread (as QUESTIONS\_QUEUE\_MAX\_S). Why: The same bounds as before for the read itself; the queue no longer counts in them, and a read not started within 20 s is dropped and reported as the pull's timeout (hive\_silent) (DESIGN\_SPEC, agent)
- D3 · Where does the deadline-checked client live? → executors.Deadlined (moved from swarm\_out.\_Deadlined, the message given by the caller); swarm\_out uses it too. Why: Two modules need the same wrapper next to run\_started; one copy (R25) (DESIGN\_SPEC, agent)
- D4 · Which pool runs the diagnose CloudWatch read? → nav\_action. Why: A person-triggered read of up to LOG\_READ\_BUDGET\_S (60 s): the pool for actions of seconds to minutes, so it never holds a thread the refresh's round reads or the round-end checks need. Its budget already counts from its own start (DESIGN\_SPEC, agent)
- D5 · Does \_from\_round keep an outer bound on outputs and usage? → No: the carrier bounds each read from its start, as the question reads are bounded; the EC2 path keeps PULL\_TIMEOUT\_S unchanged. Why: An outer asyncio.wait\_for counts the wait for a thread, the defect being fixed; session resolution and client make stay as they are on elastic\_session / elastic\_s3, as for the question reads (DESIGN\_SPEC, agent)
- D6 · Run the s\_chat-brain-check quick check? → Not run. Why: The change touches none of its probe targets (useChatStreamingLifecycle, TabView, ChatPage, turnControls, services/chat) nor any module on the send or streaming path; its tests would answer no question about this change. MessageStore and the per-token path are untouched (BUILD report · swarmai, agent)
- D7 · Keep usage's ledger write (usage\_accounting.insert\_now) on the default executor? → Yes. Why: A local sqlite write, not an S3 read, as in the EC2 Hive's usage sync; its only bound was the outer wait\_for that is gone, so it waits for a thread but never fails for the wait. Measured: the S3 read finishes in 0.001 s, the write after it waits for the held executor (BUILD report · swarmai, agent)
- D8 · Cache the diagnose CloudWatch logs client too? → No. Why: Diagnose is a rare person-triggered read with its own 60 s budget from its start; only its pool was the defect named. A per-call logs client stays as it was (BUILD report · swarmai, agent)
- D9 · The plan put the diagnose log read on nav\_action; keep it? → No: its own elastic\_logs pool (2 threads) through run\_started with a queue bound. Why: Review: nav\_action is held for minutes by a job's Run now, so a diagnose would hang behind it and could block Run now (TEST report · swarmai, agent)
- D10 · How are record pulls kept from filling elastic\_s3 when callers outside the background checks start them? → A per-loop asyncio semaphore of ROUND\_PULLS\_AT\_ONCE (2) in \_round\_read, its wait counted in ROUND\_READ\_QUEUE\_MAX\_S. Why: Review: card refreshes and the delegate bot call fetch without MAX\_CONCURRENT\_CHECKS; the round-end check before every request waits on elastic\_s3 (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep asyncio.to\_thread and raise PULL\_TIMEOUT\_S, or enlarge the default executor. Not taken: The reads still wait behind unrelated work and still hold threads /health and the chat path need while they wait on S3; a wider bound only hides the queue (the rejected option of the question-read fix).
- A3 · Run the results pull on swarm\_out\_waits next to the question reads. Not taken: A pull runs up to minutes; on swarm\_out\_waits it would make the refresh's question reads (QUESTIONS\_QUEUE\_MAX\_S 20 s) fail for their wait. elastic\_s3 is the carrier's own pool for round reads, named by the task.
- A4 · Keep elastic\_s3 at 4 threads. Not taken: Two result pulls of tens of seconds would leave two threads for the refresh's four state reads, which are bounded by 4\*PROBE\_TIMEOUT\_S counted from submit: the rounds would show unknown/hive\_silent. Six threads give each read a refresh starts its own thread.
- A5 · Also move the result check's local steps (load, summarize, save, the usage ledger insert) off the default executor. Not taken: They are local file and sqlite work of milliseconds with no time bound: they never fail for a wait and never hold a thread on the network. The only wider pool, io, is on the chat path (prompt builder). Out of scope; the measurement shows them.

Requirements analysis:

- missing\_edge (R1.1, R2.1): The results pull is long (many S3 calls, entry files streamed to disk) and elastic\_s3 also serves the round-end check before every request to a round and the refresh's ROUND\_READS\_AT\_ONCE state reads. At most MAX\_CONCURRENT\_CHECKS result checks run at a time and each makes one read at a time, so elastic\_s3 is widened by that many threads, so a refresh's state reads never queue behind result pulls. → rewritten
- missing\_edge (R2.4): \_from\_round wraps car.outputs and car.usage in asyncio.wait\_for(PULL\_TIMEOUT\_S), which counts the wait for a thread. The carrier now bounds the read itself (from its start, the thread wait apart), as the question reads do; the outer bound that counts the queue is removed for these two calls. → rewritten
- missing\_edge (R1.2): usage's ledger insert (usage\_accounting.insert\_now) and the result check's other local steps (load, summarize, save) are local file/sqlite work of milliseconds with no time bound; they stay where they are (not S3 reads; the io pool is on the chat path). Only the S3 read moves. → rewritten
- missing\_edge (R2.2): The deadline-checking S3 client wrapper (\_Deadlined) lives privately in core/swarm\_out; the carrier needs the same, so it moves to core/executors next to run\_started and both use it. → rewritten
- missing\_edge (R1.5): Gate-0: the diagnose CloudWatch read (\_read\_logs, up to LOG\_READ\_BUDGET\_S = 60 s and a new logs client per call) also runs on the default executor through asyncio.to\_thread. It moves to nav\_action, the pool for person-triggered work of seconds to minutes, rather than elastic\_s3, so a diagnose never holds a thread the refresh's round reads and the round-end checks need; its budget already counts from its own start. → rewritten
- missing\_edge (R1.1): Gate-0 round 2: placement and the Hive panel probe (AgentCoreCarrier.offers, AgentCoreLocation.probe / open\_run) also resolve sessions and run \_readiness (get\_agent\_runtime) through asyncio.to\_thread. They are on the dispatch path, not on the Runs refresh or diagnose reads this run moves, so they are a separate follow-up change after this one lands. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 3/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 15/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ de143647c321: 5 pass, 0 fail, 0 not run
- test · swarmai @ 9cc6848e0f0a: 9 pass, 0 fail, 0 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_2a6d3c63/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_elastic\_round\_reads.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 backend-import-smoke --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 backend-problem-values --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 backend-security-scan --run run\_2a6d3c63 → pass (exit 0 on the run's worktree (first call failed: the new test's literal log group name read as a high-entropy string; the test now builds the name from LOG\_GROUP\_ROOT and the fixture ARN))
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 skills-lint --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 experts-lint --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 version-check --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_2a6d3c6356b4 backend-bvt --run run\_2a6d3c63 → pass (exit 0 on the run's worktree)
- .venv/bin/python -m pytest tests/test\_elastic\_round\_reads.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (11 tests, exit 0 on the current tree; red on the base (7 of the first 9 for the stated reasons))
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_2a6d3c63 → pass (35 walks pass, 0 fail)
