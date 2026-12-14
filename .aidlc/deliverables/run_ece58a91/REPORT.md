# # Swarm Out: a run whose base commit was rewritten on the Host can still be tak… · Audit through DELIVER

Delivered: # Swarm Out: a run whose base commit was rewritten on the Host can still be taken back, landed by hand or discarded ## What happened (2026-12-14) A Hive run (code-change, returns commits) was dispatch. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 37m 47s wall · 37m 47s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/4 findings closed (5 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 665k comparable · 525k input · 140k output · 29.6M cache reads, not counted · 30.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Only the dispatch's own recorded start (row repos\[\].sha) can be a rewritten base that is taken back → Only the dispatch's own recorded start (row repos\[\].sha) can be a rewritten base that is taken back; any other off-main prerequisite is refused as before. Why: the bundle header is the Hive's word; without this a Hive could name any commit this machine has (another Swarm Run's snapshot) and have its commits taken back; an existing test caught it (BUILD report · swarmai, agent)
- D2 · A base the branch only lags behind (in its upstream, branch an ancestor of the upstream) keeps the 'bring main up to date' refusal → A base the branch only lags behind (in its upstream, branch an ancestor of the upstream) keeps the 'bring main up to date' refusal. Why: there the right move is to update main and retake, not a hand takeover (BUILD report · swarmai, agent)
- D3 · Also record a refused replay (conflict, merge, too many commits) as taken\_back → Also record a refused replay (conflict, merge, too many commits) as taken\_back. Why: it was the same dead end: its commits were kept at the -hive ref for a takeover by hand, but landed-by-hand then refused it as not prepared (BUILD report · swarmai, agent)
- D4 · Bundles with a stranded base are not replayed and keep their own history at the run's ref (as the task asks) → Bundles with a stranded base are not replayed and keep their own history at the run's ref (as the task asks). Why: no commit of main to place them on; a rerun continues from them on the old base (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 17/26 tool calls
- correctness · review r2: read 100% of its prompt · 2/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 2/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 089a012be1ae: 6 pass, 0 fail, 0 not run
- test · swarmai @ f22c82c45a67: 14 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_hive\_return.py, desktop/src/components/swarm-out/ReturnPanel.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d backend-import-smoke --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d backend-problem-values --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d backend-security-scan --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d skills-lint --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d experts-lint --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d desktop-typecheck --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d desktop-contract-lint --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d desktop-build --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d version-check --run run\_ece58a91 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_ece58a916a8d backend-bvt --run run\_ece58a91 → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_ece58a91: environment: 22 reached walks not run, runtime unavailable (the replay sandbox's IMDS network rule, swarmai-replay-imds.service, is not active on this Hive)
