# # Fix: the same lesson is written twice when a session also ran a pipeline run … · Audit through DELIVER

Delivered: # Fix: the same lesson is written twice when a session also ran a pipeline run (S7 vs S3) ## The problem (measured on the Host on 2026-11-30) A Hive returns a dispatched session's lessons to the Host. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 0m wall · 1h 0m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 7 not run · 11/11 findings closed (14 reported; within 10 lines of one file they count once) (8 test-closed, confirmed by review) · CF-09d74590: no mutation check (the defect shows only on a machine at UTC+9 or east; this Hive is UTC, so reverting it stays green here. The reported run in TZ=Australia/Sydney (and one in TZ=) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 992k comparable · 769k input · 223k output · 40.2M cache reads, not counted · 41.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which rows of the session are the run's work? → Assistant rows whose time lies between the run's run\_create and reflect\_complete event times, plus the assistant rows after them up to the next user row (the closing reply of that turn summarises the run). User rows are always kept. Why: Times come from the run's protected, checksummed event log and the transcript's own timestamps; no text is compared. The person's words during the run are what S7 alone knows (DESIGN\_SPEC, agent)
- D2 · What does S7 do with a run the session created that is still open? → The review covers only rows before the run's creation; reviewed\_to stays before its first row, so the next review after it closes decides: left to S3 when it reflected, reviewed when it ended without a report. Why: A Hive review fires during a decision wait; reviewing then and again from REFLECT is the duplication. Holding loses nothing: the rows stay after the watermark (DESIGN\_SPEC, agent)
- D3 · Which ended runs count as covered? → Only a run whose event log holds reflect\_complete (appended by reflect\_job only after s3\_run.enqueue\_report returned). Abandoned, failed, reflect\_exhausted, an unreadable or unverifiable log, or a contract naming another session: not covered, reviewed as before. Why: S7 gives a run's work away only when S3 provably took it; anything that cannot be read covers nothing (commit\_coverage precedent) (DESIGN\_SPEC, agent)
- D4 · How are the session's runs found? → Scan the protected audit area (state/pipeline\_agent\_audit/runs/\*): skip a run whose events.jsonl was last written before the watermark's time, read contract.json (no symlink, at most 1 MiB) and keep it when its session\_id is this session; never run.json. Why: run.json is agent-writable (DDD decision 33b8fa25); a run that overlaps rows after the watermark was written at or after it, so the mtime skip only avoids reading old contracts (DESIGN\_SPEC, agent)
- D5 · How are naive transcript times compared with the run's UTC times? → A naive created\_at is read as this machine's local time (datetime.timestamp on a naive value), an aware one as written; both become epoch seconds. A row whose time cannot be parsed is kept. Why: database/sqlite writes messages.created\_at with datetime.now().isoformat() (local, no zone); the run's at is UTC with an offset (DDD 2e18fa22, 643a19c0) (DESIGN\_SPEC, agent)
- D6 · Does the review model learn that rows are left out? → build\_prompt names the runs left out and says their reports record their lessons, so from the person's messages during them it records only what the person said. REVIEW\_VERSION goes to r18. Why: The record shows user rows with no reply between them; the note keeps the model from reconstructing the run's work from the person's messages. The deciding step stays deterministic (DESIGN\_SPEC, agent)
- D7 · What does the review return when an open run holds it at its first row? → status nothing\_new with the watermark unchanged and held\_by. Why: the worker moves the watermark only on reviewed; nothing was read (BUILD report · swarmai, agent)
- D8 · Does the context shown before a window (\_exchange\_before) see the run's rows? → no: the rows left out are removed from the transcript it reads. Why: otherwise the 'you replied' lead would carry the run's text back into the prompt (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Give S7's relations turn the run's REFLECT units as candidates so the review declares its own units \`same\` as them. Not taken: The decision would rest on a model's declaration and on the REFLECT units being visible: on a Hive no judge runs, so S3's units never reach the pool S7 is shown, and a review that fires while the run waits on a decision (hive\_records.on\_session\_job\_end) sees no report yet. The measured pairs are paraphrases a model is free to call new; the task asks for a deterministic decision from records.
- A3 · Leave S7 as it is and drop from hive\_lessons.collect the S7 units of a session that created an S3 run. Not taken: Hive-only, while local sessions have the same shape; it would also drop what S7 alone knows (the person's corrections, the work outside the run).
- A4 · Leave out only runs already closed with their report, and review an open run's rows as today. Not taken: On a Hive the session's review runs while its run waits on a host decision, so the run's work would be reviewed mid-run and again by REFLECT later: the measured duplicates would stay.

Requirements analysis:

- missing\_edge (R1.3): On a Hive, S7's job runs while a run waits on a host decision (hive\_records.on\_session\_job\_end with hive\_review.decision\_waits), so a review of a still-open run is a designed path, not a corner: leaving out only closed runs would keep the measured duplicates. The review therefore stops before an open run's first row; the next review after the run closes leaves its span to S3, or reviews it when the run ended without a report. → rewritten
- missing\_edge (R1.2): The agent's closing reply after the landing command, in the same turn, summarises the run's work and would be extracted again; the span therefore extends to the next user row after the reflect\_complete time. → rewritten
- missing\_edge (R1.1): Transcript rows carry naive local timestamps (database/sqlite datetime.now().isoformat()) while the run's contract and events carry aware UTC times; naive row times are read as this machine's local time before they are compared. → rewritten
- missing\_edge (R1.4): S4 (commit\_coverage) marks a commit made in a session as covered by S7; a commit made inside a run's span is now covered by the run's REFLECT report, written by the same agent with the whole context. The docstring is updated; nothing else changes at that door. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 11/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls
- correctness · review r2: read 100% of its prompt · 15/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 46d2363a0b60: 2 pass, 0 fail, 0 not run
- test · swarmai @ 86d519ae07b8: 6 pass, 0 fail, 7 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not_run
  - experts-lint: not_run
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
  - backend-bvt: pass
  - frontend-run-frontend-tests: not_run

## Feature checks

**swarmai**:
- – brain-hub-bvcc · \* [\*] not\_run: runtime unavailable
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_cdf\_s7\_run\_coverage.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_cdf\_s7\_run\_coverage.py -q --timeout=60 -p no:cacheprovider → pass (27 tests; 19 of 19 mutations caught; also green with TZ=Australia/Sydney (fixture zone-safe))
- perl -e 'alarm 200; exec @ARGV' .venv/bin/python -m pytest tests/test\_cdf\_s7\_review.py tests/test\_cdf\_v2\_sources\_s3.py tests/test\_hive\_lessons.py tests/test\_cdf\_s7\_run\_coverage.py -q --timeout=60 --ma → pass (90 tests: every existing s7\_review, s3\_run and hive\_lessons test plus the new ones)
- python scripts/smoke\_import.py → pass (759 modules import)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (no new HIGH findings)
- bash scripts/run\_bvt.sh → pass (1583 tests)
- python scripts/lint\_skills.py → not\_run (no skill changed; run through task\_checks after landing)
- python scripts/lint\_experts.py → not\_run (no expert changed; run through task\_checks after landing)
- npx tsc --noEmit → not\_run (backend-only change; run through task\_checks after landing)
- npm run lint:contract → not\_run (backend-only change; run through task\_checks after landing)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · python scripts/lint\_skills.py: no skill changed; run through task\_checks after landing
- swarmai · python scripts/lint\_experts.py: no expert changed; run through task\_checks after landing
- swarmai · npx tsc --noEmit: backend-only change; run through task\_checks after landing
- swarmai · npm run lint:contract: backend-only change; run through task\_checks after landing
- swarmai · npm run build: backend-only change; run through task\_checks after landing
- swarmai · bash scripts/sync-version.sh check: no version changed; run through task\_checks after landing
- swarmai · npx vitest run --reporter=verbose: backend-only change; run through task\_checks after landing

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ingestion/sources/run\_coverage.py
- swarmai: backend/tests/test\_cdf\_s7\_run\_coverage.py
