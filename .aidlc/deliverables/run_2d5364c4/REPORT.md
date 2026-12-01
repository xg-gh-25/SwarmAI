# # Pollinate G: the deck template cuts clean in every design system · Audit through DELIVER

Delivered: # Pollinate G: the deck template cuts clean in every design system Repository: swarmai. Skill \`backend/skills/s\_pollinate\`: read \`kinds/deck.md\`, \`templates/html-deck/shared/\` (html-template.md, viewp. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 33m 57s wall · 33m 57s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 2/2 findings closed (3 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 521k comparable · 408k input · 113k output · 29.9M cache reads, not counted · 30.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · How should the template's texts set at caption or label size be judged by the font floor? → Mark them with their role in the template markup (class caption on the steps' hand-off line, data-role=label on compare row headers and the quote attribution), as kinds/deck.md says to do when the guess from the tag is wrong. Why: They are styled as captions/labels; the probe guessed body. The floors are unchanged (DESIGN\_SPEC, agent)
- D2 · Where does the cover/closing spacing live? → viewport-base.css § 5 gets a cover/closing layout rule: centred stack, gap twice --gap; the template's slide-CSS example no longer needs .cover centring. Why: Tight-leading display faces draw their glyph box 40-50px past the line box; the shared layout must leave room in every system (DESIGN\_SPEC, agent)
- D3 · How are the cards' empty bands removed? → The item after the card figure gets margin-top:auto too, so the free height is split above the heading and above the last line. Why: Keeps figure at top and owner line at the foot; one band of \~45% becomes two of \~22% (DESIGN\_SPEC, agent)
- D4 · What title size for peoples-platform and creative-mode? → 80px each. Why: At 108/96 their uppercase wide faces wrap template titles to 3 lines; 84 for creative-mode still broke under 2.5% wider tracking (a stand-in for macOS widths) (DESIGN\_SPEC, agent)
- D5 · How should the cards split their free height without staggering the headings across cards? → Cards with a figure first share four grid rows (subgrid, auto 1fr auto 1fr) instead of per-card auto margins. Why: The contact sheet of the per-card margin version showed headings up to \~20px apart across cards; shared rows keep every part aligned (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Change each failing system only (raise leading, enlarge labels, add per-system card CSS). Not taken: The cards, cover/closing and role failures come from the shared template and recur in any system with the same metrics; 34 copies would drift (decision 83d94a7a: layouts live once in viewport-base.css).
- A3 · Fix the renderer's CSS url() pattern so it skips url() nested inside a quoted data: URI. Not taken: scripts/ is outside this task's scope; the systems' data URIs are fixed instead and the renderer bug is reported as a follow-up.

Requirements analysis:

- missing\_edge (R2.1): The macOS list names 18 systems; on the Hive 15 fail (editorial-tri-tone, retro-windows, soft-editorial pass). Fixes for the shared causes (cards fill, title sizes) are made with margin so the macOS-only cases are covered by the same cause fix; a macOS-only residue cannot be verified here and is reported. → rewritten
- missing\_edge (R1.1): A failed cut reports its fail findings under failed\_checks, not findings; the test reads both. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 1/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 389ecbbf4498: 3 pass, 0 fail, 0 not run
- test · swarmai @ 29d171eab902: 9 pass, 0 fail, 5 not run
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
- LD\_LIBRARY\_PATH=/tmp/chromelibs/usr/lib64 POLLINATE\_REQUIRE\_NETWORK=1 backend/.venv/bin/python -m pytest backend/skills/s\_pollinate/tests/test\_deck\_fonts\_online.py -m slow -k template -n 6 --maxfail=1 → pass (42 passed)
- backend/.venv/bin/python -m pytest skills/s\_pollinate/tests/test\_deck\_systems\_agree.py skills/s\_pollinate/tests/test\_deck\_starting\_point.py skills/s\_pollinate/tests/test\_style\_selection.py skills/s\_po → pass (254 passed, 33 skipped by design)
- python scripts/smoke\_import.py → pass (767 modules import)
- python scripts/lint\_problem\_values.py → pass (ok)
- python scripts/security\_scan.py → pass (no new HIGH findings)
- python scripts/lint\_skills.py → pass (43 SKILL.md, 796 corpus files ok)
- python scripts/lint\_experts.py → pass (13 expert files ok)
- bash scripts/sync-version.sh check → pass (all versions 2.6.0)
- bash scripts/run\_bvt.sh → pass (1596 tests, exit 0)
- npx tsc --noEmit → not\_run (the change touches no desktop/ file; run on the work order's clone through task\_checks, which records it as affected or not)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no desktop/ file; run on the work order's clone through task\_checks, which records it as affected or not
- swarmai · npm run lint:contract: the change touches no desktop/ file; run through task\_checks on the clone
- swarmai · npm run build: the change touches no desktop/ file; run through task\_checks on the clone
- swarmai · npx vitest run --reporter=verbose: the change touches no desktop/ file; run through task\_checks on the clone
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_2d5364c4: environment: the replay needs the swarmai-replay-imds network rule, which only root can load (hive/replay-host.sh); this Hive session has no root. The 9 reached walks are chat/app walks reached through an ownership mapping that places backend/skills/s\_pollinate/templates/html-deck/shared/html-templa
