# Replace the republished third-party ffmpeg builds with SwarmAI's own FFmpeg + x… · Audit through DELIVER

Delivered: Replace the republished third-party ffmpeg builds with SwarmAI's own FFmpeg + x264 static build: a pinned build script with a self-test of every product invocation, a release script, manifest-driven p. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 19m wall · 1h 19m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 6/6 findings closed (5 test-closed, confirmed by review) · review coverage: security r1 read 17% of its prompt; correctness r1 read 25% of its prompt · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 754k input · 311k output · 57.4M cache reads, not counted · 58.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Python or shell for the build script? → Python 3.9+ standard library only. Why: Runs unchanged on macOS (Xcode's python3 is 3.9), Linux and Windows; checksums, gpg status lines, deterministic archives and binary static checks need no host tools beyond the compilers (DESIGN\_SPEC, agent)
- D2 · How does a rebuild of the same FFmpeg version stay publishable when assets are never replaced? → pins.json has a release label (default the FFmpeg version, 9.1) that names the tag mirror\_tag(release) and every archive file; a rebuild bumps it (9.1-2). Why: Every release stays immutable and the release script's refusal of a differing asset becomes the signal to bump the label (DESIGN\_SPEC, agent)
- D3 · Which libc and toolchain for Linux? → musl built from its pinned source with its musl-gcc wrapper around the host gcc; native arch only (linux-x64 on an x64 runner, linux-arm64 on an arm64 runner). Why: Fully static binaries with no root and no container; musl 1.2.6's open advisories (regcomp, 32-bit qsort, iconv) do not reach this build (FFmpeg uses none of them with --disable-autodetect on 64-bit) (DESIGN\_SPEC, agent)
- D4 · How is pkg-config handled (FFmpeg finds libx264 only through it)? → The script writes a small pkg-config shim that answers only from the build's own prefix. Why: No host pkg-config needed (the person's Mac may lack it) and no host .pc file can leak another library into the build (DESIGN\_SPEC, agent)
- D5 · --disable-autodetect also turns off threads, without which FFmpeg 7+ does not build the ffmpeg program. → Enable threads explicitly: --enable-pthreads on Linux and macOS, --enable-w32threads on Windows; x264 uses --enable-win32thread there. Why: Threads are an OS primitive, not an outside library; without them there is no ffmpeg binary (DESIGN\_SPEC, agent)
- D6 · A cross-built target (win32-x64 on Linux, darwin-x64 on an arm Mac without Rosetta) cannot run its self-test on the build host. → build needs --defer-selftest for it, writes selftest: deferred in the manifest line, and \`build\_ffmpeg.py selftest --archive A\` on a host of the target writes a selftest record; the release script refuses an archive without a passed self-test. Why: The self-test stays a hard gate before publishing without requiring an emulator on the build host (DESIGN\_SPEC, agent)
- D7 · After the SwarmAI build was dead and the publisher pin was installed, does every later call retry the dead release? → No: a ready publisher folder whose ready.json says it replaced this SwarmAI pin (fallback\_for) is used without a download; a publisher folder installed before the manifest named the target is not, so the switch to SwarmAI's build happens once. Why: Deterministic, no network on every call, and existing installs move to the SwarmAI build (DESIGN\_SPEC, agent)
- D8 · Do the publisher pins keep SwarmAI's mirror as first source? → No, they download from their publisher only. Why: The mirror releases were never published (both tags answer 404 today) and option A never republishes a third-party build (DESIGN\_SPEC, agent)
- D9 · MP3 input for the TTS and whisper split cases when the build has no MP3 encoder → Commit a 13 KB MP3 fixture (24 kHz mono 48 kbit/s, edge-tts's output format) made once with the publisher build's libmp3lame, with how it was made. Why: The product decodes and stream-copies MP3 (tts.py trim, whisper split); the self-test must exercise exactly that (DESIGN\_SPEC, agent)
- D10 · The secret scanner flags the public SHA-256s in pins.json/manifest.json, and would flag every manifest the release job writes → Extend security\_scan.py's existing PROVENANCE.json digest-line exemption to exactly these two files and exact whole-line shapes (sha256/signature\_sha256 64 hex, commit/x264\_commit 40 hex, key\_fingerprint 40 upper hex). Why: Same mechanism the repo already uses for public digests; a baseline update would need regenerating on every release; the same lines elsewhere and any other key stay scanned (tested) (BUILD report · swarmai, agent)
- D11 · The Windows build imports avicap32.dll (FFmpeg's vfwcap input device) → Allow it as a Windows system DLL (System32), keep FFmpeg's default device set. Why: It ships with every Windows; disabling devices would diverge from the default build for no product need (BUILD report · swarmai, agent)
- D12 · FFmpeg's configure looks for &lt;cross-prefix&gt;pkg-config when cross-compiling → Write the pkg-config shim under both names. Why: Found by the win32 build; the shim still answers only from the build prefix (BUILD report · swarmai, agent)
- D13 · Self-test copies of product commands or the product's own code? → Call the product's own functions (render, mix, tts, bgm, defects, review\_evidence, check\_specs, voice\_transcribe, media\_tools.check) on the backend venv; only whisper-transcribe's documented commands are copied, with a test that they match the document. Why: No drift between the self-test and the product; a test fails when a new file runs ffmpeg without a case (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A POSIX shell build script (build\_ffmpeg.sh) with the self-test in shell. Not taken: The script must run unchanged on macOS (BSD tools: shasum vs sha256sum, no xz, tar flags), Linux and the Windows self-test runner; SHA-256, signature status parsing, deterministic zip/tar.xz, ELF/Mach-O/PE static checks and JSON from ffprobe are each a few lines of standard-library Python and fragile in shell.
- A3 · Build inside containers (Alpine for musl, a mingw image for Windows) from the CI workflow. Not taken: Containers are not on the person's Mac or this Hive (no docker, no root), and a container image is another unpinned input; building musl from its pinned source gives the same fully static result on any Linux host with gcc.
- A4 · Keep zlib (PNG) and libmp3lame in the build because two product invocations use them. Not taken: The person decided FFmpeg + x264 only. The two invocations change to FFmpeg-native formats instead: review\_evidence extracts BMP frames (Pillow reads them, they are only converted to JPEG), whisper-transcribe extracts AAC .m4a, which every transcription backend it names accepts.

Requirements analysis:

- missing\_edge (R2.3): With --disable-autodetect FFmpeg drops zlib, so its PNG encoder and decoder are gone; review\_evidence.py extracts frames as PNG. whisper-transcribe's INSTRUCTIONS extract audio with libmp3lame, which is an outside library. → rewritten
- missing\_edge (R3.2, R3.1): A rebuild of the same FFmpeg version (new x264 commit, script fix) produces different bytes under the same names and would be refused forever. The pins file carries a release label (default the FFmpeg version, e.g. 9.1; a rebuild bumps it to 9.1-2) that names the tag and the archive files, so every release stays immutable. → rewritten
- missing\_edge (R4.3, R4.2): After a fallback install, later calls must not hit the dead release on every call: a ready publisher folder whose ready.json says it replaced this SwarmAI pin is used without a download; an earlier publisher install made before the manifest named the target is not (the switch to SwarmAI's build happens once). → rewritten
- missing\_edge (R2.1, R1.4): A cross-built win32-x64 (or darwin-x64 on an arm Mac without Rosetta) cannot run its self-test on the build host. The build then needs an explicit --defer-selftest and the selftest subcommand runs on a host of that target (a CI Windows job) before release. → rewritten
- missing\_edge (R4.1): No SwarmAI release is published by this change (push and publish are refused), so the committed manifest names no target and every platform keeps its publisher pin; the publisher pins lose the never-published mirror source. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 17% of its prompt · 15/28 tool calls
- correctness · review r1: read 25% of its prompt · 22/29 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 0f84b0ee9ece: 10 pass, 0 fail, 0 not run
- test · swarmai @ e70ef13129e8: 7 pass, 0 fail, 2 not run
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
  - backend-bvt: not_run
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
- changed paths under no target: docs/design/2026-11-30-media-tools.md, scripts/media-tools/build\_ffmpeg.py, scripts/media-tools/fixtures/tone-then-silence-24k-mono.mp3, scripts/media-tools/release\_ffmpeg.py, scripts/media-tools/selftest.py, scripts/security\_scan.py
- changed paths the targets ignore: backend/tests/test\_media\_tools.py, backend/tests/test\_media\_tools\_build.py, backend/tests/test\_mirror\_media\_tools.py, backend/tests/test\_security\_scan.py


TEST · swarmai:
- cd backend &amp;&amp; /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_78c5f577f7e9/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_media\_tools.py tests/test\_media\_tools\_build.py -x -q --timeout=60 -p n → pass (the change's tests; includes the new valid-and-bad-signature case)
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_78c5f577f7e9/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_media\_tools.py tests/test\_media\_tools\_build.py tests/test\_voice\_transcribe.py skills → pass (121 tests, 0 failed (opt-in real-download / built-archive tests skipped))
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_78c5f577f7e9/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_security\_scan.py -q --timeout=200 --maxfail=1000 → pass (29 tests, 0 failed)
- python scripts/smoke\_import.py → pass (exit 0)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (exit 0)
- python scripts/lint\_skills.py → pass (exit 0)
- bash scripts/run\_bvt.sh → not\_run (none of the changed test files is in the BVT manifest; it runs through task\_checks on the landed branch, which records it on the card)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_78c5f577 → not\_run (environment: all 16 reached walks not\_run 'runtime unavailable' on this Hive (the pinned Chromium lacks libnspr4/libnss3 here, and the replay IMDS network rule is not loaded: no root))

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: none of the changed test files is in the BVT manifest; it runs through task\_checks on the landed branch, which records it on the card
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_78c5f577: environment: all 16 reached walks not\_run 'runtime unavailable' on this Hive (the pinned Chromium lacks libnspr4/libnss3 here, and the replay IMDS network rule is not loaded: no root)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/media\_tools\_data/manifest.json
- swarmai: backend/core/media\_tools\_data/pins.json
- swarmai: backend/tests/test\_media\_tools\_build.py
- swarmai: scripts/media-tools/build\_ffmpeg.py
- swarmai: scripts/media-tools/fixtures/tone-then-silence-24k-mono.mp3
- swarmai: scripts/media-tools/release\_ffmpeg.py
- swarmai: scripts/media-tools/selftest.py
