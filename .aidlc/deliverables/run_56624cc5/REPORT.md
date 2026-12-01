# # Two leftovers of the locked-install runs · Audit through DELIVER

Delivered: # Two leftovers of the locked-install runs 1. \*\*Delete the deprecated \`hive/setup.sh\` and \`hive/update-hive.sh\`.\*\* Both stop with \`exit 1\` at their first line, yet a Gate-0 review flagged them as unlo. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 33m 1s wall · 33m 1s active · 15.5% budget |
| Quality | WARN | 1/1 verification · 0/3 findings closed (4 reported; within 10 lines of one file they count once) · 2 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 381k comparable · 304k input · 77k output · 13.8M cache reads, not counted · 14.1M billed · $6.73 book cost · host-session responses in the run window · 19.9% budget |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 1×

## Decisions

- D1 · Rewrite the historical run records under .aidlc/deliverables that name the scripts? → No. Why: They record what earlier runs decided; rewriting them falsifies the record. The dated design docs are rewritten because the task names them and they still read as guidance (DESIGN\_SPEC, agent)
- D2 · What does 'installs anything' cover in the new hive/ test? → Language package installers: pip install, python -m pip install, uv pip install, uv sync, npm install, npm ci; OS package managers (dnf) are not covered. Why: dnf installs the host's system packages (replay-host.sh, smoke\_al2023.sh, the Elastic Dockerfile); the locked-install guarantee is about the backend's dependency set (DESIGN\_SPEC, agent)
- D3 · Where does the rig's identity go? → \_git sets user.name/user.email in the new repo's local config right after any init it runs; Rig.\_\_init\_\_ already creates its repo through \_git. Why: Tests that import \_git to make extra repos (deliver\_reopen, project\_binding) get the identity without per-test edits (DESIGN\_SPEC, agent)
- D4 · What happens to hive/.env.example's 'Repository (for setup.sh)' block? → Removed with the first line's setup.sh mention reworded. Why: SWARMAI\_REPO\_URL/BRANCH were read only by setup.sh's clone; nothing else reads them (DESIGN\_SPEC, agent)
- D5 · Fix tests that build their own landing repos with their own helper? → No extra edits: every rig-driven landing file the project knowledge named as failing on a Hive (untracked report, deliver reopen, project binding, base moved, e2e profiles, interrupted attempt, review closure, swarm\_run\_cli) passes on this machine with no global or system config after the rig fix. Why: Measured on a machine with no identity; they either make their repos through the rig or pass their own identity already (BUILD report · swarmai, agent)
- D6 · How to word the ship-loop design doc's citation of the deleted script? → Say the source-checkout setup script it cited was deleted and name the provisioner as the live update, without the deleted path. Why: The gone-file test holds every tracked file outside .aidlc/ to not name the deleted paths (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the two scripts but strip their bodies to the deprecation stub. Not taken: A stub nothing calls is dead weight (P9): the live paths are user\_data.py and the provisioner, and two tests exist only to check the stub; deleting removes the review question for good.
- A3 · Give the rig's subprocess environment GIT\_AUTHOR\_\*/GIT\_COMMITTER\_\* (or a conftest-wide GIT\_CONFIG\_GLOBAL with an identity). Not taken: The landing reads the repository's identity with git var on purpose (repo\_ident) and run\_worktree.git drops GIT\_CONFIG\_\*; an environment identity would also hide the product's own 'no identity' refusal from tests that pin it. A repo-local identity is what a real repository has.

Requirements analysis:

- missing\_edge (R1.1): The historical run records under .aidlc/deliverables/\*/REPORT.md name both scripts. They record what earlier runs decided at the time; rewriting them would falsify the record, so they are left as they are. → rewritten
- missing\_edge (R1.2): OS package managers (dnf in replay-host.sh, smoke\_al2023.sh and the Elastic Dockerfile) install the host's system packages, not the backend's dependencies, and are not what the locked install guards; the test covers language package installers only and says so. → rewritten
- missing\_edge (R1.1): hive/.env.example says 'before running setup.sh' and 'Repository (for setup.sh)'; the file is a reference for manual setups. Its two setup.sh mentions are rewritten (the repository block only served setup.sh's clone and is removed). → rewritten
- missing\_edge (R2.1): Tests that import the rig's \_git and init their own repo (deliver\_reopen, project\_binding) get the local identity through \_git's init, so the fix is at the shared helper, not per test. → rewritten
- missing\_edge (R2.2): A global environment-wide identity (GIT\_AUTHOR\_\* or a conftest GIT\_CONFIG\_GLOBAL) would hide product refusals that tests rely on (a repo with no identity is refused at landing); the identity goes into each temporary repo's own config instead. → rewritten
- missing\_edge (R1.1): Three dated design docs (docs/design/2026-12-01-ship-loop.md, 2026-11-04-kirocrew-borrow.md, 2026-10-31-swarm-out-single-loop-fixes.md) cite the scripts with line numbers. The task names the design docs, so they are rewritten to cite the current path (hive/install-backend.sh, backend/hive/user\_data.py) or to note the deletion; the historical .aidlc/ run records stay as they are. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f2bc1a40959b: 6 pass, 0 fail, 0 not run
- test · swarmai @ 677dcd67eaf5: 11 pass, 0 fail, 0 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_56624cc5/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-10-31-swarm-out-single-loop-fixes.md, docs/design/2026-11-04-kirocrew-borrow.md, docs/design/2026-12-01-ship-loop.md, hive/.env.example, hive/release.sh, hive/setup.sh, hive/swarmai-hive.sh, hive/update-hive.sh
- changed paths the targets ignore: backend/tests/pipeline\_v1\_rig.py, backend/tests/test\_hive\_build\_identity.py, backend/tests/test\_hive\_locked\_install.py, backend/tests/test\_hive\_provisioner.py, backend/tests/test\_hive\_replay\_host.py, backend/tests/test\_pipeline\_v1\_rig\_identity.py, backend/tests/test\_tree\_sitter\_bundle\_setup.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 backend-import-smoke --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 backend-problem-values --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 backend-security-scan --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 skills-lint --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 experts-lint --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 version-check --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 lint-terms-diff --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 docs-frontmatter-diff --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_56624cc53b36 backend-bvt --run run\_56624cc5 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_56624cc5 → pass
- 1 more in run_audit.json
