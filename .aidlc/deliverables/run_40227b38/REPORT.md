# # Pollinate: an exported PPTX whose text the person can edit in PowerPoint · Audit through DELIVER

Delivered: # Pollinate: an exported PPTX whose text the person can edit in PowerPoint Repository: swarmai. Skill: \`backend/skills/s\_pollinate\`. Decks are HTML (the only source; PPTX is export-only, a standing de. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 3m wall · 1h 3m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 3 not run · 5/5 findings closed (9 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 781k input · 286k output · 48.1M cache reads, not counted · 49.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where the text layer is stored → out/text-layer/NN-&lt;id&gt;.json and out/text-layer/NN-&lt;id&gt;.png, written only when the deck is exported as editable PPTX. Why: out/slides/ keeps its one-PNG-per-slide contract (the overlay, the contact sheet and export\_pptx's NN-&lt;id&gt;.png scan read it); a sibling folder lets export\_pptx.py run on its own later (DESIGN\_SPEC, agent)
- D2 · How export\_pptx.py chooses the mode → Editable by default with --text-layer DIR (default: the text-layer folder next to --slides); --pictures gives the old export; a missing layer without --pictures is exit 2 naming --pictures. Why: The request makes editable the default; silently falling back to pictures would hide a broken render (DESIGN\_SPEC, agent)
- D3 · How work.py selects pictures mode → cut --pptx-pictures stores pptx.pictures=true in work.json (kept for later cuts like the template), --pptx-editable removes it; render reads it. Why: Same remembered-choice model as --template, so later cuts stay consistent (DESIGN\_SPEC, agent)
- D4 · Wrap and box per block → Box x/width = the block container's content box (tight union of the line rects when the text is an anonymous flex/grid item); y = first line box top, height = lines x line height; one-line blocks wrap off, multi-line blocks wrap at that width; zero insets, noAutofit, top anchor. Why: A one-line title or number can never wrap differently in PowerPoint; paragraphs keep their CSS wrap width (DESIGN\_SPEC, agent)
- D5 · Font mapping → latin = the first CSS family that is not generic and not CJK (generic and Chromium-only families mapped to Arial / Times New Roman / Courier New); ea = the first CJK family (by loaded web-font unicode-range or name) else Microsoft YaHei (SimSun for serif); lang zh-CN / ja-JP / ko-KR on runs with such text. Why: PowerPoint uses the deck's family when installed and substitutes otherwise; an ea font keeps Chinese from falling back to a Latin face (DESIGN\_SPEC, agent)
- D6 · Text a text box cannot reproduce → Gradient/transparent fill, background-clip:text, skew or non-uniform scale, vertical writing mode and SVG text stay visible in the background and are listed as kept\_as\_picture; pseudo-element content (bullets, counters) is never hidden. Why: A wrong-looking editable box is worse than a correct picture; the person sees the note (DESIGN\_SPEC, agent)
- D7 · How to hide the text for the background picture → A CSS custom highlight over exactly the measured text nodes (fill/decoration transparent) plus text-shadow:none on their owners, instead of visibility:hidden. Why: Measured on the fixture: visibility would erase pill backgrounds and list bullets; the highlight is paint-only (layout cannot move) and keeps them; a highlight does not remove an originating text-shadow, so owners get text-shadow:none and the shadow is rebuilt as a PowerPoint outer shadow (BUILD report · swarmai, agent)
- D8 · Runs that mix CJK and Latin text → Split every run where it changes between CJK and other characters; only CJK pieces carry lang zh-CN/ja-JP/ko-KR. Why: LibreOffice drew the comma of a zh-CN-tagged mixed run as a full-width CJK comma; PowerPoint itself tags typed mixed text this way (BUILD report · swarmai, agent)
- D9 · Control characters in DOM text → Dropped in the measurement. Why: They draw nothing, and python-pptx escapes them as \_xHHHH\_, which would show in PowerPoint and fail the text check (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Parse the HTML/CSS in Python and lay text out from the source. Not taken: The request forbids it, and the cascade, web fonts, flex/grid and wrapping would have to be re-implemented; positions would not match the render.
- A3 · Hide the text with visibility:hidden on every text-owning element. Not taken: visibility hides the element's own background, border and list marker too, so pills, highlighted boxes and bullets would vanish from the background picture; children that are kept as picture would inherit the hiding.
- A4 · Add a new driver op (CDP CSS.getPlatformFontsForNode) to learn the exact used font per run. Not taken: A second protocol surface for a marginal gain: the run already records the CSS family list and the loaded web fonts, which is what the PowerPoint mapping needs.

Requirements analysis:

- conflict (R1.3): The request says to hide text with visibility. visibility:hidden on a text-bearing element also hides its own background, border and list marker, so a coloured pill or a bullet would vanish from the background picture. Text is hidden with paint-only means instead (a CSS custom highlight over exactly the measured text nodes that makes their fill and decoration transparent, plus text-shadow:none on their owner elements), which, like visibility, cannot move layout. → rewritten
- missing\_edge (R2.1): PowerPoint's font metrics differ from Chromium's, so wrapped text may break differently. A one-line block gets wrap off (it can never wrap to a second line); a multi-line block wraps at the measured block width; hard line breaks (&lt;br&gt;, preserved newlines) become PowerPoint line breaks. → rewritten
- missing\_edge (R1.4): Text the background-picture approach cannot turn into a text box (gradient-clipped, transparent fill, skew, vertical writing, SVG text, pseudo-element content such as counters and bullets) stays in the picture and is reported. → rewritten
- undefined\_term (R2.3): 'font mapping (the deck's web font -&gt; the family name)' is read as: the CSS family name of the web font becomes the run's typeface (PowerPoint uses it when installed and substitutes otherwise); generic and platform-only CSS families map to fonts Office ships; CJK runs get an East-Asian typeface. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 3/26 tool calls
- correctness · review r1: read 100% of its prompt · 8/27 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r1: read 100% of its prompt · 1/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5868e757bb08: 11 pass, 0 fail, 0 not run
- test · swarmai @ c67d164a7c89: 7 pass, 0 fail, 3 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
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
- LD\_LIBRARY\_PATH=/tmp/so\_libs/root/usr/lib64 perl -e 'alarm 590; exec @ARGV' .venv/bin/python -m pytest skills/s\_pollinate/tests --timeout=300 -p no:cacheprovider --maxfail=1000 -rA → pass (232 passed, 1 skipped (test\_html\_deck\_track needs Python Playwright; skipped on the base too))
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- backend/.venv/bin/python scripts/lint\_skills.py → pass
- backend/.venv/bin/python scripts/lint\_experts.py → pass
- HOME=/tmp/so\_lo/home LD\_LIBRARY\_PATH=/tmp/so\_libs/root/usr/lib64 .venv/bin/python /home/swarm/.swarm-ai/SwarmWS/Outputs/so\_40227b38f8fb/validation/compare\_lo.py "$PWD" /tmp/so\_lo/root/opt/libreoffice2 → pass (editable, --pictures and template exports: python-pptx reopens each, no missing relationship target, every part has a content type, no duplicate shape id; LibreOffice 26.8.3 converts each to PDF; per-)
- LD\_LIBRARY\_PATH=/tmp/so\_libs/root/usr/lib64 "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_40227b38 → not\_run (every reached walk is not\_run for an environment reason: swarmai-replay-imds.service (the nftables rule keeping replays off the instance metadata service) is not active on this Hive and needs root)
- npx tsc --noEmit &amp;&amp; npm run lint:contract &amp;&amp; npm run build &amp;&amp; npx vitest run --reporter=verbose → not\_run (the change touches no desktop file; these run through task\_checks on the landed branch)
- bash scripts/run\_bvt.sh &amp;&amp; bash scripts/sync-version.sh check → not\_run (no BVT manifest file and no version file is touched; these run through task\_checks on the landed branch)

## Not run (the agent's reason, not checked)

- swarmai · LD\_LIBRARY\_PATH=/tmp/so\_libs/root/usr/lib64 "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_40227b38: every reached walk is not\_run for an environment reason: swarmai-replay-imds.service (the nftables rule keeping replays off the instance metadata service) is not active on this Hive and needs root
- swarmai · npx tsc --noEmit &amp;&amp; npm run lint:contract &amp;&amp; npm run build &amp;&amp; npx vitest run --reporter=verbose: the change touches no desktop file; these run through task\_checks on the landed branch
- swarmai · bash scripts/run\_bvt.sh &amp;&amp; bash scripts/sync-version.sh check: no BVT manifest file and no version file is touched; these run through task\_checks on the landed branch

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_pollinate/tests/fixtures/text-layer/deck.html
- swarmai: backend/skills/s\_pollinate/tests/test\_text\_layer.py
