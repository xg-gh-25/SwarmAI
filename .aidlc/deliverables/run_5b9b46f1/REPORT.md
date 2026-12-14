# Implement docs/design/2026-12-14-persistent-ssh-machine-hive.md (r3, decided by… · Audit through DELIVER

Delivered: Implement docs/design/2026-12-14-persistent-ssh-machine-hive.md (r3, decided by the person; read it whole first), §3 items B, C, D, E, F and G, with §5's final test set and §6's decisions: automatic r. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 7m wall · 1h 7m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/4 findings closed (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 941k comparable · 739k input · 202k output · 45.3M cache reads, not counted · 46.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · How the 15 minutes are counted so that the Mac's sleep does not count (§5.3). → Only time this Host saw the machine blocked accumulates. A gap between two reads over BLOCKED\_GAP\_S (600 s, two check\_once rounds) adds nothing, and time not running (updating, restarting) is paused. The clock is in memory. Why: swarm\_out\_silence keeps 'since' across a gap and only re-confirms for 3 minutes, which would count the sleep. The design's test says sleep is not counted. An in-memory clock only delays a reminder by up to 15 minutes after a Host restart; the restart count, which the design asks to survive one, is in carrier\_config (BUILD report · swarmai, agent)
- D2 · G refuses an update on a short disk, but W3's 'Update now' is the panel's remedy for disk\_full. → Before refusing, update() removes the Hive's own build cache and its images no container uses (ROOM\_SH) and measures again. It refuses (claim back, error on the row, disk recorded as health, returns False to retry next round) only if still short. Why: Otherwise the panel's own remedy would do nothing. ROOM\_SH touches only what the Hive put there (BUILD report · swarmai, agent)
- D3 · Which source and tier the SSH Needs You item uses. → source swarm\_out, context kind swarm\_out / view settings (as the Hive-count item), BLOCKING while tasks run or are being sent there, REVIEW otherwise. Why: No new frontend source label is needed. A blocked machine with no task stops nothing: placement takes another place (BUILD report · swarmai, agent)
- D4 · An older Brain decision (2026-11-24) said certificate expiry is not a Needs You item. → Follow r3 §6, which the person decided on 2026-12-14: remind 1 hour before expiry, in Needs You only when a task waits on the machine. Why: The newer decision by the person overrides the older one (BUILD report · swarmai, agent)
- D5 · A Hive that does not answer while its container is still running (hung). → Not restarted (outcome running). The Needs You text says to run docker restart swarmai-hive. Why: The design restarts only a container that stopped by itself (BUILD report · swarmai, agent)
- D6 · W3's HEALTH\_TIMEOUT\_S = 30 (the health look) shadowed the 120 s /health wait. → Renamed the look's timeout to LOOK\_TIMEOUT\_S, with a test. Why: restart waits for /health, so the shadow was in the path of this change. Install and update had been waiting only 30 s since W3 (BUILD report · swarmai, agent)
- D7 · The run's worktree had no desktop/node\_modules (it was created before setup ran npm ci), so the desktop checks found no tsc or eslint. → Made the repo's declared dependency links (\[worktree\] link: desktop/node\_modules, backend/.venv) with core/run\_worktree.\_link\_dependencies: real directories that git ignores and the code tree leaves out. Why: The TEST card says to link a dependency directory into the worktree when the checks need it. A plain symlink is untracked and changes the code tree (TEST report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/27 tool calls
- correctness · review r1: read 100% of its prompt · 15/27 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ b3d80cabcb3b: 8 pass, 0 fail, 0 not run
- test · swarmai @ db03a216ba6a: 14 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-24-swarm-out-ssh-machine.md, docs/design/2026-12-14-persistent-ssh-machine-hive.md
- changed paths the targets ignore: backend/tests/test\_hive\_ssh\_mode.py, backend/tests/test\_ssh\_machine\_persistent.py, desktop/src/components/swarm-out/\_\_tests\_\_/SshMachineBlocked.test.tsx, desktop/src/components/swarm-out/\_\_tests\_\_/SshMachineCertAndRestart.test.tsx, desktop/src/components/swarm-out/\_\_tests\_\_/SshMachines.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 backend-import-smoke --run run\_5b9b46f1 → pass (the work order's check (python scripts/smoke\_import.py in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 backend-problem-values --run run\_5b9b46f1 → pass (the work order's check (python scripts/lint\_problem\_values.py in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 backend-security-scan --run run\_5b9b46f1 → pass (the work order's check (python scripts/security\_scan.py in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 skills-lint --run run\_5b9b46f1 → pass (the work order's check (python scripts/lint\_skills.py in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 experts-lint --run run\_5b9b46f1 → pass (the work order's check (python scripts/lint\_experts.py in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 desktop-typecheck --run run\_5b9b46f1 → pass (the work order's check (npx tsc --noEmit in desktop), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 desktop-contract-lint --run run\_5b9b46f1 → pass (the work order's check (npm run lint:contract in desktop), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 desktop-build --run run\_5b9b46f1 → pass (the work order's check (npm run build in desktop), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 version-check --run run\_5b9b46f1 → pass (the work order's check (bash scripts/sync-version.sh check in .), exit 0 on the run's final worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_5b9b46f11f12 backend-bvt --run run\_5b9b46f1 → pass (the work order's check (bash scripts/run\_bvt.sh in .), exit 0 on the run's final worktree)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_5b9b46f1: 22 reached walks not run for an environment reason: the replay sandbox's network rule (swarmai-replay-imds.service, nftables as root) is not in force on this Elastic Workers microVM; no walk failed
