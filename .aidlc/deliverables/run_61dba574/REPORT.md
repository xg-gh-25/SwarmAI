# Bug: on a Hive, a task's clone of each repository lives at \`&lt;SwarmWS&gt;/Hive/work… · Audit through DELIVER

Delivered: Bug: on a Hive, a task's clone of each repository lives at \`&lt;SwarmWS&gt;/Hive/work/&lt;work\_id&gt;/repos/&lt;name&gt;\`, and the Hive's SwarmWS sits in its app data, which is a hidden directory (an SSH machine Hive:. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 1m wall · 1h 1m active · 29.1% budget |
| Quality | PASS | 1/1 verification · 5/5 findings closed (3 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 879k comparable · 671k input · 208k output · 38.6M cache reads, not counted · 39.5M billed · $17.26 book cost · host-session responses in the run window · 45.9% budget |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 2×

## Decisions

- D1 · Where does the physical root come from? → A third root hive-work of core/worktree\_base with its own pointer hive-work-base, switched at daemon start only on a Hive (SWARMAI\_MODE=hive), only when refusal passes and only when the root in effect holds no so\_\* directory. Why: It reuses every validation rule of worktree\_base (absolute, no hidden folder, not in a git repository, the SwarmWS or the app data dir, a root holding foreign files refused, no link on its path at use) and its switch-when-empty discipline, so a live order never loses its directory. Off a Hive no order is ever prepared, so no root is made there (DESIGN\_SPEC, agent)
- D2 · What happens with no hive-work root in effect (pointer missing or refused)? → prepare uses the old layout (real directories in the workspace). Why: Falling back to &lt;app data&gt;/hive-work, as the run root falls back to the app data dir, would be hidden too and add a third layout for nothing; the old layout is the one every reader already supports (DESIGN\_SPEC, agent)
- D3 · How does a reader tell the old and new layouts apart? → From the filesystem: Hive/work/&lt;id&gt; a real directory with no link on the way = old; a symlink whose text is exactly str(&lt;hive-work root&gt;/&lt;id&gt;) and whose target resolves to itself = new; anything else = absent. Why: Nothing is added to the order file or the wire, so the Host and old Hives are untouched; one predicate in hive\_workspace decides it and nothing follows a link the daemon did not make (DESIGN\_SPEC, agent)
- D4 · Do readers get the real path or the link path? → work\_path returns the real path (what tools, git and build providers should see); checks\_dir stays the link path so the log and record paths written relative to the workspace keep their wire form. Why: The tool in the bug uses the real path; giving processes the real path means every cwd, git toplevel and build-dir check agrees. Records keep workspace-relative names the Host already reads (DESIGN\_SPEC, agent)
- D5 · How is the clone moved from the daemon's staging dir to the physical root? → os.rename as before; on EXDEV (another filesystem) a copy that keeps links, then the staging copy is removed; after the move the destination is checked again through work\_path. Why: Keeps the staging-then-rename guarantee (TECH guideline 5a828c8c) while allowing a worktree base on another volume (DESIGN\_SPEC, agent)
- D6 · What does release remove? → &lt;hive-work root&gt;/&lt;id&gt; when it is a plain directory (never through a link), then the link Hive/work/&lt;id&gt; without following it (or the old real directory), then Outputs and the order files; the records sweep also removes a hive-work directory with no order file after RETENTION\_DAYS. Why: Physical first, so a crash in between leaves a dangling link the next release still removes; an orphan directory from a prepare killed mid-way would otherwise keep the pointer from ever switching (DESIGN\_SPEC, agent)
- D7 · How is the order layout told apart without changing the order file? → From the filesystem only (link text equal to &lt;hive root&gt;/&lt;work\_id&gt;), nothing added to the order JSON. Why: The order JSON is returned to the Host by prepare; keeping it unchanged keeps old Hives and Hosts compatible (BUILD report · swarmai, agent)
- D8 · Does task\_checks keep recording log paths relative to the workspace? → Yes: checks\_dir stays the link path, clones and base clones resolve to real paths through work\_path. Why: The Host reads log paths in the record as workspace-relative names (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A per-repository link: Hive/work/&lt;work\_id&gt;/repos/&lt;name&gt; is a symlink to a clone under the worktree base; the order's directory stays in the workspace. Not taken: task\_checks makes its base clones inside the order's checks dir (Hive/work/&lt;id&gt;/checks/base-\*/&lt;name&gt;), which would stay under the hidden path: a check failing on the change for a real reason would fail on the base for the hidden-path reason with the same exit code and be read as pre\_existing, hiding the regression. Moving base clones too means a second physical location and N links per order to validate instead of one.
- A3 · One link for Hive/work/&lt;work\_id&gt;/repos as a whole. Not taken: Same base-clone defect as A2 (checks/ stays hidden), and it gains nothing over A1: the readers still need the same link-aware resolution, only one component lower.
- A4 · Move all of Hive/work behind one link, or move the Hive's SwarmWS out of the app data dir. Not taken: Hive/work is a real directory holding live old-layout orders, which may not be migrated, so a link for it could only take effect once every old order is released (up to 30 days); moving the SwarmWS moves every Brain, session record and deliverable of an existing Hive and changes what the Host and the Hive exchange.
- A5 · Derive the physical root from the run worktree root's base (&lt;run base&gt;/hive-work) without a pointer of its own. Not taken: Measured on this Elastic Hive: the run-root pointer has not switched (old run worktrees remain in the app data dir), so the clones would stay hidden; and a later run-base switch would move the root under live orders. An own pointer switches independently and only when its root is empty.

Requirements analysis:

- missing\_edge (R1.1): task\_checks makes its base clones inside the order's checks dir; a per-repository link or a link for repos/ alone would leave base clones under the hidden path, so a check that fails on the change for a real reason would also fail on the base for the hidden-path reason with the same exit code and be read as pre\_existing, hiding a regression → rewritten
- missing\_edge (R2.1, R2.2): on a measured Hive the run-root pointer has not switched because old run worktrees remain in the app data dir; deriving the hive-work root from the run root's base would keep clones hidden there, so the hive-work root has a pointer of its own that switches independently → rewritten
- missing\_edge (R4.1): the clone is checked out in the daemon's staging dir and renamed into place; with the hive-work root on another filesystem the rename fails with EXDEV, so the move falls back to a copy that keeps links → rewritten
- missing\_edge (R4.2, R3.4): the agent can replace or re-point the link; readers and release accept only a link naming exactly &lt;hive-work root&gt;/&lt;work\_id&gt; and never follow another → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ de86d29ffa15: 5 pass, 0 fail, 0 not run
- test · swarmai @ 6ae5b4d717e8: 11 pass, 0 fail, 0 not run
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
  - artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ canvas-feature-checks-w3nq · a native session's replay shows in its Canvas Changes tab [compact] pass
  - artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ canvas-feature-checks-w3nq · a native session's replay shows in its Canvas Changes tab [regular] pass
  - artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - artifacts/feature-checks/swarmai/35/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - artifacts/feature-checks/swarmai/36/0-0-test-finished-1.png
- ✓ bots-inbox-bot-goal-r4wk · the Inbox Bot runs to its default goal, and to the person's once written [compact] pass
  - artifacts/feature-checks/swarmai/37/0-0-test-finished-1.png
- ✓ bots-inbox-bot-goal-r4wk · the Inbox Bot runs to its default goal, and to the person's once written [regular] pass
  - artifacts/feature-checks/swarmai/38/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [compact] pass
  - artifacts/feature-checks/swarmai/39/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [regular] pass
  - artifacts/feature-checks/swarmai/40/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [compact] pass
  - artifacts/feature-checks/swarmai/41/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [regular] pass
  - artifacts/feature-checks/swarmai/42/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-12-14-build-workspace-on-ssh-hives.md
- changed paths the targets ignore: backend/tests/test\_hive\_work\_root.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-import-smoke --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-problem-values --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-security-scan --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae skills-lint --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae experts-lint --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae version-check --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae lint-terms-diff --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae docs-frontmatter-diff --run run\_61dba574 → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_61dba574ddae backend-bvt --run run\_61dba574 → pass (exit 0 on the run's worktree)
- .venv/bin/python -m pytest tests/test\_hive\_work\_root.py -x -q --timeout=60 -p no:cacheprovider → pass (the change's own tests (11); no work order check runs them; fail on the base commit)
- 1 more in run_audit.json
