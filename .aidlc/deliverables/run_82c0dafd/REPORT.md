# 系统化的修 EVOLUTION 膨胀问题 不要一次次打补丁。实现设计 docs/design/2026-11-30-every-turn-weight.md … · Audit through DELIVER

Delivered: 系统化的修 EVOLUTION 膨胀问题 不要一次次打补丁。实现设计 docs/design/2026-11-30-every-turn-weight.md 的 §1.3 ① ② ③（执行计划的 A+B）：relations\_v2.resolve 的修复，并把候选列表的装饰挪出可抄的那一行；写入器把 adds 并进类条目（一个单元一个 op，分片追加作为 archive 步骤，编号不复用，可撤回单. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 3h 7m wall · 3h 7m active · 86.6% budget |
| Quality | WARN | 1/1 verification · 8/10 findings closed (13 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 2.6M comparable · 2.1M input · 486k output · 110.8M cache reads, not counted · 113.4M billed · $49.00 book cost · host-session responses in the run window · 201.3% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 8 · searched the DDD 3×

## Decisions

- D1 · Where is the fold decided: pipeline\_v2 or the writer? → pipeline\_v2 decides (class entry, same file, basis, no overrides) and records version\_vector.fold; the writer re-checks the class against the file it is about to change and writes a block as today when the class is gone or not foldable. Why: the decision belongs with the other relation facts; the writer must not trust a stale decision about bytes it re-reads under the lock (DESIGN\_SPEC, agent)
- D2 · Which class entries can take a fold? → an EVOLUTION ### block with a \*\*Holds:\*\* line whose last line is its own &lt;\!-- cand: --&gt; marker. Why: units.cand\_marker takes the last marker in a block; inserting the fold line before the class's own marker keeps the class's identity and anchor. A hand-written class without a marker would take the folded unit's identity (DESIGN\_SPEC, agent)
- D3 · What basis does a class entry with no recorded basis have? → user (the strongest), as overrides.\_target\_basis does. Why: never fold on a guess about what the class rests on; such a unit is written as its own block, as today (DESIGN\_SPEC, agent)
- D4 · Where does the fold payload (verbatim block, shard path) live in the journal? → archive\_path = the shard, tree\_manifest = {"fold": {...}} (a column ingestion\_unit plans never used). Why: no schema migration; recovery reads the plan from the journal alone (DESIGN\_SPEC, agent)
- D5 · What does the relation of a folded unit point from? → keep derived\_from &lt;unit anchor&gt; -&gt; &lt;class anchor&gt;; writer.\_anchor\_exists also accepts an anchor whose cand marker sits on a fold line of that file. Why: otherwise every fold raises a relation\_skipped alarm (Need You count) and the adds is not recorded (DESIGN\_SPEC, agent)
- D6 · What does a withdrawal of a folded unit record as its original? → the verbatim shard block when found (else the fold line); the shard block gets a '- \*\*Withdrawn\*\* (&lt;date&gt;, &lt;status&gt;)' line in the target step of the redact plan, idempotently. Why: withdrawn.restating matches a later unit's text against the record's text: a fold line carries only the title, so a user-withdrawn lesson would be written again (DESIGN\_SPEC, agent)
- D7 · How are the shard and Holds counted for numbering? → \_next\_evolution\_id takes the shard texts; it counts ### &lt;prefix&gt;N headings in every shard, every number on a Holds line and on fold lines in the main file, plus withdrawn texts, as today. Why: design I4; a number must never be reused (DESIGN\_SPEC, agent)
- D8 · Where does the \*\*Holds:\*\* pattern live? → writer.is\_class\_entry, imported lazily by relations\_v2.resolve. Why: test\_i6\_no\_pattern\_reads\_what\_a\_unit\_says forbids content regexes in the decision modules; the class-entry format is the writer's (BUILD report · swarmai, agent)
- D9 · Live class entries without their own cand marker (9 of 17 today: C046, C204-C211) → not foldable; units adding to them are written as blocks, as today. Why: a fold line's marker would become the block's identity, so withdrawing the folded unit would resolve to the whole class; giving those classes a marker belongs to the backfill (part 4) (BUILD report · swarmai, agent)
- D10 · Existing tests that parse the old listing line → updated test\_cdf\_extraction\_at\_task\_end (open gap mark) and test\_cdf\_agent\_decides\_review\_fixes (fake model's ref parser) to read the mark on the next line; extended test\_brain\_knowledge for shards and Holds. Why: the listing format change is the fix (part 1) (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Two journal ops per fold (shard append, then class rewrite). Not taken: op\_id is per unit and inserted with INSERT OR IGNORE, so the second op is silently dropped; recovery marks a unit written once any plan is done, so a crash between the two loses the fold for good (design 1.3 part 2, TECH cc5c3110).
- A3 · A new op\_kind ('ingestion\_fold') with its own columns for the shard payload. Not taken: ingestion\_writes.op\_kind has a CHECK constraint; a new kind needs a table-rebuild migration, and readers that select op\_kind='ingestion\_unit' (detect\_out\_of\_band, \_archive\_fields, change feeds) would stop seeing folded units.
- A4 · Keep asking the extractor to rewrite the whole class and declare overrides. Not taken: 0 of 130 writes took effect since 11-03 (design 1.2 root cause two); external-basis units can never override.

Requirements analysis:

- missing\_edge (R2.1): a class entry whose last line is not its own cand marker (hand-written): a fold line with a cand marker added inside it would become the block's identity (units.cand\_marker takes the last marker) and change its anchor → rewritten
- missing\_edge (R2.1, R2.6): a unit that adds to a class and also declares overrides: overrides.apply retires targets through the new unit's anchor, which a fold line is not → rewritten
- missing\_edge (R1.4): a second unit of the same review declares the class by its pre-fold id; class headings start with ### C&lt;n&gt; and are unique in the file → rewritten
- missing\_edge (R2.2): op\_id is per unit and INSERT OR IGNORE: a second op for the fold would be silently dropped, and recovery marks a unit written once any plan is done → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 20/26 tool calls
- correctness · review r2: read 100% of its prompt · 14/25 tool calls
- security · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 13/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 37932a4e8bdc: 3 pass, 0 fail, 0 not run
- test · swarmai @ e9c2e33f424d: 7 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

## Feature checks

**swarmai**:
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/6/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_82c0dafd/artifacts/feature-checks/swarmai/18/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_brain\_knowledge.py, backend/tests/test\_cdf\_agent\_decides\_review\_fixes.py, backend/tests/test\_cdf\_extraction\_at\_task\_end.py, backend/tests/test\_evolution\_class\_fold.py


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_evolution\_class\_fold.py tests/test\_cdf\_v2\_writer.py tests/test\_cdf\_writer\_core.py tests/test\_brain\_knowledge.py tests/test\_ → pass
- perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_cdf\_v2\_pipeline.py tests/test\_cdf\_s7\_review.py tests/test\_cdf\_every\_turn\_overrides.py tests/test\_cdf\_v2\_reinforce.py tests/ → pass
- perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_cdf\_v2\_e2e.py tests/test\_replay\_tab\_limit.py tests/test\_dynamic\_tab\_scaling.py -q --timeout=60 -p no:cacheprovider --maxfai → pass
- .venv/bin/python ../scripts/smoke\_import.py → pass
- .venv/bin/python ../scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_82c0dafd → pass

Tests were not run again after main moved: tests carried over a main move: swarmai (main 2921363dd42a-&gt;1f57320e8765): main's new commits change none of the run's files, so the TEST report from before the sync stands
