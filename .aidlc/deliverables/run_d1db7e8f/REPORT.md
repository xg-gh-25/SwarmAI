# Make storyboard \`cues\` the single source of truth for cue points (resolved once… · Audit through DELIVER

Delivered: Make storyboard \`cues\` the single source of truth for cue points (resolved once by tts.py through one shared Python resolver, looked up by id in MV.cue), keep legacy scenes byte-identical, check holds. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 43m 29s wall · 43m 29s active · no baseline yet (0/5 runs) |
| Quality | PASS | 1/1 verification · 4/4 findings closed (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 820k comparable · 657k input · 163k output · 37.4M cache reads, not counted · 38.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 2×

## Decisions

- D1 · What counts as an occurrence of \`at\`? → Exact substring of the markup-stripped narration (whitespace normalised like the narration), with ASCII word boundaries when \`at\` starts or ends with a Latin letter/digit. Why: Same rule as apply\_pronounce, so \`cost\` does not bind inside \`costs\`; CJK has no word boundaries (DESIGN\_SPEC, agent)
- D2 · Where does the time of an \`at\` that starts mid-word come from? → Linear interpolation by original-character position inside the mapped word that contains it; an \`at\` starting on a gap takes the next word's start. Why: Multi-character CJK tokens from the voice would otherwise snap the cue to an earlier word, the very defect being fixed (DESIGN\_SPEC, agent)
- D3 · How do readers know cues.json is current? → tts.py records cues\_key = sha256(narration text, \[(id, at, nth)\]) in &lt;id&gt;.tts.json next to cues.json; render.py and check.py recompute it from the storyboard; a mismatch or a missing file while words.json exists is a usage error naming tts.py; no voice at all means an estimate (MV.estimated). Why: cues.json stays the flat {id: start} the task names; show does not change times so it is not in the key (DESIGN\_SPEC, agent)
- D4 · How is the per-scene push cap enforced? → film.py refuses film.json push &gt; 1.05 (exit 2); film-layer.js refuses a per-scene push option &gt; 1.05 (page error); one constant each, kept equal by a test. Why: film.py cannot evaluate scene JavaScript; the layer is where the per-scene option is parsed (DESIGN\_SPEC, agent)
- D5 · Severity of text outside the safe area → Unchanged (warning; caption band stays a failure). Why: Out of scope; the task changes what is measured, not the level (DESIGN\_SPEC, agent)
- D6 · How is 'legacy films re-render frame-identical' tested durably on any machine? → A browser test renders the legacy fixture scene (MV.cue("word"), no cues) and a copy whose cue call is replaced by the old algorithm's number, and compares framemd5; it also asserts scene\_data adds no cue keys. A one-off before/after framemd5 against the base commit's runtime is recorded in the delivery evidence. Why: A stored golden hash depends on the platform's font rasterisation; the equivalence test is machine-independent and goes red when the legacy path changes (DESIGN\_SPEC, agent)
- D7 · How to get a real browser and ffmpeg on this Hive (no root, Chromium missing libnss3/libnspr4, no ffmpeg)? → Extracted the Amazon Linux nss/nspr RPMs into /tmp/mvdl and pointed LD\_LIBRARY\_PATH at only those libraries; a static ffmpeg 7.0.2 in /tmp/mvdl/bin. Nothing installed system-wide. Why: The task asks for results with a real browser (MV\_REQUIRE\_BROWSER=1) (BUILD report · swarmai, agent)
- D8 · Severity of an undeclared cue name in check.py → A static failure (rule undeclared-cue) from the page source, plus the page error the runtime throws in the stills. Why: Fails with a clear message even with --no-render (BUILD report · swarmai, agent)
- D9 · A per-scene push of true or 0 → Accepted as before (no push); only a number above 1.05 (or below 0.5) is refused. Why: Keeps existing pages valid; the cap targets crop risk (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Resolve cues in the browser: pass the declared cue list in \_\_MV\_DATA and let scene-runtime.js search the words with an nth. Not taken: It keeps a content search on words.json (the tokens tts.py already mapped) and a second implementation in check.py; tts.py's own s2o alignment is the only exact source, and the task asks for one Python resolver.
- A3 · Put the cues into the synthesis hash (tts\_hash) so a cue edit invalidates the cache. Not taken: A cue edit would re-voice the scene (cost, and edge-tts audio is not reproducible), and it would change the existing edge payload that test\_edge\_cache\_key\_unchanged pins; cues are re-resolved from the cached boundaries on every run instead, with their own key recorded for readers.

Requirements analysis:

- missing\_edge (R1.1, R1.3): Latin \`at\` text could match inside a longer word (cost in costs). Occurrences require ASCII word boundaries at a Latin first/last character, the same rule apply\_pronounce already uses; CJK has no boundaries. → rewritten
- missing\_edge (R1.4): An \`at\` that starts in the middle of a voiced word (multi-character CJK tokens): the time is interpolated by character position inside that word, never snapped to an earlier word. → rewritten
- vague (R5.4): The per-scene push lives in scene JavaScript that film.py cannot evaluate. film.py validates film.json; the per-scene option is refused by the film layer at page load (a page error, so check.py and render.py fail), with the same 1.05 constant kept equal by a test. → rewritten
- vague (R5.2): 'fails the safe-area check' keeps today's severity: text outside the safe area is a warning in check.py (caption band stays a failure). The test asserts the item is reported. → confirmed
- missing\_edge (R2.3): Adding a \`cues\` key to every scene's \_\_MV\_DATA would change every legacy fingerprint; the key is added only for scenes that declare cues. → rewritten
- missing\_edge (R2.1): A scene with cues but no audio/voice/&lt;id&gt;.cues.json yet (before tts.py): render.py estimates each cue from its position in the narration (MV.estimated = true), like today's no-voice path, and check.py --storyboard says it is estimated. A cues.json whose ids differ from the storyboard's cues is stale: render.py and check.py name tts.py. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 3/27 tool calls
- correctness · review r1: read 100% of its prompt · 15/27 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ cf7485ce21f7: 6 pass, 0 fail, 0 not run
- test · swarmai @ 0ca85394dd8a: 7 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: not run
  - backend-problem-values: not run
  - backend-security-scan: not run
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
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable


TEST · swarmai:
- PATH=/tmp/mvdl/bin:$PATH LD\_LIBRARY\_PATH=/tmp/mvdl/nsslib MV\_REQUIRE\_BROWSER=1 perl -e 'alarm 590; exec @ARGV' .venv/bin/python desktop\_main.py py -m pytest skills/s\_motion-video/tests -q -p no:cachep → pass (166 passed with the real pinned Chromium)
- perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest tests/test\_app\_registry.py -q -p no:cacheprovider --timeout=100 → pass
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_skills.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/lint\_experts.py → pass

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_motion-video/scripts/cues.py
- swarmai: backend/skills/s\_motion-video/tests/test\_camera\_safe\_area.py
- swarmai: backend/skills/s\_motion-video/tests/test\_cues.py
