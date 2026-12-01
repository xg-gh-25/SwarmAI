# # Video I: what the third clean-room trial still found in the video skill · Audit through DELIVER

Delivered: # Video I: what the third clean-room trial still found in the video skill Repository: swarmai. Skill \`backend/skills/s\_motion-video\`: read \`SKILL.md\`, \`INSTRUCTIONS.md\`, \`scripts/read.py\` output for a. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 22m wall · 1h 22m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 5/5 findings closed (5 test-closed, confirmed by review) · CF-94a82d15: no mutation check (the fix is inside the test (which run's output an assertion reads); deck\_type.py is unchanged by it. The guard that assertion protects is still mutation-checked) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 920k input · 289k output · 81.3M cache reads, not counted · 82.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 1

## Decisions

- D1 · How does an agent grab a still → scripts/frame.py --video --at\|--frame --out (.png/.jpg/.bmp): ffmpeg writes BMP to a pipe, PIL saves the asked format. Why: the build is FFmpeg + x264 only (no zlib, so no PNG encoder); BMP is lossless and needs nothing, and PIL is bundled (DESIGN\_SPEC, agent)
- D2 · What does the add-narration hint ask for when the final pause alone would cover the shortfall → at least one unit (the pause exists only once something is said after it); the scene length stated is computed with that unit. Why: a hint of 0 characters asks for nothing while saying the scene grows (DESIGN\_SPEC, agent)
- D3 · Which number decides the flat-colour check → the std rounded to the 2 decimals the message prints. Why: the message and the comparison then cannot disagree at the boundary (DESIGN\_SPEC, agent)
- D4 · Where is the default style decided → styles/INDEX.md § How to choose, first match wins after the person's choice; when nothing matches, the method's fallback style in writing-methods.md's table (read at the choose stage); method sections list only other styles. Why: the choice is made at the choose stage, which reads INDEX and the methods table; a default in the method section is read only after the style is chosen (DESIGN\_SPEC, agent)
- D5 · Which film-layer parts are on by default → film.py DEFAULTS (only the push); templates/film.json carries exactly those values; a style that asks for parts says so in its own file. Why: copying the template must not switch parts on that the style does not ask for (DESIGN\_SPEC, agent)
- D6 · Where does a film read a deck's fonts → film.json 'type' (written by deck\_type.py from the deck work's CSS and Pollinate's font cache; families the skill bundles map to its MV faces) -&gt; film-data.js -&gt; FL.setup sets the style's font tokens at :root. Why: every scene already calls FL.setup and loads film-data.js, so no scene page changes; :root is where --cap-font resolves (DESIGN\_SPEC, agent)
- D7 · What a short path skips → a style's Known gaps (new-style), a long film's per-section budgets (A minute or more), and second copies of rules already stated in director.md or the contract. Why: measured: these are not used to make a 30 s explainer, and each removed copy still has its single statement on the path (DESIGN\_SPEC, agent)
- D1 · test\_docs asserted '1.05' in scene-contract.md → changed to assert the scene contract refers to the contract's cap and states no number. Why: the cap is stated once, in project-contract.md (R4); the test now holds that (BUILD report · swarmai, agent)
- D2 · examples (a style's JS snippets) to delete or to move → moved into a '### Snippets' subsection the short path skips (new skip reason 'examples'); the long path reads them. Why: the task says move behind sections the short path skips; nothing is lost (BUILD report · swarmai, agent)
- D3 · the film layer's parts on the short path → printed only when the chosen style's file has a 'Film layer:' line (exec-dark), with templates/film.json. Why: a style that asks for no parts never writes film.json for them; measured 3 KB of the 30 s exec-brief path (BUILD report · swarmai, agent)
- D4 · where deck font files come from → the skill's bundled MV faces for families it bundles, else Pollinate's font cache (full files, read only); never a download. Why: the deck's out/deck.html inlines faces cut to the deck's glyphs, which the film's other text would miss (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Document only: say which formats ffmpeg writes, and tell the agent to write deck fonts into shared.css by hand. Not taken: leaves the agent to rebuild the same PIL pipe and the same @font-face by hand every film; a hand-written shared.css cannot override --cap-font (resolved at :root) and nothing checks it
- A3 · Deck fonts from the deck's finished out/deck.html (inlined @font-face data URIs). Not taken: those faces are cut to the glyphs the deck draws; the film's narration and captions draw other glyphs, which would fall back mid-word
- A4 · Shrink the short path by moving method/mode symptom tables to the review stage. Not taken: moves bytes between stages without reducing what the path reads

Requirements analysis:

- missing\_edge (R1.1): this Hive's installed backend has no core.media\_tools; the doc's --which command fails here; handled: frame.py resolves ffmpeg through scripts/media.py like every other script; the environment gap is reported, not worked around → rewritten
- missing\_edge (R6.1): a deck font family the skill does not bundle and Pollinate's font cache lacks; handled: kept in the stack by name, reported, with the bundled CJK face and the generic family after it, so the sans/serif decision still follows the deck → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/27 tool calls
- correctness · review r1: read 100% of its prompt · 14/27 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 72d4f5931bdd: 6 pass, 0 fail, 0 not run
- test · swarmai @ a4b1a07b4abd: 11 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not_run
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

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
- /tmp/mv/tools/t.sh -rs tests/test\_check\_text\_hold.py tests/test\_check\_messages.py tests/test\_frame\_grab.py tests/test\_single\_source.py tests/test\_reading\_path.py tests/test\_docs.py tests/test\_film\_lay → pass (the final test set the plan named (every changed file, its callers and the new tests), browser required)
- /tmp/mv/tools/t.sh tests/test\_deck\_type.py -k "not scene\_draws" → pass (with the @import containment test and deck2's own output assertion (both reviewed ADEQUATE))
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (1627 tests)
- export BASE=475f6db9e &amp;&amp; python scripts/lint\_terms.py --diff "$BASE" → pass
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no file under desktop/
- swarmai · npm run lint:contract: the change touches no file under desktop/
- swarmai · npm run build: the change touches no file under desktop/
- swarmai · npx vitest run --reporter=verbose: the change touches no file under desktop/
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_91750c43: environment: all 9 reached walks not\_run, runtime unavailable: the replay sandbox's IMDS network rule (swarmai-replay-imds.service, loaded as root with nftables) is not in force on this Hive and there is no root

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_motion-video/scripts/deck\_type.py
- swarmai: backend/skills/s\_motion-video/scripts/frame.py
- swarmai: backend/skills/s\_motion-video/tests/test\_check\_messages.py
- swarmai: backend/skills/s\_motion-video/tests/test\_deck\_type.py
- swarmai: backend/skills/s\_motion-video/tests/test\_frame\_grab.py
- swarmai: backend/skills/s\_motion-video/tests/test\_single\_source.py
