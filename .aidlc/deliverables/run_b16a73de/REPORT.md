# core.media\_tools gains ordered download sources per pin (SwarmAI's GitHub relea… · Audit through DELIVER

Delivered: core.media\_tools gains ordered download sources per pin (SwarmAI's GitHub release first, the publisher second, same SHA-256) with dead-versus-transient failure handling and checked redirects, and a ma. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 54m 0s wall · 54m 0s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 2 red at base · 3/4 findings closed (2 test-closed, confirmed by review) · CF-7ca3798b: no mutation check (the fix is in the opt-in real-download test itself (it skips a 404 from SwarmAI's release); the reported command runs it against GitHub's real 404s and skips al) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 781k comparable · 569k input · 212k output · 31.8M cache reads, not counted · 32.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which failures make a source dead? → HTTP 4xx other than 408/429, a refused URL or redirect, a checksum mismatch, an unreadable archive or missing/oversized/non-file member; everything else (offline, DNS, refused connection, timeout, 5xx, 408, 429, a body shorter than Content-Length, the install deadline) ends the install. Why: the person's rule and recorded decision fcbf0586; a short body would otherwise look like a checksum mismatch (pitfall 4142a07f), so \_download compares bytes with Content-Length and raises IncompleteRead (DESIGN\_SPEC, agent)
- D2 · How is each release asset named? → the publisher's own file name, under the tag media-tools-ffmpeg-&lt;pin version&gt;; the mirror script refuses two archives with one name and different checksums. Why: the task's URL shape; the names are unique today and the refusal keeps them so (DESIGN\_SPEC, agent)
- D3 · Which FFmpeg source corresponds to each build? → a new Pin field ffmpeg\_commit: set for the BtbN builds (n9.0.2-39-g7adfbe40dc, a release-branch commit) and fetched as GitHub's archive of that FFmpeg commit; unset pins use the ffmpeg.org release tarball of pin.version with its .asc signature verified by gpg against FFmpeg's release key fingerprint held in the script; the script checks each binary's embedded version string matches. Why: the 9.0.2 release tarball is not BtbN's source; ffmpeg.org publishes signatures, no checksums (DESIGN\_SPEC, agent)
- D4 · How are build configuration, version and x264 revision read from binaries the maintainer's host cannot run? → from the strings the binary embeds (FFmpeg's configuration string, the '%s version &lt;v&gt;' literal, x264's ' r&lt;rev&gt; &lt;hash&gt;' version literal); the host's own binary is also run with -buildconf; the script refuses --enable-nonfree, a missing --enable-libx264, or no single x264 revision. Why: one method for every platform, and the refusals keep an unredistributable or unmatched build out of the release (DESIGN\_SPEC, agent)
- D5 · Upload order and idempotency → gh release create when missing; source tarballs, licence texts, build configurations and MEDIA-TOOLS-SOURCES.md uploaded before the binary archives; an existing asset with the same SHA-256 (GitHub's digest, else downloaded and hashed) is kept, a different one exits non-zero. Why: binaries never appear in the release without their source; re-runs are safe (DESIGN\_SPEC, agent)
- D6 · Other GPL libraries in the builds (beyond FFmpeg and x264) → MEDIA-TOOLS-SOURCES.md lists every --enable-lib flag of each build and points to the publisher's build scripts where named (BtbN's repository at its autobuild tag); their sources are not collected in this change. Why: the task scopes the collected source to FFmpeg and x264; the report names this as an open legal question for the person (DESIGN\_SPEC, agent)
- D7 · Where does the x264 revision come from when a binary does not report it (BtbN, osxexperts)? → Pin.x264\_commit, named by the publisher (BtbN's scripts.d/50-x264.sh at the autobuild tag: 0480cb05); compared with the binary's when both exist. Why: measured: BtbN and osxexperts binaries embed no X264\_VERSION; evermeet and gyan report r3223 0480cb0 (BUILD report · swarmai, agent)
- D8 · What happens to the osxexperts Apple-silicon build, whose x264 revision neither the binary nor the publisher names (its x264 says 2003-2023)? → the script refuses it by default; --skip-unsourced leaves it out of the release and records why; its pin keeps both sources (the release 404s and the install takes osxexperts' file). Why: redistributing it without its exact corresponding source would not meet the GPL; the person decides on a replacement pin (BUILD report · swarmai, agent)
- D9 · Host-dependent outputs → build-configuration files are always written from the embedded string; a binary of this host's platform is run and its -buildconf must match. Why: a re-run from another host must produce the same bytes, since a release asset is never replaced (BUILD report · swarmai, agent)
- D10 · Archive hosts that regenerate source archives → a source file the release already holds is taken from the release and checked the same way. Why: keeps re-runs idempotent (BUILD report · swarmai, agent)
- D11 · A cut-short download → \_download compares bytes with Content-Length and raises IncompleteRead (transient). Why: otherwise a short body is a checksum mismatch and would fall through to the next source (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A list of URLs on each Archive, each archive falling back on its own. Not taken: a pin's archives could then come from different sources, so ready.json could not name one source used; the per-source loop is simpler to report and test, and a dead mirror usually loses every asset of its release at once
- A3 · Replace the publisher URLs by the mirror (a single source). Not taken: the person decided the publisher stays a second source; a single source makes a missing release asset (before the maintainer runs the script) break every first install
- A4 · Fall through to the publisher on any download error. Not taken: recorded decision fcbf0586: an offline Mac reports DNS failure, and a blip would silently shift every install onto the second source; transient errors must end the install so the first source is tried next time

Requirements analysis:

- missing\_edge (R1.5): urllib's default redirect handler follows https to http or ftp redirects, so \_allowed\_url only checked the first URL → rewritten
- missing\_edge (R3.1, R3.5): the Linux pins are a BtbN build of the release/9.0 branch (n9.0.2-39-g7adfbe40dc), not the 9.0.2 release, so the ffmpeg.org 9.0.2 tarball is not their corresponding source; the source is the FFmpeg git commit, fetched as GitHub's archive of that commit and checked against the version the binary embeds → rewritten
- missing\_edge (R3.1): the evermeet and osxexperts zips carry no licence text, so the release carries COPYING.GPLv2 and COPYING.GPLv3 from the FFmpeg source → rewritten
- missing\_edge (R3.4): two pins of one version could share an archive file name; the script refuses a name that maps to two different checksums → rewritten
- missing\_edge (R3.1): binaries for other platforms cannot be run on the maintainer's host; their configuration, version and x264 revision are read from the strings the binary embeds (the same text -buildconf prints), and the host's own binary is also run with -buildconf → rewritten

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 4/26 tool calls
- security · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r2: read 100% of its prompt · 2/25 tool calls
- correctness · review r2: read 100% of its prompt · 18/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 39945c1683f9: 7 pass, 0 fail, 0 not run
- test · swarmai @ 34cc81d3c724: 8 pass, 0 fail, 5 not run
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
- changed paths under no target: docs/design/2026-11-30-media-tools.md
- changed paths the targets ignore: backend/tests/test\_media\_tools.py, backend/tests/test\_mirror\_media\_tools.py


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_media\_tools.py tests/test\_mirror\_media\_tools.py -q --timeout=60 -p no:cacheprovider --maxfail=100 → pass
- backend/.venv/bin/python scripts/smoke\_import.py → pass
- backend/.venv/bin/python scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- backend/.venv/bin/python scripts/lint\_skills.py → pass
- backend/.venv/bin/python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pre\_existing (only tests/test\_precommit\_uv\_lock.py fails, and it fails the same way on the untouched base checkout da634d488; the other 1565 BVT tests pass (run without that file, --maxfail=1000))
- perl -e 'alarm 560; exec @ARGV' .venv/bin/python -m pytest skills/s\_pollinate/tests -q --timeout=120 -p no:cacheprovider --maxfail=1000 → pass
- perl -e 'alarm 560; exec @ARGV' .venv/bin/python -m pytest skills/s\_motion-video/tests -q --timeout=120 -p no:cacheprovider --maxfail=1000 → pre\_existing (5 tests of test\_media\_tools\_render.py (planted resolver / missing SWARM\_BACKEND\_BIN) fail the same way on the base checkout; every other motion-video test passes)
- 5 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · bash scripts/run\_bvt.sh: only tests/test\_precommit\_uv\_lock.py fails, and it fails the same way on the untouched base checkout da634d488; the other 1565 BVT tests pass (run without that file, --maxfail=1000)
- swarmai · perl -e 'alarm 560; exec @ARGV' .venv/bin/python -m pytest skills/s\_motion-video/tests -q --timeout=120 -p no:cacheprovider --maxfail=1000: 5 tests of test\_media\_tools\_render.py (planted resolver / missing SWARM\_BACKEND\_BIN) fail the same way on the base checkout; every other motion-video test passes

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_b16a73de: environment: all 16 reached walks not\_run, the pinned Chromium cannot load libnspr4/libnss3 on this Hive and the replay IMDS network rule is not active
- swarmai · npx tsc --noEmit: the change touches no desktop file
- swarmai · npm run lint:contract: the change touches no desktop file
- swarmai · npm run build: the change touches no desktop file
- swarmai · npx vitest run --reporter=verbose: the change touches no desktop file

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/scripts/mirror\_media\_tools.py
- swarmai: backend/tests/test\_mirror\_media\_tools.py
