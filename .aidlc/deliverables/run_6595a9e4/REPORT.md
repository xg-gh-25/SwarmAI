# # Video (s\_motion-video): a new user's agent makes a 30-second film from a deck… · Audit through DELIVER

Delivered: # Video (s\_motion-video): a new user's agent makes a 30-second film from a deck without a detour Repository: swarmai. Skill: \`backend/skills/s\_motion-video\` (read SKILL.md, INSTRUCTIONS.md whole first. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 32m wall · 1h 32m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 3 not run · 1 red at base · 4/4 findings closed (5 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 842k input · 291k output · 71.9M cache reads, not counted · 73.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 4 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where does the film title come from at registration? → storyboard.json title when it exists, else brief.md's first '# ' heading; neither: exit 2. Why: the brief is written before adopt and is where the agent decides the film; the storyboard is the later truth when it exists (derive.py writes one); refusing without a title is what keeps the folder name from being listed (DESIGN\_SPEC, agent)
- D2 · Which places does register.py search for Pollinate's work.py, in what order? → the skill's sibling s\_pollinate (built-in skills sit together, also in the workspace projection), then the running backend's built-in skills (packaged program, the backend on the import path, $SWARM\_BACKEND\_BIN's backend), then $SWARM\_WORKSPACE/.claude/skills. Why: every SwarmAI install ships s\_pollinate as a built-in skill; the sibling covers the source tree and the projection, the backend covers a skill installed alone (DESIGN\_SPEC, agent)
- D3 · What is the freeze threshold? → 0.15 % of the frame width per second, the fastest textured block over 1 s and 0.3 s lags, displacement estimated as block difference over block gradient; a flat block counts as changing at 1.5 grey levels per window. Why: motion with a still reference is seen from about 2 arcmin/s; a 1920 px frame about 25 degrees wide (a phone held in landscape, a laptop at arm's length) makes that about 2.5-3 px/s; normalising by the gradient makes it independent of contrast, the share of width independent of resolution; measured noise floor of a static render 0.007 %/s (DESIGN\_SPEC, agent)
- D4 · What is the default push? → push true: the camera scale grows at ln(1.03)/6 per second (the old 1.03 over a typical 6 s scene), capped at 1.05 at the scene end; a number keeps meaning the end scale. Why: an end-scale default slows with scene length (1.03 over 12 s moves the margin content at 0.11 %/s, below the threshold); a constant rate with the cap keeps margin content at or above 0.17 %/s up to the 12 s scene cap and leaves a 6 s scene as it was (DESIGN\_SPEC, agent)
- D5 · Which films take the short path? → films under 60 s read only what read.py prints (choose, make, review stages); longer films keep the full reference table. Why: the task asks for a short path under a minute and the long references for longer work (DESIGN\_SPEC, agent)
- D6 · How to measure 'what a viewer perceives' in the freeze check? → block Lucas-Kanade optical flow over 1 s and 0.7 s lags on a lightly blurred 192x108 frame, median over 0.5 s, threshold 0.15 % of the frame width per second, a still stretch from runs of quiet pairs at least 0.5 s long. Why: a per-frame difference is below the encoder noise for any slow push and scales with contrast; flow is exact on smooth texture (synthetic test within 20 %), reads rendered text 10-25 % fast, and a static render measures under 0.06 %/s; contiguous quiet runs keep a 1 s breathing drift from reading as still while finding a freeze at its own edges (BUILD report · swarmai, agent)
- D7 · Short-path budget measured how? → choose + make + review stages of read.py for a 30 s principle/explainer/exec-brief film against the whole files the old table routed (about 252 KB): 57 %. Why: R3.1's 60 % bound; the full style catalog is classified new-style because every installed style is named in INDEX § How to choose, which a test enforces (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Add a retitle command and a 'find skill' command to Pollinate's work.py / backend core, and write the short path as a condensed new manual copied out of the long references. Not taken: The task forbids edits to backend/skills/s\_pollinate and backend/core; a copied manual duplicates rules in two places, which drift (project-contract says docs must not restate numbers), and moving rules out of director.md would make every long film read the new file too.
- A3 · Keep the per-frame freeze check and raise the default push (e.g. 1.05 always) until the template passes it. Not taken: The per-frame mean difference is below the encoder's noise and depends on the picture's contrast (a dark style needs ten times the motion of a light one): a bigger push passes one template and still fails a dark or sparse scene, and it tunes the motion to a metric instead of to what a viewer sees.
- A4 · Let tts.py extend a voiced scene by the hold its cues need (a silent picture tail) instead of asking for more narration. Not taken: director.md 4.1 forbids padding a voiced scene ('a picture still waiting after the voice ends is the first thing viewers feel as slow'), and a tail adds narration gaps the mix check limits; the hold stays the narration's job, so the estimate and the advice count it instead.

Requirements analysis:

- missing\_edge (R2.1, R2.4): Once work.json carries a title the overlay prefers it to the storyboard's; a later storyboard title change cannot be pushed into work.json without a Pollinate retitle command, and s\_pollinate is not to be edited here. → rewritten
- missing\_edge (R5.1): An older project's film.json copied from the old template says push 1.03 explicitly; on a long scene that push is slower than the threshold and is reported frozen. The defects note names the fix (push true). → rewritten
- vague (R3.1): 'short' made measurable: the printed path for a 30 s explainer is at most 60 % of the bytes previously routed (about 250 KB measured). → rewritten
- undefined\_term (R5.3, R5.4): 'what a viewer perceives' is set from the motion-detection threshold with a stationary reference (about 2 arcmin/s), at a frame about 25 degrees wide: 0.15 % of the frame width per second. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 16/27 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 11/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 10d379e9ed3c: 4 pass, 1 fail, 0 not run
- test · swarmai @ 4fe5815ae500: 8 pass, 0 fail, 3 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: pass
  - backend-bvt: not_run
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
- LD\_LIBRARY\_PATH=/tmp/blibs/root/usr/lib64 MV\_REQUIRE\_BROWSER=1 perl -e 'alarm 580; exec @ARGV' python -m pytest tests -p no:cacheprovider -q --maxfail=1000 -k "not (test\_tts\_writes\_the\_cue\_table\_and\_r → pass (196 passed, 0 skipped: every test of the skill with the pinned browser and SwarmAI's ffmpeg, the shadowed-index fix's new test included)
- LD\_LIBRARY\_PATH=/tmp/blibs/root/usr/lib64 MV\_REQUIRE\_BROWSER=1 python -m pytest tests/test\_cues.py::test\_tts\_writes\_the\_cue\_table\_and\_resolves\_edits\_without\_revoicing tests/test\_tts\_engines.py -q -p n → pre\_existing (the 6 tests that write an mp3 fixture with libmp3lame fail on the base the same way: SwarmAI's pinned ffmpeg has no libmp3lame ('Encoder not found'))
- "$SWARM\_BACKEND\_BIN" py -m scripts.mutation\_check /tmp/run\_6595/mutD.json --timeout 120 -- python -m pytest tests/test\_register.py tests/test\_reading\_path.py tests/test\_check\_text\_hold.py tests/test\_f → pass (the R2 finding's fix (the scene index no longer shadowed by hold\_advice's flag) is caught when reverted)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → not\_run (the worktree's backend/.venv is a link to the task checkout's venv and backend/conftest.py refuses it (WRONG PYTHON); the BVT names no test of this skill besides the skill linter (run above), and it i)
- 2 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · LD\_LIBRARY\_PATH=/tmp/blibs/root/usr/lib64 MV\_REQUIRE\_BROWSER=1 python -m pytest tests/test\_cues.py::test\_tts\_writes\_the\_cue\_table\_and\_resolves\_edits\_without\_revoicing tests/test\_tts\_engines.py -q -p n: the 6 tests that write an mp3 fixture with libmp3lame fail on the base the same way: SwarmAI's pinned ffmpeg has no libmp3lame ('Encoder not found')

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: the worktree's backend/.venv is a link to the task checkout's venv and backend/conftest.py refuses it (WRONG PYTHON); the BVT names no test of this skill besides the skill linter (run above), and it is run through task\_checks on the landed checkout
- swarmai · npx tsc --noEmit: the change touches no desktop file; run through task\_checks on the landed checkout
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_6595a9e4: all 9 reached walks not run for an environment reason: the replay sandbox's pinned Chromium cannot load libnss3 (no system nss on this host, no root to install it) and the replay IMDS network rule is not in force; the skill's own browser tests ran with a user-space nss copy

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_motion-video/scripts/read.py
- swarmai: backend/skills/s\_motion-video/scripts/register.py
- swarmai: backend/skills/s\_motion-video/tests/test\_freeze.py
- swarmai: backend/skills/s\_motion-video/tests/test\_reading\_path.py
- swarmai: backend/skills/s\_motion-video/tests/test\_register.py
