# Implement the settled design in the SwarmAI Brain at Projects/SwarmAI/2-underst… · Audit through DELIVER

Delivered: Implement the settled design in the SwarmAI Brain at Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-15-brain-attribution-off.md (read it whole first; it is the requirement). Summary: bindi. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 12m wall · 1h 12m active · no baseline yet (2/5 runs) |
| Quality | WARN | 1/1 verification · 4/6 findings closed (2 test-closed, confirmed by review) · CF-146ade1d: no mutation check (documented design choice; the code path is unchanged, so there is no fix to take out) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 692k comparable · 552k input · 140k output · 29.6M cache reads, not counted · 30.3M billed · $13.12 book cost · host-session responses in the run window · no baseline yet (2/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where does the one predicate live? → A new module core/repo\_attribution (predicate, guidance line, commit check), reusing repo\_guidance.\_repo\_root/\_main\_checkout and a new repo\_changes.attribution\_off\_roots that shares the bindings loop with \_bindings. Why: The design names the repo\_guidance lookup; a module of its own keeps hive\_return, the landing and coverage from importing hook code, and every consumer calls the same function (BUILD report · swarmai, agent)
- D2 · Does the commit check report any HEAD? → Only a HEAD committed within the last 10 minutes. Why: A git commit that fails (nothing to commit) leaves an older HEAD; in a repository whose history already carries the co-author line the check would otherwise tell the agent to amend an old, possibly pushed commit (BUILD report · swarmai, agent)
- D3 · ship\_ledger: when does the stamp alone name the owner? → When none of the landing's commits carries a trailer of that kind; a landing stamped for one id whose commits name another stays outside. Why: Keeps the existing copied-trailer rule and its test unchanged while covering trailer-less landings (BUILD report · swarmai, agent)
- D4 · Hive landing in an attribution-off repo: which parts of the message stay? → Title, summary and Files only; the protected-paths, replay and reviewed-files lines are left out (the return state and the run's land entry keep them). An empty title becomes 'Land the reviewed change'. Why: The design lists title, summary and Files only; the default title 'a Hive run' would name the Hive (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 12/26 tool calls
- correctness · review r1: read 100% of its prompt · 12/26 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2a1cb0f0e9fe: 3 pass, 0 fail, 0 not run
- test · swarmai @ 3eead17dd672: 11 pass, 0 fail, 0 not run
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
- ✓ bots-review-work-page-t6vn · a review Bot's Work page shows what needs the person at once [compact] pass
  - artifacts/feature-checks/swarmai/39/0-0-test-finished-1.png
- ✓ bots-review-work-page-t6vn · a review Bot's Work page shows what needs the person at once [regular] pass
  - artifacts/feature-checks/swarmai/40/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [compact] pass
  - artifacts/feature-checks/swarmai/41/0-0-test-finished-1.png
- ✓ bots-inbox-while-slow-m8qd · the Inbox shows while the Bots are slow to answer [regular] pass
  - artifacts/feature-checks/swarmai/42/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [compact] pass
  - artifacts/feature-checks/swarmai/43/0-0-test-finished-1.png
- ✓ bots-reply-survives-sources-h2tc · a half-written reply survives a visit to Sources [regular] pass
  - artifacts/feature-checks/swarmai/44/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Bots: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/45/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Bots: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/46/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Brain Hub: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/47/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Brain Hub: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/48/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · C&amp;M: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/49/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · C&amp;M: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/50/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Capabilities: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/51/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Capabilities: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/52/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Jobs &amp; Runs: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/53/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Jobs &amp; Runs: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/54/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Library: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/55/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Library: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/56/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · OS Eval: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/57/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · OS Eval: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/58/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Pipeline: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/59/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Pipeline: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/60/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Pollinate: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/61/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Pollinate: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/62/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Settings: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/63/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Settings: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/64/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Swarm Out: the dashboard and the chat beside it keep their content inside the tab [compact] pass
  - artifacts/feature-checks/swarmai/65/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Swarm Out: the dashboard and the chat beside it keep their content inside the tab [regular] pass
  - artifacts/feature-checks/swarmai/66/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · ToDo: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/67/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · ToDo: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/68/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Usage: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/69/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Usage: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/70/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Workspace: every tab keeps its content inside the panel [compact] pass
  - artifacts/feature-checks/swarmai/71/0-0-test-finished-1.png
- ✓ overlays-fit-window-wmag · Workspace: every tab keeps its content inside the panel [regular] pass
  - artifacts/feature-checks/swarmai/72/0-0-test-finished-1.png
- changed paths under no target: AGENTS.md
- changed paths the targets ignore: backend/tests/test\_cdf\_s4\_s6\_extraction\_volume.py, backend/tests/test\_hive\_return.py, backend/tests/test\_native\_not\_blocked.py, backend/tests/test\_repo\_attribution.py, backend/tests/test\_run\_protocol\_landing.py, backend/tests/test\_ship\_ledger.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 backend-import-smoke --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 backend-problem-values --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 backend-security-scan --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 skills-lint --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 experts-lint --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 version-check --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 lint-terms-diff --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 docs-frontmatter-diff --run run\_7bf6ca50 → pass (exit 0 on this tree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bf6ca50bd77 backend-bvt --run run\_7bf6ca50 → pass (exit 0 on this tree)
- ./.venv/bin/python -m pytest tests/test\_repo\_attribution.py tests/test\_ddd\_bindings.py tests/test\_repo\_guidance.py tests/test\_repo\_guidance\_lessons.py tests/test\_hive\_return.py tests/test\_run\_protocol → pass (398 tests: the change's new tests (no work-order check runs them) and the existing tests of every changed module and trailer reader)
- 1 more in run_audit.json
