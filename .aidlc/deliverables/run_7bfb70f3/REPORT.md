# Review Bots gain an enforced per-Bot bar, silence when clean, a configurable st… · Audit through DELIVER

Delivered: Review Bots gain an enforced per-Bot bar, silence when clean, a configurable stability wait, and following a commented change: own open comments in later reviews, resolving them, follow-up reviews on. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 1m wall · 1h 1m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/9 findings closed (13 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.3M comparable · 1.0M input · 272k output · 62.7M cache reads, not counted · 64.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+1 found on demand) · searched the DDD 3×

## Decisions

- D1 · What is &lt;n&gt; in a follow-up thread id &lt;source&gt;:&lt;change&gt;@&lt;rev&gt;\~&lt;n&gt;? → one more than the follow-up reviews of that change and revision whose review is done in the ledger. Why: deterministic from the ledger: a failed follow-up is retried under the same id, a done one is never offered again (reviewable skips a done thread id) (DESIGN\_SPEC, agent)
- D2 · May a resolve that did not come back resolved be tried again? → no: a ref with any recorded resolve attempt (stage resolving, or a result) is never offered again; a held (person) or not-supported one was not attempted and stays open. Why: same rule as publishing: an unknown outcome is never retried (DESIGN\_SPEC, agent)
- D3 · Which of the Bot's refs are its open comments? → refs the ledger records for this Bot on this change, never attempted to resolve, present in the fetched comments.json on a line (not the review-level comment), published, and not already fixed there. Why: matched by ref only; the review-level summary is not something to fix; a draft the person never published is not followed (DESIGN\_SPEC, agent)
- D4 · A finding whose severity is outside the bar: told to the person or dropped? → dropped and counted with a reason. Why: the person chose not to hear about those severities; only confidence below the bar keeps the told path, as the task says (DESIGN\_SPEC, agent)
- D5 · Where does the poll learn which changes to watch for replies? → core.bots.review.followed(source) reads every Bot's ledger (app data); the crux source takes it as an injectable callable. Why: the ledger stays the one record (A1); poll is per source, not per Bot (DESIGN\_SPEC, agent)
- D6 · Does GitHub get follow-up threads? → no: GitHub cannot resolve here (A4), so a follow-up could only produce nothing; its fetch writes comments.json so a later revision's review still sees the Bot's own open comments. Why: no model session for a result that cannot be acted on (DESIGN\_SPEC, agent)
- D7 · How does a per-Bot stable\_after\_s reach the sources? → runner passes stable\_after\_s to pending only when it differs from the default; triggers passes the smallest value of the Bots on that input to poll. Why: test doubles and sources with the old signature keep working; poll is per source, so it must use the quickest Bot's wait (DESIGN\_SPEC, agent)
- D8 · abandoned / approved shapes for crux are not measured → abandoned = get-cr-info status in DISCARDED/ABANDONED/CLOSED; approved = get-approval-status data.approved true or a status APPROVED; an unreadable answer keeps following. Why: keeping following costs at most a follow-up that resolves the Bot's own comments; stopping on a wrong guess would silently lose replies (DESIGN\_SPEC, agent)
- D9 · Which ref is a review-level comment the Bot must not follow? → the first ref of each drafted batch (top\_ref, recorded; the first ref in older records). Why: \_one always drafts the review-level comment first; a summary is nothing to fix and would keep a change followed forever (BUILD report · swarmai, agent)
- D10 · A followups failure: fail the reviews pending found? → no: the input error is recorded (the wake fails) but the revisions pending found are still reviewed. Why: following is secondary to reviewing a new revision (BUILD report · swarmai, agent)
- D11 · crux comments.json reply link → parentRef is added to a comment only when the page carries one (parentRef or parent\_ref); the poll and followups read replies with get-cr-comments, whose parentRef is measured. Why: the page's allComments shape for replies is not measured; the existing exact-keys contract stays for top-level comments (BUILD report · swarmai, agent)
- D12 · May the Bot resolve a blocking comment under resolve\_review: auto? → never: a blocking comment is kept for the person, who is told it looks fixed. Why: the two review rounds showed every deterministic signal for 'fixed' (a reply, a changed file) is the author's, and an unresolved blocking comment can hold a change from merging; the task forbids anything new that could merge (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Source-owned following: each adapter keeps its own record of the Bot's comments and replies in its app-data poll state and decides what to follow. Not taken: two records of what the Bot wrote (adapter state and ledger) drift apart; the resolve admission must come from the ledger (task: refs the ledger says this Bot wrote), and a lost poll state would forget comments
- A3 · Enforce the bar in the prompt (tell the model the min confidence, severities and silence). Not taken: the task requires enforcement in parse\_review/\_one, not prompts; a model can ignore a prompt
- A4 · GitHub resolving through a GraphQL resolveReviewThread mutation. Not taken: the GitHub adapter's invariant is that GraphQL carries one constant read only (a mutation path widens what a write can reach); the task allows not implementing it, so the executor records not supported

Requirements analysis:

- missing\_edge (R5.4): GitHub resolving needs a GraphQL mutation; the adapter's invariant is that GraphQL carries one constant read only → rewritten
- missing\_edge (R4.1): the review-level comment is one of the Bot's refs but is not a thing to fix → rewritten
- undefined\_term (R6.1): &lt;n&gt; of the follow-up id: one more than the follow-up reviews done for that revision, read from the ledger, so a failed one is retried under the same id and a done one never repeats → rewritten
- missing\_edge (R2.2): a finding outside the severities is dropped (not told): the person chose not to hear about those severities → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/27 tool calls
- correctness · review r1: read 100% of its prompt · 13/28 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ af67624b35b3: 7 pass, 0 fail, 0 not run
- test · swarmai @ 53319193b038: 14 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-08-bots-review.md
- changed paths the targets ignore: backend/tests/test\_bots\_review\_bar.py, backend/tests/test\_bots\_review\_crux\_follow.py, backend/tests/test\_bots\_review\_follow.py, desktop/src/components/layout/BotsReviewBar.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 backend-import-smoke --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 backend-problem-values --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 backend-security-scan --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 skills-lint --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 experts-lint --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 desktop-typecheck --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 desktop-contract-lint --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 desktop-build --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 version-check --run run\_7bfb70f3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_7bfb70f37370 backend-bvt --run run\_7bfb70f3 → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7bfb70f3: environment: all 22 reached walks not\_run, runtime unavailable (the replay IMDS network rule swarmai-replay-imds.service is not active on this Hive machine)
