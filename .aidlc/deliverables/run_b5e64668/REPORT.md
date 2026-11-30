# # Implement: CDF gaps leave the DDD (plan A), parts P1-P5 and P7 · Audit through DELIVER

Delivered: # Implement: CDF gaps leave the DDD (plan A), parts P1-P5 and P7 The design is in this repository: \`docs/design/2026-11-30-cdf-gaps-out-of-ddd.md\` (r2). Read it whole first; it lists every writer and. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 52m wall · 1h 52m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/8 findings closed (2 test-closed, confirmed by review) · a requirement not covered by the design · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.6M comparable · 1.3M input · 370k output · 164.4M cache reads, not counted · 166.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where is the same-ToDo check made? → In the writer, right before create: a declared same naming an open CDF ToDo of the project, else an open CDF ToDo of the project with the same normalized title; the unit ends rejected already\_exists naming it. Why: The writer is the one place that sees data.db at create time; the judge stays free of data.db reads (DESIGN\_SPEC, agent)
- D2 · How is a ToDo the gate refuses told apart from an infrastructure failure? → The writer runs ToDoManager.gate\_ai\_detected itself first (synchronous); its ValueError is the terminal todo\_refused; any exception from the bridged create is infrastructure. Why: create raises ValueError for other reasons too (no workspace config), which must be retried, not refused (DESIGN\_SPEC, agent)
- D3 · How long may the bridged create wait? → 60 seconds, then the future is cancelled and the unit retried; a create that still completed is found by its source on the retry. Why: A timeout guards only a genuine hang; idempotency comes from the source lookup, not from the timeout (DESIGN\_SPEC, agent)
- D4 · How are legacy gap closes in a judged decision (override\_closes) treated after deploy? → Ignored: every declared override retires as overridden. Why: The machinery is deleted; such decisions are written and applied within seconds, so only a stale retry can carry one (DESIGN\_SPEC, agent)
- D5 · Which S3 vs S7 todo is kept when one Hive session's two say the same? → hive\_lessons.ingest queues a session's S3 todos before its S7 todos, so the writer's same-title check keeps the S3 one. Why: The design's P2 note; the Host reconciles the concurrent S7/S3 dedup change at landing (DESIGN\_SPEC, agent)
- D1 · How is the TODO plan journaled, given ingestion\_writes.op\_kind has a CHECK constraint? → op\_kind ingestion\_unit, target\_path TODO, the spec in tree\_manifest.todo; done records anchors\_present todo:&lt;id&gt;. Why: a new op\_kind needs a table rebuild on every install (BUILD report · swarmai, agent)
- D2 · How do CDF worker threads reach the async ToDo manager? → core/ingestion/main\_loop: run\_coroutine\_threadsafe onto the daemon loop recorded at WorkerHandle.start, with a timeout; no loop is an environment failure, retried. Why: asyncio.run in a thread leaks DB pools keyed per event loop (BUILD report · swarmai, agent)
- D3 · Where is a todo deduplicated? → in the writer, by source key then by normalized title among open cdf ToDos of the project; a duplicate is rejected already\_exists. Why: the writer is the one place every source passes; S3 is kept over S7 by queuing S7 todos last (BUILD report · swarmai, agent)
- D4 · What does a host S7 answer's todo become? → recorded invalid todo\_not\_on\_host. Why: the design gives todo to worker Hives only; the person is there on the host (BUILD report · swarmai, agent)
- D5 · What status does a ticked entry get? → done. Why: with gaps gone there is no closed gap to tell apart (BUILD report · swarmai, agent)
- D6 · Extract and extend in separate commits? → one landed commit; the two extract steps are saved as patches in the run's outputs and noted in design section 9. Why: the run worktree refuses manual commits: land makes one commit (BUILD report · swarmai, agent)
- D1 · Fix the integration finding (CDF ToDos counted as brain additions and in the used rate) and the residual credential paths of the ToDo manager now or later? → now, in TEST, with one incremental review. Why: the first comes from this change's new journal row shape; the second makes the gate's documented redaction true on every write (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A new op\_kind 'ingestion\_todo' in ingestion\_writes for the TODO plan. Not taken: ingestion\_writes.op\_kind has a CHECK constraint; adding a value needs a table rebuild migration with backup for a store holding irreplaceable history, for no reader benefit.
- A3 · Create the ToDo with asyncio.run inside the CDF thread. Not taken: database pools are keyed per (db file, event loop): every call would leak a new pool and its connections; the design requires the main loop.
- A4 · withdraw\_many as one journal row holding every withdrawn entry. Not taken: withdrawn.records, brain\_changes, the Brain page and restore all read one entry per user\_redact row; one row per entry keeps every reader and restore unchanged.

Requirements analysis:

- missing\_edge (R1.3): A pending inbox payload of kind gap would fail SOURCE\_UNIT validation, retry and become poison after deploy. → rewritten
- missing\_edge (R3.1): Runs created before the change still send a gaps section and closes on events; prepare must keep the rest of the report. → rewritten
- missing\_edge (R2.3, R2.5): A create that times out on the main loop may still complete later; the retry must find it by source instead of creating a second ToDo. → rewritten
- missing\_edge (R2.1): ingestion\_writes.op\_kind has a CHECK constraint; a new op\_kind would need a table rebuild, so the TODO plan is an ingestion\_unit plan with a TODO target and the ToDo data in tree\_manifest. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 16% of its prompt · 24/30 tool calls
- correctness · review r1: read 23% of its prompt · 43/30 tool calls · stopped at the cap
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ b1756e81157a: 7 pass, 0 fail, 0 not run
- test · swarmai @ db1634e33313: 12 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-10-30-cdf-gap-lifecycle.md, docs/design/2026-11-30-cdf-gaps-out-of-ddd.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/pipeline\_v1\_rig.py, backend/tests/test\_backend\_fixed\_text\_english.py, backend/tests/test\_brain\_driven.py, backend/tests/test\_brain\_eval.py, backend/tests/test\_brain\_knowledge.py, backend/tests/test\_cdf\_contracts\_v2.py, backend/tests/test\_cdf\_extraction\_at\_task\_end.py, backend/tests/test\_cdf\_extraction\_standard.py, backend/tests/test\_cdf\_extraction\_structure.py


TEST · swarmai:
- cd backend &amp;&amp; .venv/bin/python -m pytest tests/test\_cdf\_todo\_contract.py tests/test\_cdf\_todo\_writer.py tests/test\_cdf\_todo\_sources.py tests/test\_cdf\_gaps\_removed.py tests/test\_governed\_edit\_withdraw\_m → pass (275 tests: the section 6 set, the ToDo manager and its callers, the readers of the write journal)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- cd desktop &amp;&amp; npx tsc --noEmit → pass (run on this tree's desktop/ (no desktop file changed after the run))
- cd desktop &amp;&amp; npm run lint:contract → pass (run on this tree's desktop/ (no desktop file changed after the run))
- cd desktop &amp;&amp; npm run build → pass (run on this tree's desktop/ (no desktop file changed after the run))
- bash scripts/sync-version.sh check → pass
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b5e64668: environment: all 17 reached walks not run on this Hive (the pinned Chromium cannot load libnspr4/libnss3; the replay IMDS network rule is not active)
