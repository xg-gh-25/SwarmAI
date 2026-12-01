# # Pollinate E: the deck template teaches more than one layout, and every design… · Audit through DELIVER

Delivered: # Pollinate E: the deck template teaches more than one layout, and every design system delivers what its prose asks for Repository: swarmai. Skill \`backend/skills/s\_pollinate\`: read \`kinds/deck.md\`, \`. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 36m 2s wall · 36m 2s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 2/2 findings closed (1 test-closed, confirmed by review) · review coverage: security r1 read 11% of its prompt; correctness r1 read 20% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 932k input · 256k output · 52.6M cache reads, not counted · 53.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which systems are professional? → blue-professional and monochrome; cartesian (Playfair, serif Chinese) and signal (Source Serif 4 display, self-described literary editorial) become editorial. Why: the register must agree with the fonts: a professional system has a sans display face and a sans Chinese body; monochrome's headlines are Jost and its Chinese is Noto Sans SC (Lora is only on quotes) (DESIGN\_SPEC, agent)
- D2 · What counts as a component the prose requires? → a {components.X}, \`.X\`, \`X\` or hyphenated bare X in a sentence of the prose after the Theme CSS that carries every / always / any new / must / non-optional / required / don't omit. Why: deterministic, catches the finding's examples (slide-header, step-circle, cta-button, bar-fill, split-highlight-block) without NLP (DESIGN\_SPEC, agent)
- D3 · What about prose that requires the source template's own deck machinery (.slide, .active, nav dots/arrows/hints, cursor)? → excluded by a named list in the test. Why: the On-the-deck-stage preamble of every design.md already tells the agent not to draw them; CSS for them would contradict the stage (DESIGN\_SPEC, agent)
- D4 · Which literary keyword leaks into professional why lines? → drop 'literary' from the education outcome and the search\_learn context keywords. Why: literary is the editorial register's word and reaches a request through the elegant tone; education asks for clear, patient, considered (DESIGN\_SPEC, agent)
- D5 · Fill: how to keep the template examples full once a box's empty interior counts as empty? → each layout fills its slide with text spread over the safe area (claims, evidence rows, step text pinned to column bottoms), verified on the rendered sample with the fill measure computed on text boxes only. Why: the other package's change is not landed here; computing on text boxes alone is that rule (DESIGN\_SPEC, agent)
- D6 · monochrome: the task called it a Lora serif system; is it professional? → kept professional. Why: its Theme CSS headline face is Jost (sans) and its Chinese is Noto Sans SC; Lora is only on quotes and insight-card titles. The 'Lora serif headlines' tagline comes from the s\_frontend-design preview card, outside this task's files (BUILD report · swarmai, agent)
- D7 · The existing Theme CSS show/hide check flagged .slide-header → narrowed \\.slide\\b / \\.active\\b to not match a hyphenated class. Why: a component class such as .slide-header is not slide show/hide CSS; the check still refuses .slide and .active (BUILD report · swarmai, agent)
- D8 · The sample renders needed Chromium libraries this Hive lacks (nss, nspr) and sudo is blocked → extracted the Amazon Linux nss/nspr RPMs into a private directory and ran the renderer with LD\_LIBRARY\_PATH. Why: no system change; the product renderer itself is unchanged (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Put layout classes in each system's Theme CSS. Not taken: 34 copies of the same layout CSS drift apart; the layouts are structure, the systems are look, and viewport-base.css already holds the shared structure
- A3 · Convert frontmatter vw/clamp sizes to stage px. Not taken: the Theme CSS scale was set on its own (craft floors), so converted values would still contradict it; one source of type sizes (the Theme CSS) cannot drift
- A4 · Fix the professional ranking with keyword weights only. Not taken: the register is already declared and the docstring says it is the dominant axis; an additive weight let editorial systems with more keyword hits outrank professional ones (vellum above monochrome for leadership/serious)

Requirements analysis:

- missing\_edge (R2.1): Some prose requirements name deck machinery of the source template (.slide, .active, nav dots, progress bar) that the preamble already tells the agent not to draw; requiring CSS for them would contradict the stage → rewritten
- missing\_edge (R4.2): After the change only a few systems are professional; the rest of a professional request's top 3 are other registers → rewritten
- missing\_edge (R1.3): Another package makes the fill check count a box's empty interior as empty; template examples must fill with text, not boxes → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 11% of its prompt · 10/29 tool calls
- correctness · review r1: read 20% of its prompt · 12/29 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5f9a3aa7c94f: 4 pass, 0 fail, 0 not run
- test · swarmai @ 40c8f57f964e: 5 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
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
- python -m pytest skills/s\_pollinate/tests/test\_deck\_systems\_agree.py skills/s\_pollinate/tests/test\_deck\_starting\_point.py skills/s\_pollinate/tests/test\_style\_selection.py skills/s\_pollinate/tests/test → pass
- python scripts/lint\_skills.py → pass
- python scripts/smoke\_import.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_problem\_values.py → pass
- python -m scripts.feature\_map replay --affected --run run\_f55ae544 → not\_run (environment: all 9 reached walks not run on this Hive (the pinned Chromium lacks libnss3/libnspr4 and sudo is blocked; the replay IMDS nftables rule needs root). They are chat/app walks the map links )

## Not run (the agent's reason, not checked)

- swarmai · python -m scripts.feature\_map replay --affected --run run\_f55ae544: environment: all 9 reached walks not run on this Hive (the pinned Chromium lacks libnss3/libnspr4 and sudo is blocked; the replay IMDS nftables rule needs root). They are chat/app walks the map links to kinds/deck.md; none exercises the deck templates, which were verified by real work.py cut renders

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_pollinate/tests/test\_deck\_systems\_agree.py
