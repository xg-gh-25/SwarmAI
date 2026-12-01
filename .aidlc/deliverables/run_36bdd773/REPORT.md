# # Video F: a 30-second ask lands at 30 seconds, and the checks agree with each … · Audit through DELIVER

Delivered: # Video F: a 30-second ask lands at 30 seconds, and the checks agree with each other Repository: swarmai. Skill \`backend/skills/s\_motion-video\`: read SKILL.md, INSTRUCTIONS.md and \`scripts/read.py\`'s. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 25m wall · 1h 25m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 8 not run · 3/3 findings closed (3 test-closed, confirmed by review) · review coverage: security r1 read 54% of its prompt; correctness r1 read 14% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 906k input · 274k output · 90.4M cache reads, not counted · 91.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · What is 'the target band'? → target\_seconds +/-10 % (the contract's existing warn line), fail above +20 %; the pre-voice check widens the estimate by the voice's measured film-level error and warns when that range leaves the band. Why: A 30 s ask should land near 30 s; the measured error makes 'passes before voicing' imply 'lands in the band after voicing' (DESIGN\_SPEC, agent)
- D2 · Polly Zhiyu cannot be measured from this host (AccessDenied on polly:SynthesizeSpeech). → Measure every curated edge-tts voice; an unmeasured voice (Zhiyu, Matthew) is estimated with its language's measured default voice and the measured spread between that language's voices added to its error; calibrate.py --engine polly measures it where Polly works. Why: No other AWS account may be used; the fallback is honest about its wider error (DESIGN\_SPEC, agent)
- D3 · Where does the speech model live? → A new stdlib module scripts/speech.py; cues.py keeps resolving cue positions and calls it for times; the hold reading speed (4.5 CJK chars/s) is decoupled from speaking rates. Why: tts.py and check.py must import it on any Python; reading speed and speaking speed are different quantities that were sharing one constant (DESIGN\_SPEC, agent)
- D4 · How is the short path cut without a second copy of the rules? → Each duplicated rule is kept once (director.md for craft, the playbooks only for genre-specific additions), long-film-only parts become sections classified 'long', symptom tables move to the review stage, style 'Materials and light' (built by the CSS) and 'Known gaps' are skipped with a reason, and the style CSS is printed as a digest of its tokens and selectors. Why: Keeps the earlier no-copy decision while the person's ask (a tested, smaller short path with no rule lost) is met (DESIGN\_SPEC, agent)
- D5 · How does a new film get Pollinate's location without changing work.py? → register.py --new &lt;slug&gt; \[--in-project &lt;P&gt;\] creates and prints the folder, resolving the workspace exactly as work.py documents (SWARM\_WORKSPACE, SWARMWS, SWARM\_DATA\_DIR/SwarmWS, \~/.swarm-ai/SwarmWS). Why: One command the docs use for new films and new cuts; existing films are untouched (DESIGN\_SPEC, agent)
- D6 · Polly Zhiyu cannot be measured here (AccessDenied on polly:SynthesizeSpeech for this Hive's account) → measured all 10 curated edge-tts voices; Zhiyu and other unmeasured voices fall back to the language default with the measured cross-voice spread added to the error; calibrate.py --engine polly measures it where Polly works. Why: no other AWS account may be used (BUILD report · swarmai, agent)
- D7 · How far can the make stage shrink without a second copy of the rules? → 121.6 -&gt; 105.3 KB (explainer) and 123.4 -&gt; 108.0 KB (ad), as a tested ratchet; a condensed copy was not written (earlier decision: two copies drift). Why: every rule stays stated once; the rest of the size is rules a short film needs (BUILD report · swarmai, agent)
- D8 · test\_render\_runtime.py::test\_chromium\_start\_failure\_exits\_2 failed once in this tree → left out of this change: it fails 1 in 4 runs on the base tree too ('Unknown child process pid' from asyncio's child watcher on the fake driver). Why: pre-existing flake in render.py's driver start path, not touched here (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Replace 4.5 chars/s by one calibrated flat rate per voice (chars/s, words/s). Not taken: Measured on 76 Yunxi samples, a flat rate leaves -10 % to +29 % per scene: the error comes from punctuation pauses, digits read as words and spelled acronyms, which a flat rate cannot see.
- A3 · A condensed short-film manual copied out of the long references, read instead of them. Not taken: Already rejected for this skill (two copies of every rule drift apart); the cut here moves, de-duplicates and classifies instead, so each rule is stated once.
- A4 · Make FL.at clamp 1 ms earlier instead of an inclusive check boundary. Not taken: Hand-written reveals at the advised time would still fail on the runtime's rounding; the boundary belongs in the check that does the rounding-sensitive comparison, and the advice is floored so following it passes.

Requirements analysis:

- undefined\_term (R1.3): 'the target band' is not defined anywhere; the contract only has warn +10 % / fail +20 %. → rewritten
- missing\_edge (R1.2): Polly Zhiyu cannot be measured from this host (its AWS identity is denied polly:SynthesizeSpeech); an unmeasured voice falls back to the language's measured default voice with the spread between measured voices of that language as its error, and calibrate.py measures it where Polly works. → rewritten
- missing\_edge (R2.2): check.py --storyboard also counts narration a late cue must get; both tools print the same film length line, and check adds the late-cue length on its own line. → rewritten
- missing\_edge (R6.1): the workspace root is resolved the way work.py resolves it (SWARM\_WORKSPACE, SWARMWS, SWARM\_DATA\_DIR/SwarmWS, \~/.swarm-ai/SwarmWS) without changing work.py. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 54% of its prompt · 11/28 tool calls
- correctness · review r1: read 14% of its prompt · 22/28 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ e48bc6b788dc: 7 pass, 0 fail, 0 not run
- test · swarmai @ 14a336154dd5: 7 pass, 0 fail, 8 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: not_run
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: not_run
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not_run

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
- LD\_LIBRARY\_PATH=&lt;local nss libs&gt; MV\_REQUIRE\_BROWSER=1 ../../.venv/bin/python -m pytest tests -q -p no:cacheprovider --timeout=500 --maxfail=1000 → pass (the whole skill suite (browser renders and ffmpeg required, none skipped))
- ../../.venv/bin/python -m pytest -q -p no:cacheprovider --timeout=90 tests/test\_length.py → pass (length, rates and their error paths)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass (the corpus fingerprint was first flagged as a hex secret; it is now 'sha256:&lt;hex&gt;')
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → not\_run (no expert prompt changed)
- npx tsc --noEmit → not\_run (no desktop file changed)
- npm run lint:contract → not\_run (no desktop file changed)
- npm run build → not\_run (no desktop file changed)
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · python scripts/lint\_experts.py: no expert prompt changed
- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · bash scripts/sync-version.sh check: no version file changed
- swarmai · bash scripts/run\_bvt.sh: the BVT manifest has no s\_motion-video test; the skill's own suite above is what this change touches (the task's checks run every check after landing)
- swarmai · npx vitest run --reporter=verbose: no desktop file changed
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_36bdd773: environment: all 9 reached walks not run: the replay runtime requires the swarmai-replay-imds network rule, which needs root/nftables this Hive worker does not have

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_motion-video/data/rate-corpus.json
- swarmai: backend/skills/s\_motion-video/data/voice-rates.json
- swarmai: backend/skills/s\_motion-video/scripts/calibrate.py
- swarmai: backend/skills/s\_motion-video/scripts/length.py
- swarmai: backend/skills/s\_motion-video/scripts/speech.py
- swarmai: backend/skills/s\_motion-video/tests/fixtures/voiced-films.json
- swarmai: backend/skills/s\_motion-video/tests/test\_length.py
- swarmai: backend/skills/s\_motion-video/tests/test\_storyboard\_schema.py
