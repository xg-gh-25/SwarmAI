# # SSH-machine Hive: stop filling the machine's disk with build cache, and say w… · Audit through DELIVER

Delivered: # SSH-machine Hive: stop filling the machine's disk with build cache, and say when the Hive cannot run ## What happened (2026-12-14, measured on the person's Cloud Desktop, an SSH-machine Hive) - The. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 56m 27s wall · 56m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 0/9 findings closed (10 reported; within 10 lines of one file they count once) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 872k comparable · 673k input · 199k output · 42.5M cache reads, not counted · 43.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · How to leave no Hive build cache when docker's BuildKit cache has no owner or label → Build with the classic builder (DOCKER\_BUILDKIT=0), which keeps no build cache; remove a failed build's leftovers by the image label only; remove the BuildKit records of earlier Hive builds one by one, only those whose description is a step of the Hive's Dockerfile. Why: a builder prune would remove the person's cache too; a dedicated docker-container buildx builder needs buildx and a moby/buildkit pull from Docker Hub; the Dockerfile already avoids BuildKit-only syntax (BUILD report · swarmai, agent)
- D2 · What of the old BuildKit cache stays → the build-context record and the pulled base image. Why: their descriptions name nothing of the Hive, so they cannot be told from the person's; the context record is one reused record, not growing (BUILD report · swarmai, agent)
- D3 · Disk threshold for disk\_full → less than 5 GB free on the home's or docker's disk (MIN\_FREE\_GB, the install preflight's floor). Why: a task's repo setup measured 5.2 GB and an update builds beside the running image; an absolute floor, since what a task needs does not grow with the disk (BUILD report · swarmai, agent)
- D4 · Clean automatically when the health look finds a full disk? → no; the row offers Update now, which cleans before it builds. Why: keeps every cache-removing step inside install/update/remove, which are serialised per machine (BUILD report · swarmai, agent)
- D5 · How to keep a look in flight from undoing forget\_health → a per-machine generation counter checked before the look writes its finding. Why: cancelling the task would leave its ssh subprocess running; the counter needs no cancellation (TEST report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 0992fe6e74eb: 7 pass, 0 fail, 0 not run
- test · swarmai @ e44b289899bf: 14 pass, 0 fail, 1 not run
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
- – canvas-feature-checks-w3nq · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-11-24-swarm-out-ssh-machine.md
- changed paths the targets ignore: backend/tests/test\_bots\_runtime.py, backend/tests/test\_ssh\_hive\_build\_cache.py, backend/tests/test\_ssh\_machine\_autoconfig.py, backend/tests/test\_ssh\_machine\_health.py, backend/tests/test\_ssh\_provisioner.py, backend/tests/test\_swarm\_out\_host.py, desktop/src/components/swarm-out/\_\_tests\_\_/SshMachineBlocked.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 backend-import-smoke --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 backend-problem-values --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 backend-security-scan --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 skills-lint --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 experts-lint --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 desktop-typecheck --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 desktop-contract-lint --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 desktop-build --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 version-check --run run\_f5654dff → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f5654dff4895 backend-bvt --run run\_f5654dff → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f5654dff: environment: all 22 reached walks not\_run, runtime unavailable (the replay sandbox's IMDS nftables rule is not active on this Elastic Workers microVM)

## Files left out of the delivery (never added to git)

These files were untracked in the run's worktree (not ignored, never added to git), so they are NOT in this delivery: a run's change is what git was told. If one belongs to the change, `git add` it in the run's worktree, test again and land again.

- swarmai: desktop/node\_modules
