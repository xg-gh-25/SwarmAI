# # Media tools: Apple-silicon Macs keep working when the native ffmpeg pin disap… · Audit through DELIVER

Delivered: # Media tools: Apple-silicon Macs keep working when the native ffmpeg pin disappears Repository: swarmai. \`backend/core/media\_tools.py\` (read its header and \`docs/design/2026-11-30-media-tools.md\` fir. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 44m 10s wall · 44m 10s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 1 red at base · 4/5 findings closed (6 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 590k comparable · 452k input · 138k output · 20.5M cache reads, not counted · 21.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 4 · searched the DDD 2×

## Decisions

- D1 · Which folder does a fallback build install into? → The pin's own folder (pin id unchanged); ready.json records the build used and why earlier builds failed. Why: One pin, one folder keeps \_read\_ready, the lock and the race handling unchanged; the next release that re-pins the native build has a new pin id and therefore a new folder, so nobody stays on Rosetta past it (DESIGN\_SPEC, agent)
- D2 · Which failures move on to the next build? → Any MediaToolsUnavailable from one build (download failed, checksum, archive, binary does not run, no libx264, Rosetta missing); never the install deadline, and never an OSError of the data folder. Why: Another publisher fixes a vanished or bad archive, not a full disk or an exhausted deadline (R1.4) (DESIGN\_SPEC, agent)
- D3 · Windows, Linux and macOS x86\_64: add second builds? → No. Why: Their first builds are durable by their publishers' policy (GyanD/codexffmpeg keeps every release; BtbN keeps month-end builds two years; evermeet keeps versioned zips); the only candidate found (BtbN win64 at the same tag) is less durable than gyan's and a different version. Recorded in the design note (DESIGN\_SPEC, agent)
- D4 · How does the weekly CI keep detecting a dead first build now that a fallback hides it? → The install job also fails when the result's \`fallback\_reason\` is set; a macos-14 step installs the arm64 pin with its first build pointed at a dead loopback URL, so the real Rosetta fallback installs and encodes, and prints the native vs Rosetta encode time. Why: Without it the fallback would turn the watch blind; with it the fallback itself is exercised on a real Apple-silicon runner, which this Linux host cannot do (DESIGN\_SPEC, agent)
- D5 · How is 'never runs an install command' tested? → subprocess.run is wrapped for the test and the only command recorded must be the probe. Why: it proves the positive claim (only the probe runs), not just the absence of the word softwareupdate (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Replace Pin.archives/publisher/licence/source with a required \`builds\` tuple on every pin. Not taken: Same behaviour, but every Pin constructor (five pins, nine test fixtures, the CI script and a subprocess test) changes shape for no gain; A1's \`builds\` property gives the same ordered view to every reader while existing single-build pins stay untouched (bugfix: smallest correct diff).
- A3 · Re-pin darwin/arm64 to evermeet's x86\_64 build only (always Rosetta). Not taken: Every Apple-silicon user would pay the Rosetta speed cost and need Rosetta installed even while the native build is available.
- A4 · Fall through to the darwin/x64 pin at resolution time (try PINS\[(darwin, x64)\] when the arm64 pin fails). Not taken: Two pin folders, two ready.json, and a cross-platform rule hidden in the resolver; the order and its Rosetta requirement would not be visible in the pin table that the design note and its test keep in step.

Requirements analysis:

- missing\_edge (R1.4): a deadline error is a MediaToolsUnavailable like a failed download; trying the next build after it would overrun INSTALL\_TIMEOUT\_S → rewritten
- missing\_edge (R3.3): the CI job only asserted source == 'pinned'; with a fallback that still holds, so the dead-pin watch would go blind → rewritten
- missing\_edge (R1.1): an install that used the fallback stays in the pin's folder until the next pin change; the next release that re-pins the native build gets a new pin id and folder → confirmed
- missing\_edge (R1.5): Gate-0: publisher, licence, source and size are Pin-level, so a fallback install would be credited to osxexperts.net in the notice and ready.json → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ df0c99b4a91e: 3 pass, 0 fail, 0 not run
- test · swarmai @ 4c542fbd28f0: 7 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run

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
- changed paths under no target: .github/workflows/media-tools.yml, docs/design/2026-11-30-media-tools.md
- changed paths the targets ignore: backend/tests/test\_media\_tools.py


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_media\_tools.py -q -p no:cacheprovider --timeout=60 --maxfail=1000 → pass (46 tests: 38 passed, 8 opt-in real-download tests skipped)
- "$SWARM\_BACKEND\_BIN" py -m scripts.mutation\_check /tmp/mt-run/mutations3.json --timeout 120 --cwd . -- .venv/bin/python -m pytest tests/test\_media\_tools.py -q -p no:cacheprovider --timeout=60 --maxfai → pass (14 mutations, 14 caught, 0 missed)
- .venv/bin/python -m pytest tests/test\_voice\_transcribe.py skills/s\_pollinate/tests/test\_check\_specs\_media\_tools.py -q -p no:cacheprovider --timeout=60 --maxfail=1000 → pass (voice transcription and Pollinate check\_specs media-tools tests green)
- .venv/bin/python -m pytest skills/s\_motion-video/tests/test\_media\_tools\_render.py -q -p no:cacheprovider --timeout=60 --maxfail=1000 → pre\_existing (the same 5 resolver tests fail identically on the base tree: this host's venv has an editable .pth pointing at the Hive checkout's backend, so core is on the interpreter's import path; media.py is unt)
- backend/.venv/bin/python scripts/smoke\_import.py → pass (743 modules import)
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass (clean)
- backend/.venv/bin/python scripts/security\_scan.py → pass (no new HIGH findings)
- bash scripts/run\_bvt.sh → pass (run as its pytest line over the manifest with tests/test\_precommit\_uv\_lock.py left out: every other BVT file passed; that file needs a uv binary this session's PATH does not have (TypeError on a None )
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b945c87d → not\_run (all 16 reached walks not run: runtime unavailable (no pinned browser runtime on this Hive); none of them exercises media tools)
- skills-lint, experts-lint, desktop-typecheck, desktop-contract-lint, desktop-build, version-check, frontend-run-frontend-tests → not\_run (the change touches no skill, expert, desktop or version file; they are run through task\_checks in the task's checkout before delivery)

## Red at the run's base too (the agent's report, not checked)

- swarmai · .venv/bin/python -m pytest skills/s\_motion-video/tests/test\_media\_tools\_render.py -q -p no:cacheprovider --timeout=60 --maxfail=1000: the same 5 resolver tests fail identically on the base tree: this host's venv has an editable .pth pointing at the Hive checkout's backend, so core is on the interpreter's import path; media.py is untouched

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b945c87d: all 16 reached walks not run: runtime unavailable (no pinned browser runtime on this Hive); none of them exercises media tools
- swarmai · skills-lint, experts-lint, desktop-typecheck, desktop-contract-lint, desktop-build, version-check, frontend-run-frontend-tests: the change touches no skill, expert, desktop or version file; they are run through task\_checks in the task's checkout before delivery
