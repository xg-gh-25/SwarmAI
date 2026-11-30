# # Implement: a dispatch plan shows as a live DAG card in the chat · Audit through DELIVER

Delivered: # Implement: a dispatch plan shows as a live DAG card in the chat The design and its mock are in this repository: \`docs/design/2026-11-30-plan-dag-in-chat.md\` (r2) and \`docs/design/2026-11-30-plan-dag. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 20m wall · 1h 20m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/8 findings closed (12 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.7M comparable · 1.3M input · 334k output · 90.0M cache reads, not counted · 91.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0

## Decisions

- D1 · one card per plan or per call → one card per call; the second of the same plan in one turn is compact. Why: design §9: the person needs the graph next to each dispatch sentence; compact avoids two identical graphs in a turn (DESIGN\_SPEC, agent)
- D2 · query by ?session= or a new ?plan= → ?plan=&lt;id&gt;. Why: design §9: a handed-over plan and plans done more than 3 days ago would vanish from ?session= (DESIGN\_SPEC, agent)
- D3 · colours that differ from STAGE\_TONE\_KIND → agent-handled needs\_answer/awaiting are busy, closed is error, done text muted. Why: design §4.5: only waitsOnPerson is amber (DESIGN\_SPEC, agent)
- D4 · where the plan text for a channel comes from → derive(packages, plan rows, facts={}) + render\_text, no snapshot read. Why: design §4.1 cost: the card is on the Bash result path (DESIGN\_SPEC, agent)
- D5 · the direct path: what of this plan's rows in the call's window that the JSON does not list → they are claimed by this card and listed as sent (a maybe\_sent item whose row exists is moved to sent). Why: what went out comes from the log, not the text; claiming them keeps the sweep from drawing a second card (BUILD report · swarmai, agent)
- D6 · no such plan on ?plan= → the frontend store treats it as a failure (the card says it cannot draw the graph and lists what was sent). Why: design §4.7: never a blank (BUILD report · swarmai, agent)
- D7 · where the per-turn compact set lives → the orchestrator's turn carry (plans\_drawn), applied after both paths. Why: the turn is the orchestrator's; the card module stays turn-agnostic (BUILD report · swarmai, agent)
- D8 · main chunk over its size cap → load PlanGraph lazily in RunGroup and PlanView instead of raising the cap. Why: the build's own gate prefers a dynamic import; PlanCard and SwarmRunCard were lazy already (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · keep the dispatch cards and render the pasted text graph as a diagram. Not taken: parses model text, which the dispatch card's rule forbids (cards come from records), and stays a stale snapshot
- A3 · one link line in the chat, the graph only in Canvas Runs. Not taken: the person asked for the graph in the conversation itself

Requirements analysis:

- missing\_edge (R1.6): the plan file is unreadable when rows are claimed: without a fallback the rows would show nothing → rewritten
- missing\_edge (R1.3): two parallel Bash calls overlapping over the same row: the direct path marks each dispatch id before drawing, the sweep skips claimed ids → rewritten
- missing\_edge (R3.3): zone ids must not use the content index, which changes at reconcile; the backend assigns cardId → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/27 tool calls
- correctness · review r1: read 100% of its prompt · 18/28 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d32118322a37: 9 pass, 0 fail, 1 not run
- test · swarmai @ 463a482a1d28: 12 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-30-session-dispatch-plan.md
- changed paths the targets ignore: backend/tests/test\_channel\_gateway.py, backend/tests/test\_context\_injector.py, backend/tests/test\_swarm\_out\_batch.py, backend/tests/test\_swarm\_out\_dispatch\_index.py, backend/tests/test\_swarm\_out\_plan\_card.py, backend/tests/test\_swarm\_out\_plans.py, desktop/src/components/swarm-out/planGraphFails.test.tsx, desktop/src/components/swarm-out/planLayout.test.ts, desktop/src/components/swarm-out/planView.test.tsx, desktop/src/components/swarm-out/runGroups.test.tsx
- expected results changed by this run:
  - .swarmai/features/features.yaml: + reach: In a chat tab, the agent dispatches two tasks with one dispatch-many
  - .swarmai/features/features.yaml: + expect: One plan card (no dispatch card) with both packages as nodes, still there after a reload; a node opens its big card saying the plan, the package and 1 / 2; J goes to the other package
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(view(page)('turn-answer').last()).toContainText('Both packages went out as one plan', { timeout: 60\_000 });
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + expect(sid).toBeTruthy();
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(cards).toHaveCount(1);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(view(page)('dispatch-card')).toHaveCount(0);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(card.getByTestId('plan-card-bar')).toContainText('Dispatched W1, W2 to Hives');
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(card.getByTestId('plan-card-title')).toHaveText(TITLE);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(graph.getByTestId('so-plan-pkg')).toHaveCount(2);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(mine).toHaveAttribute('aria-selected', 'true');
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(again.getByTestId('so-plan-pkg')).toHaveCount(2);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(big).toBeVisible();
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(big.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W1 · 1 / 2\`);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(big.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W2 · 2 / 2\`);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: + await expect(big).toHaveCount(0);


TEST · swarmai:
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- backend/.venv/bin/python scripts/lint\_skills.py → pass
- backend/.venv/bin/python scripts/lint\_experts.py → pass
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass (main chunk 3,824 kB of 3,832 kB (PlanGraph lazy in RunGroup and PlanView))
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (1583 tests)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · .venv/bin/python -m scripts.feature\_map replay --affected --run run\_4960bfad: runtime unavailable on this Hive: the pinned Chromium cannot load libnspr4.so, libnss3.so, libnssutil3.so (system packages not installed); every reached walk, plan-card-dag-p4c8 included, recorded not\_run

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: .swarmai/features/fixtures/model/scripts/plan-card.yaml
- swarmai: .swarmai/features/specs/plan-card-dag-p4c8.spec.ts
- swarmai: desktop/src/components/swarm-out/PlanGraph.tsx
- swarmai: desktop/src/components/swarm-out/planGraphFails.test.tsx
- swarmai: desktop/src/components/swarm-out/planLayout.test.ts
- swarmai: desktop/src/components/swarm-out/planLayout.ts
- swarmai: desktop/src/pages/chat/components/PlanCard.tsx
- swarmai: desktop/src/pages/chat/components/\_\_tests\_\_/AssistantMessageView.planCardFails.test.tsx
- swarmai: desktop/src/pages/chat/components/\_\_tests\_\_/PlanCard.test.tsx
