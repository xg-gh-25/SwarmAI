# # Implement the session dispatch plan (design option A, plus B2) · Audit through DELIVER

Delivered: # Implement the session dispatch plan (design option A, plus B2) Read the whole design first: \`docs/design/2026-11-30-session-dispatch-plan.md\` in the swarmai repository (r2). It is the spec. Implemen. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 2m wall · 1h 2m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 7/8 findings closed (6 test-closed, confirmed by review) · review coverage: security r1 read 80% of its prompt; correctness r1 read 73% of its prompt, stopped at its 28-call cap |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 869k input · 254k output · 67.0M cache reads, not counted · 68.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 5 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Who writes &lt;plan&gt;.sent.json and is there a plan.dispatch route? → dispatch\_spec's plan branch marks the package under the plan lock before anything is sent and unmarks it only on a plain refusal with no log row; no extra route, so the ops table gains two rows (plan.write, plan.view) and the design's third row is corrected. Why: one writer in the daemon; every ops row must be a served route (tests/test\_swarm\_out\_ops.py) (DESIGN\_SPEC, agent)
- D2 · Where does the session-plan store live? → core/swarm\_out\_plans.py beside the pure core/dispatch\_plan.py. Why: keeps the shared format testable without files, the daemon store next to the other swarm\_out\_\* modules (DESIGN\_SPEC, agent)
- D3 · How is a plan dispatch bound to the package it names? → the dispatch's brain, task, acceptance, execution, returns, mode and base must equal the package's (with again, the task may carry the appended correction section). Why: otherwise a count could cover different work, which is what the frozen fields prevent (DESIGN\_SPEC, agent)
- D4 · Where do done / closed and their times come from? → the snapshot row's stage, else the settle record's closed\_state; times from the settle record (verdict/handled/landed/settled/abandoned at). Why: both are Swarm Out's own records, nothing new is stored (DESIGN\_SPEC, agent)
- D5 · What happens to tests that reach swarm\_run.\_INFLIGHT / \_DISPATCH\_LOCK? → point them at dispatch\_plan, where the counters now live; swarm\_run keeps MAX\_WP\_DISPATCHES / MAX\_RUN\_DISPATCHES and passes them. Why: a monkeypatch of a name nothing reads would weaken those tests silently (DESIGN\_SPEC, agent)
- D6 · What does the Swarm Run card show for packages? → the PlanView component from GET /plans?run=, replacing RunList's pending list; swarm\_run.view drops not\_dispatched once nothing reads it. Why: one component for both surfaces (P9), after edges kept for dispatched children (B2) (DESIGN\_SPEC, agent)
- D7 · Where does the Swarm Run card put the plan? → above the children's list. Why: the same place as in the Canvas Runs tab (above Running); the overview first (BUILD report · swarmai, agent)
- D8 · Measured cost on the send path (the digest) → the plan line costs 0.3 ms per plan (20 packages, 290 snapshot rows); a block with 10 runs of one plan 2.3 ms vs 1.9 ms without; runs in asyncio.to\_thread already. Why: a later run of a plan already in the block is skipped before any read (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Session plans written by the CLI under a file lock, like children.json. Not taken: the CLI's file lock and the daemon's \_OWNERS\_LOCK are not one lock, and hand\_over/adopt run in the daemon; the design's review (finding 4) already rejected it
- A3 · A separate POST /plans/{plan}/dispatch route that runs the whole plan dispatch in the daemon. Not taken: duplicates dispatch\_batch and the per-package spec/revision step; the design keeps the CLI's per-package /spec then /dispatch (child\_cli.\_send\_one), and the daemon's plan check inside dispatch\_spec already gives one writer of the sent mark

Requirements analysis:

- missing\_edge (R2.4): an unready package dispatched anyway: dependencies are advisory by design (decision 292aaf78) → rewritten
- missing\_edge (R3.1): a dispatch that may have been sent (504 / no answer) keeps the package marked as being sent so the plan cannot change it until verified → rewritten
- missing\_edge (R1.2): the cycle check is a behaviour change for lead runs: a cycle child plan accepted before is refused now; said in the commit → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 80% of its prompt · 11/28 tool calls
- correctness · review r1: read 73% of its prompt · 33/28 tool calls · stopped at the cap
- security · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ c006d6f8c440: 12 pass, 0 fail, 0 not run
- test · swarmai @ 20876d529d1b: 12 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-30-session-dispatch-plan-mock.html, docs/design/2026-11-30-session-dispatch-plan.md
- changed paths the targets ignore: backend/tests/test\_dispatch\_plan.py, backend/tests/test\_swarm\_out\_actor.py, backend/tests/test\_swarm\_out\_follow.py, backend/tests/test\_swarm\_out\_ops.py, backend/tests/test\_swarm\_out\_plans.py, backend/tests/test\_swarm\_run\_children.py, backend/tests/test\_swarm\_run\_cli.py, desktop/src/components/swarm-out/planView.test.tsx, desktop/src/pages/chat/components/\_\_tests\_\_/SwarmRunCard.test.tsx


TEST · swarmai:
- python scripts/smoke\_import.py → pass (backend import smoke)
- python scripts/lint\_problem\_values.py → pass (problem values)
- python scripts/security\_scan.py → pass (security scan)
- python scripts/lint\_skills.py → pass (skills lint)
- python scripts/lint\_experts.py → pass (experts lint)
- npx tsc --noEmit → pass (desktop typecheck)
- npm run lint:contract → pass (contract lint)
- npm run build → pass (desktop build within the bundle caps)
- bash scripts/sync-version.sh check → pass (version check)
- bash scripts/run\_bvt.sh → pass (the BVT allowlist (1568 tests), with uv on PATH as CI has it; it first found backend/generated/apps\_index.json stale (the s\_swarm-out skill edit moves a package digest), regenerated with scripts/gener)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9275646a: runtime unavailable on this Hive: the pinned Chromium cannot load libnspr4/libnss3, and the replay IMDS network rule is not in force; all 16 reached features reported not\_run for that environment reason

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/dispatch\_plan.py
- swarmai: backend/core/swarm\_out\_plans.py
- swarmai: backend/tests/test\_dispatch\_plan.py
- swarmai: backend/tests/test\_swarm\_out\_plans.py
- swarmai: desktop/src/components/swarm-out/PlanView.tsx
- swarmai: desktop/src/components/swarm-out/planView.test.tsx
- swarmai: docs/design/2026-11-30-session-dispatch-plan-mock.html
