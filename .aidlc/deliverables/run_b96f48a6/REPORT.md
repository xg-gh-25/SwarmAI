# Implement part P1 of the design \`docs/design/2026-12-02-correction-loop-gaps.md… · Audit through DELIVER

Delivered: Implement part P1 of the design \`docs/design/2026-12-02-correction-loop-gaps.md\` in the swarmai repo (read the whole design first; § 1, § 2, § 4's measure and § 5 are yours). P1 is: 1. The repeat meas. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 46m 7s wall · 46m 7s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 7/13 findings closed (19 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) · CF-628724be: no mutation check (the guard is a broadened except clause around a side output of the CDF health pass; forcing it needs the whole pass (judge, stores, reading), which the P1 tests) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 790k input · 211k output · 41.4M cache reads, not counted · 42.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Since when are a class's conversations counted when no change was ever recorded for it? → since the start of the four-week window the headline uses. Why: counting since the start of the record would open items for classes that stopped growing long ago; the design names only 'since the last change' (DESIGN\_SPEC, agent)
- D2 · What time bounds 'new conversations after a change'? → the time the change was recorded; the change date bounds the before/after measure (start of that local day, as accepted\_outcomes does). Why: counting from the start of the change day would let the conversations that opened the item reopen it at once (DESIGN\_SPEC, agent)
- D3 · What is the repeating session's spawn when no spawn time is recorded? → its first registered input (session\_inputs), stated as an upper bound. Why: a respawn rebuilds the prompt; the first input is the earliest the prompt can have been built, so a zero count proves zero (DESIGN\_SPEC, agent)
- D4 · Which copy of a (session, title) correction is kept? → the first recorded. Why: a second review of the same session re-records the same correction; the first is the original record (DESIGN\_SPEC, agent)
- D5 · Where does an anchor outside EVOLUTION (a project DDD entry) count? → under 'no class'. Why: the class view is keyed on EVOLUTION classes (DESIGN\_SPEC, agent)
- D6 · Where does the class view live? → a new module core/ingestion/repeat\_classes.py instead of cognition\_level.py. Why: cognition\_level.level() feeds a strict API model and runs on every tab open; the class view is north-star detail only (BUILD report · swarmai, agent)
- D7 · What are the north star measures keys? → known\_class\_rate, known\_class\_corrections, known\_class\_weeks replace repeat\_rate and corrections. Why: the measures carry the headline's readings; no UI reads the old keys (BUILD report · swarmai, agent)
- D8 · How are recorded corrections kept from steering the agent that handles the item? → fenced JSON data, and the body only of a correction CDF's provenance store records as user, measured or inferred; others by title. Why: a deterministic trust boundary from the record the UNTRUSTED fence already reads; no unit is cut (R23) (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Compute the class view and growing classes inside cognition\_level.level() and return them in its result. Not taken: the CognitionLevel API model forbids extra keys and level() runs on every Needs You tab open; the class view and the open-tab measure are detail for the north star only.
- A3 · Let attention\_authority.collect compute growing classes live on every read. Not taken: collect() is called on every Needs You read and must stay cheap; the design says the health pass opens the item, and collect stays a read-only aggregator of what sources recorded.

Requirements analysis:

- missing\_edge (R4.1): a class with no recorded change: since when are conversations counted? The design names only 'since the last change'. Counting since the beginning of the record would open items for classes that stopped growing months ago. → rewritten
- missing\_edge (R7.1): no spawn time is recorded per session; the session's first registered input is the earliest the prompt could have been built, so the count is an upper bound (a respawn rebuilds the prompt). → rewritten
- missing\_edge (R3.1): an anchor in a project DDD (a correction rerouted before 2026-11-24) is not an EVOLUTION class; it is counted under 'no class' with the unknown ones. → rewritten
- missing\_edge (R2.1): the cognition-level API model forbids extra keys, so the class view and the section 4 count are computed beside level(), not inside it; the four-week share is summed from level()'s weeks. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r1: read 100% of its prompt · 11/27 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2e79308ea50f: 4 pass, 0 fail, 0 not run
- test · swarmai @ 1c5ff973d91e: 11 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/Memory-Management-Design.md
- changed paths the targets ignore: backend/tests/test\_background\_credentials.py, backend/tests/test\_cdf\_review\_corrections.py, backend/tests/test\_correction\_loop\_p1.py, backend/tests/test\_job\_structured\_answers.py, backend/tests/test\_jobs.py, backend/tests/test\_memory\_health.py, backend/tests/test\_north\_star.py, backend/tests/test\_skill\_proposer.py


TEST · swarmai:
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_b96f48a64851/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_correction\_loop\_p1.py -q --timeout=60 -p no:cacheprovider -x → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_b96f48a64851/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_attention\_authority.py tests/test\_north\_star.py tests/test\_cdf\_review\_corrections.py → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 backend-import-smoke --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 backend-problem-values --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 backend-security-scan --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 skills-lint --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 experts-lint --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 version-check --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 backend-bvt --run run\_b96f48a6 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b96f48a64851 lint-terms-diff --run run\_b96f48a6 → pass
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b96f48a6: runtime unavailable on this Hive: the replay sandbox's metadata-service network rule (swarmai-replay-imds.service) is not active, so all 21 reached walks were recorded not\_run; the change has no desktop file
