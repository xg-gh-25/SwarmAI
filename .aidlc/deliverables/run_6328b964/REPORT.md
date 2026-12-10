# # W2 · Neutralize internal special cases in the core (design §4.3, §5 step 2, w… · Audit through DELIVER

Delivered: # W2 · Neutralize internal special cases in the core (design §4.3, §5 step 2, without the no\_git\_push template) Design: Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-10-internal-overlay.m. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): skills-lint pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 29m 36s wall · 29m 36s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/6 findings closed (8 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · CF-bf408447: no mutation check (docs-only fix: the contract text was narrowed to the existing engine behaviour; no code path changed) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 568k comparable · 452k input · 116k output · 22.1M cache reads, not counted · 22.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where does repo\_for\_write read the isolate declaration from? → isolate is read from the committed pipeline.toml at HEAD with one git call capped at 1s inside repo\_for\_write, instead of reading the working-tree file. Why: repo\_pipeline\_config's contract is commit-read only; an uncommitted edit cannot flip isolation; a slow git fails toward isolation (the default) (BUILD report · swarmai, agent)
- D2 · Which path honours isolate = false? → isolate = false is honoured where the marker check lived (repo\_for\_write, the lazy per-write path); a repo named with --repo at create still gets a worktree, as the marker layout did before. Why: keeps today's behaviour for that path; per-repo shared mode in the engine is a separate change (BUILD report · swarmai, agent)
- D3 · Where is the profile kind/contract consistency checked? → the profile consistency check lives in \_internal\_profiles beside the other semantic checks. Why: only deployment profiles can be inconsistent; the message stays whole instead of being truncated inside a pydantic error (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 18/26 tool calls
- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ ec906d3b811c: 6 pass, 0 fail, 0 not run
- test · swarmai @ 99704f2ee620: 11 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/pipeline-run-worktree.md
- changed paths the targets ignore: backend/tests/test\_bind\_code\_host\_profiles.py, backend/tests/test\_brain\_teardown.py, backend/tests/test\_code\_intel\_bound\_graph.py, backend/tests/test\_code\_intel\_e2e\_pass.py, backend/tests/test\_ddd\_bind\_orchestration.py, backend/tests/test\_ddd\_bindings.py, backend/tests/test\_repo\_pipeline\_config.py, backend/tests/test\_run\_worktree.py, backend/tests/test\_worktree\_gates.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-import-smoke --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-problem-values --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-security-scan --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf skills-lint --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf experts-lint --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf version-check --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf lint-terms-diff --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf docs-frontmatter-diff --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6328b964e3cf backend-bvt --run run\_6328b964 → pass (task check exit 0 on the run worktree)
- perl -e 'alarm 115; exec @ARGV' python -m pytest tests/test\_ddd\_bindings.py tests/test\_bind\_code\_host\_profiles.py tests/test\_ddd\_bind\_orchestration.py tests/test\_repo\_pipeline\_config.py tests/test\_wor → pass (the change's own new and changed tests (248) on the reviewed tree; no task check runs them)
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_6328b964: every reached walk was not run for an environment reason: runtime unavailable (the replay network rule swarmai-replay-imds.service is not active on this Hive microVM); the change is backend binding/worktree logic owned by no app feature
