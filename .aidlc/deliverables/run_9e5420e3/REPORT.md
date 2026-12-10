# # Brains stop storing copies of the enablement skills s\_ddd-\* · Audit through DELIVER

Delivered: # Brains stop storing copies of the enablement skills s\_ddd-\* Run this through the pipeline (profile full) in the swarmai repository. ## Problem (verified on a real install, 2026-12-10) - \`backend/cor. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 11m wall · 1h 11m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/10 findings closed (11 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 841k input · 203k output · 55.7M cache reads, not counted · 56.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: requirement recalled · 6 · design recalled · 6 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Delete or move an unmodified copy? → Move it into &lt;workspace&gt;/.trash/ddd-native-copies-&lt;time&gt;-&lt;id&gt;/ with the existing \_batch\_move\_to\_trash (git-ignored, atomic rename). Why: The rename is the backup and the removal in one step (the legacy cleanup's decision); the product's earlier template versions are not on the install, so the copy is not provably replaceable from local data (DESIGN\_SPEC, agent)
- D2 · Where is the kept-copy record and how is it reported once? → A JSON state file in the app data dir keyed by the copy's absolute path; record only if absent; a review-tier Needs You item (source brain\_skill, handler person) while unresolved and the directory still exists; \`py -m core.ddd\_native\_skills resolve &lt;brain&gt; &lt;skill&gt;\` ends it for good. Why: Needs You is the person's channel; keying by path and never re-recording makes the report happen once; the live file content is never inlined (names of differing files only) (DESIGN\_SPEC, agent)
- D3 · What counts as unmodified? → Every regular file's (relative path, sha256 of bytes with CRLF/CR normalised to LF) is in the shipped set for that skill (generated from git history of backend/templates/ddd-skills) or equals the current template file; \_\_pycache\_\_, \*.pyc, \*.pyo and .DS\_Store are ignored; a symlink anywhere makes the copy modified; only directory names the product ever shipped are considered. Why: Matches how provisioning wrote the files (read\_text/write\_text, per file), gives every platform the same result, and never touches a person's own s\_ddd-&lt;x&gt; skill (DESIGN\_SPEC, agent)
- D4 · Which version ships when a Brain still holds a kept copy? → The product template; the result warns that the Brain's own copy was not shipped. An on-disk enablement skill with no template ships from the Brain as before. Why: The templates are the single maintained source; the kept copy is reported to the person separately (DESIGN\_SPEC, agent)
- D5 · How does staleness detection see template changes? → A package that shipped template skills records enablement\_templates and enablement\_hash in its source stamp; detect\_stale\_package recomputes it. Why: Before, the copies were inside the Brain and covered by source\_hash; without this a template change would leave a package reporting itself fresh (DESIGN\_SPEC, agent)
- D6 · The current s\_ddd-persist and s\_ddd-manager templates failed the packager's own layout-path and sibling-reference gates, so no with-enablement package of a real Brain could be emitted (pre-existing: every Brain copy had the same lines). Fix or leave? → Fixed in the templates: the three layout paths and two s\_-prefixed sibling references were made layout- and name-neutral, and the stale 'copied in at CREATE' wording corrected. Why: The task's done-when needs exported packages to carry working s\_ddd-\* skills; without the fix the new template sourcing would only ever raise PackagingError (BUILD report · swarmai, agent)
- D7 · The secret scanner flags the generated sha256 table. → The generator writes the scanner's per-line allowlist pragma, with the reason in the file header. Why: Excluding the file from the scan would weaken an existing control; the pragma is the sanctioned false-positive mechanism (BUILD report · swarmai, agent)
- D8 · The DDD\_SKELETON product golden case asserted the copies exist. → Its probe now checks aim.json declares the default skills, each has a product template, and no s\_ddd-\* directory is in the new project; title/purpose rewritten and the case re-stamped with compute\_case\_stamp. Why: The property the case guards changed by design; the negative mode still proves its teeth (DDD\_SKELETON\_TEETH) (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the copies and refresh them from the template at every startup. Not taken: Overwrites the person's edits or needs the same modified/unmodified split anyway, and keeps a copy nobody inside SwarmAI loads; the copy itself is the defect.
- A3 · Compare a whole-tree digest per copy against known template versions. Not taken: Provisioning copied file by file only-if-absent, so long-lived Brains hold mixes of versions that no whole-tree digest matches; they would all be reported as modified.
- A4 · Ship the s\_ddd-\* skills in every package by default. Not taken: Reverses the documented design (docs/2026-07-20-ddd-dual-target-distribution-design.md §4: enablement is DEFAULT EXCLUDE, a with-enablement variant serves bare hosts) and its regression test; the request's goal (packages keep working skills without a Brain copy) is met by sourcing the variant from the templates.

Requirements analysis:

- missing\_edge (R4.1): A Brain made long ago may hold copies assembled from several template versions, because provisioning copied each file only if absent; a whole-tree hash would call them modified. The check is per file: every file must equal that relative path's content in some shipped version. → rewritten
- missing\_edge (R4.1): On Windows the copy was written with write\_text and so has CRLF line endings; hashing after CRLF-&gt;LF normalisation gives every platform the same result. → rewritten
- missing\_edge (R4.1, R4.4): Earlier releases also copied s\_ddd-pipeline and s\_ddd-pollinate (retired templates); their shipped versions are in the known set too. A person's own s\_ddd-&lt;x&gt; skill that the product never shipped is not touched or reported. → rewritten
- missing\_edge (R4.1): Removal is a move into the workspace .trash folder (the existing \_batch\_move\_to\_trash, git-ignored) rather than an unlink, so even an unmodified copy stays recoverable; build cruft (\_\_pycache\_\_, \*.pyc, .DS\_Store) does not count as a local change. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 5/27 tool calls
- correctness · review r1: read 100% of its prompt · 11/27 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d2efdb643e1f: 11 pass, 0 fail, 0 not run
- test · swarmai @ fb67deb1839d: 15 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: pass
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
- – canvas-feature-checks-w3nq · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: scripts/lint\_skills.py
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_attention\_authority.py, backend/tests/test\_ddd\_native\_skills.py, backend/tests/test\_ddd\_packager.py, backend/tests/test\_lint\_skills\_body.py, backend/tests/test\_project\_crud\_properties.py, desktop/src/components/layout/NeedsYouRow.test.tsx, desktop/src/utils/\_\_tests\_\_/newBrainDispatch.test.ts


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 backend-import-smoke --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 backend-problem-values --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 backend-security-scan --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 skills-lint --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 experts-lint --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 desktop-typecheck --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 desktop-contract-lint --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 desktop-build --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 version-check --run run\_9e5420e3 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9e5420e30df7 backend-bvt --run run\_9e5420e3 → pass
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9e5420e3: environment: all 22 reached walks report 'runtime unavailable' because this Hive microVM has no replay sandbox (the swarmai-replay-imds network rule is not active); nothing failed
