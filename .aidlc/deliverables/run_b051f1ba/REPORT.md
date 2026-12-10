# # W3 · Command delivery in SHIP with a per-repository grant (design §5 step 3, … · Audit through DELIVER

Delivered: # W3 · Command delivery in SHIP with a per-repository grant (design §5 step 3, core part only) Design: Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-10-internal-overlay.md in the SwarmAI. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 56m 27s wall · 56m 27s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 10/11 findings closed (15 reported; within 10 lines of one file they count once) (9 test-closed, confirmed by review) · review coverage: security r2 read 76% of its prompt · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 790k input · 240k output · 37.9M cache reads, not counted · 38.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 4 (+1 found on demand)

## Decisions

- D1 · Where does the rebase happen, given SHIP never writes the person's checkout? → A throwaway detached git worktree (shared object store), no hooks, rebase.updateRefs off; deliver runs in the person's checkout with the rebased range. Why: keeps the checkout untouched while the rebased commits exist for a command run in the checkout (BUILD report · swarmai, agent)
- D2 · How is a failure raised? → Straight to one Needs You item (id = failure fingerprint) naming the owner sessions, not through the owner wake. Why: design section 5 step 3 hands it to the deliverer as one Needs You item; the stable id keeps it to one (BUILD report · swarmai, agent)
- D3 · What do the fake commands' contract look like? → deliver\_command &lt;file&gt; &lt;range&gt;, prints the review reference as its last line, SWARM\_SHIP\_REVIEW carries an earlier review to update; readback\_command &lt;ref&gt; &lt;range&gt; prints {state, description, commits}. Why: a generic contract a private wrapper can meet; the real command comes later from the person's private package (BUILD report · swarmai, agent)
- D5 · Should SHIP hand an earlier review to the deliver command to update? → No: the deliver command creates the branch's review or updates the open one it made itself. Why: the earlier review could only come from the ledger, which a session can write; every guard on that path (format check, ownership check, a Bash regex gate) was bypassable or blocked ordinary work in review, and deleting the path removes the whole class (TEST report · swarmai, agent)

## Findings

Requirements analysis:

- missing\_edge (R2.1): the ship-loop design forbids rebasing the shared checkout; the rebase is done in a throwaway detached worktree sharing the object store, so the rebased commits exist for the deliver command run in the person's checkout while the person's branch and working tree are untouched → rewritten
- missing\_edge (R2.8): a code review does not put the local shas on origin, so delivered landings stay above origin; the ledger marks each landing delivered (review reference) and a later delivery passes the previous open review reference to the command in SWARM\_SHIP\_REVIEW so it can update it → rewritten
- missing\_edge (R2.6): the existing SHIP facts wake the owner session first; a delivery failure is raised straight as one Needs You item that names the owner sessions and can be dispatched to one, as the design section 5 step 3 says → rewritten
- missing\_edge (R1.3): a broken setting on a command-delivery repository must never fall back to git push, so any delivery value other than push fails closed → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 11/26 tool calls
- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 76% of its prompt · 19/27 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 5/26 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ ad5a72dd80f8: 5 pass, 0 fail, 0 not run
- test · swarmai @ 21a924bfe433: 11 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-01-ship-loop.md
- changed paths the targets ignore: backend/tests/test\_protected\_paths.py, backend/tests/test\_ship\_delivery.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 backend-import-smoke --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 backend-problem-values --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 backend-security-scan --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 skills-lint --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 experts-lint --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 version-check --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 lint-terms-diff --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 docs-frontmatter-diff --run run\_b051f1ba → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b051f1bac301 backend-bvt --run run\_b051f1ba → pass
- .venv/bin/python -m pytest tests/test\_ship\_delivery.py -q -p no:cacheprovider --timeout=60 -x → pass
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b051f1ba: all 22 reached walks not run: runtime unavailable on this host (the replay network rule that keeps swarm-replay off the instance metadata service is not in force here); the change touches no desktop file
