# # Backend tests that fail only on a Hive: find every one and fix it by cause · Audit through DELIVER

Delivered: # Backend tests that fail only on a Hive: find every one and fix it by cause Repository: swarmai (backend). On Hives, some backend tests fail on an untouched checkout while the same files pass on the. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 24m 53s wall · 24m 53s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 3 not run · 2/3 findings closed (2 test-closed, confirmed by review) · 2 fail-to-pass · CF-fe3205da: no mutation check (the test covers the hook's existing no-uv branch; the hook (scripts/precommit\_uv\_lock.sh) is not changed by this run, so no mutation of a run-changed file takes) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 319k comparable · 250k input · 69k output · 11.1M cache reads, not counted · 11.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 0 (+6 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which uv wins when both PATH and the venv have one? → PATH first, the venv's second. Why: The owner's Mac keeps today's behaviour (Homebrew uv) even before its venv is re-synced; the venv's uv is the fallback that makes a Hive shell work (DESIGN\_SPEC, agent)
- D2 · What happens when no uv is found at all? → the tests fail with a message naming the fix (\`uv sync --extra dev\`), not a TypeError, and are not skipped. Why: uv is now part of the dev environment the BVT runs in; a missing uv is a broken setup, and a skip would verify nothing (DESIGN\_SPEC, agent)
- D3 · Does scripts/precommit\_uv\_lock.sh also look in the venv? → no. Why: No Hive checkout installs the repo's git hooks (.git/hooks holds only samples here), and the hook's no-uv branch is designed (warn, exit 0); changing it is outside this failure's cause (DESIGN\_SPEC, agent)
- D4 · uv.lock's header revision went from 3 to 5 when the Hive's newer uv relocked → kept revision = 3. Why: uv lock --check passes with it and the owner's / CI's uv, which wrote revision 3, keeps reading the lock without a format change (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Skip the two uv-dependent tests when uv is not on PATH (pytest.mark.skipif) and make the third not need uv. Not taken: On a Hive uv exists (setup installs it) but not on the agent shell's PATH, so the skip would verify nothing exactly where the lock check matters, and bvt\_manifest.txt's admission rule forbids keeping a BVT alive with a skip guard.
- A3 · Put uv in the Hive image (hive/agentcore/build\_image.sh, Dockerfile). Not taken: Another package is changing those files (task instruction), and it would fix only Elastic Workers: any machine whose venv is the only Python environment would still miss uv.
- A4 · Bump tests/silent\_except\_baseline.json to absorb the new handler. Not taken: The baseline is a ratchet against silent swallows; the sanctioned fix is to log, and the sibling handler 30 lines above already logs with exc\_info.

Requirements analysis:

- missing\_edge (R1.1): The hook itself (scripts/precommit\_uv\_lock.sh) looks uv up with command -v; the test must give the hook subprocess a PATH containing the uv it resolved, otherwise the hook takes its 'uv not installed' branch and exits 0. → rewritten
- missing\_edge (R1.2): The owner's existing Mac venv has no uv until it is re-synced; PATH uv is preferred so the Mac behaves as before. → rewritten
- missing\_edge (R3.1): Lead test\_swarm\_out\_hive\_decisions.py is not in bvt\_manifest.txt and passes on this Hive (plain PATH and setup PATH); not reproduced, reported. test\_swarm\_workspace\_manager.py (not in the BVT) fails two tests here because the Hive has no global git identity and \_ensure\_git\_repo ignores the failed initial commit: reported as a separate product defect, outside this run's scope. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a99e8728c2a6: 4 pass, 0 fail, 0 not run
- test · swarmai @ ba577ac08bc8: 7 pass, 0 fail, 3 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not_run
  - experts-lint: not run
  - desktop-typecheck: not_run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: pass
  - backend-bvt: pass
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
- changed paths the targets ignore: backend/tests/test\_evolution\_class\_fold.py, backend/tests/test\_precommit\_uv\_lock.py


TEST · swarmai:
- PYTEST\_ADDOPTS=--maxfail=1000 bash scripts/run\_bvt.sh → pass (1569 tests, exit 0, run from a shell whose PATH has no uv; the starting commit failed 5 (3 uv-lock: UV None; 2 silent-swallow: pipeline\_v2.py))
- .venv/bin/python -m pytest -n 0 --timeout=60 -q -p no:cacheprovider tests/test\_evolution\_class\_fold.py::test\_class\_basis\_logs\_an\_unreadable\_store tests/test\_precommit\_uv\_lock.py → pass (6 passed, none skipped, no uv on PATH)
- uv lock --check → pass (uv.lock matches pyproject.toml)
- python scripts/smoke\_import.py → pass (exit 0)
- python scripts/security\_scan.py → pass (PASS: no new HIGH findings, secrets, or wildcard CORS (uv.lock gained hashes only))
- python scripts/lint\_problem\_values.py → pass (exit 0)
- bash scripts/sync-version.sh check → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_33883057 → not\_run (environment: all 16 reached walks not\_run, runtime unavailable on this Elastic Worker: the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so (the image's browser libraries, being chang)
- npx tsc --noEmit / npm run lint:contract / npm run build / npx vitest run → not\_run (no desktop file changed)
- python scripts/lint\_skills.py &amp;&amp; python scripts/lint\_experts.py → not\_run (no skill or expert file changed)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_33883057: environment: all 16 reached walks not\_run, runtime unavailable on this Elastic Worker: the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so (the image's browser libraries, being changed by another package), and the swarm-replay IMDS rule (swarmai-replay-imds.service) is not active; 
- swarmai · npx tsc --noEmit / npm run lint:contract / npm run build / npx vitest run: no desktop file changed
- swarmai · python scripts/lint\_skills.py &amp;&amp; python scripts/lint\_experts.py: no skill or expert file changed
