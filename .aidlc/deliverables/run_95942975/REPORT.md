# Add backend/core/media\_tools.py (pinned, checksummed, first-use install of GPL … · Audit through DELIVER

Delivered: Add backend/core/media\_tools.py (pinned, checksummed, first-use install of GPL static ffmpeg/ffprobe builds from their publishers, plus a CLI), and route every ffmpeg/ffprobe consumer through it. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 28m wall · 1h 28m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 1 red at base · 11/12 findings closed (18 reported; within 10 lines of one file they count once) (8 test-closed, confirmed by review) · CF-383d2207: no mutation check (the fix is a test fixture that skips on a machine with no ffmpeg; there is no product line to take out) · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 920k input · 320k output · 64.9M cache reads, not counted · 66.1M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 4 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Resolution order → 1) SWARM\_MEDIA\_TOOLS (a folder, or 'system' for PATH only) when set, no fallback; 2) the pinned folder when ready, installed first when missing; 3) ffmpeg+ffprobe on PATH only when the pinned tools cannot be had, reported with the pinned reason; 4) else MediaToolsUnavailable with one line. Why: the pinned build is the only source whose version and encoder are known on every machine; an explicit override wins for tests and pre-provisioned machines; the PATH fallback keeps an offline machine with its own ffmpeg working as it does today (DESIGN\_SPEC, agent)
- D2 · How stdlib-only skill scripts reach the resolver → a subprocess of python -m core.media\_tools --json: the frozen backend binary's 'py -m', else the backend folder the skill lives in with sys.executable, else $SWARM\_BACKEND\_BIN py -m; one call per process, cached. Why: keeps the scripts free of backend imports while every one uses the same module (DESIGN\_SPEC, agent)
- D3 · What an install checks before ready.json → each archive's SHA-256, only the named members extracted to fixed names, both binaries run (-version) and ffmpeg lists the libx264 encoder. Why: a checksum guards bytes, the run guards architecture and loader, and the libx264 check guards a pin swapped for a build that cannot meet the output contract (DESIGN\_SPEC, agent)
- D4 · Folder layout → &lt;app data&gt;/media\_tools/&lt;pin id&gt;/ with ffmpeg\[.exe\], ffprobe\[.exe\], LICENSE.txt when the archive has one, and ready.json written last inside a staged folder renamed into place. Why: same pattern as core.feature\_map.runtime: a half-written folder never has ready.json and is never used (DESIGN\_SPEC, agent)
- D5 · Voice transcription on first use → ensure() in asyncio.to\_thread; a first-use download blocks only that request and finishes in the thread even when the caller gives up. Why: no second install path; the next request finds the ready folder (DESIGN\_SPEC, agent)
- D6 · Encoder and quality bar → libx264 on every platform, encode arguments unchanged. Why: every pin carries libx264 (checked at install), so the output contract and the join/frame-exact tests hold without a per-platform encoder (DESIGN\_SPEC, agent)
- D7 · Tests must never trigger a first-use download (a 130 MB download is past any test timeout) → skill test gates and helpers use the client with install disabled; voice tests wrap ensure with install=False. Why: same rule as the browser runtime's test gate; CI keeps converting through the PATH fallback (BUILD report · swarmai, agent)
- D8 · The video access hint told the agent to run a bare ffmpeg → it now points at /s\_whisper-transcribe, whose instructions resolve ffmpeg through the CLI. Why: a fresh machine has no ffmpeg on PATH (BUILD report · swarmai, agent)
- D9 · Hive smoke when the download fails but the build machine has ffmpeg on PATH → the smoke step fails unless the source is the pinned build. Why: a PATH fallback on the build machine says nothing about a Hive (BUILD report · swarmai, agent)
- D10 · Where the shipped-backend fallback sits in the client's order → after $SWARM\_BACKEND\_BIN. Why: a SwarmAI session always has $SWARM\_BACKEND\_BIN, so the workspace's deployed copy never reaches the fallback; it stays for a source checkout run without SwarmAI (CI) (TEST report · swarmai, agent)
- D11 · How the background install avoids holding the backend at exit → a daemon thread resolving a Future instead of a ThreadPoolExecutor. Why: a killed install leaves only a staged folder and a lock that the next install sweeps and takes over (TEST report · swarmai, agent)
- D12 · The PYTHONPATH-into-the-workspace variant the last review raised → left as a residual risk, not patched. Why: PYTHONPATH pointing at an attacker-writable folder already lets planted files shadow any module (stdlib included) before the resolver runs; a discovery rule cannot defend that, and a SwarmAI session sets no such PYTHONPATH (TEST report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · LGPL builds with a platform or BSD H.264 encoder (h264\_videotoolbox on macOS, h264\_mf on Windows, libopenh264 on Linux). Not taken: changes the encoder on every platform: VideoToolbox and Media Foundation output differs by chip and driver and is not reproducible, Media Foundation has no CRF and weak rate control, OpenH264 covers only constrained baseline/main and needs far higher bitrates for PSNR 40 dB against libx264 CRF 18; no publisher ships pinned LGPL+OpenH264 builds for all five platforms, and macOS/Windows output cannot be verified on this Hive
- A3 · one rehoster for all platforms (the npm ffmpeg-static GitHub release b6.1.1). Not taken: its darwin-arm64 build is configured with --enable-nonfree (FFmpeg marks such binaries unredistributable) and its builds are copies of other publishers' files at mixed versions (6.x-8.0)
- A4 · Martin Riedl's build server for macOS and Linux (one publisher, timestamped URLs, .sha256 files). Not taken: every build is configured with --enable-nonfree --enable-decklink, so it is not redistributable under FFmpeg's own licence terms
- A5 · bundle ffmpeg binaries in the app or the Hive image. Not taken: SwarmAI would then distribute GPL binaries itself (source offer obligations on a public non-GPL repo) and the package would grow by 80-200 MB per platform; the task rules it out
- A6 · prefer a system ffmpeg on PATH before the pinned one. Not taken: not deterministic across machines: a distribution build may lack libx264 (Fedora's ffmpeg-free) or behave differently by version, which breaks the stream-copy join contract; PATH stays only as a reported fallback when the pinned tools cannot be had

Requirements analysis:

- missing\_edge (R1.5): A machine that is offline but already has ffmpeg on PATH would regress if the pinned install were the only source. Handled: PATH is a reported fallback used only when the pinned tools cannot be had. → rewritten
- missing\_edge (R1.1): Two processes may install at once (render and tts in parallel). Handled: an exclusive lock directory as in core.feature\_map.runtime; the second waits and reuses the ready folder. → rewritten
- missing\_edge (R3.3): Voice transcription is on a request path; a first-use download must not block the event loop. Handled: ensure() runs in asyncio.to\_thread. → rewritten
- missing\_edge (R1.1): A pin swapped for a build without libx264 would break every encode later. Handled: install checks the extracted ffmpeg runs and has the libx264 encoder before writing ready.json. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 13/27 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 8/26 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ bd8134cd31f2: 9 pass, 0 fail, 0 not run
- test · swarmai @ 427295f16a0d: 13 pass, 0 fail, 5 not run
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
  - backend-bvt: pre_existing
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
- changed paths under no target: docs/design/2026-11-30-media-tools.md, hive/smoke\_package.sh
- changed paths the targets ignore: backend/tests/test\_media\_tools.py, backend/tests/test\_voice\_transcribe.py


TEST · swarmai:
- perl -e 'alarm 200; exec @ARGV' .venv/bin/python -m pytest tests/test\_media\_tools.py tests/test\_voice\_transcribe.py tests/test\_session\_router\_pure.py tests/test\_skill\_python.py tests/test\_aws\_account\_ → pass (all passed; 13 skipped (6 opt-in real-download tests, 7 voice conversion tests where this sandbox has no ffmpeg without a download))
- PATH=$HOME/.swarm-ai/media\_tools/ffmpeg-9.0.2-btbn-linux-arm64:$PATH .venv/bin/python -m pytest tests/test\_voice\_transcribe.py -q --timeout=60 → pass (the voice conversion tests with an ffmpeg on PATH (CI-like))
- MEDIA\_TOOLS\_REAL\_DOWNLOAD=1 perl -e 'alarm 580; exec @ARGV' .venv/bin/python -m pytest tests/test\_media\_tools.py -k real -q → pass (every pin of all five platforms downloaded and matched; the linux-arm64 pin installed and encoded)
- LD\_LIBRARY\_PATH=/tmp/nss/root/usr/lib64 SWARM\_FEATURE\_MAP\_RUNTIME=/tmp/fmrt/rt MV\_REQUIRE\_BROWSER=1 perl -e 'alarm 580; exec @ARGV' .venv/bin/python -m pytest skills/s\_motion-video/tests -q --timeout= → pass (175 passed, 0 skipped)
- LD\_LIBRARY\_PATH=/tmp/nss/root/usr/lib64 SWARM\_FEATURE\_MAP\_RUNTIME=/tmp/fmrt/rt perl -e 'alarm 400; exec @ARGV' .venv/bin/python -m pytest skills/s\_pollinate/tests -q --timeout=300 --maxfail=1000 → pass (217 passed, 1 skipped (playwright not in this interpreter, unrelated))
- python backend/scripts/mutation\_check.py /tmp/so959/mut/r4.json --cwd . -- bash /tmp/so959/mut/r4cmd.sh → pass (4 of 4 caught: missing SWARM\_BACKEND\_BIN fails closed (both clients), the first sys.path entry is never a backend, no backend under .claude)
- python backend/scripts/mutation\_check.py /tmp/so959/mut/r3.json --cwd . -- bash /tmp/so959/mut/r3cmd.sh → pass (2 of 2 caught: SWARM\_BACKEND\_BIN before the shipped-backend fallback; the install thread never holds the process at exit)
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- 9 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · PYTEST\_ADDOPTS=--maxfail=1000 bash scripts/run\_bvt.sh: 1591 tests; the only failures are the 3 tests/test\_precommit\_uv\_lock.py tests (uv is not on PATH on this Hive), which fail the same way on the run's base checkout; test\_app\_registry is green after regenerating backend/generated/apps\_index.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no desktop file; run through task\_checks on the landed branch
- swarmai · npm run lint:contract: the change touches no desktop file; run through task\_checks on the landed branch
- swarmai · npm run build: the change touches no desktop file; run through task\_checks on the landed branch
- swarmai · npx vitest run --reporter=verbose: the change touches no desktop file; run through task\_checks on the landed branch
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_95942975: every reached walk reported 'runtime unavailable': this Hive's replay runtime (the replay user's shared folder) is not provisioned; an environment reason, not a failed walk

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/media\_tools.py
- swarmai: backend/skills/s\_motion-video/scripts/media.py
- swarmai: backend/skills/s\_motion-video/tests/test\_media\_tools\_render.py
- swarmai: backend/skills/s\_pollinate/tests/test\_check\_specs\_media\_tools.py
- swarmai: backend/tests/test\_media\_tools.py
- swarmai: docs/design/2026-11-30-media-tools.md
