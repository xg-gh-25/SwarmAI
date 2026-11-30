# task\_checks gains a \`--run &lt;run\_id&gt;\` seam bound to the order's own runs and rec… · Audit through DELIVER

Delivered: task\_checks gains a \`--run &lt;run\_id&gt;\` seam bound to the order's own runs and records each check's code tree, a later run of a check that passed on the same tree reuses that pass, and the TEST card, nex. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 37m 21s wall · 37m 21s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/5 findings closed (6 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 554k comparable · 419k input · 135k output · 22.0M cache reads, not counted · 22.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+4 found on demand) · searched the DDD 2×

## Decisions

- D1 · What is the code a check ran on? → per order repository, the tree of the files on disk as git sees them: a private copy of the checkout's index, \`git add -A\` (no pathspec), \`.aidlc/deliverables/\` removed (only a landing writes it: the run's REPORT), \`write-tree\`; git run with core/hive\_workspace's safe options and environment. Why: Equal for the tested worktree and the landed clone exactly when their non-ignored files are equal; ignored setup output (.venv, node\_modules) and the REPORT do not count; one extra git call set per check, measured at \~30 ms on this repo (DESIGN\_SPEC, agent)
- D2 · When is a pass reused? → only when the check's last record line is an end line with an int exit 0, a recorded \`trees\` equal to every order repo's tree now, and the same \`command\_sha\` (sha256 of repo, cwd, command); else the command runs. Why: A cut-off run (start line last), a failure, a line from before this change (no trees) and a changed command all run again; the decision reads only the record task\_checks wrote and git (DESIGN\_SPEC, agent)
- D3 · How does a reused pass look to the Host? → one end line {id, exit: 0, started\_at, ended\_at, log of the reused run, trees, command\_sha, reused\_from: started\_at of the run that passed}; no start line. Why: core/swarm\_out\_results check\_line keeps id/exit/started\_at/ended\_at only, so the kept line has the same shape as any pass and reads \`ran\` on both carriers; nothing runs, so nothing can be cut off between a start and an end (DESIGN\_SPEC, agent)
- D4 · How does TEST learn the work order? → next\_step reads it from the run's repo roots: a root that is \`Hive/work/&lt;work\_id&gt;/repos/&lt;name&gt;\` of the run's workspace whose prepared order lists that repo there and has checks (core/hive\_workspace order\_for\_repo); TEST's \`why\` then names the task\_checks command with this run's id and the order's check ids. Why: deterministic from the contract and the order file; a local run has no such root and keeps today's text (DESIGN\_SPEC, agent)
- D5 · Where does TEST's checks text live in next\_step? → moved into \_note\_test\_checks(engine, out), beside the other \_note\_\* helpers. Why: testable with a plain engine object; the local-run branch is the old text unchanged (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · \`--dir &lt;path&gt;\`: the agent passes the worktree directory and task\_checks checks it is a linked worktree of the order's clone. Not taken: the agent chooses a path that task\_checks must then prove; deriving the path from the run id leaves nothing to choose, and the run id ties the run to the order's own runs as the Host already counts them (swarm\_out\_results.execution\_check).
- A3 · task\_checks reads the pipeline's TEST validation report (its code\_tree and the rows naming a check) and skips a check the report says passed on the landed tree. Not taken: the report is the agent's word; the record the Host reads must stay written by the program that ran the command, decided from its own recorded tree and exit code.
- A4 · Code identity = the pipeline's own code tree (git\_tree.write\_tree: index + add -u, untracked left out). Not taken: an untracked file the agent made by hand in the worktree would count as the same code as the landed commit that lacks it (IMPROVEMENT: lint\_skills passed in the worktree, failed once landed); add -A on a private index copy counts every non-ignored file on disk, so such a tree differs and the check runs again.

Requirements analysis:

- missing\_edge (R2.1, R2.3): A new file the agent created in the worktree without \`git add\` is not landed by the pipeline (git\_tree.write\_tree leaves untracked files out); a tree identity that left it out too would reuse a pass the landed code may not have. → rewritten
- missing\_edge (R2.1, R2.2): The landed commit adds the run's REPORT under \`.aidlc/deliverables/&lt;run&gt;/\` (run\_worktree.deliverable\_prefix), which the tested worktree lacks; without leaving that prefix out the landed tree never equals the tested one. → rewritten
- missing\_edge (R2.2): A check cut off after an earlier pass (a start line with no end) leaves its last line a start line: no reuse, it runs again. → rewritten
- missing\_edge (R1.2): A directory argument would let any path stand for the run's code; the run id is resolved to the derived worktree path and checked against the order's clone by git itself. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/26 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 3a4c0e17c851: 6 pass, 0 fail, 0 not run
- test · swarmai @ 68cab4cd21c9: 14 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_task\_checks.py, backend/tests/test\_task\_checks\_once.py


TEST · swarmai:
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 backend-import-smoke --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 backend-problem-values --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 backend-security-scan --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 skills-lint --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 experts-lint --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 version-check --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 desktop-typecheck --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 desktop-contract-lint --run run\_cc4df629 → pass
- perl -e 'alarm 280; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 desktop-build --run run\_cc4df629 → pass
- perl -e 'alarm 590; exec @ARGV' /home/swarm/.swarm-ai/worktrees/run\_cc4df629/swarmai/backend/bin/python-backend py -m scripts.task\_checks run so\_cc4df6294675 backend-bvt --run run\_cc4df629 → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · perl -e 'alarm 400; exec @ARGV' "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_cc4df629: environment: all 17 reached walks not run, runtime unavailable on this Hive (the pinned Chromium cannot load libnspr4/libnss3; the replay metadata-service rule swarmai-replay-imds.service is not active)
