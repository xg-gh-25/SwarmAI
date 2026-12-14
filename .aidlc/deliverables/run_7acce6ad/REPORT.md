# Implement the settled design docs/design/2026-12-14-build-workspace-on-ssh-hive… · Audit through DELIVER

Delivered: Implement the settled design docs/design/2026-12-14-build-workspace-on-ssh-hives.md (r2) in this repository (SwarmAI). Read it whole first: its §2 header lists what a zero-context review found in r1 a. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 10m wall · 1h 10m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/5 findings closed (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 905k input · 240k output · 74.9M cache reads, not counted · 76.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · The design says a run from the upstream tip lands by the existing ff-only; the engine resolves a run's base as merge-base with main, checks base==main tip in land and base ancestor of main in sync, so a run started ahead of a lagging main could not land. → facts.resolve\_base takes the later fork on the branch's upstream; run\_worktree.sync is a noop when main is only behind the base; land fast-forwards main to the base first (on its branch, no operation; git's ff protects uncommitted files); a diverged main gets a clear 'git pull --rebase' message. Why: Without it every run made from a lagging clean checkout would fail at DELIVER; recorded in design §5 (BUILD report · swarmai, agent)
- D2 · session\_worktree land of a branch that started at the upstream tip → no rebase when the branch already holds main's tip (a rebase flattens the upstream's merges); check\_no\_revert skipped when main is an ancestor of the branch start; refuse when the branch started on the upstream and main has commits of its own. Why: Measured in the tests: the rebase dropped the upstream merge and check\_no\_revert flagged the upstream's files as reverts (BUILD report · swarmai, agent)
- D3 · Which dispatches send the remote's branch (sha None) → clean, no operation, HEAD ancestor of the upstream tip as last fetched, and the upstream is the binding's clone URL under the same branch name; otherwise HEAD as before. Why: The Hive fetches &lt;url&gt; at the branch name and hive\_return lands only on that same branch (BUILD report · swarmai, agent)
- D4 · What the toolkit sync unit carries → every code-host-profiles/\*.yaml with delivery and inplace\_markers removed, plus the files the workspace command lines name inside the toolkit (program and toolkit-relative script arguments), 0755. Why: A delivery program that does not travel would make the whole profile file fail to load on the Hive; markers describe the person's own layout (BUILD report · swarmai, agent)
- D5 · How a check sees the build dir → each setup line and check runs with PWD set to its directory (the link path), as after cd. Why: bash and build systems that walk up from $PWD otherwise see the resolved clone path and miss the workspace (BUILD report · swarmai, agent)
- D6 · Does no\_build\_dir stop an agent landing → no (like not\_seen), but the card counts it as missed (amber) and s\_swarm-out says to run that check locally in a build dir first. Why: It is not a result of the code; the person's rule to fix everything is served by naming it, not by blocking (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/27 tool calls
- correctness · review r1: read 100% of its prompt · 13/27 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 83eb7740e822: 6 pass, 0 fail, 0 not run
- test · swarmai @ 469b009b8546: 14 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-14-build-workspace-on-ssh-hives.md
- changed paths the targets ignore: backend/tests/test\_build\_workspace\_ssh\_hives.py, backend/tests/test\_hive\_return.py, backend/tests/test\_task\_spec.py, backend/tests/test\_task\_spec\_named\_repos.py, desktop/src/components/swarm-out/brain.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 backend-import-smoke --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 backend-problem-values --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 backend-security-scan --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 skills-lint --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 experts-lint --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 desktop-typecheck --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 desktop-contract-lint --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 desktop-build --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 version-check --run run\_7acce6ad → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7acce6adf410 backend-bvt --run run\_7acce6ad → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7acce6ad: every reached walk (22) was not run for an environment reason: runtime unavailable, the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this Hive container
