# # Implement: Swarm Out and Canvas Runs grouped by plan · Audit through DELIVER

Delivered: # Implement: Swarm Out and Canvas Runs grouped by plan Implement the design \`docs/design/2026-11-30-runs-grouped-by-plan.md\` (r3, Chinese) exactly, with the mock \`docs/design/2026-11-30-runs-grouped-b. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | WARN | 1h 51m wall · 1h 51m active · 101.0% budget |
| Quality | WARN | 1/1 verification · 1 red at base · 4/5 findings closed (4 test-closed, confirmed by review) · review coverage: correctness r1 read 72% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.2M comparable · 921k input · 244k output · 81.3M cache reads, not counted · 82.5M billed · $28.51 book cost · host-session responses in the run window · 69.0% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 1×

## Decisions

- D1 · what dispatch-many does with an item that cannot be validated or whose /spec fails → every item is checked (dispatch\_plan.validate with the failing index, then /spec for each) before the plan is written; any failure refuses the whole file, names that index and sends nothing. Why: design §4.1 whole-plan validation; writing the plan only after every spec passes leaves nothing behind on a refusal (DESIGN\_SPEC, agent)
- D2 · plan dispatch of packages of an existing plan when one package's /spec fails → that package's result says why and the others still go out in the one batch (today's per-package behaviour). Why: the plan exists already and its packages are independent dispatches; the whole-file rule is about writing a plan (DESIGN\_SPEC, agent)
- D3 · lead-run children (child\_cli) still on send\_many → moved onto the same dispatch\_plan.send\_batch. Why: design §4.1 says to move them too; same 540 s-per-child ceiling problem (DESIGN\_SPEC, agent)
- D4 · whom scope=all treats as 'this person' → the install's owner (person ""): Swarm Out routes are Host-only and the App asking is the owner; plans and lead-run rows of another person are left out. Why: swarm\_out.\_person\_of gives "" for the owner; routers refuse Swarm Out on a Hive (DESIGN\_SPEC, agent)
- D5 · the mtime skip vs an open plan untouched for days → a plan file (and its sent mark) older than DONE\_SHOWN\_DAYS by mtime is not parsed unless the snapshot has a live run of that plan. Why: keeps the skip's cost win without dropping a plan whose run still runs (DESIGN\_SPEC, agent)
- D6 · the big card's attempts section for a package sent once → shown only from the second attempt on. Why: one attempt repeats the card itself (design-judgment: no redundant data-ink) (DESIGN\_SPEC, agent)
- D7 · cache staleness of scope=all → keyed on the dispatch log's mtime and size, the plans folder's mtime, the snapshot object and a 60 s clock bucket. Why: durations to now must not freeze; the snapshot refreshes about every minute anyway (DESIGN\_SPEC, agent)
- D8 · the task asks for small commits per part → no commits in the run worktree. Why: the pipeline's worktree gate refuses hand commits: the landing makes the one commit (BUILD report · swarmai, agent)
- D9 · the Feature Map replay user could not find uv (it lives under the Hive user's home, which the replay PATH drops) → pip install uv into the shared task-tools python (/var/lib/swarmai/replay/mise) and put it and its node on PATH for the replay. Why: the repo's own CI setup installs uv the same way; nothing in the product changed (BUILD report · swarmai, agent)
- D10 · the walk in the compact viewport → click the card (its track), not its title. Why: in a narrow Canvas the card's time and pill leave its title no width; the card itself opens the big card, and the card must stay unchanged (BUILD report · swarmai, agent)
- D11 · lint:contract was already red on the base (RunOverlay's J/K button titles) → moved them to an i18n key swarmOut.review.withKey. Why: they are the J/K walk this change touches; English reads the same (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · plan dispatch keeps dispatch\_plan.send\_many (4 threads, one /dispatch each). Not taken: each package gets its own 540 s and no shared Brain package / bundle: 5+ packages exceed the 10-minute Bash ceiling (the review's HIGH finding)
- A3 · group the board from plan documents only (a run is drawn where its plan says). Not taken: a run whose plan is unread, failed or owned by another session would vanish from the board (review HIGH); groups must come from the rows

Requirements analysis:

- missing\_edge (R1.2): dispatch-many items today carry a revision from the agent's own spec; with plan packages /spec is run by the CLI per package, so a given revision is ignored → rewritten
- missing\_edge (R5.1): a group whose plan document is not loaded has no unsent packages and no dependency edges; it is still drawn from its rows, items ordered by wp → rewritten
- missing\_edge (R1.3): lead-run children (child\_cli) also use send\_many; the design says to move them too if they go the same path → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 16/28 tool calls
- correctness · review r1: read 72% of its prompt · 18/28 tool calls
- security · review r2: read 100% of its prompt · 14/25 tool calls
- correctness · review r2: read 100% of its prompt · 15/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 6414ba2cfde8: 12 pass, 0 fail, 0 not run
- test · swarmai @ 799ad16fe576: 12 pass, 0 fail, 0 not run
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

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/12/0-0-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/12/1-1-trace.zip
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/12/2-2-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/12/3-3-trace.zip
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/13/0-0-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/13/1-1-trace.zip
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/13/2-2-test-failed-1.png
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/13/3-3-trace.zip
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c58a3de7/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-11-30-session-dispatch-plan.md
- changed paths the targets ignore: backend/tests/test\_plan\_metrics.py, backend/tests/test\_runs\_grouped\_by\_plan.py, backend/tests/test\_swarm\_out\_batch.py, backend/tests/test\_swarm\_out\_ops.py, backend/tests/test\_swarm\_run\_cli.py, desktop/src/components/swarm-out/SwarmOutDashboard.test.tsx, desktop/src/components/swarm-out/planView.test.tsx, desktop/src/components/swarm-out/runGroups.test.tsx, desktop/src/components/swarm-out/sessionRuns.test.tsx, desktop/src/components/swarm-out/swarmOutI18n.test.tsx
- expected results changed by this run:
  - .swarmai/features/features.yaml: + reach: Dispatch two tasks with one dispatch-many from a chat tab, open the tab's Canvas Runs
  - .swarmai/features/features.yaml: + expect: One group named after the plan holds both run cards; a card opens its big card saying the plan, the package and 1 / 2; J goes to the second package
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(page.getByTestId('turn-answer').filter({ visible: true }).last())
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + expect(sid).toBeTruthy();
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(mine).toHaveAttribute('aria-selected', 'true');
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(group).toHaveCount(1);
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(group.getByRole('heading', { name: TITLE })).toBeVisible();
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(group.getByTestId('so-run-card')).toHaveCount(2);
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(runs.getByTestId('so-run-card')).toHaveCount(2); // each run once, both in the group
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(group.getByTestId('so-track').first()).toBeVisible();
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card).toBeVisible();
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card).toBeInViewport({ ratio: 1 });
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W1 · 1 / 2\`);
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W2 · 2 / 2\`);
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card.getByTestId('swarm-out-review-title')).toContainText('Gates read the system record');
  - .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts: + await expect(card).toHaveCount(0);


TEST · swarmai:
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass
- 3 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · python -m scripts.feature\_map replay --affected --run run\_c58a3de7: 31 walks pass, runs-grouped-plan-g7k2 included in both viewports; capabilities-view-6qa4 fails in both viewports and fails the same way on the run's base (base\_results), unrelated to this change

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: .swarmai/features/specs/runs-grouped-plan-g7k2.spec.ts
- swarmai: backend/tests/test\_runs\_grouped\_by\_plan.py
- swarmai: desktop/src/components/swarm-out/RunGroup.tsx
- swarmai: desktop/src/components/swarm-out/runGroups.test.tsx
- swarmai: desktop/src/components/swarm-out/runGroups.ts
