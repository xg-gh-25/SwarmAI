# Record source facts, what/decisions/direction and findings on every finished re… · Audit through DELIVER

Delivered: Record source facts, what/decisions/direction and findings on every finished review, serve them with live status and a rule-computed advice from a person-only route, and render them as a three-group t. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 43m 23s wall · 43m 23s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 6/6 findings closed (7 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 858k comparable · 692k input · 166k output · 41.6M cache reads, not counted · 42.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where does an abandoned change go in the advice rule, which names only merged and not merged? → Rule order: merged with an open blocking comment -&gt; fix\_after\_merge; abandoned -&gt; none; open blocking -&gt; wait; conflict/duplicate -&gt; dont\_approve; open -&gt; approve; else -&gt; none. The page says 已放弃 for an abandoned none. Why: Rule 4 read literally would advise approving an abandoned change (DESIGN\_SPEC, agent)
- D2 · Which comment states count as an open blocking comment? → Every state but fixed: open, draft, kept (not written on the change) and unknown (live read failed, or the source keeps no state for it). Why: The advice must never say approve while a blocking finding may still stand; an unknown state is shown as unknown, not hidden (DESIGN\_SPEC, agent)
- D3 · Who may read GET /api/bots/{id}/reviews? → Only the person (require\_person); the page sends the caller key on this read (callerKeyOnRead). Why: It makes live reads with the person's own logins; the other detail reads answer any caller, so the request's 'same rule' is taken as the person-only rule of the Bot routes that act for the person (DESIGN\_SPEC, agent)
- D4 · Which other changes does the review prompt list for judging a duplicate? → Changes of the same source sharing at least one package with this one, from this Bot's done reviews of the last 7 days and this wake's other threads, at most 30, title and what only, fenced as untrusted data. Why: Another package's change may belong to a private repository; a comment on a public one must have no way to carry its title (DESIGN\_SPEC, agent)
- D5 · How are live reads bounded? → At most 60 rows read live, 4 at a time, the whole read waiting at most 20 s; a successful read cached 60 s per (source, change, revision, refs); a failed, late or skipped read falls back to the recorded status (a later follow stop record wins over the review's) with live false and the reason. Why: The page must answer even when a source hangs; caching only successes means the next open retries (DESIGN\_SPEC, agent)
- D6 · How is a live read addressed for an old record without the thread's ref? → New records keep thread\_ref (the thread's whole ref); for a record without it, the ref is rebuilt from source, change, revision and url. input\_measures uses thread\_ref too. Why: GitHub's comment\_states needs the head sha and host from the ref; the measures read built a ref without them, so GitHub comment states were never read (DESIGN\_SPEC, agent)
- D7 · Are what/decisions/direction checked against ticket quotes? → No: links stripped, mentions broken, length-bounded and redaction-checked like the other fields, but no ticket-quote check, because they never leave the person's record. Why: The ticket-quote check exists to keep a ticket's text off the change; these fields are never written there (DESIGN\_SPEC, agent)
- D8 · How does the GitHub change\_state read review states without naming a review event in the module (a test guards that no APPROVE / REQUEST\_CHANGES text exists there)? → Review states are compared lower-cased. Why: The guard's intent (no code path can send another event) holds: \_api still refuses any event but COMMENT, and this is a read (BUILD report · swarmai, agent)
- D9 · What key names another change in the prompt's other-changes list? → id, never change. Why: change is the key that names the change under review in the prompt; a second one could be taken for it (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Compute the table on the desktop from the ledger summary and the existing published-comments / kept-comments reads, reading live state from each source in the browser. Not taken: The desktop cannot reach the sources (MCP and gh run in the backend with the person's logins); the advice would be computed in two places; findings are not in those reads.
- A3 · Keep the live status in the ledger, refreshed by the poll loop for every reviewed change. Not taken: Adds a second record of change state that drifts from the source (the ledger stays the one record of what the Bot wrote, not of the source's state), and polls changes nobody looks at; the request asks for a read when the page asks.

Requirements analysis:

- missing\_edge (R5.2): The request's five advice rules do not name an abandoned change; rule 4 'not merged' would advise approving an abandoned change. → rewritten
- conflict (R4.4): The request says 'the same caller rule as the other Bot detail routes', but those reads answer any caller; this route makes live reads with the person's own logins, so it answers only the person (require\_person) and the page sends the caller key on this read (callerKeyOnRead), as the ship status reads do. → rewritten
- missing\_edge (R5.7, R4.2): A comment state can be unknown (a live read failed, or GitHub keeps no thread for a comment moved into the review body) or the comment was kept for the person; the rule must not advise approve while a blocking finding may be open. → rewritten
- missing\_edge (R2.6): Judging duplicate needs the other changes; listing changes of other packages could carry a private repository's title into a comment on a public one, so only changes sharing a package of the same source are listed. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/27 tool calls
- correctness · review r1: read 100% of its prompt · 16/27 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 007a265271f4: 7 pass, 0 fail, 0 not run
- test · swarmai @ 81bde6660f6b: 14 pass, 0 fail, 1 not run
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
- changed paths the targets ignore: backend/tests/test\_bots\_review.py, backend/tests/test\_bots\_review\_crux.py, backend/tests/test\_bots\_review\_table.py, desktop/src/components/layout/BotReviewTable.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 backend-import-smoke --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 backend-problem-values --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 backend-security-scan --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 skills-lint --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 experts-lint --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 desktop-typecheck --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 desktop-contract-lint --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 desktop-build --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 version-check --run run\_3c45d499 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_3c45d4994006 backend-bvt --run run\_3c45d499 → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_3c45d499: all 22 reached walks not run: runtime unavailable (the replay sandbox's metadata-service network rule is not in force on this machine: swarmai-replay-imds.service is not active)
