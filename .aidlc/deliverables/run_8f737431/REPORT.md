# work\_render.cached\_remote\_css fetches font files concurrently into an atomic pe… · Audit through DELIVER

Delivered: work\_render.cached\_remote\_css fetches font files concurrently into an atomic per-file store and builds the stylesheet entry from it (resumable, hang-guarded), and work.py adopt normalises a script-bui. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 1m wall · 1h 1m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 1 red at base · 7/7 findings closed (8 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 808k comparable · 585k input · 224k output · 31.8M cache reads, not counted · 32.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 2×

## Decisions

- Q1 · Should the normalised source carry assets as data: URIs or as references render inlines? → References relative to the source (inside the work folder); render inlines them into deck.html. The source stays editable and the guard tracks the files (REQUIREMENTS, agent)
- D1 · Where do finished font files live between runs? → The existing per-file store &lt;cache&gt;/files/ (same key and atomic write as cached\_remote\_file), hard-linked into the entry. Why: It is never renamed, so a killed run keeps its files and concurrent runs cannot corrupt each other; a font named by two stylesheets is fetched once (DESIGN\_SPEC, agent)
- D2 · Limits → Per file: the socket timeout DOWNLOAD\_TIMEOUT (20 s) plus a wall-clock FONT\_FILE\_DEADLINE\_S (120 s) checked while reading; per stylesheet: FONT\_FETCH\_TOTAL\_S (600 s). Workers: 8. Why: Hang guards only: the measured real case (331 files) took 7.8 s in parallel. A slow-drip server could otherwise hold one file far past 20 s, since the socket timeout is per read (DESIGN\_SPEC, agent)
- D3 · On a failed file → Stop scheduling the rest, wait for running downloads (each bounded), raise FetchError naming the file's URL and how many files are kept. Why: Fail fast without retry (a retry would hide a real problem); every finished file is kept, so the next run resumes (DESIGN\_SPEC, agent)
- D4 · When does adopt normalise? → Only for kind deck whose source has no top-level &lt;section&gt; and has a &lt;script&gt; element. Why: A deck with static sections, and a script-less deck with no sections (an empty skeleton), adopt exactly as today (DESIGN\_SPEC, agent)
- D5 · How are assets carried? → file:// URLs inside the work folder become paths relative to the source; data: stays; blob: and canvas become data: URIs in the page; https stays (render blocks it as for any deck); a file outside the work refuses the adopt. Why: Render then resolves and inlines them under its own rules (relative to the source, inside the work) (DESIGN\_SPEC, agent)
- D6 · Comparison threshold → A pixel differs when any channel differs by more than 40; a slide fails when more than ADOPT\_DIFF\_MAX = 1% of its pixels differ, or its size differs. Why: Same engine and same fonts: a faithful normalisation differs only by anti-aliasing; a lost font or image changes far more (DESIGN\_SPEC, agent)
- D7 · Comparison threshold → ADOPT\_DIFF\_MAX = 0.2% of a slide's pixels (the plan said 1%). Why: Measured: a faithful copy differs by 0.0; a paragraph set in capitals (a document rule wrongly carried) differed by 0.5-0.95%, which 1% let through (BUILD report · swarmai, agent)
- D8 · A transparent slide over a coloured stage element → The static section gets the nearest coloured ancestor's background colour. Why: On the page the stage shows through; without it the copy differs and a common export shape would be refused (BUILD report · swarmai, agent)
- D9 · Chromium on this Hive lacks NSS/NSPR and sudo is refused → The official Amazon Linux 2023 nss/nspr RPMs (from dnf's own repo metadata) were extracted into /tmp/chromelibs and given through LD\_LIBRARY\_PATH (a variable the renderer already passes to its driver) for the test runs only; nothing in the repository depends on it. Why: The task requires the Pollinate tests with a real browser; without the libraries every browser test skips (BUILD report · swarmai, agent)
- D10 · test\_work.py's fake HTTP response → It gets an empty headers mapping. Why: http\_get now reads Content-Length; every real response has headers, the fake modelled one without them (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the per-stylesheet temporary folder but make it a stable name (&lt;key&gt;.partial/) that a later run continues and renames when complete. Not taken: Two concurrent renders would write into and rename the same folder: a run can rename it while the other still writes into it, losing that run's files or failing it. The per-file store is never renamed, so concurrent runs only ever replace a complete file with an equal one.
- A3 · Teach the renderer and the revision guard to run the deck's script and read slides from the live DOM at every render. Not taken: The task rules it out: the guard hashes each slide's source text, so slides that exist only after a script runs have no source to guard. Normalising once at adopt keeps Pollinate's one-source, static-section model.
- A4 · Normalised source with every asset as a data: URI and every element's full computed style. Not taken: The source the agent edits would be megabytes of data URIs and \~300 properties per element; the guard could no longer see image files as shared files. Relative references are inlined by render under its usual rules, and a style diff against the browser defaults and the parent keeps the source readable.

Requirements analysis:

- vague (R2.2): 'resolves and inlines the assets' can mean data: URIs in the normalised source or references that render inlines. Data URIs would make the source the agent edits large and hide the images from the guard's shared-file tracking; relative references keep the source editable and render inlines them into deck.html under the same rules as any static deck. → confirmed
- missing\_edge (R2.1): A deck runtime usually shows one slide at a time (display:none or visibility on the others) and may scale or position it. Capture forces each slide visible in turn (the display value of a visible sibling, else block), hides the other slides and the chrome around it, finishes animations, and drops position/offset/transform/margin from the slide's own top-level style. → rewritten
- missing\_edge (R2.1): Document stylesheets would also match the flattened slides (rules that never reached shadow content), so the normalised source keeps only their @font-face rules (a font-only stylesheet stays a &lt;link&gt;); everything else is carried by computed styles. Fonts a script adds through the FontFace API are not carried; the per-slide comparison catches that and refuses. → rewritten
- missing\_edge (R1.3, R1.4): urllib's read(n) returns a short body without error when the connection closes early, so a truncated download would be kept as complete; http\_get now compares the body with Content-Length. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 5/26 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 596fb8440f34: 6 pass, 0 fail, 0 not run
- test · swarmai @ 35a18f33cf3a: 10 pass, 0 fail, 5 not run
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


TEST · swarmai:
- LD\_LIBRARY\_PATH=/tmp/chromelibs/root/usr/lib64 perl -e 'alarm 580; exec @ARGV' python -m pytest skills/s\_pollinate/tests -q --timeout=300 -p no:cacheprovider --maxfail=1000 → pass (262 passed, 1 skipped (test\_html\_deck\_track needs Python Playwright; skipped on the base too))
- python -m pytest skills/s\_pollinate/tests/test\_work\_adopt\_built.py skills/s\_pollinate/tests/test\_work\_font\_prefetch.py -q --timeout=100 -p no:cacheprovider --maxfail=1000 → pass
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- python backend/scripts/generate\_app\_registry.py --check → pass
- SWARMAI\_SUITE=1 python -m pytest -n 0 --timeout=60 --timeout-method=thread -q -p no:cacheprovider -m 'not slow and not pbt' --maxfail=1000 $(bash ../scripts/run\_bvt.sh --list) -k 'not test\_precommit\_u → pass (every BVT file except the three uv-lock pre-commit tests, which are reported apart)
- 6 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · python -m pytest -n 0 --timeout=60 -q -p no:cacheprovider tests/test\_precommit\_uv\_lock.py: fails the same way on the run's base (pipeline-v1 base-tree): TypeError, a None path in this Hive's environment; untouched by this change

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file changed (the regenerated desktop/src/generated/appBindings.ts is byte-identical); it runs through scripts.task\_checks on the task's branch after landing
- swarmai · npm run lint:contract: no desktop file changed (the regenerated desktop/src/generated/appBindings.ts is byte-identical); it runs through scripts.task\_checks on the task's branch after landing
- swarmai · npm run build: no desktop file changed (the regenerated desktop/src/generated/appBindings.ts is byte-identical); it runs through scripts.task\_checks on the task's branch after landing
- swarmai · npx vitest run --reporter=verbose: no desktop file changed (the regenerated desktop/src/generated/appBindings.ts is byte-identical); it runs through scripts.task\_checks on the task's branch after landing
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_8f737431: 16 reached walks not run for an environment reason: this Hive lacks the swarmai-replay-imds network rule (root + nftables at boot, hive/replay-host.sh), so replay refuses to start

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_pollinate/scripts/work\_normalise.py
- swarmai: backend/skills/s\_pollinate/tests/fixtures/work/built/deck.html
- swarmai: backend/skills/s\_pollinate/tests/fixtures/work/built/deck.js
- swarmai: backend/skills/s\_pollinate/tests/fixtures/work/built/fonts.css
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_adopt\_built.py
- swarmai: backend/skills/s\_pollinate/tests/test\_work\_font\_prefetch.py
