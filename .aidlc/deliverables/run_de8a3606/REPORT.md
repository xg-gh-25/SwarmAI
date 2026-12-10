# Add an agent CLI \`bots change\` whose apply endpoint changes Bot settings only a… · Audit through DELIVER

Delivered: Add an agent CLI \`bots change\` whose apply endpoint changes Bot settings only after a PreToolUse gate records the person's in-chat approval of the exact hashed change for that session, plus visible sa. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 38m 3s wall · 38m 3s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/4 findings closed (5 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · CF-c2e5a153: no mutation check (where a file read runs (event loop or nav pool) changes no result a test can observe; the fix is one line read in the diff) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 872k comparable · 702k input · 170k output · 49.0M cache reads, not counted · 49.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+7 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where is the approval stored? → In daemon memory (core.bots.chat\_change), never on disk. Why: anything the agent can write cannot carry trust (knowledge 61ac3ae3); a daemon restart loses at most a 120 s approval, which the person re-approves (DESIGN\_SPEC, agent)
- D2 · Who may approve? → Only decided\_by == person; a host answer (the dispatching agent on a Hive) records nothing. Why: widening a Bot's reach is the person's decision; the Host is an agent (DESIGN\_SPEC, agent)
- D3 · What does the CLI send? → Its argv, parsed by the same function the gate used. Why: one parser means the gate and the daemon cannot disagree on meaning; any shell expansion difference changes the hash and is refused (DESIGN\_SPEC, agent)
- D4 · Order of applying a mixed change → Check everything first, apply the crux option (network read) first, then visibility and policy under record\_hashes.WRITE\_LOCK with their befores re-checked. Why: the only part that can fail for outside reasons fails before anything local is written (DESIGN\_SPEC, agent)
- D5 · Session approvals (permission\_mgr.approve\_command) → Never read or written by bot\_change\_gate. Why: each change is its own decision; a remembered command would skip the card (DESIGN\_SPEC, agent)
- D6 · Which shapes of command are recognised → Exactly one simple command whose program is the backend binary, no shell metacharacters, no $ beyond the program reference; a composed command naming bots change is denied with the shape to use. Why: what the gate reads must be what runs; a form the gate cannot see still gets no approval at the daemon, so the daemon side is the authority (DESIGN\_SPEC, agent)
- D7 · How does the daemon find the approval an apply is about when a relative change (--read-brain +X) makes a different after once the policy moved? → Approvals are keyed by the parsed command (Spec) and bound by the sha of the full canonical change, so such an apply is refused as stale (with what moved), not as a different change. Why: the refusal says the real cause; the binding is unchanged (BUILD report · swarmai, agent)
- D8 · Should a value already set be part of a change? → Refused by the gate before the card (leave it out). Why: the approved list and the applied list are then the same entries, and the daemon can rebuild with no-ops kept to detect a value that moved (BUILD report · swarmai, agent)
- D9 · The Bots page already showed a failed policy save, but at the top of the page → Also say saved / not saved next to the Save button. Why: the error line is out of sight while editing the policy far below; the task's real case was a save nobody saw fail (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Reuse the v1 land pattern: the CLI first writes a request (prepare), the agent runs a second command with --request that the dangerous\_command\_gate asks about, and run\_owner\_gate-style approved phase writes the authorization. Not taken: two commands and a stored request file the agent can write; the approval would bind a request id, and the request content would have to be re-validated anyway. A1 binds the hash directly with one command.
- A3 · An AskUserQuestion staging card (like context\_staging) the agent asks, adopted by the daemon on the person's pick. Not taken: channel gateways auto-answer AskUserQuestion with the first option (answered\_by auto), the card text is agent-authored and must be rebuilt and compared, and the task asks for the approval card the product shows before an off-machine or dangerous action.
- A4 · Let the person's 'yes' in chat (a quoted user message) authorise an agent call to the page endpoints. Not taken: a genuine yes can be paired with a broader change (knowledge a15b541f); the approval must bind the exact content.

Requirements analysis:

- missing\_edge (R3.1): a three-part change where the crux read fails after the local parts would leave a partial apply. Everything is checked first, the crux change (the only one that reads the network) is applied first, and the local writes follow under the record lock; a crux failure applies nothing. → rewritten
- missing\_edge (R2.1): the existing per-session command approval memory would let a second identical command pass without a card. bot\_change\_gate never reads or writes session approvals; every command is asked. → rewritten
- missing\_edge (R1.1): brain visibility is global, not per Bot, so a visibility-only change needs no Bot id. The Bot id is optional and required only for a policy change. → rewritten

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 12/27 tool calls
- security · review r1: read 100% of its prompt · 14/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 11029d949e2c: 6 pass, 0 fail, 0 not run
- test · swarmai @ 78e7aa8c6a0c: 14 pass, 0 fail, 1 not run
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
- changed paths under no target: AGENTS.md, docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/test\_bots\_chat\_change.py, backend/tests/test\_native\_not\_blocked.py, desktop/src/components/layout/BrainVisibilityControl.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb backend-import-smoke --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb backend-problem-values --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb backend-security-scan --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb skills-lint --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb experts-lint --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb desktop-typecheck --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb desktop-contract-lint --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb desktop-build --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb version-check --run run\_de8a3606 → pass (exit 0 on the run worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_de8a360659eb backend-bvt --run run\_de8a3606 → pass (exit 0 on the run worktree)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_de8a3606: environment: every reached walk reports runtime unavailable on this Hive (swarmai-replay-imds.service, the rule that keeps the replay off the instance metadata service, is not active and needs root to load); nothing was replayed, nothing failed
