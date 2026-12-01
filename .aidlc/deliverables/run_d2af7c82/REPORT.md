# Six defects of the Pollinate deck flow, each reproduced on this host (cards 618… · Audit through DELIVER

Delivered: Six defects of the Pollinate deck flow, each reproduced on this host (cards 618px tall with 17-28% bands; cobalt 4%/8% tints composite to grey; prose with clamp/vw and 13.6-16.8px sizes and CSS-less c. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 19m wall · 1h 19m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 5/5 findings closed (10 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) · review coverage: security r1 read 6% of its prompt; correctness r1 read 5% of its prompt · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 3.4M comparable · 2.6M input · 872k output · 105.0M cache reads, not counted · 108.4M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+6 found on demand) · searched the DDD 3×

## Decisions

- D1 · Does fill need a sharper card rule once cards size to their content? → decided by measurement after the CSS fix: the bands of content-sized template cards and of the calibration fixture are measured and the rule is sharpened only if a value separates good from half-empty cards without failing the dense fixture. Why: the task asks for numbers; a threshold chosen before measuring repeats the 40% calibration error (DESIGN\_SPEC, agent)
- D2 · How certain is a change seen in a registered work the session never met? → recorded as unsure (unmet), so open and cut ask instead of putting anything back or storing it as the person's. Why: a person's save in another work during an unrelated agent call is as likely as an agent's script write there; asking never loses either (DESIGN\_SPEC, agent)
- D3 · Typography tokens without a CSS class: are they components? → no; components are front-matter component ids, {components.x} and \`.x\` mentions; a typography token's size must still be a stage px the CSS sets (R3.2). Why: tokens describe text styles applied with the contract variables; requiring a class per token would bloat every Theme CSS (DESIGN\_SPEC, agent)
- D4 · Where do Chinese thumbnails go? → --lang zh draws &lt;slug&gt;.zh.png with its own fingerprint and the system's Chinese family in the link; the recommender with --lang zh points at those. Why: Latin and Chinese thumbnails stay comparable within a language and the cache stays honest (DESIGN\_SPEC, agent)
- D5 · Does fill need a sharper rule once cards size to content? → no threshold change. Why: measured: stretched trial cards 17-28% bands, content-sized cards with uneven text 8-24%, dense fixture 25-39%, half-empty 70-77%: no card-band value separates them; the slide-level empty area now carries the free height (cards slides 11-30% in the 34 template cuts, the template split layout already 20-30%), so a sharper slide rule would fail the template's own split slides (BUILD report · swarmai, agent)
- D6 · The four-card fixture of test\_template\_four\_cards\_cut\_clean failed fill (32-35%) once cards stopped stretching → its card sentences were lengthened to one realistic line each. Why: its one-word sentences only passed because stretched cards hid the bare slide; the check now reports that slide honestly (BUILD report · swarmai, agent)
- D7 · Met works across sessions → the met-works memory is per session hooks (in memory); a resumed session that writes through the registry without naming the work gets an unsure entry and is asked. Why: asking never loses either side's edit (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Lower fill\_card\_empty\_max to about 0.15 and leave the template stretching cards. Not taken: The 40% was calibrated on dense stretched cards at 22-37%; lowering it fails good decks and leaves the cause (the row taking the leftover height) in the template, so every agent deck keeps failing until each agent patches its own CSS.
- A3 · Centre the row of content-sized cards in the leftover height. Not taken: It splits the free height into two empty areas above and below the cards, each under fill\_empty\_max, hiding a half-empty slide from the slide-level check: a loosening by layout.
- A4 · Use color-mix() for the tints. Not taken: Chromium serialises color-mix() as color(srgb ...), which the probe's rgba parser does not read: cards would stop being boxes and the fill check would not see them.
- A5 · Only document the write record's limits (R5 doc-only). Not taken: The task prefers the fix; the trial's script ran in a session that had met the work (work.py init --dir D), so watching met works in any state closes the observed case at small cost.

Requirements analysis:

- missing\_edge (R1.3): cards sized to content move the free height out of the cards; centring them would split it in two and hide a half-empty slide from fill\_empty\_max → rewritten
- missing\_edge (R5.1): snapshotting every registered work on every Bash call can cost reads and stats on the hot path; a person's save during a long call in another work would be taken as the agent's → rewritten
- missing\_edge (R2.1): color-mix() would read as no background to the probe's rgba parser and hide cards from fill; tints must stay hex/rgba → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 6% of its prompt · 19/47 tool calls
- correctness · review r1: read 5% of its prompt · 17/47 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ bd3a5ad3513a: 6 pass, 0 fail, 0 not run
- test · swarmai @ a4f691683709: 11 pass, 0 fail, 2 not run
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
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: runtime unavailable
- – pipeline-view-vmna · \* [\*] not\_run: runtime unavailable
- – todo-view-55s5 · \* [\*] not\_run: runtime unavailable
- – jobs-view-k98s · \* [\*] not\_run: runtime unavailable
- – settings-view-ze9a · \* [\*] not\_run: runtime unavailable
- – brain-hub-bvcc · \* [\*] not\_run: runtime unavailable
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – no-account-banner-6atk · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_work\_write\_record.py


TEST · swarmai:
- python scripts/smoke\_import.py → pass (772 modules import)
- python scripts/lint\_problem\_values.py → pass (problem values kept)
- python scripts/security\_scan.py → pass (no new HIGH findings)
- python scripts/lint\_skills.py → pass (skill corpus clean)
- python scripts/lint\_experts.py → pass (experts pass)
- bash scripts/sync-version.sh check → pass (versions match)
- python scripts/lint\_terms.py --diff 475f6db9ebf1 → pass (no banned terms in the diff)
- python scripts/lint\_doc\_frontmatter.py --diff 475f6db9ebf1 → pass (no docs changed)
- bash scripts/run\_bvt.sh → pass (1627 tests green on the reviewed tree)
- .venv/bin/python -m pytest -q --timeout=100 -p no:randomly tests/test\_work\_write\_record.py skills/s\_pollinate/tests/test\_work\_agent\_writes.py → pass (write record and Pollinate agent-write tests on the reviewed tree)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit; npm run lint:contract; npm run build; npx vitest run: the change touches no file under desktop/; the work order's checks record them as not affected
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_d2af7c82: environment: 18 walks reached only because backend/core/hook\_builder.py is owned by no feature; all not\_run, the replay's IMDS network rule (hive/replay-host.sh, needs root) is not active on this Hive

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/scripts/bench\_work\_write\_record.py
- swarmai: backend/skills/s\_pollinate/tests/test\_deck\_tints.py
