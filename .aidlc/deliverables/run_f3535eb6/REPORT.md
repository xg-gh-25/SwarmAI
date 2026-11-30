# # Tighten CDF extraction volume from S4 (code\_change) and S6 (external / Hive r… · Audit through DELIVER

Delivered: # Tighten CDF extraction volume from S4 (code\_change) and S6 (external / Hive run lessons) ## Problem (measured on the owner's machine, 2026-11-30, read-only from \~/.swarm-ai/ingestion.db) The SwarmAI. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 26m 5s wall · 26m 5s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 6 not run · 4/4 findings closed (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 481k comparable · 372k input · 109k output · 20.4M cache reads, not counted · 20.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+6 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which reflog entries show a commit was made on this machine? → An entry whose action is commit (incl. amend, initial, merge) or a rebase step (pick, reword, edit, squash, fixup), matched on the new id of the entry; pull, fetch, merge fast-forward, reset, checkout and cherry-pick do not. Why: pull --rebase of a session's own commits rewrites them with rebase pick entries; without them a session's rebased commits would be re-extracted. A cherry-pick copies another commit's text (DESIGN\_SPEC, agent)
- D2 · Does a session landing stamp alone cover a commit? → No: the commit must also carry the Swarm attribution trailer. Why: A landing can bring fetched commits; the trailer says a SwarmAI session wrote the commit (DESIGN\_SPEC, agent)
- D3 · Where does the S3 run report read the standard? → In the knowledge\_standard field of pipeline-v1 events, named by one clause in the DELIVER card. Why: The DELIVER card is at its 5,000-character limit; events is what the card already tells the agent to read for anchors and the event rule (DESIGN\_SPEC, agent)
- D4 · What happens when git cannot be read? → No commit is covered; S4 extracts as before. Why: Failing toward extraction keeps today's behaviour; a wrong skip would lose knowledge silently (DESIGN\_SPEC, agent)
- D5 · Should commits a session covers still leave an audit trace? → Yes: one no\_unit extraction attempt names them with their reason (session / hive / run). Why: The CDF audit then shows why a commit produced no unit, without any model call (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Skip every commit that carries the Swarm attribution trailer. Not taken: A collaborator's commit pulled from a shared repository carries the same trailer but was reviewed into another person's Brain; the earlier S4 trust decision rejected trailer-alone for the same reason. A Hive landing commit also needs its own rule (its lessons return only for a Project Agent dispatch).
- A3 · Record each session's commit ids at commit time (a hook writing a per-session commit ledger) and skip what the ledger names. Not taken: Adds a new write path on the Bash tool path of every session (a hot path) and a new store, for information git's reflog and the landing stamp already hold.
- A4 · Keep S4 as is and lower its volume with a cap per commit or a post-extraction dedup pass. Not taken: Owner rule: no caps, no budgets, no review layer; volume must fall because extraction asks for less.

Requirements analysis:

- missing\_edge (R1.1): A commit pulled from a collaborator also carries the Swarm trailer, but was reviewed in another person's Brain; trailer alone would drop it (the earlier S4 trust decision rejected trailer-alone for the same reason). Coverage also needs this repository's reflog to show local creation. → rewritten
- missing\_edge (R1.2): A session worktree's branch reflog is deleted when the worktree is removed; the landing stamp on the destination branch is the remaining record. → rewritten
- missing\_edge (R1.3): A Hive landing squashes the whole Hive run; its lessons return through S6 only for a Project Agent dispatch. → rewritten
- missing\_edge (R2.3): S3's run report is written by the agent from the DELIVER card, which is at its 5,000-character limit, so the standard travels in the events output the card already makes the agent read. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 395d9ce71996: 5 pass, 0 fail, 0 not run
- test · swarmai @ 73e67f1d7f1a: 7 pass, 0 fail, 6 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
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
- changed paths the targets ignore: backend/tests/test\_cdf\_s4\_s6\_extraction\_volume.py


TEST · swarmai:
- python -m pytest tests/test\_cdf\_s4\_s6\_extraction\_volume.py tests/test\_cdf\_v2\_sources\_s4.py tests/test\_cdf\_v2\_sources\_s6.py tests/test\_ddd\_refresh.py tests/test\_cdf\_extraction\_standard.py tests/test\_cd → pass (171 tests: the change's tests and the existing tests of the touched CDF sources and standard)
- bash scripts/run\_bvt.sh → pass (1583 tests of the BVT manifest, exit 0)
- python scripts/smoke\_import.py → pass (every module imports)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (exit 0)
- python scripts/lint\_skills.py → pass (DELIVER card within its 5,000-character limit)
- python scripts/lint\_experts.py → pass (exit 0)
- npx tsc --noEmit → not\_run (no desktop file changed)
- npm run lint:contract → not\_run (no desktop file changed)
- npm run build → not\_run (no desktop file changed)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · bash scripts/sync-version.sh check: no version file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed
- swarmai · $SWARM\_BACKEND\_BIN py -m scripts.feature\_map replay --affected --run run\_f3535eb6: environment: all 16 reached walks not\_run, runtime unavailable on this Hive (the pinned Chromium cannot load libnspr4/libnss3; the replay IMDS network rule is not active); no UI code changed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ingestion/sources/commit\_coverage.py
- swarmai: backend/tests/test\_cdf\_s4\_s6\_extraction\_volume.py
