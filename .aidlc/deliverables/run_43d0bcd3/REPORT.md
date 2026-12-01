# # The dispatching session lands its runs, person-only files included · Audit through DELIVER

Delivered: # The dispatching session lands its runs, person-only files included ## The problem (Host, 2026-12-01) A Hive run returned \`.swarmai/pipeline.toml\`. \`return-land\` refused the dispatching agent (\`core/. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 28m 51s wall · 28m 51s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/5 findings closed (6 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 681k comparable · 538k input · 143k output · 31.3M cache reads, not counted · 32.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 4 (+1 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which files must --reviewed name in a hand landing? → every person-only file the run returned (base..tip), dropped or not, scoped &lt;url&gt;::&lt;path&gt; like --dropped when several repositories returned it. Why: git cannot tell a dropped file from one landed in an unnamed commit (decision 685f390b), so the checkable set is the returned one (DESIGN\_SPEC, agent)
- D2 · How is the reviewed set checked in a child merge of several children? → after preparing every named child, the union of their person-only files must equal the --reviewed set, else the whole merge is refused before the chain moves. Why: the named set belongs to the command; refusing per item would leave a merge half done on a typo (DESIGN\_SPEC, agent)
- D3 · Where is the person-only set read from? → git over the landing's base..tip, plus the review's files and protected files. Why: the review list is capped at 300 files; the held set must not depend on the cap (DESIGN\_SPEC, agent)
- D4 · Does the person's own landing from the card need --reviewed? → no: the card's Land is the person's judgment, unchanged. Why: the task only adds the requirement to the dispatcher's landing (DESIGN\_SPEC, agent)
- D5 · How is an abbreviated --reviewed kept from slipping past the gate's literal match? → the return-land, landed-by-hand and child merge subparsers set allow\_abbrev=False. Why: argparse accepts unique prefixes by default (DESIGN\_SPEC, agent)
- D6 · Where does the child-merge instruction to name --reviewed live? → in the merge's own refusal text, not the BUILD card. Why: the BUILD card is at its 5,000-char lint limit; the refusal appears exactly when the files are held and names what to pass (BUILD report · swarmai, agent)
- D7 · Should land\_blocker's advice still say 'leave it for the person to land'? → no: the errored-check refusal now says re-run or take over. Why: the person's rule: nobody hands a Hive run to the person to land (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Drop the person-only refusal for the dispatcher entirely (no --reviewed). Not taken: the task keeps an explicit, recorded review of the files that configure agents or run code; without a named list nothing on the card says the dispatcher read them
- A3 · A daemon-side main-agent proof (require the gate-exported SWARM\_TURN\_ID in the request body for a reviewed landing). Not taken: the turn id is as forgeable as the command text (same OS user, caller key shared with sub-agents) and adds a failure for sessions without a turn id; the gate's agent\_id check is the existing, tested precedent for rule and withdraw commands

Requirements analysis:

- missing\_edge (R1.2): the review list is capped at 300 files, so a person-only file beyond the cap would not be seen; the held set is read from git over base..tip → rewritten
- missing\_edge (R2.2): a dropped person-only file cannot be told apart from one landed in an unnamed commit (decision 685f390b), so every returned person-only file must be named --reviewed, dropped or not → rewritten
- missing\_edge (R3.1): child merge also read the capped review files; the held set is read from git over the child's base..tip → rewritten
- missing\_edge (R4.2): the daemon cannot tell a sub-agent from the main agent (same caller key); the run\_owner\_gate sees agent\_id and already refuses sub-agents for rule and withdraw commands, so the same check covers --reviewed → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 10/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 12/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 54a6a895d70d: 6 pass, 0 fail, 0 not run
- test · swarmai @ 0a72ef33e325: 8 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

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
- changed paths the targets ignore: backend/tests/test\_hive\_return.py, backend/tests/test\_hive\_run\_funnel.py, backend/tests/test\_person\_only\_reviewed.py, backend/tests/test\_swarm\_out\_actor.py, backend/tests/test\_swarm\_out\_landed\_by\_hand.py, backend/tests/test\_swarm\_run\_cli.py, backend/tests/test\_zero\_touch.py, desktop/src/components/swarm-out/funnel.test.tsx


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_person\_only\_reviewed.py tests/test\_hive\_return.py tests/test\_swarm\_out\_landed\_by\_hand.py tests/test\_swarm\_run\_cli.py tests/test\_sw → pass (501 passed: the change's tests and the hive\_return, child\_merge, swarm\_out\_ops, swarm\_out\_settle, actor, funnel and gate suites)
- python scripts/smoke\_import.py → pass (exit 0)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (exit 0)
- python scripts/lint\_skills.py → pass (exit 0)
- python scripts/lint\_experts.py → pass (exit 0)
- npx tsc --noEmit → pass (exit 0)
- npx vitest run src/components/swarm-out → pass (41 files, 399 tests passed (the swarm-out components this change touches))
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_43d0bcd3 → not\_run (environment: the pinned Chromium cannot load libnspr4/libnss3 on this Hive, and the replay IMDS network rule is not active; all 18 reached walks report not\_run (runtime unavailable), none failed)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_43d0bcd3: environment: the pinned Chromium cannot load libnspr4/libnss3 on this Hive, and the replay IMDS network rule is not active; all 18 reached walks report not\_run (runtime unavailable), none failed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_person\_only\_reviewed.py
