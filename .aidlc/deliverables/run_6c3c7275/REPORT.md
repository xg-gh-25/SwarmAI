# # 实现设计：人的话在 CDF 里有一个一致的依据（docs/design/2026-12-02-person-words-provenance.md） · Audit through DELIVER

Delivered: # 实现设计：人的话在 CDF 里有一个一致的依据（docs/design/2026-12-02-person-words-provenance.md） 先完整读设计文档 \`docs/design/2026-12-02-person-words-provenance.md\`（r2，过了一次零上下文前提审查），以及它依赖的 \`docs/design/2026-12-01-project-agent-. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 45m 58s wall · 45m 58s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/6 findings closed (9 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 764k comparable · 602k input · 162k output · 30.5M cache reads, not counted · 31.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · What deterministic criterion marks an entry 'written before 967b4395f'? → Its unit decision (ingestion\_units.decision version\_vector) holds no user\_check conclusion and no basis\_rejudge row exists for it. Why: Since 967b4395f every DDD unit with a verified quote is asked and the verdict is stored in version\_vector.user\_check; a unit rerouted from an every-turn file after a negative check also carries it, which is exactly 'already has a conclusion'. A later unit whose quote was not verbatim has none either; re-judging it gives the same answer without a model call (DESIGN\_SPEC, agent)
- D2 · What does G1 do when the user\_check call itself fails (reason 'check failed: ...')? → Not an answer: nothing is recorded and the basis is left as it is; after three such failures in a row the pass stops; the next start asks again. Why: On the live path a failed check is a no for one new unit; in a one-time pass an outage at start would permanently demote every policy. Only an answered question counts as the one ask (DESIGN\_SPEC, agent)
- D3 · How does the G3 DDD branch read a target with no unit\_basis row? → Not user (no row = no policy, as policies() reads it); a query error counts as user. Why: Treating no row as user (the every-turn rule) would refuse every inferred override of every DDD entry written before unit\_basis existed; policies are exactly the entries recorded as user, so that is what G3 must protect (DESIGN\_SPEC, agent)
- D4 · What basis does G1 record for an entry it cannot check? → No candidate record: inferred. Candidate present but quote not verified or grounds denies: Facts.basis of its evidence with user\_words false (external / measured / inferred). Unreadable payload: external if its envelope says cited\_external, else inferred. Why: Not user is what the design requires; inferred claims nothing about external content it cannot see and is strictly weaker than the user it had (DESIGN\_SPEC, agent)
- D5 · Does G1 or G2 update the baseline manifest trust? → No: only unit\_basis and the re-judge row; the baseline re-reads unit\_basis when the file is next written (writer.\_manifest\_entry). Why: Same as the untrusted-fence migration (store rows only); policies() and overrides read unit\_basis directly, and no DDD file is written (DESIGN\_SPEC, agent)
- D6 · How to run tests in the run's worktree whose .venv bin is a link to the clone's venv? → backend/.venv/bin/python directly (activate points VIRTUAL\_ENV at the clone, which conftest refuses). Why: conftest's venv guard resolves both sides (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Run G1 inside IngestionWorker.\_maintain at startup. Not taken: The design forbids it: \_maintain runs before on\_ready, so \~75 model calls of up to 60s each would hold the run lane and every judgment.
- A3 · Add the table through a schema v12 migration in store.py. Not taken: A new table needs no rebuild; a version bump adds a backup-before-migration step and touches every store's open path for an audit table only this module reads. Lazy CREATE TABLE IF NOT EXISTS is the existing pattern for module-owned tables.
- A4 · G2 records the raise in the decision and lets the writer apply it. Not taken: A reinforce/already\_exists decision has no write plan, so nothing would apply it; reinforce\_or\_reject already writes claim\_support from the judge.

Requirements analysis:

- missing\_edge (R1.8): The design says a check failure is fail-closed on the live path; in a one-time pass an outage at start would permanently demote every policy. An unanswered call is not a conclusion: nothing is recorded and the pass stops after consecutive failures, retried next start. → rewritten
- missing\_edge (R3.1): A DDD entry with no unit\_basis row is no policy (policies() reads only recorded user). For the DDD branch the guard reads the recorded basis: no row is not user; a store error counts as user (never retired on a guess). Treating no row as user (every-turn rule) would block inferred overrides of every pre-v9 DDD entry. → rewritten
- missing\_edge (R1.1, R1.4): The deterministic 'written before 967b4395f' criterion: the unit's decision version\_vector has no user\_check entry. A later unit whose quote was not verbatim also has none; re-judging it gives the same answer without a model call. → rewritten

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 5/26 tool calls
- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ fff57a72c679: 4 pass, 0 fail, 0 not run
- test · swarmai @ 25e9b65b62b9: 10 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-02-person-words-provenance.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_cdf\_person\_words\_provenance.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 backend-import-smoke --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 backend-problem-values --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 backend-security-scan --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 skills-lint --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 experts-lint --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 lint-terms-diff --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 docs-frontmatter-diff --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 version-check --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_6c3c727505a2 backend-bvt --run run\_6c3c7275 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_6c3c7275 → not\_run (environment: the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this Hive, so all 21 reached walks were not run)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_6c3c7275: environment: the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this Hive, so all 21 reached walks were not run
