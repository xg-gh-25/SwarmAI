# 起 pipeline：DDD 语料改为 CDF 写入时后台更新。缺陷：c357b4b49 的 DDD 检索语料缓存（backend/core/ddd\_corp… · Audit through DELIVER

Delivered: 起 pipeline：DDD 语料改为 CDF 写入时后台更新。缺陷：c357b4b49 的 DDD 检索语料缓存（backend/core/ddd\_corpus.py）在文件变化后由下一次读者在聊天路径上整文件重建；DDD 步骤每个会话只跑一次，而 CDF 恰在会话结束时改写 DDD，所以新会话多半命中失效缓存。线上实测：2026-11-30 17:06:25–17:06:40 CDF 改写 S. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 43m wall · 1h 43m active · 18.4% budget |
| Quality | WARN | 1/1 verification · 1 red at base · 2/5 findings closed (1 test-closed, confirmed by review) · 4 fail-to-pass · tests not run again after main moved |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 1.3M comparable · 1.1M input · 263k output · 65.4M cache reads, not counted · 66.8M billed · $26.79 book cost · host-session responses in the run window · 137.2% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 5 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · How is 'only appended' decided? → By content: the new text equals the cached corpus's text with one contiguous span inserted (longest common prefix p, then new\[p+d:\] == old\[p:\]); index units are then spliced over the common prefix/suffix of their texts. Why: Independent of which CDF path wrote it, exact (a unit's postings depend only on its text), and cheap to check (chunked slice compares) (DESIGN\_SPEC, agent)
- D2 · Trust the stamp the writer installs? → No: the writer installs the slot untrusted (just written, inside RACY\_NS); the first reader re-reads and hashes the file (\~5-10 ms for 2 MB) and keeps the prepared corpus on a digest match. Why: Keeps the racy-file rule (4e95bc82): another write in the same timestamp tick must still be seen (DESIGN\_SPEC, agent)
- D3 · Where does a write to a project not in the LRU go? → Its directory is added as the least recently used one (never moved to most recent by a write); a write to a cached directory does not change the LRU order. Why: A write is not a read: CDF writing a project the user is not in must not evict the one being read (53cb8f92) (DESIGN\_SPEC, agent)
- D4 · Which thread prepares on a governed write made on the event loop thread? → None: writing() skips preparation when an asyncio loop runs in the calling thread; the reader rebuilds as before. Why: A rare rename handler calls apply\_user\_edit on the loop; \~1 s of CPU must never block the event loop (DESIGN\_SPEC, agent)
- D5 · How to meet 50 ms on the warm step? → Add a line view (line start offsets and lengths, and the section spans) to the prepared corpus and let recall\_multi.\_locator use it when the text came from the cache, instead of splitting the 2 MB doc into lines twice per hit. Why: Measured: \_locator was \~50 ms of a \~170 ms warm step under load; offsets cost \~70 KB instead of a second copy of the text (DESIGN\_SPEC, agent)
- D6 · Where does the prebuild run? → One daemon threading.Thread named ddd-corpus-prebuild started in main.py's lifespan, projects ordered by least recent DDD change first so the most recently changed one ends most recently used. Why: Off the event loop, the io pool and asyncio's default executor that chat-path to\_thread calls share (2c08c41c: a dedicated thread keeps long background work off the chat path) (DESIGN\_SPEC, agent)
- D7 · Prepare the corpus synchronously inside every write\_bytes (the PLAN's A1) or coalesce? → Coalesce: write\_bytes only marks the doc dirty (ddd\_corpus.written, after the replace); one daemon refresher thread (ddd-corpus-refresh) updates each dirty doc once it has been quiet for QUIET\_S = 2 s, or MAX\_DELAY\_S = 20 s after its first unrefreshed write during a continuous burst, and swaps the prepared corpus in under \_LOCK with a compare-and-swap (only if no reader replaced the slot meanwhile). Why: Measured on the live journal (read-only): CDF writes the DDD docs in bursts, median 0.44 s apart, 84% of TECH.md writes within 2 s of the previous one, 1641 writes on 11-29/30 with up to 46 a minute; a synchronous update costs 0.25-0.6 s per write under md\_lock on the CDF thread (minutes of CPU on a busy day), the coalesced one costs one update per burst. The quiet period also puts the refresher's read past RACY\_NS, so its slot is trusted and the next reader does not even re-hash the file. The trade: a DDD step that runs during a burst (before the refresh) builds the corpus itself as before, counted as reader\_builds.before\_refresh; the live gap from CDF's last write to the next session was 21 s (BUILD report · swarmai, agent)
- D8 · How to make the writer's update incremental? → Postings.reuse(old\_texts, new\_texts): matched units (same text, in order) keep their lengths and postings, renumbered; only new or grown units are tokenized. derive() takes the incremental path when every addressing unit of the cached corpus is still there in order (only units appended, any number, any places), else rebuilds the file fresh. Why: A burst appends several entries in several sections, which a single-span splice cannot handle; reuse is exactly equal to a fresh build for any change (a unit's data depends only on its text), measured 1.5-2x faster than a fresh build on the live docs (BUILD report · swarmai, agent)
- D9 · How to meet 50 ms on the calling thread when the warm step alone was 60-170 ms under load? → Line view (offsets) and section spans in the prepared corpus for recall\_multi.\_locator, with the first-line candidates found by str.find (Lines.find\_run), and the content digest over the file's bytes so an unchanged file is never decoded. Why: \_locator split each hit doc into lines twice per hit and scanned the section line by line; the warm step is now 16-25 ms (BUILD report · swarmai, agent)
- D10 · Test names that changed with D7 → X9's test is test\_reader\_before\_the\_refresh\_builds\_itself\_and\_is\_counted (no pending corpus exists any more); X3's is test\_failed\_refresh\_never\_fails\_the\_write; added test\_a\_burst\_of\_writes\_is\_refreshed\_once and test\_max\_delay\_refreshes\_during\_a\_long\_burst. X11 keeps its name test\_splice\_equals\_postings\_of and tests Postings.reuse. Why: The PLAN's exit criteria name the files; the tests follow the built design (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Hook CDF's writer only (writer.\_execute\_plan and governed\_edit.recover\_redact\_plan) after the target step. Not taken: Two call sites instead of one, user edits through governed\_edit.apply\_user\_edit and Brain sync would still be rebuilt on the chat path, and a future governed writer would silently miss the hook; write\_bytes is already the one sanctioned writer (tests/test\_cdf\_materializer\_static.py).
- A3 · Update after the write in a background refresher thread (queue of changed paths). Not taken: Between os.replace and the refresh (0.3-1 s) a reader sees the new digest and rebuilds on the chat path anyway, and a burst of CDF writes needs coalescing logic; preparing before the replace closes the window with no extra thread.
- A4 · Make the reader-side rebuild cheaper (incremental on the reader) and keep it on the chat path. Not taken: Still puts tokenization and \_file\_units (\~150 ms for TECH.md) on the calling thread and does nothing for the cold start; the requirement is no rebuild on the calling thread.
- A5 · Always splice (also for removals) instead of rebuilding the file when text is removed. Not taken: The requirement asks for a rebuild of the one file on overrides and withdrawals; a fresh build is the simplest guarantee that removed text leaves every index. Splice stays for pure insertions, the frequent CDF case.

Requirements analysis:

- missing\_edge (R1.1, R4.1): A reader can read the new file content between os.replace and the writer installing the new corpus; without care it would rebuild on the chat path in that window. → rewritten
- missing\_edge (R1.1): The writer may write a project whose directory is not in the LRU; inserting it as most recently used could evict the project the user is reading. → rewritten
- missing\_edge (R2.1): On the base, the warm DDD step on the live SwarmAI copy already takes 60-170 ms (machine load \~17): \_locator splits each hit doc into lines twice per hit and load\_blobs lists knowledge/ each call. Meeting 50 ms needs the line view in the prepared corpus too. → rewritten
- vague (R1.2, R1.3): 'Only appended' is decided by content (one contiguous insertion relative to the cached text), not by which CDF path wrote it; every other change rebuilds the file. → confirmed

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 11/26 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ b62d61653d94: 15 pass, 0 fail, 0 not run
- test · swarmai @ 2feacc0d31f4: 6 pass, 0 fail, 0 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/12/0-0-test-failed-1.png
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/12/1-1-trace.zip
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/12/2-2-test-failed-1.png
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/12/3-3-trace.zip
- ✗ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] fail (red at the run's base too): Error: expect(locator).toBeVisible() failed
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/13/0-0-test-failed-1.png
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/13/1-1-trace.zip
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/13/2-2-test-failed-1.png
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/13/3-3-trace.zip
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_48a9d664/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_ddd\_corpus.py, backend/tests/test\_ddd\_corpus\_writer.py


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_ddd\_corpus\_writer.py tests/test\_ddd\_corpus.py -q --timeout=60 -p no:cacheprovider --maxfail=1000 → pass
- perl -e 'alarm 110; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_cdf\_writer\_core.py tests/test\_cdf\_materializer\_static.py tests/test\_chat\_ddd\_pointer.py tests/test\_recall\_ddd\_purpose.py -q → pass
- perl -e 'alarm 110; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_cdf\_v2\_writer.py tests/test\_governed\_save\_refusal.py tests/test\_cdf\_v2\_e2e.py -q --timeout=60 -p no:cacheprovider --maxfail → pass
- .venv/bin/python ../scripts/smoke\_import.py → pass
- .venv/bin/python ../scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_48a9d664 → pre\_existing (29 pass, 2 fail: capabilities-view-6qa4 (regular, compact) cannot find cap-app-frontend-design in the Capabilities dialog; the same walk fails on the synced base e281debe0 in the same replay. Main mov)

Tests were not run again after main moved: tests carried over a main move: swarmai (main e281debe0d6a-&gt;4ccec49394d2): main's new commits change none of the run's files, so the TEST report from before the sync stands

## Red at the run's base too (the agent's report, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_48a9d664: 29 pass, 2 fail: capabilities-view-6qa4 (regular, compact) cannot find cap-app-frontend-design in the Capabilities dialog; the same walk fails on the synced base e281debe0 in the same replay. Main moved here by commits this run does not touch (most likely 39148f6ed, 'App index: generate it where it
