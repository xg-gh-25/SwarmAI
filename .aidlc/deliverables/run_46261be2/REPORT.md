# Keep rerouted EVOLUTION/MEMORY corrections out of G1/G2 raising and out of poli… · Audit through DELIVER

Delivered: Keep rerouted EVOLUTION/MEMORY corrections out of G1/G2 raising and out of policies(), add a dry-run-first, backup-verified re-admission script that uses the S7 relation turn and run\_unit\_v2, and dele. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 44m 30s wall · 44m 30s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/4 findings closed (2 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 731k comparable · 578k input · 153k output · 31.2M cache reads, not counted · 31.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which fact identifies a unit rerouted from an every-turn file? → COALESCE(json\_extract(ingestion\_units.destination,'$.rerouted\_from'), ingestion\_units.rerouted\_from) in EVOLUTION, MEMORY, guarded by json\_valid. Why: pipeline\_v2.\_home stamps it on every rerouted decision (the store the producer declared); the producer's declaration for EVOLUTION / MEMORY says the unit is about the agent or the world, never the Brain's requirement. STEERING / USER / TOOLS reroutes are the person's standing requests and keep today's rule (DESIGN\_SPEC, agent)
- D2 · What does G1 record for a rerouted unit? → Nothing: it is no target (no model call, no row, unit\_basis unchanged). Why: A row would make the skip permanent and claim a judgment that was not made; the lookup is one indexed query per entry (DESIGN\_SPEC, agent)
- D3 · Which submit path declares same / adds? → The S7 review's second turn (s7\_review.relation\_prompt + \_relations with no fork, apply\_relations); only same / adds are kept, overrides and repeats dropped. Why: extract\_llm.\_NOT\_EXTRACTED: no other source writes same / adds; run\_unit\_v2 only resolves them. Re-admission retires nothing and must not inflate the repeat measure with old corrections (DESIGN\_SPEC, agent)
- D4 · Which entries does the relation turn see? → The entries of the every-turn file the unit is declared for (EVOLUTION or MEMORY), ranked by relations\_v2.candidates plus its captured corrections; never its own DDD copy. Why: The re-admission gives the lesson its every-turn home; a same against a DDD entry (often its own copy or a sibling copy) would keep it out (DESIGN\_SPEC, agent)
- D5 · Which units are selected? → written, rerouted from EVOLUTION / MEMORY, no user\_check conclusion in the decision, cognition correction with a user\_quote found in its cited person's message, copy still in its file, no readmit or backfill\_b1 record, no basis\_rejudge row denying it. Why: No user\_check conclusion is the mark G1 uses for 'judged before the check existed'; a recorded answer is never asked again (DESIGN\_SPEC, agent)
- D6 · What happens to an unanswered check or relation turn? → Nothing is recorded for that unit; after three in a row the run stops and exits non-zero; a rerun asks again. Why: An outage must not turn into a permanent 'stays' (the B1 backfill lesson: model-unreachable skipped units for good) (DESIGN\_SPEC, agent)
- D7 · What about B1 (scripts/cdf\_backfill\_user\_words\_timeline.py part 1)? → Remove its unit part; keep its TIMELINE part; the readmission skips units B1 already decided and reuses its verified backup helper. Why: B1 re-decides the same rows and withdraws their DDD copies, which this design forbids; two doors on one set would double-write EVOLUTION (DESIGN\_SPEC, agent)
- D8 · Does health C5 keep reading admitted\_by=repeat? → Yes, unchanged. Why: It reads stored decisions; another install where the door once fired keeps an honest check. Only the live plumbing (pipeline\_v2, overrides.check) is deleted (DESIGN\_SPEC, agent)

## Findings

Considered and not taken:

- A2 · Only exclude rerouted units where policies() selects them; let G1 raise them to user. Not taken: The done criterion requires G1 not to raise them; unit\_basis user on a DDD copy would also make it refuse every weaker override (G3, weaker\_than\_target) and keep the copy sticky as a second home of a lesson that lives in EVOLUTION.
- A3 · Identify rerouted units by the rerouted\_from:&lt;store&gt; text the writer puts in the entry's cand marker. Not taken: A file's text is not provenance: any session can write or copy a marker; the decision record the router wrote is the fact.
- A4 · Re-submit through api\_v2.enqueue\_stored and let the daemon worker decide. Not taken: Enqueue re-resolves evidence against today's stores (session inputs pruned since) instead of the original envelope, does not run the relation turn that declares same / adds, and leaves no synchronous per-unit outcome for the dry run / report.

Requirements analysis:

- missing\_edge (R1.1): Which fact identifies a rerouted unit: pipeline\_v2.\_home stamps destination.rerouted\_from (the store the producer declared) on every rerouted decision since e15eed5c6 (2026-10-30); ingestion\_units.destination holds it, with the legacy rerouted\_from column as fallback. The rerouted\_from text in the in-file cand marker is not used: a file's text is not provenance. → rewritten
- missing\_edge (R2.4): Only the S7 review's second turn declares same / adds (extract\_llm \_NOT\_EXTRACTED: other sources never write them); run\_unit\_v2 only resolves declarations and finds an exact restatement in the destination file. The original payload's declarations named the pool of its own day, so they are replaced. → rewritten
- conflict (R2.3): scripts/cdf\_backfill\_user\_words\_timeline.py part 1 (B1) re-decides the same rerouted units and withdraws their DDD copies, which this design forbids; two doors for the same units would double-write EVOLUTION. Resolution: B1 part 1 is removed (its TIMELINE part stays); units B1 already decided are skipped by the new script. → rewritten
- missing\_edge (R2.3): Selection: state written, rerouted\_from EVOLUTION or MEMORY, no user\_check conclusion in its decision (user\_check never ran: the same mark G1 uses), a correction with a user\_quote found in its cited person's message, its copy still in its file. A unit with a recorded user\_check answer is never asked again. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 13/26 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d9a0e42b23c4: 6 pass, 0 fail, 0 not run
- test · swarmai @ 4f9b90d2defb: 9 pass, 0 fail, 1 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-12-02-correction-loop-gaps.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_cdf\_backfill\_user\_words\_timeline.py, backend/tests/test\_cdf\_every\_turn\_overrides.py, backend/tests/test\_cdf\_lesson\_compounding.py, backend/tests/test\_cdf\_rerouted\_corrections.py, backend/tests/test\_trust\_repeat\_provenance.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde backend-import-smoke --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde backend-problem-values --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde backend-security-scan --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde skills-lint --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde experts-lint --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde version-check --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde backend-bvt --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde lint-terms-diff --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_46261be22bde docs-frontmatter-diff --run run\_46261be2 → pass (work order check on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_46261be2 → not\_run (environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive, so all 21 reached walks were not run)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_46261be2: environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive, so all 21 reached walks were not run
