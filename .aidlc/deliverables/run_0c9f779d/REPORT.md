# # Three small leftovers found while landing today's changes · Audit through DELIVER

Delivered: # Three small leftovers found while landing today's changes 1. \*\*\`backend/channels/install\_backend\_daemon.py\` installs a launcher that does not start what it deploys.\*\* Since the fixed runtime path (\`. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 42m 35s wall · 42m 35s active · 20.0% budget |
| Quality | WARN | 1/1 verification · 1 red at base · 3/5 findings closed (1 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 474k comparable · 388k input · 86k output · 20.3M cache reads, not counted · 20.7M billed · $8.88 book cost · host-session responses in the run window · 24.8% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 · searched the DDD 1×

## Decisions

- D1 · Delete the deprecated installer or fix it? → delete. Why: git grep finds no caller of the route or module outside its own tests and verify\_build's import probe; the app installs the daemon itself (lib.rs auto\_install\_daemon) (DESIGN\_SPEC, agent)
- D2 · Delete the channels guardian assets too? → keep. Why: backend/channels/swarmai\_guardian.sh and com.swarmai.guardian.plist are the source desktop/scripts/sync-guardian-assets.sh copies into the app bundle, and tests compare the two (DESIGN\_SPEC, agent)
- D3 · What start time does the mtime filter use? → time.time() at test start minus 2 s. Why: file systems with coarse timestamps (FAT, HFS+ at 1 s) could stamp a file written in the first second before the start; reading a few extra files costs nothing (DESIGN\_SPEC, agent)
- D4 · Wrapper/plist property tests of the deleted channels copy: drop or retarget? → retarget to desktop/resources/daemon/. Why: the properties (fixed port, port-conflict retry, caffeinate -i, daemon mode, ProcessType Standard) are still required of the wrapper launchd runs; only the tests of the installer module itself go (DESIGN\_SPEC, agent)
- D5 · scripts/daemon-lib.sh falls back to backend/channels/com.swarmai.backend.plist when the desktop template is missing; keep it? → remove the fallback. Why: the desktop template is always in the repo; the fallback named a file this change deletes (BUILD report · swarmai, agent)
- D6 · Update the design docs that mention install\_backend\_daemon.py? → leave them. Why: docs/design/\* are dated decision records; rewriting history there is not this task (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the module and route and make install() copy desktop/resources/daemon/swarmai\_backend.sh and its plist template. Not taken: No caller exists in desktop/src, the Rust app, scripts or any skill (git grep for install-daemon, install\_daemon, install\_backend\_daemon); a repaired copy of a second installer stays dead code that drifts again (P9).
- A3 · Speed the key test by scanning only the data dir and tmp\_path. Not taken: Drops what the test proves: a temp file the daemon writes under $TMPDIR outside those dirs would no longer be caught.

Requirements analysis:

- missing\_edge (R3.1): file systems with 1 s or 2 s mtime resolution could stamp a file written in the test's first second earlier than time.time() at start → rewritten
- missing\_edge (R1.3): deleting the channels wrapper must not drop coverage of wrapper behaviour the app's wrapper still needs, nor the guardian sources the app bundle is synced from → rewritten
- missing\_edge (R2.1): s\_chat-brain-check lives in the SwarmAI DDD (Projects/SwarmAI/4-capabilities), not in the repository, so its edit is not part of the run's git landing; it is edited in the workspace DDD and the patched files are delivered under Outputs/ → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4e56a4ce7dcd: 3 pass, 0 fail, 0 not run
- test · swarmai @ 3595a8496d5d: 14 pass, 0 fail, 0 not run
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
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0c9f779d/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-11-30-caller-inventory.md, docs/design/2026-11-30-macos-backend-identity.md, hive/swarmai-hive.sh, scripts/daemon-lib.sh
- changed paths the targets ignore: backend/tests/conftest.py, backend/tests/test\_app\_registry.py, backend/tests/test\_backend\_daemon.py, backend/tests/test\_backend\_exe\_name.py, backend/tests/test\_backend\_program.py, backend/tests/test\_caller\_claim.py, backend/tests/test\_daemon\_deploy\_resources.py, backend/tests/test\_daemon\_first.py, backend/tests/test\_daemon\_guard.py, backend/tests/test\_daemon\_plist\_reload.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 backend-import-smoke --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 backend-problem-values --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 backend-security-scan --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 skills-lint --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 experts-lint --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 desktop-typecheck --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 desktop-contract-lint --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 desktop-build --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 version-check --run run\_0c9f779d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0c9f779d8375 backend-bvt --run run\_0c9f779d → pass
- 5 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest tests/test\_caller\_claim.py tests/test\_daemon\_first.py tests/test\_deploy\_hardening.py tests/test\_daemon\_deploy\_resources.py tests/test\_backend: all pass but test\_deploy\_hardening.py::TestShellDeployFailures::test\_invalid\_rendered\_plist\_never\_replaces\_the\_live\_one, which fails the same way on the base clone at 87ecd47 (no plutil on Linux); none of these files changed after BUILD
