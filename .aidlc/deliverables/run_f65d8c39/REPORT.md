# Fix ten trial findings in s\_pollinate's work flow (work.py, work\_render.py, cra… · Audit through DELIVER

Delivered: Fix ten trial findings in s\_pollinate's work flow (work.py, work\_render.py, craft\_checks.py, docs) and make core/work\_write\_record record agent writes by content. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 19m wall · 1h 19m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 6/7 findings closed (11 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) · CF-2ec0720e: no mutation check (the finding asks for measured timings in the docs: the fix is the measurement and its numbers in a docstring, not behaviour a mutation can take out; a timing as) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 916k input · 298k output · 77.0M cache reads, not counted · 78.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 3 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Where does a failed cut's record go so no version number is burnt → it stays in work.json versions (status failed, the overlay and Eval read it) with id &lt;next&gt;-try&lt;N&gt;; next\_version\_id skips -try ids. Why: keeps the Eval first-pass rate and the overlay's failed dots, while the person's version numbers stay contiguous (DESIGN\_SPEC, agent)
- D2 · Which subtitles must be one line → texts declared nowrap and subtitles marked by markup (data-role or a subtitle/subhead class); a guessed subtitle keeps its role for other checks but is not held to one line, and the guess skips list, table and quote content. Why: matches INSTRUCTIONS' 'marked one-line' and stops the guess failing body text (DESIGN\_SPEC, agent)
- D3 · How may a title wrap → an undeclared title may take two lines when its shorter line is at least 0.5 of the longer one (probe measures line widths); three lines or a widow fail; nowrap\_roles naming title keeps the strict rule. Why: a balanced two-line headline is normal design (the design systems' own statement slides); a widow is not (DESIGN\_SPEC, agent)
- D4 · How does fill judge emptiness → besides coverage, the largest empty rectangle inside the safe area must stay under fill\_empty\_max (0.30 of the safe area). Why: a union bounding box ignores a bare bottom third; the largest empty rectangle is the empty area a reader sees (DESIGN\_SPEC, agent)
- D5 · Where does render write → review/render/ always; out/ is written only by a passing cut. Why: out/ holds the current version; a preview there replaced its PDF/PPTX (DESIGN\_SPEC, agent)
- D6 · What triggers a content snapshot → the call's cwd lies in a work, a word of a Bash command or a Write/Edit path resolves into a work, or the session named a work earlier and that work has an open revision. Why: the hook has no app session id to match open.session; works the session met are known (DESIGN\_SPEC, agent)
- D7 · Which font faces are inlined → a @font-face with a unicode-range is inlined only when the range covers a character of the source or its local text files. Why: a face whose range covers no character is never used to draw (DESIGN\_SPEC, agent)
- D8 · fill and card layouts → texts' visible containers (a box with a background, border or shadow) count as content for both fill measures. Why: the new empty-rectangle rule would otherwise fail card layouts whose cards fill the slide; a box that only clips does not count (BUILD report · swarmai, agent)
- D9 · title balance threshold → 0.33 (not the 0.5 the plan named). Why: the trial's statement headline has its second line at 43 % of the first, which the finding says must pass; a cover title with 3 of 17 characters left (23 %) still fails (BUILD report · swarmai, agent)
- D10 · stat cache and coarse file clocks → a stat signature stands for content only when the file's last change (mtime or ctime) is at least 2 s before the read. Why: a same-size rewrite in the same clock tick leaves the stat unchanged; measured in the first test run (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Extend the Bash path parser to expand shell variables and $(...) for the write record. Not taken: the task forbids it, and a parser can never see a path a script builds or holds; content comparison sees every write that lands in src/
- A3 · Page numbers by CSS counters (counter-increment on section, a total via a custom property). Not taken: CSS-generated content is not text: the PPTX text layer and the craft probe never see it, and the total still needs the renderer; filling text at render is one mechanism every output shares
- A4 · Element-level three-way merge inside one slide. Not taken: elements carry no stable identity (no ids), so matching them across three versions is positional and a merge can make a slide neither side wrote; after page numbers leave the markup the reported case disappears and a real both-edited slide stays the person's call

Requirements analysis:

- missing\_edge (R2.1): a content snapshot also attributes a person's save that lands during an agent call (now any call of a session with an open revision) to the agent; handled: kept the unsure rule for long calls; documented as the residual window → rewritten
- missing\_edge (R1.3): close after open --mine: the agent's own edits would stay in src and be stored as the person's at the next open; handled: close puts them back to the base version unless the person changed that unit since open → rewritten
- missing\_edge (R5.1): generated slide numbers change the render of every later slide after an insert; handled: render comparison hides the generated counters → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 11/27 tool calls
- correctness · review r1: read 100% of its prompt · 18/27 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ a9c2f94f204b: 8 pass, 0 fail, 0 not run
- test · swarmai @ 86ebdc8fa7fa: 11 pass, 0 fail, 5 not run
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
- changed paths under no target: docs/Pollinate-Content-Engine.md
- changed paths the targets ignore: backend/tests/test\_work\_write\_record.py


TEST · swarmai:
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass (1591 tests)
- npx tsc --noEmit → not\_run (no desktop file changed)
- npm run lint:contract → not\_run (no desktop file changed)
- npm run build → not\_run (no desktop file changed)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file changed
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f65d8c39: environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive; 18 reached features listed not\_run, none failed

## Doc-class files changed after REVIEW, not sent to a review

- swarmai: backend/skills/s\_pollinate/INSTRUCTIONS.md

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_pollinate/tests/test\_craft\_nowrap\_fill.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_first\_cut.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_font\_subsets.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_init\_registry.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_page\_numbers.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_render\_checks.py
