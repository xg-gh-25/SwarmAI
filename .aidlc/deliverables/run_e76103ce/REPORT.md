# Add core/ship\_ledger.py (landings from the reflog with owners, an atomic per-re… · Audit through DELIVER

Delivered: Add core/ship\_ledger.py (landings from the reflog with owners, an atomic per-repo ledger and its update API, owners\_of\_range and steward\_for), call its refresh from the Swarm Out refresh loop on a ded. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 43m 15s wall · 43m 15s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/8 findings closed (9 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 755k comparable · 548k input · 207k output · 34.7M cache reads, not counted · 35.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · What does owner.session hold? → the 12-hex session key (core.app\_session\_id.session\_key) for every kind; dispatch and run owners' full ids are hashed. Why: a stamp carries only the key, so one comparable form across kinds; consumers map a live session id to its key with the same function (DESIGN\_SPEC, agent)
- D2 · Where does the reflog's old id come from? → the raw reflog line of the files backend (old new ident ts tz TAB msg); the previous entry's new only when the repo uses reftable. Why: the DDD pitfall 7808f290: reflog expiry changes which entry comes before; the raw line names the old id exactly (DESIGN\_SPEC, agent)
- D3 · How is a refresh kept cheap on a long reflog? → a per-branch cursor {old,new,at} of the newest processed entry; only entries after it are resolved with git (one git log per new landing); unchanged ledgers are not rewritten. Why: the reflog parse is local text; git calls scale with new landings only (DESIGN\_SPEC, agent)
- D4 · What is a landing's id? → l\_ + 16 hex of sha256(branch, old, new, at). Why: stable across refreshes (reflog selectors shift), unique per move (DESIGN\_SPEC, agent)
- D5 · Which repos and branch does the loop refresh? → every binding with a worktree that is a main checkout (.git directory), its delivery\_contract.branch; deduplicated by real path. Why: the binding names the branch landings go to; generic for every Brain (DESIGN\_SPEC, agent)
- D6 · What does record\_ci do to landing states? → it records the CI result per sha; with state shipped it marks every contained landing that is not held shipped; other states change no landing (part C attributes reds with owners\_of\_range + set\_state). Why: §4.2: success ships every landing the sha contains; attribution of a red belongs to part C (DESIGN\_SPEC, agent)
- D7 · What does count do? → count(repo, landing\_id, kind, add=1) adds add (0 reads) and returns the new value. Why: the counters are bounded by callers (part C/D); one call increments and reads atomically under the lock (DESIGN\_SPEC, agent)
- D8 · Prewarmed sessions → a prewarm unit's env gets no GIT\_REFLOG\_ACTION (as SWARM\_APP\_SESSION\_ID today); its direct commits are outside landings. Why: its env is fixed at spawn under a temporary id that adoption does not change; stamping it would name the wrong session. Outside landings ship with the prefix and their reds go to the steward (DESIGN\_SPEC, agent)
- D9 · Repo key → the normalized origin URL (task\_repos.\_origin\_key + \_split: host/owner/name) as a readable slug plus 8 hex of its sha256; no or unparsable origin: local-&lt;dir&gt;-&lt;8 hex of the real path&gt;. Why: the same normalization Hive repos are keyed by; the hash suffix keeps two slugs that sanitize alike apart (DESIGN\_SPEC, agent)
- D11 · Set GIT\_REFLOG\_ACTION=swarm-commit for every agent session's environment (task item 3, T6)? → No. The ledger reads the swarm-commit stamp (session\_landings.commit\_action/\_COMMIT, tested), but no session sets it for its whole shell; direct commits stay outside landings. Why: Observed on git 2.50: git uses GIT\_REFLOG\_ACTION for every ref it moves. With it set, \`git checkout -\` / \`git switch -\` fail (checkout no longer writes \`checkout: moving from\`), \`git fetch\`/\`pull\` write it instead of \`fetch\` (core/task\_repos.\_pulled\_upstream reads that word), and commits/rebase picks lose the \`commit\`/\`rebase (pick)\` words core/ingestion/sources/commit\_coverage.\_MADE\_HERE reads. A product-wide regression for every user, against 4 of 118 moves attributed; a stamp scoped to git commit alone is a later change. Design §4.1 and its changelog say so (r4) (BUILD report · swarmai, agent)
- D12 · Landing id → l\_ + 16 hex of sha256(branch, old, new, at, reflog message). Why: a reset away and back within one second is two entries with the same old/new/at (BUILD report · swarmai, agent)
- D13 · A ledger file of a newer schema version → left untouched and refused (LedgerError); only an unparsable or non-ledger file is set aside. Why: it holds CI results, holds and counters the reflog cannot give back; an older daemon must not overwrite a newer one's (BUILD report · swarmai, agent)
- D14 · Steady-state cost with thousands of unpushed landings → the cursor records origin's tip; when it has not moved, only new landings are checked against it. Why: measured 145 ms -&gt; 73 ms per pass on 3000 landings (BUILD report · swarmai, agent)
- D15 · asyncio.to\_thread (task text) or a dedicated pool → executors pool ship\_ledger (1 thread). Why: to\_thread is the default pool /health and chat scheduling wait on (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Extend core/session\_landings (it already reads reflog stamps) to also produce ship landings. Not taken: session\_landings answers one session's landings for its cards, with a per-call deadline and display caps; the ledger needs every entry of a branch, all owner kinds, a persisted writer and an update API. Mixing them couples a chat-path display reader to a daemon writer
- A3 · Record landings at land time (a hook in session\_worktree land / run land / return-land) instead of reading the reflog. Not taken: design §4.1 and §10: landings made while the daemon is down, Kiro merges and terminal commits are missed, and pipeline-v1 runs in the agent's process; the reflog already holds every move
- A4 · Run refresh with asyncio.to\_thread as the task text says. Not taken: to\_thread uses the default pool that /health and chat scheduling wait on (core/executors module doc); a dedicated pool keeps a first build of a long reflog off it

Requirements analysis:

- missing\_edge (R1.2): Hive landings stamp swarm-land hive/&lt;id&gt;, which \_STAMP (session/ and run/ branches only) does not match, so they fall through to the Hive-Dispatch trailer whatever their session field holds → rewritten
- missing\_edge (R1.3, R1.4): owner.session is the 12-hex session key for every kind (stamps carry only the key); dispatch and run owners' full session ids are hashed with app\_session\_id.session\_key so one form is compared everywhere → rewritten
- missing\_edge (R6.1): a prewarmed unit's env is fixed at spawn under a temporary id, so it gets no GIT\_REFLOG\_ACTION (like SWARM\_APP\_SESSION\_ID today); its direct commits stay outside landings and go to the steward → rewritten
- missing\_edge (R5.1): the task names asyncio.to\_thread; the default pool is the one /health and chat wait on (core/executors), so a dedicated one-thread pool is used instead → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 18/26 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 13a128495ce0: 3 pass, 0 fail, 0 not run
- test · swarmai @ ad1fcc7b0873: 7 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: not run
  - backend-problem-values: not run
  - backend-security-scan: not run
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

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
- changed paths under no target: docs/design/2026-12-01-ship-loop.md
- changed paths the targets ignore: backend/tests/test\_ship\_ledger.py


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_ship\_ledger.py tests/test\_session\_landing\_stamp.py tests/test\_session\_landings.py tests/test\_executors.py tests/test\_swarm\_out\_run → pass (124 passed: the ledger's invariant tests and the tests of every module the change touched)
- backend/.venv/bin/python scripts/smoke\_import.py → pass (all 764 modules import)
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass (exit 0)
- backend/.venv/bin/python scripts/security\_scan.py → pass (exit 0)
- backend/.venv/bin/python scripts/lint\_skills.py → pass (exit 0)
- backend/.venv/bin/python scripts/lint\_experts.py → pass (exit 0)
- perl -e 'alarm 580; exec @ARGV' bash scripts/run\_bvt.sh → pass (1595 BVT tests pass (the CI allowlist))
- desktop checks (tsc, contract lint, build, vitest) → not\_run (no desktop file changed; they run as the task's recorded checks on the landed tree)

## Not run (the agent's reason, not checked)

- swarmai · desktop checks (tsc, contract lint, build, vitest): no desktop file changed; they run as the task's recorded checks on the landed tree

## Doc-class files changed after REVIEW, not sent to a review

- swarmai: docs/design/2026-12-01-ship-loop.md

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ship\_ledger.py
- swarmai: backend/tests/test\_ship\_ledger.py
