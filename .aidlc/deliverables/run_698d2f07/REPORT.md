# Rebuild the Needs You Cognition flow tab as the approved mock's four stacked zo… · Audit through DELIVER

Delivered: Rebuild the Needs You Cognition flow tab as the approved mock's four stacked zones, add a per-source learned series, Brain list, entry IDs, window-free scoped lists and can\_redact for every written un. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 57m 27s wall · 57m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 7/8 findings closed (9 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) · CF-5ca0e04c: no mutation check (new end-to-end coverage of existing route and governed\_edit behaviour that this run does not change; the run's own rule on this path (\_own\_document) is mutation) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 810k input · 232k output · 46.4M cache reads, not counted · 47.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Where does an entry's visible ID come from? → Parsed from .context/EVOLUTION.md: the ### C&lt;n&gt;/K&lt;n&gt; heading of the block whose own cand marker names the unit, a fold line's number for a unit folded into a class, the class's \*\*Holds:\*\* list; for a withdrawn entry, from the original text in its withdrawal record. Cached by the file's mtime and size. Why: The number exists only in the rendered file; the writer's own regexes (\_FOLD\_LINE, \_HOLDS\_LISTS) define the shapes, so they are reused rather than re-specified (DESIGN\_SPEC, agent)
- D2 · Which units get can\_redact? → Every unit in state written with a target path (the done write's target\_path, else the destination path), except a Knowledge/General Brain reference written as its own per-unit document (withdraw refuses a whole document) and an entry already withdrawn or overridden (withdrawn\_as set). Why: Owner decision: all stores; a button that can only fail, or that targets an entry no longer in its file, is not offered (DESIGN\_SPEC, agent)
- D3 · Does a withdrawal lower the flow counts? → No: learned / landed counts stay what CDF learned in the window; the row shows withdrawn and every ingestion query is refetched. Why: The counts describe the flow; subtracting a later verdict would break the series-sums-to-total identity and change the How it works numbers (DESIGN\_SPEC, agent)
- D4 · How is the window-free scoped list bounded? → window=all is accepted by /units only together with a scope (path, path\_prefix, place, store or project); without one the route answers 422. Why: An unscoped all-time list would count the whole store on every page (DESIGN\_SPEC, agent)
- D5 · How are sources grouped in the bars? → S4, S6, S7, S3, S1 each their own colour; S0, S2, S5 and anything else as other; legend in that fixed order with totals, zero sources left out. Why: The mock and task name these groups; a fixed order keeps colours stable across windows (DESIGN\_SPEC, agent)
- D6 · What do the minor counts show? → reinforced, already known (steps.known), not kept (totals.not\_kept minus already known), moved out of every-turn files. Why: Today's row labels totals.not\_kept as 'already known'; the mock separates the two (DESIGN\_SPEC, agent)
- D7 · How expensive may the withdrawal lookup be per page? → removed\_entries scans the finished withdrawals once per request but parses original texts only for the page's units. Why: Measured: parsing every withdrawal's text tripled the page time (19 to 57 ms at 2,000 withdrawals); restricted, 31 ms (BUILD report · swarmai, agent)
- D8 · Minor counts in the verdict → captured is no longer shown (the mock leaves it out); already known now shows steps.known and not kept the rest. Why: the old row labelled the whole not-kept total as already known (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Store the visible ID in ingestion.db at write time (a new column filled by the writer) and read it in SQL. Not taken: Changes how CDF writes (out of scope), needs a migration and a backfill, and still misses IDs given by hand-merged class entries; the file is the authority for the number.
- A3 · Fetch the entry IDs and the withdraw anchor per row from the item-detail endpoint when a row is hovered or opened. Not taken: Hover-Withdraw and ID search need the anchor and ID on the list row; one detail request per row multiplies reads and leaves search unable to match IDs.

Requirements analysis:

- missing\_edge (R5.1): A Knowledge or General Brain reference note written as its own document is one whole unit; governed\_edit.withdraw refuses it (WholeDocument), so a button there would always fail. → rewritten
- missing\_edge (R3.4, R3.5): A window-free list without a scope would count the whole store on every page. → rewritten
- missing\_edge (R4.1): The C-number is not stored in ingestion.db; it exists only in the rendered EVOLUTION.md heading or fold line, and in a withdrawal's original text, so it is read from there by the unit's cand marker. → rewritten
- missing\_edge (R1.2): Today's minor counts label totals.not\_kept as 'already known'; the redesign shows already known (steps.known) and not kept (the rest) separately. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 12/27 tool calls
- correctness · review r1: read 100% of its prompt · 19/27 tool calls
- security · review r2: read 100% of its prompt · 13/25 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 13/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2bdb2b561d4f: 9 pass, 0 fail, 0 not run
- test · swarmai @ 181c60e8224b: 13 pass, 0 fail, 2 not run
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
  - frontend-run-frontend-tests: not_run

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
- changed paths the targets ignore: backend/tests/test\_cdf\_flow\_redesign.py, desktop/src/components/layout/CognitiveDistillationFlow.test.tsx


TEST · swarmai:
- python scripts/smoke\_import.py → pass (749 modules import)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- python scripts/lint\_skills.py → pass (clean)
- python scripts/lint\_experts.py → pass (clean)
- npx tsc --noEmit → pass (clean)
- npm run lint:contract → pass (no hardcoded UI text)
- npm run build → pass (main chunk 3,809 kB under the 3,832 kB cap)
- bash scripts/sync-version.sh check → pass (versions match)
- bash scripts/run\_bvt.sh → pass (1583 passed)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx vitest run --reporter=dot: the full suite ran twice in this task (red: two design-system ratchet violations; then green: 491 files, 5364 tests); since then only CdfUnitFeed's outcome group changed, covered below by its own tests and both ratchets. It runs again as the recorded task check on the landed commit.
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_698d2f07: environment: replayed on this tree (code\_tree 181c60e8), all 16 reached walks not run, runtime unavailable (the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so; the replay IMDS network rule is not active on this Hive). No Feature Map walk owns the Cognition flow tab.

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ingestion/entry\_ids.py
- swarmai: backend/tests/test\_cdf\_flow\_redesign.py
