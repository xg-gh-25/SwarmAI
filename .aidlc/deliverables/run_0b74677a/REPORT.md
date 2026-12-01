# # Three defects the Hive-setup run found (it landed as "Hives set themselves up… · Audit through DELIVER

Delivered: # Three defects the Hive-setup run found (it landed as "Hives set themselves up for the product's checks") 1. \*\*A Hive installs its backend without the locked dependency versions.\*\* The run measured t. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 54m 18s wall · 54m 18s active · 25.5% budget |
| Quality | WARN | 1/1 verification · 2/5 findings closed (2 test-closed, confirmed by review) · 5 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 747k comparable · 568k input · 179k output · 48.8M cache reads, not counted · 49.6M billed · $17.89 book cost · host-session responses in the run window · 39.0% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+6 found on demand) · searched the DDD 4×

## Decisions

- D1 · Where does the locked requirement set come from? → hive/release.sh exports it into the package from the package's own uv.lock (uv export --locked) and fails the build when it cannot; hive/verify\_package.sh refuses a package without it. Why: uv is present wherever a package is built (CI installs it, a developer's venv has it), never needed on a Hive, and --locked refuses a lock that no longer matches pyproject.toml (DESIGN\_SPEC, agent)
- D2 · What does an update or rollback do with a package older than this change (no install script)? → install\_backend falls back to that package's own \`pip install -e .\` only when the package carries no hive/install-backend.sh. Why: the rollback restores the previous version, which predates the script on the first update; refusing would leave the restored Hive without its dependencies (DESIGN\_SPEC, agent)
- D3 · What does a rebase that stops without unmerged paths do at the first rebase of a sync? → abort it, return the worktree to the run's base (as every other non-conflict failure does) and raise rebase\_stopped with git's stderr. Why: nothing is to be resolved in the worktree, so leaving a rebase in progress would make the next land re-enter as if a conflict were waiting (DESIGN\_SPEC, agent)
- D4 · And at the rebase --continue of a re-entered sync? → keep the rebase in progress and raise rebase\_stopped with git's stderr. Why: aborting there would throw away the conflict resolution the run already made; the next land continues the rebase once the cause is fixed (DESIGN\_SPEC, agent)
- D5 · How do the two CLI tests run on a Hive? → their child process starts through a bootstrap that applies the file's as-the-person fixture (replay\_user.needs\_replay\_user -&gt; False) and then runs scripts.feature\_map as \_\_main\_\_. Why: the other five tests of the file replay as the person by that fixture; the child process was the only place it did not reach. A checkout under the 0700 home can never be reached by the replay user by design (DESIGN\_SPEC, agent)
- D6 · Should the rollback reinstall dependencies when only uv.lock changed? → yes: it compares pyproject.toml and uv.lock. Why: with locked installs a lock-only change moves installed versions too (DESIGN\_SPEC, agent)
- D7 · How does the update tell a failed install\_backend from success, since a function's failure does not reach the ERR trap? → install\_backend ... \|\| { echo ERROR ...; rollback\_update; exit 1; }. Why: keeps the named error line the ERR trap used to print before the rollback (BUILD report · swarmai, agent)
- D8 · Does the prebaked first boot still define install\_backend? → no: the segment it strips starts with the definition. Why: the prebaked render must not carry a pip install line (test\_hive\_provisioner checks it), and nothing calls the function there (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Install on each Hive with \`uv sync --locked\`, with uv taken from hive/replay-host.sh's pinned install. Not taken: uv comes from a GitHub download that is warn-only and runs after the venv step at first boot and update; a failed download would leave a Hive either without a backend or back on an unlocked install. pip is already on every Hive and the hashes come from the same lock, checked at release where uv is always present.
- A3 · Make the replay user able to run a checkout's helper: copy replay\_user\_helper.py into the shared location and run it with a system Python, so the two tests replay as swarm-replay on a Hive. Not taken: the tests would then write the machine's real shared location and use the real replay user from a temporary app data folder, whose lock is not the daemon's, so a test's kill\_all could stop another task's replay on the same Hive; the tests' questions are the CLI's (quarantine, verify, exit codes), and the boundary has its own tests (test\_feature\_map\_replay\_user.py).
- A4 · Commit an exported requirements file to the repository. Not taken: a second lock every dependency change must regenerate; generated at release from uv.lock it cannot drift.

Requirements analysis:

- missing\_edge (R1.1): the provisioner's update and its rollback may install a package older than this change, which carries no hive/install-backend.sh → confirmed
- missing\_edge (R1.1): hive/setup.sh and hive/update-hive.sh still contain pip install lines; no build or install file calls them → confirmed
- missing\_edge (R1.1): an updated Hive keeps packages an earlier unlocked install left that the lock no longer lists → confirmed
- missing\_edge (R3.1): making the checkout's own Python reachable for the replay user would open the 0700 home, which is the replay boundary → confirmed

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 2/26 tool calls
- correctness · review r1: read 100% of its prompt · 10/26 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 3bddb337d7d5: 7 pass, 0 fail, 0 not run
- test · swarmai @ 3962d6b0e7dd: 10 pass, 0 fail, 0 not run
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
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_0b74677a/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths under no target: hive/agentcore/Dockerfile, hive/install-backend.sh, hive/release.sh, hive/smoke\_package.sh, hive/swarmai-hive.sh, hive/verify\_package.sh
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/feature\_map\_fixtures.py, backend/tests/test\_feature\_map\_replay.py, backend/tests/test\_feature\_map\_replay\_user.py, backend/tests/test\_hive\_locked\_install.py, backend/tests/test\_hive\_package\_publish.py, backend/tests/test\_pipeline\_v1\_e2e\_sync.py, backend/tests/test\_run\_worktree.py, backend/tests/test\_session\_worktree\_land\_stop.py, backend/tests/test\_tree\_sitter\_bundle\_setup.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 backend-import-smoke --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 backend-problem-values --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 backend-security-scan --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 skills-lint --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 experts-lint --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 version-check --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_0b74677a2ed8 backend-bvt --run run\_0b74677a → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_0b74677a → pass
- perl -e 'alarm 560; exec @ARGV' .venv/bin/python -m pytest tests/test\_session\_worktree\_land\_stop.py 'tests/test\_pipeline\_v1\_e2e\_sync.py::test\_a\_rebase\_stopped\_without\_a\_conflict\_is\_landed\_once\_its\_cau → pass
- perl -e 'alarm 280; exec @ARGV' .venv/bin/python -m pytest tests/test\_hive\_provisioner.py tests/test\_hive\_locked\_install.py tests/test\_tree\_sitter\_bundle\_setup.py tests/test\_hive\_replay\_host.py tests/ → pass
