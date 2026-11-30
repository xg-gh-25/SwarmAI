# 找到 pre\_send 变慢的原因, 出系统化解决方案。实现设计 docs/design/2026-11-30-every-turn-weight.md 的 … · Audit through DELIVER

Delivered: 找到 pre\_send 变慢的原因, 出系统化解决方案。实现设计 docs/design/2026-11-30-every-turn-weight.md 的 §2.3 ① ② ③（执行计划的 D）：每个 DDD 文件一份已备好的检索语料（文本、section、条目单元、词频和倒排索引），按 (路径, st\_mtime\_ns, 大小) 再加内容哈希做键，有界、带锁、只读值，所有 DDD 读者共用；s. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 37m wall · 1h 37m active · 45.0% budget |
| Quality | WARN | 1/1 verification · 1 not run · 5/5 findings closed (6 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.3M comparable · 981k input · 285k output · 45.8M cache reads, not counted · 47.1M billed · $22.71 book cost · host-session responses in the run window · 96.9% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 5 (+2 found on demand) · searched the DDD 4×

## Decisions

- D1 · Which stamp detects a same-size, same-mtime replacement that R1.3 requires to be seen? → (st\_mtime\_ns, st\_size, st\_ctime\_ns, st\_ino, st\_dev); a mismatch re-reads the file and keeps the built corpus when its blake2b content digest is unchanged. Why: With (mtime, size) alone that replacement never mismatches; ctime and inode change on every write or rename and cannot be set back by user tools. The content-hash confirm keeps a touch or chmod from rebuilding the index. Same convention as core.ingestion.units.parse\_units and core.term\_map (DESIGN\_SPEC, agent)
- D2 · Build all views of a DDD file at once, or on first use? → On first use: each view (sections, entries, units, and their indexes) is a functools.cached\_property of the frozen DocCorpus. Why: The units view (addressing.\_file\_units with unit ids, \~70 ms on TECH.md) is needed only for docs that got a section hit; a race on first use computes the same pure value twice, which is harmless, as in memory\_index.\_bm25\_tokenize\_doc (DESIGN\_SPEC, agent)
- D3 · How does a reader that only holds docs\_text (base, {doc: text}) reach the prepared corpus without changing its signature? → ddd\_corpus.lookup(text) returns the cached corpus whose text is that very object (identity); a text not from the cache, e.g. a test's patched loader, gets an uncached corpus built on the spot, so one scoring path serves both. Why: Tests and callers patch recall\_multi.\_load\_ddd\_docs\_text and call \_best\_entry\_of\_section with their own texts; identity can never return a corpus of different content, and the scan is over at most a few dozen cached docs (DESIGN\_SPEC, agent)
- D4 · How does record\_recalled\_result move after unit.send() without changing \_unified\_recall\_body's (body, hits) return that 20+ tests and scripts patch? → \_unified\_recall\_body puts (result, session id, project) into a lock-guarded per-session pending store; \_run\_conversation\_impl flushes that session's items in the send block's finally by submitting record\_recalled\_result to the io pool (no await). The store is bounded to 64 sessions; an evicted session's items are submitted at once. Why: The finally runs on completion, error, SessionBusyError and generator close, so the record is still always written; submit() needs no await, which is unsafe in an async generator's finally after GeneratorExit (DESIGN\_SPEC, agent)
- D5 · Should the knowledge/ and data-contract legs keep their exact limits and error behaviour? → Yes: first 60 / 20 files of the sorted rglob, files over 64K / 32K skipped, OSError skipped, and a UnicodeDecodeError still propagates as today; only file contents are cached, the directory is listed every call. Why: R1.5 requires identical results; changing error behaviour is outside this run (recorded as an open item) (DESIGN\_SPEC, agent)
- D6 · Which tokenizer feeds the index? → memory\_index.\_bm25\_tokenize directly, not the \_DOC\_TOKEN\_CACHE wrapper. Why: Same pure function, so identical tokens; keeps \~15K DDD units from filling the shared token LRU (its saturation warning) once their tokens live in the index (DESIGN\_SPEC, agent)
- D7 · How big is the 'small LRU over projects/versions'? → 6 project directories (ddd\_corpus.MAX\_BRAINS). Why: A turn reads one project; a person switches among a few. SwarmAI's entry is its \~4 MB text plus the compact postings, measured in the BUILD report (DESIGN\_SPEC, agent)
- D1 · The plan bounded the LRU at 6 project directories; measured, SwarmAI's corpus with every view built is \~55 MB. → MAX\_BRAINS = 4. Why: A turn reads one project; 4 still covers switching among projects, and bounds the worst case (4 SwarmAI-sized Hive versions) at \~220 MB instead of \~330 MB (BUILD report · swarmai, agent)
- D2 · A file system with coarse timestamps (Linux updates mtime/ctime at jiffy granularity) can keep mtime, ctime and inode across an in-place same-size rewrite, which no stat stamp sees (IMPROVEMENT fe21314e). → A file whose last change is within RACY\_NS (1 s) of its read is re-read and hashed on its next use even with an equal stamp (git's racily-clean rule); tests set RACY\_NS=0 where they assert no reads. Why: Costs one read and hash only right after a write; makes the cache correct on any timestamp granularity (BUILD report · swarmai, agent)
- D3 · Memory: entry and unit views held two copies of every entry's text, and each index its own term strings. → Units reuse the entry's string object when equal; index terms are sys.intern'ed. Why: Measured -8.3 MB on SwarmAI (63 -&gt; 55 MB) at no cost (BUILD report · swarmai, agent)
- D4 · Commit the change in BUILD? → Left uncommitted in the worktree. Why: The worktree gate refuses a hand commit: the landing makes the one commit from the worktree (BUILD report · swarmai, agent)
- D1 · Fix the R2 LOW residual CF-73bc45bf (a run directory moved away and back during the failed read could still pin None) now, or leave it as a residual risk? → Fix it in TEST: before/after snapshot of the run directories (not kept when they differ) plus a 60 s expiry of any cached failure, the warning still once per stamp. Why: No stamp can see a move-and-restore inside the read; a bounded lifetime closes it deterministically and still collapses the six reads a turn to one a minute. The run returns to REVIEW for this change (TEST report · swarmai, agent)
- D2 · Run the backend-bvt brain check? → Not run. Why: The requester's test scope rule: new tests plus tests of changed functions and direct callers only (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Cache only the text and the ## section split per file (stamp-keyed, like \_GENERAL\_CACHE) and keep scoring every unit with memory\_index.\_bm25\_scores. Not taken: The design measured that the per-query scoring of all \~7.2K units (blake2b per unit, list copies, set builds, tf counts) is the part that grows with the corpus; tokenisation is already cached by \_DOC\_TOKEN\_CACHE. Text-only caching would save the reads and the parse (\~60 ms) and leave \_recall\_ddd and \_best\_entry\_of\_section near today's cost (PROJECT 239bc034: caching only the text was rejected).
- A3 · Run the DDD leg and the other recall legs concurrently on threads. Not taken: recall\_multi PERF note measured 1.14x for a 5-worker pool (the legs are CPU-bound under the GIL) and nests threads in the io pool (starvation risk); the design and the run's instructions exclude it.
- A4 · Persist the DDD index on disk (SQLite FTS5) and query it. Not taken: FTS5's bm25() is not memory\_index.\_bm25\_scores (different IDF, weights, CJK bigram weighting), so rankings would change; it also adds a write path and on-disk state to a READ-only recall module, and a second source of truth to keep in sync with the files.
- A5 · Key the cache on (path, st\_mtime\_ns, st\_size) only, exactly as relations\_v2.\_GENERAL\_CACHE. Not taken: A replacement of the same size whose mtime is put back (cp -p, rsync -t, os.utime, a Hive install) never mismatches, so it is never read and stale DDD reaches the prompt (IMPROVEMENT fe21314e; TECH f1330743, 4b736efe use ctime and inode for this reason).

Requirements analysis:

- conflict (R1.3): The design keys the cache on (path, st\_mtime\_ns, size) and confirms by content hash only on a mismatch, yet also requires that a replace keeping mtime and size is seen: with that key alone such a replace never mismatches, so it is never read. Resolved by adding st\_ctime\_ns and st\_ino to the stat stamp (a write or rename always changes one of them and neither can be set back by cp -p / rsync -t / os.utime), the existing convention for file caches here (TECH f1330743, 4b736efe). A stamp mismatch then reads the file and a matching content hash keeps the built index. → rewritten
- missing\_edge (R1.5): BM25 scores are floats: an inverted-index scorer that sums term contributions in another order can differ in the last bit and flip ties. The new scorer sums each unit's terms in their first-occurrence order (the order \_bm25\_scores uses) and emits candidates in corpus order, so scores are equal, not just close. → rewritten
- missing\_edge (R1.1, R1.6): knowledge/ and the data-contract dir are listed (rglob) on each run so a new or removed file is seen; only file contents are cached. Their existing limits (first 60 / 20 files in sorted order, size caps) are kept as they are. → rewritten
- missing\_edge (R3.2): A turn can end before or inside unit.send() (exception, SessionBusyError, client disconnect). The deferred record is flushed from the send block's finally without awaiting, so it runs on those paths too; a recall whose turn never reaches the send block is flushed by the session's next turn. → rewritten
- vague (R1.7): 'a small LRU over projects/versions' has no number; this run bounds it to 6 project directories (each SwarmAI-sized entry is a few MB of text plus compact postings), a named constant. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 12/26 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5bda58e895de: 8 pass, 0 fail, 0 not run
- test · swarmai @ f46a2220eb6a: 9 pass, 0 fail, 1 not run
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
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not run

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_c513afe4/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_ddd\_corpus.py, backend/tests/test\_recall\_usage\_after\_send.py, backend/tests/test\_swarm\_run\_lead\_cache.py


TEST · swarmai:
- for t in test\_ddd\_corpus test\_swarm\_run\_lead\_cache test\_recall\_usage\_after\_send; do perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/$t.py -q --timeout=60 -p no:cacheprovider -- → pass (the run's tests (I8-I12, ranking equality, LRU, Hive, concurrency, lead failure cache incl. TTL and run-dir moves, usage after send): every file exit 0; red on the base (no ddd\_corpus; load\_engine 6x;)
- for t in test\_recall\_multi test\_chat\_ddd\_pointer test\_recall\_ddd\_purpose test\_addressing test\_brain\_versions test\_recall\_filter test\_swarm\_run\_children test\_session\_router\_pure test\_recall\_injection t → pass (existing tests of the changed functions and their direct callers: every file exit 0)
- perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_swarm\_run\_cli.py -q --timeout=60 -p no:cacheprovider --maxfail=1000 → pass (exit 0)
- perl -e 'alarm 590; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_ddd\_absent\_or\_broken.py -q --timeout=300 -p no:cacheprovider --maxfail=1000 → pass (exit 0)
- backend/.venv/bin/python scripts/smoke\_import.py → pass (All 743 discovered modules imported)
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass (2117 files keep their loaders' problem values)
- backend/.venv/bin/python scripts/security\_scan.py → pass (PASS: no new HIGH findings, secrets, or wildcard CORS)
- bash scripts/run\_bvt.sh → not\_run (The requester limited this run's test scope to the new tests plus the existing tests of the changed functions and their direct callers (never a wider suite); BVT's 93 curated files go beyond that scop)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_c513afe4 → pass (31 reached walks pass, 0 fail, 0 not run on the rebased tree)
- perl -e 'alarm 280; exec @ARGV or die' .venv/bin/python -I /tmp/c513/scripts/time\_ddd.py "$PWD" 10 → pass (DDD step (session\_router.\_inject\_ddd\_for\_active\_project, perf\_counter, live SwarmAI DDD read-only, recall\_metrics stubbed) on this final tree vs the main checkout, back to back on the same files: BEFO)

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: The requester limited this run's test scope to the new tests plus the existing tests of the changed functions and their direct callers (never a wider suite); BVT's 93 curated files go beyond that scope.

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/ddd\_corpus.py
- swarmai: backend/tests/test\_ddd\_corpus.py
- swarmai: backend/tests/test\_recall\_usage\_after\_send.py
- swarmai: backend/tests/test\_swarm\_run\_lead\_cache.py
