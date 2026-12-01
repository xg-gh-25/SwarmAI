# Close E4's three backend gaps: scans run with the repository's declared environ… · Audit through DELIVER

Delivered: Close E4's three backend gaps: scans run with the repository's declared environment (scan\_path) or hold as 'program missing'; the CI reader command is the person's policy setting set by a person-only. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 3m wall · 1h 3m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 7/9 findings closed (12 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 890k input · 280k output · 57.3M cache reads, not counted · 58.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+5 found on demand) · searched the DDD 3×

## Decisions

- D1 · With scan\_path declared but no python in it, fall back to the backend's interpreter? → No: python/python3 found nowhere in scan\_path is 'program missing'. Why: the repo said its scans run in its environment; a silent fallback to the frozen interpreter is exactly the generic exit 2 the task removes (DESIGN\_SPEC, agent)
- D2 · Which landing does a missing program hold? → the first push tip of the prefix, without the binary search. Why: a missing program is not caused by any landing; nothing may ship without the scanner and no clone needs to be made to know it (DESIGN\_SPEC, agent)
- D3 · Does the person's ci\_command replace a GitHub Actions reader too? → yes: when set it is the reader; when unset \[ship\] decides, and a \[ship\] ci command still waits. Why: it is the person's decision (P5); the field is the repo's reader command in the shared contract (DESIGN\_SPEC, agent)
- D4 · What is one change of a divergence? → its origin tip (a rewritten origin: the local tip); a new owner of a landing on the diverged branch gets a first wake, owners already woken are not woken again for it. Why: origin moving elsewhere is the fact; per-session first wakes are the red line's existing rule (DESIGN\_SPEC, agent)
- D5 · Where do the scan hold's logs and missing programs come from for the wake? → structured facts on the hold (ship\_ledger.hold facts=), never parsed from the why text. Why: the wake must not read text; an additive optional field keeps part A's contract (DESIGN\_SPEC, agent)
- D6 · Which marker do the new wakes carry? → a new SHIP\_MARKER\_PUSH '\[Ship auto-continue\]' recognised by is\_wake\_text. Why: these are not CI wakes; the red line keeps its own marker (DESIGN\_SPEC, agent)
- D7 · A landing could commit a program into a scan\_path directory and so bring its own scanner into the person's checkout → scan\_path directories are guarded paths (ship\_change hold until the person confirms). Why: the same rule as a scan's own script; found while trying to break the design (BUILD report · swarmai, agent)
- D8 · Blank ci-command → blank or null clears; the literal github-actions is refused. Why: a clear UI action and no command named like the default reader (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Bundle bandit and detect-secrets into the frozen backend. Not taken: needs desktop/scripts/build-backend.sh (a desktop/ file, owned by no part of this run), and still fails: scripts/security\_scan.py runs \`sys.executable -m bandit\`, and on the frozen binary sys.executable is SwarmAI-Agent, whose \`-m\` prints usage and exits 2; it would also tie the product build to one repo's scanner pins (P7)
- A3 · Make the frozen binary accept python's -m/-c so sys.executable -m works. Not taken: changes the backend program's argument contract for every caller to serve one repo's script, and the modules are still not in the bundle
- A4 · A {checkout} placeholder in the scan line ("{checkout}/backend/.venv/bin/python scripts/security\_scan.py"). Not taken: platform-bound (bin vs Scripts) and leaves the PATH of the scan's own subprocesses unset; scan\_path does both in one declared key

Requirements analysis:

- missing\_edge (R1.2): bundling bandit and detect-secrets would need desktop/scripts/build-backend.sh (out of scope) and security\_scan.py's sys.executable -m calls do not work on the frozen binary (it is not a python): so the scans run with the repository's own declared environment → rewritten
- missing\_edge (R1.2): a missing program is not range-dependent: the binary search is skipped and the first push tip is held, so nothing ships without the scanner → rewritten
- missing\_edge (R2.2): a command is validated: one line, shell-splittable, not the word github-actions (null means: use \[ship\]) → rewritten
- missing\_edge (R3.1): a divergence's change is its origin tip (or the rewritten-origin case keyed by local); a new owner landing on the diverged branch is woken once as a first wake, already-woken owners are not re-woken for it → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 0a914967177a: 6 pass, 0 fail, 0 not run
- test · swarmai @ d16ba92c1540: 12 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not_run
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
- changed paths under no target: .swarmai/pipeline.toml
- changed paths the targets ignore: backend/tests/test\_ship\_e4.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_ship\_engine.py tests/test\_ship\_ci.py tests/test\_ship\_policy.py tests/test\_ship\_ledger.py tests/test\_ship\_gate.py tests/test\_ci\_reader.py tests/test\_ship\_e4.py -q  → pass (277 tests: the ship modules and the 30 E4 tests on the final tree)
- .venv/bin/python -m pytest tests/test\_swarm\_out\_wake.py tests/test\_swarm\_out\_wake\_metadata.py tests/test\_repo\_pipeline\_config.py tests/test\_backend\_fixed\_text\_english.py tests/test\_ui\_language\_text.py → pass (135 tests: wake, config parsing, fixed English texts, protected paths)
- .venv/bin/python -m scripts.mutation\_check /tmp/e4/mutH.json --timeout 100 -- .venv/bin/python -m pytest tests/test\_ship\_e4.py -q --timeout=60 --maxfail=1000 -p no:cacheprovider → pass (second review's fixes: shared alias trigger, HFS+ ignorables, 8.3 names, digest compat: 4/4 caught; the re-wake remedy (mutI) 1/1 caught)
- python scripts/smoke\_import.py → pass (775 modules import)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- python scripts/lint\_skills.py → pass (exit 0)
- python scripts/lint\_experts.py → pass (exit 0)
- bash scripts/sync-version.sh check → pass (exit 0)
- bash scripts/run\_bvt.sh → pass (1629 BVT tests)
- 7 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no desktop/ file; the task's own check runner decides affected checks on the clone after landing
- swarmai · npm run lint:contract: no desktop/ file changed
- swarmai · npm run build: no desktop/ file changed
- swarmai · npx vitest run --reporter=verbose: no desktop/ file changed
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_2304d6a7: environment: all 18 reached walks not\_run (runtime unavailable): the pinned Chromium cannot load libnspr4/libnss3 on this Hive and the swarm-replay IMDS network rule is not active

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_ship\_e4.py
