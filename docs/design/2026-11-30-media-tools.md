---
title: Media tools (ffmpeg / ffprobe) provided by the product
date: 2026-11-30
created: 2026-11-30
updated: 2026-12-18
project: SwarmAI
status: built
---
# Media tools (ffmpeg / ffprobe) provided by the product

**Status:** built (`backend/core/media_tools.py`, `scripts/media-tools/`). **Decision (option A, 2026-11-30):**
SwarmAI builds ffmpeg and ffprobe itself, with FFmpeg and x264 as the only components from outside FFmpeg, static,
for five targets, and publishes each build on its own GitHub Release `media-tools-ffmpeg-<release>` together with
exactly the sources and the build script it came from. The install downloads SwarmAI's build of a target once the
committed manifest names it; until then, and afterwards only when SwarmAI's release is a dead source, it installs
the publisher build pinned today. The builds are never bundled in the app or the Hive package. The encoder stays
libx264 on every platform, so the motion-video encode arguments and quality bar are unchanged.

## Problem

SwarmAI makes videos (`s_motion-video`), checks media specs (`s_pollinate/scripts/check_specs.py`) and transcribes
voice input (`core/voice_transcribe.py`). Each found ffmpeg/ffprobe on its own (`shutil.which` plus a hard-coded
`/opt/homebrew/bin`) and on a miss told the person to run `brew install ffmpeg` or `winget install ...`. Most people
on a fresh Mac or Windows machine have no ffmpeg, and neither do the Hive images, so the first video failed at its
first step.

## What the product does now

`core.media_tools.ensure()` returns ffmpeg and ffprobe, deterministically and with a report of which binary and
which version (`Tools.source`, `Tools.version`, `Tools.build`):

1. `SWARM_MEDIA_TOOLS` set: a folder holding `ffmpeg` and `ffprobe` (or its `bin/`), or `system` for the ones on
   PATH. This is for tests and for machines that provision the tools in advance. Nothing else is tried: an explicit
   choice that does not work is reported, never quietly replaced.
2. This platform's pinned tools. They are used when their folder is ready, and installed first when it is not.
3. ffmpeg and ffprobe on PATH, only when the pinned tools cannot be had: no pin for the platform, a download that
   fails (offline) or no source that serves the pinned bytes. The result carries the pinned reason, and an offline
   machine that has its own ffmpeg keeps working as before.
4. Otherwise `MediaToolsUnavailable`, with one line saying why.

The pinned build comes first because it is the only source whose version and encoders are known on every machine.
A distribution's ffmpeg may lack libx264 (Fedora's `ffmpeg-free` does), and the stream-copy join depends on
identical encoder behaviour across segments.

**Which pin.** `core.media_tools.PINS` is built from two files beside the module, shipped with the backend
(`desktop/scripts/build-backend.sh` adds them to the packaged backend; the Hive package ships every tracked file):

- `backend/core/media_tools_data/pins.json`: the inputs of SwarmAI's build (below) and the repository its releases
  are on (`RELEASE_REPO`). The build script, the release script and the product read this one file.
- `backend/core/media_tools_data/manifest.json`: one entry per published target (release label, file, SHA-256,
  size, FFmpeg version, x264 commit), written by the release script after it published them, never by hand.

A target the manifest names gets SwarmAI's build, `ffmpeg-<release>-swarmai-<target>`, downloaded from
`https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-<release>/ffmpeg-<release>-<target>.<zip|tar.xz>`,
with the publisher build of that platform as its `fallback`. A target it does not name (all five, until the first
release) gets the publisher build, from its publisher. An entry that cannot be read leaves its platform on the
publisher build (and logs why); a test keeps the committed manifest readable.

The install follows the browser runtime's pattern (`core/feature_map/runtime.py`):

- **Folder.** One versioned folder per pin, `<app data>/media_tools/<pin id>/`, holding `ffmpeg[.exe]`,
  `ffprobe[.exe]`, the build's licence text (and, for SwarmAI's builds, `BUILD-INFO.txt`), and `ready.json`.
- **Download.** Every archive of the pin is downloaded over https into a staged folder next to the final one. Each
  is accepted only if its SHA-256 equals the pin's. Only the named members are read, each is written under a fixed
  name, and each is capped in size. Nothing else in an archive is unpacked. Every redirect is checked like the first
  URL (https only; plain http only to this machine): urllib's own handler would follow an https URL to plain http or
  ftp. A body shorter than its Content-Length is a cut-short download, not a checksum mismatch.
- **Dead source or blip.** A source moves the install on only when it cannot serve the archive: an HTTP 4xx other
  than 408/429, a refused URL or redirect, a checksum mismatch, an unreadable archive. When SwarmAI's build fails
  that way, its fallback, the publisher build, is installed, and its `ready.json` records `build: "publisher"`,
  `fallback_for` (the SwarmAI pin it replaced) and `fallback_from_reason`; later calls use that folder without a
  download. Being offline, a host name that does not resolve (an offline Mac reports it that way), a timeout, a
  5xx, 408/429 or a cut-short download end the install with nothing else tried, so the next install starts again
  at SwarmAI's build; otherwise a blip would quietly move every install to the publisher build. A publisher folder
  installed before the manifest named its target keeps working while SwarmAI's build cannot be installed now
  (`install=False`, as voice input asks, or offline; `pinned_reason` says so), and the first install that can
  moves the machine to SwarmAI's build. A dead result is kept: that machine stays on the publisher build until a new
  release label (a new pin id) is published.
- **Checks before ready.json.** Both binaries must run here (`-version`), and ffmpeg must list the libx264 encoder.
  The libx264 check refuses a pin that was swapped for a build unable to meet the output contract. `ready.json`
  names the build installed (`build`: `swarmai` or `publisher`), the source it came from (`downloaded_from`) and
  why that pin's earlier sources failed (`fallback_reason`), when it has more than one.
- **Ready.** `ready.json` is written last, inside the staged folder, and the staged folder is then renamed into
  place. A half-written folder therefore never has `ready.json` and is never used; the next call installs again.
- **Locking and deadline.** An exclusive lock directory, holding its owner's token, lets one installer run at a
  time; a second process waits and reuses the result.
  - *Heartbeat:* a live install refreshes the lock's and its staged folder's mtime every few seconds (a fallback
    install also refreshes the SwarmAI pin's lock it runs under).
  - *Abandoned lock:* a lock with no beat for 120 s (its installer was killed) is taken over.
  - *Release:* only the owner releases the lock.
  - *Deadline:* the whole install must finish within 1200 s.
  - *Race:* an installer that finishes second keeps the first one's folder.

The CLI, `python -m core.media_tools`, is for skill scripts that stay standard-library only:

| Command | Output | Exit |
|---|---|---|
| `--which ffmpeg` (or `ffprobe`) | the path | 0 |
| the tools cannot be had | one line on stderr | 2 |
| `--json` | the whole result | 0, or 2 when unavailable |
| `--no-install` | never downloads | |
| `--check` | also encodes a 1 s H.264 yuv420p + AAC clip and reads it back with ffprobe | |
| a usage error | | 64 |

Consumers:

- **Motion-video.** All six scripts go through `scripts/media.py`, a standard-library client of the CLI that runs
  once per process. `review_evidence.py` extracts its frames as BMP (lossless; PNG needs zlib, which the build does
  not have).
- **`check_specs.py`.** It has its own small client of the CLI.
- **`voice_transcribe`.** It imports the module. A request never downloads: it takes ready pinned tools, or an
  ffmpeg on PATH, at once (`ensure(install=False)`). Otherwise it starts the one background install
  (`install_in_background()`, on its own thread, never a pool the chat path waits on) and waits for it at most
  20 s. Past that it answers "being installed, try again in a minute" while the install goes on. The client gets a
  fixed message; the reason (paths, URLs) goes to the backend log.
- **`s_whisper-transcribe`.** Its INSTRUCTIONS.md has the agent run ffmpeg/ffprobe from `--which`; a video's audio
  is extracted to AAC `.m4a` (the build has no MP3 encoder).
- **`hive/smoke_package.sh`.** Runs `--check` in its temp data folder and fails unless the pinned build encodes.

Measured on a Hive (Amazon Linux 2023, arm64), with the publisher build:

- a first-use install from an empty data folder, including the download, took 15 s;
- `ensure()` with the tools ready takes about 0.07 ms;
- one CLI call takes about 70 ms.

## SwarmAI's build

### The inputs (`backend/core/media_tools_data/pins.json`)

| Input | Pin | Why |
|---|---|---|
| FFmpeg | `ffmpeg-9.1.tar.xz` from https://ffmpeg.org/releases/, SHA-256 `1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433`, its `.asc` checked with gpg against FFmpeg's release signing key `FCF986EA15E6E293A5644F10B4322F04D67658D8` | the release, signed |
| x264 | commit `0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee` (r3223), code.videolan.org's archive, SHA-256 `d0967a1348c85dfde363bb52610403be898171493100561efa0dd05d5fd1ae50` | the commit the publisher builds carry |
| musl | 1.2.6, SHA-256 `d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a` | the C library the Linux binaries link statically, so they run on any distribution. Its open advisories (regcomp with untrusted patterns, qsort on 32-bit, iconv) do not reach this build: FFmpeg calls no regcomp, the targets are 64-bit, iconv is not enabled |
| nasm | 2.16.03, SHA-256 `1412a1c760bbd05db026b6c0d1657affd6631cd0a63cddb6f73cc6d4aa616148`, built only when the host has no nasm 2.13+ | x264 and FFmpeg keep their x86-64 assembly; a build tool, no part of any binary |

`release` in the pins file (today `9.1`) names the release tag and every archive. A published asset is never
replaced, so a rebuild of the same FFmpeg version with any other input or script change bumps it (`9.1-2`); the
release script refuses a differing asset, which is the signal to bump.

Every input is taken from SwarmAI's own release first (it holds the same files once published: code.videolan.org
generates its archives on request, so their bytes could change) and from its upstream URL second, only with its
pinned SHA-256.

### `scripts/media-tools/build_ffmpeg.py`

Standard-library Python 3.9+ (the python3 macOS ships), so it runs unchanged on a Mac, on Linux and on the Windows
self-test runner; checksums, gpg status lines, deterministic zip/tar.xz and the static-linking checks are a few
lines each, and fragile in shell across BSD and GNU tools. One target per call:

```
python scripts/media-tools/build_ffmpeg.py build --target <darwin-arm64|darwin-x64|linux-x64|linux-arm64|win32-x64> --out dist
python scripts/media-tools/build_ffmpeg.py selftest --archive dist/ffmpeg-9.1-win32-x64.zip     # on a host of the target
```

1. Fetches and checks the inputs (above); a wrong SHA-256 or signature stops it before anything is built.
2. Builds its tools: musl (Linux; the `musl-gcc` wrapper around the host gcc, so Linux targets build on Linux of
   the same architecture), nasm when needed, and a pkg-config that answers only from the build's own prefix (no
   host pkg-config needed, no host library found).
3. Builds x264 (static, assembly checked on in its `config.h`) and FFmpeg with
   `--enable-gpl --enable-libx264 --disable-autodetect --disable-ffplay --disable-doc --enable-static --disable-shared`,
   plus the threads `--disable-autodetect` would drop (`--enable-pthreads`, `--enable-w32threads` on Windows; the
   ffmpeg program needs them) and `--extra-version=swarmai`. Per target: `--cc=musl-gcc --extra-ldexeflags=-static`
   on Linux; mingw-w64 cross-build on Windows (`--target-os=mingw32 --cross-prefix=x86_64-w64-mingw32-`, the
   `-gcc` or llvm-mingw's `-clang`, runtime linked statically); on macOS `clang -arch <arch>
   -mmacosx-version-min=<v>`, where `<v>` is `bundle.macOS.minimumSystemVersion` of
   `desktop/src-tauri/tauri.conf.json` (10.15 today), cross-arch on either Mac. The configuration is checked against
   the policy (every flag above, no other `--enable-lib*`, no nonfree, version3, zlib or other autodetected
   library) before and after configure, and no host path appears in it.
4. Checks the binaries: Linux ones have no ELF interpreter and no dynamic section; Windows ones import only Windows
   system DLLs; macOS ones link only `/usr/lib` and `/System` and carry the deployment target.
5. Runs the self-test. A missing filter, codec, demuxer or muxer fails the build here, never a person's first
   video. A host that cannot run the target (win32-x64 on Linux) needs `--defer-selftest`; `selftest --archive`
   then runs on a host of the target, and the release refuses the archive until it has.
6. Writes `ffmpeg-<release>-<target>.zip` (Windows, macOS) or `.tar.xz` (Linux): one folder of that name with
   `ffmpeg`, `ffprobe`, `BUILD-INFO.txt` (the configure line as `-buildconf` prints it, FFmpeg version, x264 commit,
   compiler, C library, nasm, the build script's commit and SHA-256) and the GPL texts; entries sorted, fixed times
   and modes, so the same binaries give the same archive. Beside it, `ffmpeg-<release>-<target>.json`: the manifest
   line (target, file, SHA-256, size, release, versions, self-test state, build time).

### `scripts/media-tools/selftest.py`

It keeps no copy of the product's commands: it imports the product's own code (render, mix, tts, bgm, defects,
review_evidence, frame and calibrate of `s_motion-video`, `core.voice_transcribe`, `core.media_tools`) and calls
the functions that run ffmpeg, with `SWARM_MEDIA_TOOLS` pointing at the build under test. Cases: the product's
`--check` encode; the scene encodes as the renderer pipes JPEGs (keyframe at the fade length, the frozen tail); the
stream-copy join (fade segment through xfade, concat demuxer with `-c copy`, `verify_picture`), which must not fall
back to the re-encode; the full re-encode join; the mix (voice MP3, a sound effect, looped music faded and ducked
with sidechaincompress, ebur128 + silencedetect, the limiter, 48 kHz WAV) and a silent film; the final mux (AAC);
the review evidence sheets; one frame by time and by number as PNG, JPEG and BMP (frame.py); the defects analysis; bgm loudness; the tts tail trim (MP3
stream copy); calibrate.py's measurement of each voicing (only edge-tts's synthesis stands in); voice input from WebM/Opus and MP4/AAC; and whisper-transcribe's duration, split and extraction
commands as its INSTRUCTIONS.md writes them. First it checks every filter, encoder, decoder, demuxer and muxer
those use (`ffmpeg -h <kind>=<name>`), so a missing one is named with the product code that needs it. It runs on
the backend's Python environment (numpy, Pillow, amazon_transcribe). `fixtures/tone-then-silence-24k-mono.mp3`
(13 KB: 1.2 s of 300 Hz then 1 s of silence, 24 kHz mono 48 kbit/s, edge-tts's format) was made once with the
publisher build's libmp3lame, because SwarmAI's build has no MP3 encoder. `tests/test_media_tools_selftest_coverage.py`
(in the CI BVT) fails when a product file that runs ffmpeg has no case.

### `scripts/media-tools/release_ffmpeg.py`

Run by a CI job after the builds: checks each build (SHA-256 and size of its line, release label, self-test passed,
`build_files_sha256` equal to this checkout's build script, self-test and pins, so the scripts published are the
ones that built it); gathers the sources (FFmpeg tarball and `.asc` with the signature checked, x264 archive, musl
source, `ffmpeg-<release>-build-scripts.tar.gz` with the build script, self-test, fixture and pins file, the GPL
texts) and writes `MEDIA-TOOLS-SOURCES.md` (what each file is and its SHA-256, which sources every archive was built
from, the licence and the H.264 note), all independent of which targets a run publishes; then, with gh: an asset
with the same name and SHA-256 is kept, a different one stops the run before anything is uploaded, the release is
created when missing (tag at the commit that built it, never marked latest), sources are uploaded before any
binary. Last it writes the manifest entries of the published targets (others kept). `--dry-run` calls no gh and
writes the manifest into its output folder only.

### The CI workflow (written on the person's machine)

CI configuration does not land from an agent's run; the workflow `media-tools-build.yml` should be:

- **on:** `workflow_dispatch`, and a push to `main` that changes `scripts/media-tools/**` or
  `backend/core/media_tools_data/pins.json`.
- **job `build`**, matrix (each: checkout, `actions/setup-python` 3.11, the backend environment as `media-tools.yml`
  sets it up (`pip install uv; uv venv backend/.venv; uv sync --locked --active` in `backend`), then
  `python scripts/media-tools/build_ffmpeg.py build --target <target> --out dist`, then `actions/upload-artifact`
  of `dist/*`):

  | target | runs-on | before the build | build flags |
  |---|---|---|---|
  | linux-x64 | `ubuntu-24.04` | `sudo apt-get install -y build-essential` | |
  | linux-arm64 | `ubuntu-24.04-arm` | `sudo apt-get install -y build-essential` | |
  | win32-x64 | `ubuntu-24.04` | `sudo apt-get install -y build-essential mingw-w64` | `--defer-selftest` |
  | darwin-arm64 | `macos-15` | `brew install gnupg` when `gpg` is missing | |
  | darwin-x64 | `macos-15-intel` | `brew install gnupg` when `gpg` is missing | |

- **job `selftest-windows`**, `needs: build`, `runs-on: windows-latest`: checkout, Python 3.11 and the backend
  environment, download the win32-x64 artifact, `backend/.venv/Scripts/python.exe scripts/media-tools/build_ffmpeg.py
  selftest --archive dist/ffmpeg-<release>-win32-x64.zip`, upload `dist/*.selftest.json`.
- **job `release`**, `needs: [build, selftest-windows]`, `runs-on: ubuntu-24.04`, `permissions: contents: write`,
  `env: GH_TOKEN: ${{ github.token }}`: checkout, Python 3.11, download every artifact into `dist`, run
  `python scripts/media-tools/release_ffmpeg.py --builds dist --out "$RUNNER_TEMP/release" --target "$GITHUB_SHA"`,
  then commit `backend/core/media_tools_data/manifest.json` (or open a pull request with it, or upload it as an
  artifact for a maintainer to commit). The manifest only names what the release step published.

The weekly check (`media-tools.yml`) keeps running `MEDIA_TOOLS_REAL_DOWNLOAD=1 pytest tests/test_media_tools.py -k
real_download_every_pin`, which covers SwarmAI's build of every target the manifest names and every publisher build.

## Licensing

The motion-video output contract is H.264 yuv420p (bt709) MP4 + AAC (`s_motion-video/references/project-contract.md`).
libx264, the encoder that meets it at today's quality, is GPL-2.0-or-later, and linking it makes an ffmpeg build GPL.
SwarmAI's repository is public and its code is not GPL. This is a record of the reasoning behind the choice, not
legal advice.

### Options

**A, chosen (2026-11-30). SwarmAI builds a minimal ffmpeg (FFmpeg + x264 only) and publishes it with its exact
source.**

- *How it works:* above (SwarmAI's build).
- *Why:* the corresponding source is complete by construction. The binary is made only from the FFmpeg release
  tarball and one x264 commit (plus musl on Linux, whose source is in the release too, and the system libraries of
  macOS and Windows), and the release holds exactly those files, the build script and its pins. No third-party
  build can be redistributed that way: the Apple-silicon build names no x264 revision, and the publisher builds
  link further GPL libraries (x265, xvid, vid.stab, rubberband and more) whose sources SwarmAI does not have.
  SwarmAI's own release also ends the two measured download failures: osxexperts.net keeps only its newest build,
  so the pinned Apple-silicon URL dies at every ffmpeg release, and evermeet.cx redirects to port 4242
  (`https://e.deolaha.ca:4242/...`), which corporate networks block (on the person's office network the Intel-Mac pin
  could not be downloaded). A versioned GitHub Release on https/443 is reachable where the product itself is.
- *What it brings:* SwarmAI conveys GPL object code, so it offers the corresponding source from the same place
  (GPL-2.0 section 3(a)): the source sits in the same release as the binaries. SwarmAI's own code still only starts
  the programs and talks to them through arguments and pipes, so it is not a work based on them
  (https://www.gnu.org/licenses/gpl-faq.html#MereAggregation). SwarmAI distributes an H.264 encoder (libx264),
  which the H.264 patent pool (Via LA, https://www.via-la.com/licensing-2/avc-h-264/) concerns; the person decided to
  distribute with that known.
- *What it costs:* five builds to keep current (three hosts: Linux of each architecture, a Mac, mingw-w64 for
  Windows), and a smaller feature set than the publisher builds: no outside library at all, so no zlib (PNG), no MP3
  encoder, no hardware encoders. The self-test proves every call the product makes is covered; two calls changed to
  FFmpeg-native formats (review frames BMP, whisper extraction AAC).
- *The publisher builds stay as the second pin* (option A1 below), downloaded from their publishers and only when
  SwarmAI's release is a dead source; they are never republished. macOS arm64 has no second pin: its only one,
  osxexperts.net, went offline in 2026-12 (its domain answers with no address), and the other Apple-silicon static
  builds found are configured with `--enable-nonfree` (A3, A4 below), so that platform installs SwarmAI's build alone.

**B1, the previous choice. SwarmAI redistributes the unmodified publisher builds with their source.**

- *Rejected now because:* its corresponding source cannot be complete. The Apple-silicon build reports no x264
  revision and its publisher names none (its page points to a stale FFmpeg 6.1 tree), so that build could not be
  redistributed at all; and the BtbN, gyan.dev and evermeet.cx builds link other GPL libraries whose sources the
  release did not carry (gyan.dev and evermeet.cx name no build scripts). The republishing script
  (`backend/scripts/` mirror script) and its test are deleted; its gh publishing, signature check and GPL-text parts
  moved into `release_ffmpeg.py`. Its releases were never published.

**A1. Download only from the publishers; SwarmAI never conveys a build.**

- *Rejected as the first source because:* of the two measured failures above (osxexperts.net replaces its file;
  evermeet.cx's port 4242 is blocked on corporate networks). It stays as the dead-source fallback where a
  redistributable publisher build exists (not on macOS arm64 since 2026-12).

**Redistribute builds without their source**, or only point to the publishers' source pages.

- *Rejected because:* the GPL asks a distributor of object code for the corresponding source, and a publisher's
  page can move (osxexperts.net's source link already points to an older FFmpeg).

**Build with more libraries (zlib, libmp3lame) because two product calls used them.**

- *Rejected because:* each one is another outside component whose source and licence the release must carry, and
  the decision is FFmpeg + x264 only. Both calls have FFmpeg-native equivalents.

**Build in containers (Alpine for musl, a mingw image).**

- *Rejected because:* neither the person's Mac nor a Hive has a container runtime or root, and an image is one more
  unpinned input; musl built from its pinned source gives the same fully static binary on any Linux host with gcc.

**A2. LGPL builds with a platform or BSD H.264 encoder.** The encoder would be h264_videotoolbox on macOS, h264_mf
(Media Foundation) on Windows, and libopenh264 elsewhere (https://ffmpeg.org/ffmpeg-codecs.html,
https://www.openh264.org/).

- *Rejected because:* it changes the encoder on every platform.
  - VideoToolbox and Media Foundation output depends on the chip and the driver, so it is not reproducible.
  - Media Foundation has no CRF mode and weak rate control.
  - OpenH264 implements only the constrained baseline and a subset of main. It needs far higher bitrates to stay
    within PSNR 40 dB of libx264 at CRF 18. Cisco's patent coverage applies only to Cisco's own binary
    (https://www.openh264.org/BINARY_LICENSE.txt).
  - The macOS and Windows encoders cannot be verified on a Linux Hive.

**A3. One rehoster for every platform** (the npm `ffmpeg-static` GitHub release b6.1.1,
https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.1.1).

- *Rejected because:* its darwin-arm64 ffmpeg is configured with `--enable-nonfree`. FFmpeg's `configure` says such
  builds are "unredistributable" (https://github.com/FFmpeg/FFmpeg/blob/master/configure, `--enable-nonfree`).
  Its other builds are copies of other publishers' files at mixed versions (6.x to 8.0).

**A4. Martin Riedl's build server** (https://ffmpeg.martin-riedl.de/; macOS and Linux, timestamped URLs, `.sha256`
files).

- *Rejected because:* every build's `versions.txt` shows `--enable-nonfree --enable-decklink`, so the builds are not
  redistributable under FFmpeg's own terms.

**A5. Bundle the binaries in the app or the Hive image.**

- *Rejected because:* every package would grow, and a new build would need a new app release. The first-use install
  stays (SwarmAI's builds are 9 to 25 MB per archive, the publisher builds 53 to 153 MB).

**A6. Prefer an ffmpeg already on PATH.**

- *Rejected because:* it is not deterministic across machines (see above). PATH stays only as a reported fallback.

Also looked at:

- **johnvansickle.com** (Linux, GPLv3, https://johnvansickle.com/ffmpeg/). Its release URL moves to `old-releases/`
  when a new release appears, and the release has not changed since 7.0.2 (2024).
- **BtbN's daily builds.** Only the last 14 dailies are kept; the month-end builds are kept for two years.

Licences:

- SwarmAI's build: FFmpeg is LGPL-2.1-or-later; built with `--enable-gpl` (no `--enable-version3`) and libx264 it is
  GPL-2.0-or-later (https://ffmpeg.org/legal.html). x264 is GPL-2.0-or-later
  (https://www.videolan.org/developers/x264.html). musl is MIT.
- The publisher builds (the fallback): built with `--enable-gpl --enable-version3`, GPL-3.0-or-later.
- The H.264 patent pool (Via LA, https://www.via-la.com/licensing-2/avc-h-264/) concerns implementations of the
  codec; SwarmAI distributes its own builds, encoder included (see A).

Every publisher build was checked with `strings` (configure line) or `-buildconf`: none has `--enable-nonfree`, and
all have `--enable-libx264`. SwarmAI's build is checked against its policy by the build script itself.

### The publisher builds (the fallback pins)

| Platform | Publisher (why) | Version | Licence |
|---|---|---|---|
| Linux x86_64, arm64 | BtbN/FFmpeg-Builds (https://github.com/BtbN/FFmpeg-Builds), its month-end build `autobuild-2026-10-31-12-59`, kept two years by its retention policy; static except glibc (needs glibc 2.28+) | n9.0.2-39-g7adfbe40dc | GPL-3.0-or-later |
| Windows x86_64 | gyan.dev (https://www.gyan.dev/ffmpeg/builds/), the "essentials" release build on its GitHub mirror GyanD/codexffmpeg, which keeps every release | 9.1 | GPL-3.0-or-later (its README.txt) |
| macOS x86_64 | evermeet.cx (https://evermeet.cx/ffmpeg/), versioned URLs that stay up for older releases, GPG signatures beside them | 9.1 | GPL-3.0-or-later |
| macOS arm64 | none since 2026-12: osxexperts.net, the only native Apple-silicon static build found without `--enable-nonfree`, went offline; SwarmAI's build has no fallback there | | |

Pin ids (folder names): `ffmpeg-9.0.2-btbn-linux-x64`, `ffmpeg-9.0.2-btbn-linux-arm64`, `ffmpeg-9.1-gyan-win32-x64`,
`ffmpeg-9.1-evermeet-darwin-x64`.

Each URL and its SHA-256 was read on 2026-11-30 from the downloaded file. The GitHub release assets also match the
digest GitHub lists. Each is downloaded from its publisher only. `backend/tests/test_media_tools.py` checks that this
table and the code agree.

| Pin | URL | SHA-256 |
|---|---|---|
| linux x64 | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linux64-gpl-9.0.tar.xz | 73e29a56974ae5a651133a04584c7483b21afe941e17dc91d79814a758b608d3 |
| linux arm64 | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linuxarm64-gpl-9.0.tar.xz | 6cad88ae5bcec356cfc5d7979a036cc4007128201928a0cf243df3db483276cc |
| win32 x64 | https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip | b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd |
| darwin x64 ffmpeg | https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip | 9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a |
| darwin x64 ffprobe | https://evermeet.cx/ffmpeg/ffprobe-9.1.zip | fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918 |

Download sizes: Linux 129 to 153 MB, Windows 119 MB, macOS Intel about 53 MB for the two zips.

## Risks and what watches them

- **SwarmAI's release loses or changes an asset.** The checksum refuses a changed one; a missing one answers 404;
  either way the install takes the publisher build and `ready.json` says so (`fallback_for`,
  `fallback_from_reason`). The weekly real-download test fails on it.
- **A publisher removes or replaces a pinned file** (osxexperts.net, the Apple-silicon pin, went offline in
  2026-12; its pin was removed, so macOS arm64 depends on SwarmAI's release alone). It matters only
  while SwarmAI's release does not name that target, or when SwarmAI's release is dead too; then the download fails
  with a one-line reason and a machine with its own ffmpeg still works through PATH. The real-download test watches
  every publisher pin.
- **code.videolan.org regenerates its x264 archive with other bytes** before the first release holds a copy: the
  build stops at the checksum; the fix is a new pin of the same commit's archive, checked against the git tree.
- **A product change needs a component the build lacks.** The self-test fails the build; `test_media_tools_selftest_coverage.py`
  (CI) fails when a new file runs ffmpeg without a self-test case.
- **macOS Gatekeeper.** A file written by Python's urllib carries no quarantine attribute, so the binaries start
  without a prompt. Not observed on a Mac in this change.
- **Windows.** SwarmAI's build imports only Windows system DLLs (the UCRT, which Windows 10 and later include, and
  kernel32, user32, gdi32, shell32, ole32, oleaut32, shlwapi, ws2_32, bcrypt, avicap32). Not run on Windows in this
  change: its self-test runs on the CI Windows runner before a release.

## Verification status

- **Run here (a Hive, Amazon Linux 2023, arm64, 8 vCPUs, no root):**
  - `build --target linux-arm64` from a clean folder: about 2.5 minutes, archive 8.7 MB, fully static (no ELF
    interpreter), the self-test's 17 cases passed (about 2 s), and the product's `--check` passed with the archive
    installed through `ensure()` from a local server;
  - `build --target win32-x64` cross-built with llvm-mingw (clang 23, UCRT): about 2.5 minutes, archive 24.8 MB,
    imports only Windows system DLLs; its self-test was not run (no Windows here);
  - the self-test against the publisher's linux-arm64 build (all 17 cases pass there too);
  - the FFmpeg 9.1 signature against FFmpeg's release key.
- **Not run:** the macOS targets (built on the person's Mac after landing: `build_ffmpeg.py build --target
  darwin-arm64 --out dist`, then `--target darwin-x64`; the script needs no change there), linux-x64, the win32-x64
  self-test, and a published release (publishing is the CI job's).
