# Add --plan/--new to the Swarm Out CLI's plan-writing commands with a refusal wh… · Audit through DELIVER

Delivered: Add --plan/--new to the Swarm Out CLI's plan-writing commands with a refusal when a session's plan is not named, and redraw Recently done as one end-time-ordered list of pieces of work. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 0m wall · 1h 0m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/9 findings closed (10 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · CF-57d285e6: no mutation check (the fix is to the test itself (its stubs); the product code it exercises is unchanged by it) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 814k input · 196k output · 46.7M cache reads, not counted · 47.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · what does plan write --plan mean now → unchanged: it rewrites the plan whole, which already adds the packages a file names anew; the skill says the next wave goes in with --plan. Why: an append-only meaning would lose removing a package not sent (DESIGN\_SPEC, agent)
- D2 · what does a single dispatch --new do → writes a one-package plan and sends it through it with the revision the agent's spec showed. Why: a loose run can never be continued; a one-package plan is drawn as its run's row anyway (DESIGN\_SPEC, agent)
- D3 · what title does a continued plan keep → the plan's own title; --title (dispatch-many) or a file title does not rename it. Why: the title names the piece of work, a wave's title names the wave (DESIGN\_SPEC, agent)
- D4 · what is a run's end time on the done list → result.ended\_at, else end.at, else the settle time, else sent\_at. Why: the Recently-done ordering decision orders by the run's end on its Hive (DDD 3d528143) (DESIGN\_SPEC, agent)
- D5 · what does a discarded run's end line show → nothing: endWord returns null for a run that is discarded (one predicate isDiscarded in stage.ts); the row's title line already says Discarded. Why: the run's row carries no discard note, and a second 'Discarded' under the title repeats it (DESIGN\_SPEC, agent)
- D6 · the main chunk passed its size cap by 345 bytes → raise the cap by 2 KiB with its reason in check-bundle-size.mjs. Why: the growth is the Recently-done list drawn by the always-loaded board; a lazy row would flash in (BUILD report · swarmai, agent)
- D7 · POST /plans bounded packages at 20 in the body model, so a rewrite past the cap got a validation error with no --new hint → bound the body at 100 and let swarm\_out\_plans.write refuse past MAX\_PACKAGES with words that say --new. Why: the cap's refusal is the plan's own rule; the body bound only limits size (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Server-side append mode on swarm\_out\_plans.write (an add flag on POST /plans) that merges under the plan lock. Not taken: a second way to change a plan next to the rewrite path the task asks to reuse; the rewrite already holds the frozen-work check under the lock, and only the owner session (one command at a time) writes its plan, so a merge read just before the write cannot race another writer
- A3 · Refuse a no-flag dispatch on the daemon (/dispatch, /plans). Not taken: the person's own dispatches from the panel go through /dispatch too and have no plan to name; the agent's door is the CLI, where the other plan rules (title required, whole file checked) already live

Requirements analysis:

- missing\_edge (R1.1): plan write --plan already rewrites a plan whole and may add packages; changing it to append-only would lose removal of unsent packages -&gt; plan write --plan keeps its rewrite meaning (its file is the whole plan, new packages included); dispatch-many/dispatch --plan merge the plan's current packages with the new ones and post them through that same rewrite route → rewritten
- missing\_edge (R1.4): single dispatch --new: a loose run cannot be continued later -&gt; dispatch --new writes a new one-package plan and sends it through it, with the revision the agent's spec showed → rewritten
- missing\_edge (R2.5): the run row carries no discard note (discard\_note stays in the settle record) -&gt; the row shows Discarded from its stage; no reason text is added → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r1: read 100% of its prompt · 19/26 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d6c2678883c7: 11 pass, 0 fail, 0 not run
- test · swarmai @ c02217a5e0b8: 15 pass, 0 fail, 1 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-11-30-runs-grouped-by-plan.md
- changed paths the targets ignore: backend/tests/test\_plan\_continues.py, backend/tests/test\_runs\_grouped\_by\_plan.py, backend/tests/test\_swarm\_out\_actor.py, backend/tests/test\_swarm\_out\_batch.py, backend/tests/test\_swarm\_out\_ops.py, backend/tests/test\_swarm\_out\_plan\_card.py, backend/tests/test\_task\_spec.py, desktop/src/components/swarm-out/recentlyDone.test.tsx, desktop/src/components/swarm-out/runGroups.test.tsx


TEST · swarmai:
- python -m pytest tests/test\_plan\_continues.py tests/test\_swarm\_out\_plan\_card.py tests/test\_swarm\_out\_card.py tests/test\_swarm\_out\_dispatch\_index.py tests/test\_swarm\_out\_plans.py tests/test\_runs\_groupe → pass (the change's tests and the suites of what it touched, on the reviewed tree)
- scripts.mutation\_check: every fix's mutations (7 + 6 at BUILD, 4 + 2 + 2 for the review's fixes) → pass (21 caught, 0 missed)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass (main chunk 3,837 kB under the raised 3,838 kB cap)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · scripts.feature\_map replay --affected --run run\_89d273e8: environment: 18 reached walks recorded not\_run, the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so on this Hive (system packages not installed)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_plan\_continues.py
- swarmai: desktop/src/components/swarm-out/recentlyDone.test.tsx
