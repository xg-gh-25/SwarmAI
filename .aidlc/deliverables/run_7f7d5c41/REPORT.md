# # A Hive must accept ssh://host:port/path repository URLs (internal git hosts) · Audit through DELIVER

Delivered: # A Hive must accept ssh://host:port/path repository URLs (internal git hosts) ## What happened Dispatching a task for a Brain whose repositories are internal Amazon packages to the person's SSH machi. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 30m 46s wall · 30m 46s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/4 findings closed (5 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 496k comparable · 396k input · 100k output · 18.7M cache reads, not counted · 19.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Are ssh://git@host/a/b, git@host:a/b and https://host/a/b the same repository? → Yes: identity is (lowercase host, path segments without .git); the port and the ssh user name are not part of it. Why: The https port and the git@ user were already ignored, and ssh://git@host\[:port\]/path already compared equal to git@host:path through \_origin\_key; the existing forms keep their identity unchanged (BUILD report · swarmai, agent)
- D2 · The task wrote seg(/seg){0..5} but also 'the same segment rules' → 2 to 6 segments, as the https and git@ forms. Why: A one-segment path would put Hive/repos/&lt;host&gt;/&lt;name&gt; at the level of owner directories and break the &lt;host&gt;/&lt;owner&gt;/&lt;name&gt; mirror layout; the reported URL has two segments (BUILD report · swarmai, agent)
- D3 · ship\_ledger keys change for ssh:// origins without a git@ user (path key to origin key) → Rename an existing path-keyed ledger to the origin key on the first locked write and read it from the old name until then; the person's push grant is not migrated. Why: Holds and cursors are daemon state that must not be lost; the grant is the person's own file, only they write it, and a missing grant reads as off (the safe direction) (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/26 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 3bd241f29d17: 3 pass, 0 fail, 0 not run
- test · swarmai @ 8c622f4c6ea8: 11 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-10-28-swarm-out-run-results.md
- changed paths the targets ignore: backend/tests/test\_hive\_workspace.py, backend/tests/test\_ship\_ci.py, backend/tests/test\_ship\_gate.py, backend/tests/test\_ship\_ledger.py, backend/tests/test\_ship\_policy.py, backend/tests/test\_task\_repos.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 backend-import-smoke --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 backend-problem-values --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 backend-security-scan --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 skills-lint --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 experts-lint --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 version-check --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 backend-bvt --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 lint-terms-diff --run run\_7f7d5c41 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7f7d5c414a46 docs-frontmatter-diff --run run\_7f7d5c41 → pass
- python -m pytest tests/test\_task\_repos.py tests/test\_ship\_gate.py tests/test\_ship\_ledger.py tests/test\_hive\_workspace.py tests/test\_hive\_repo\_ship.py tests/test\_ship\_policy.py tests/test\_ship\_ci.py -q → pass
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7f7d5c41: all 22 reached walks not run: runtime unavailable (the replay sandbox's network rule that keeps it off the instance metadata service is not active on this microVM); the change is backend-only (task\_repos/ship\_\*), covered by the suites above
