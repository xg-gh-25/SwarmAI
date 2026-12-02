# # SHIP: a landing cannot loosen the scan that checks it (rules from origin) · Audit through DELIVER

Delivered: # SHIP: a landing cannot loosen the scan that checks it (rules from origin) Repository: swarmai. Commit 1e2c09f47 removed the person's confirmation of push-rule changes (the person's direction: SHIP p. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 54m 27s wall · 54m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/9 findings closed (23 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · 2 HIGH findings open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 961k comparable · 754k input · 207k output · 28.6M cache reads, not counted · 29.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Does a --name=value word of a scan command name a rule file? → yes, by its value. Why: a scan pointed at a config with --config=path reads it as a rule; the removed guarded\_paths skipped such words (BUILD report · swarmai, agent)
- D2 · How is a rule path set to origin's version in the scan tree? → git rm, then git checkout &lt;origin&gt; -- &lt;path&gt;, inside the throwaway clone. Why: git writes nothing through a link the range added (it puts a real directory back), keeps the clone's index consistent for scans that list tracked files, and never touches the person's checkout (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 8/26 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 659ed60ee7fa: 3 pass, 0 fail, 0 not run
- test · swarmai @ a0eee11a5ec8: 10 pass, 0 fail, 1 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: .swarmai/pipeline.toml, docs/design/2026-12-01-ship-loop.md, scripts/ship\_range\_scan.py
- changed paths the targets ignore: backend/tests/test\_range\_exposure\_scan.py, backend/tests/test\_ship\_e4.py, backend/tests/test\_ship\_engine.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d backend-import-smoke --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d backend-problem-values --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d backend-security-scan --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d skills-lint --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d experts-lint --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d version-check --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d backend-bvt --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d lint-terms-diff --run run\_e391cfa8 → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_e391cfa82c6d docs-frontmatter-diff --run run\_e391cfa8 → pass (exit 0)
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_ship\_engine.py tests/test\_range\_exposure\_scan.py tests/test\_repo\_pipeline\_config.py tests/test\_ship\_e4.py tests/test\_ship\_ledger.p → pass (212 passed, the change's new tests included (no task check runs them))
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_e391cfa8: environment: all 21 reached walks not run, runtime unavailable (the replay sandbox's network rule swarmai-replay-imds.service is not active on this Hive); the change touches no UI or route those walks drive
