---
title: Media tools (ffmpeg / ffprobe) provided by the product
date: 2026-11-30
created: 2026-11-30
updated: 2026-11-30
project: SwarmAI
status: built
---
# Media tools (ffmpeg / ffprobe) provided by the product

**Status:** built (`backend/core/media_tools.py`, `backend/scripts/mirror_media_tools.py`). **Decision:** GPL static
builds with libx264, made by their publishers and pinned by SHA-256 in code, installed on first use and run only as
separate programs. SwarmAI redistributes the unmodified builds, byte for byte, on its own GitHub Release
`media-tools-ffmpeg-<version>`, with their corresponding source in the same release; the install downloads from that
release first and from the publisher second, checked against the same SHA-256. The builds are never bundled in the app
or the Hive package. The encoder stays libx264 on every platform, so the motion-video encode arguments and quality bar
are unchanged.

## Problem

SwarmAI makes videos (`s_motion-video`), checks media specs (`s_pollinate/scripts/check_specs.py`) and transcribes
voice input (`core/voice_transcribe.py`). Each found ffmpeg/ffprobe on its own (`shutil.which` plus a hard-coded
`/opt/homebrew/bin`) and on a miss told the person to run `brew install ffmpeg` or `winget install ...`. Most people
on a fresh Mac or Windows machine have no ffmpeg, and neither do the Hive images, so the first video failed at its
first step.

## What the product does now

`core.media_tools.ensure()` returns ffmpeg and ffprobe, deterministically and with a report of which binary and
which version (`Tools.source`, `Tools.version`):

1. `SWARM_MEDIA_TOOLS` set: a folder holding `ffmpeg` and `ffprobe` (or its `bin/`), or `system` for the ones on
   PATH. This is for tests and for machines that provision the tools in advance. Nothing else is tried: an explicit
   choice that does not work is reported, never quietly replaced.
2. This platform's pinned tools. They are used when their folder is ready, and installed first when it is not.
3. ffmpeg and ffprobe on PATH, only when the pinned tools cannot be had: no pin for the platform, a download that
   fails (offline) or no source that serves the pinned bytes. The result carries the pinned reason, and an offline machine that has its
   own ffmpeg keeps working as before.
4. Otherwise `MediaToolsUnavailable`, with one line saying why.

The pinned build comes first because it is the only source whose version and encoders are known on every machine.
A distribution's ffmpeg may lack libx264 (Fedora's `ffmpeg-free` does), and the stream-copy join depends on
identical encoder behaviour across segments.

The install follows the browser runtime's pattern (`core/feature_map/runtime.py`):

- **Folder.** One versioned folder per pin, `<app data>/media_tools/<pin id>/`, holding `ffmpeg[.exe]`,
  `ffprobe[.exe]`, the build's licence text when its archive carries one, and `ready.json`.
- **Download.** Every archive of the pin is downloaded over https into a staged folder next to the final one. Each
  is accepted only if its SHA-256 equals the constant in code. Only the named members are read, each is written
  under a fixed name, and each is capped in size. Nothing else in an archive is unpacked. Every redirect is checked
  like the first URL (https only; plain http only to this machine): urllib's own handler would follow an https URL
  to plain http or ftp. A body shorter than its Content-Length is a cut-short download, not a checksum mismatch.
- **Sources.** A pin's archives come from its sources, tried in order, each serving the same bytes under the same
  SHA-256: first SwarmAI's release
  (`https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-<version>/<file>`, https on port 443,
  versioned, never removed; GitHub redirects it to its https asset host), then the publisher's URL. A source moves
  the install on only when it cannot serve the archive: an HTTP 4xx other than 408/429, a refused URL or redirect, a
  checksum mismatch, an unreadable archive. Being offline, a host name that does not resolve (an offline Mac reports
  it that way), a timeout, a 5xx, 408/429 or a cut-short download end the install, so the next install starts again
  at the first source; otherwise a blip would quietly move every install to the second source. `ready.json` and the
  result name the source used (`downloaded_from`) and why earlier ones failed (`fallback_reason`).
- **Checks before ready.json.** Both binaries must run here (`-version`), and ffmpeg must list the libx264 encoder.
  The libx264 check refuses a pin that was swapped for a build unable to meet the output contract.
- **Ready.** `ready.json` is written last, inside the staged folder, and the staged folder is then renamed into
  place. A half-written folder therefore never has `ready.json` and is never used; the next call installs again.
- **Locking and deadline.** An exclusive lock directory, holding its owner's token, lets one installer run at a
  time; a second process waits and reuses the result.
  - *Heartbeat:* a live install refreshes the lock's and its staged folder's mtime every few seconds.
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
  once per process.
- **`check_specs.py`.** It has its own small client of the CLI.
- **`voice_transcribe`.** It imports the module. A request never downloads: it takes ready pinned tools, or an
  ffmpeg on PATH, at once (`ensure(install=False)`). Otherwise it starts the one background install
  (`install_in_background()`, on its own thread, never a pool the chat path waits on) and waits for it at most
  20 s. Past that it answers "being installed, try again in a minute" while the install goes on. The client gets a
  fixed message; the reason (paths, URLs) goes to the backend log.
- **`hive/smoke_package.sh`.** Runs `--check` in its temp data folder and fails unless the pinned build encodes.

Measured on a Hive (Amazon Linux 2023, arm64):

- a first-use install from an empty data folder, including the download, took 15 s;
- `ensure()` with the tools ready takes about 0.07 ms;
- one CLI call takes about 70 ms.

## Licensing

The motion-video output contract is H.264 yuv420p (bt709) MP4 + AAC (`s_motion-video/references/project-contract.md`).
libx264, the encoder that meets it at today's quality, is GPL-2.0-or-later, and linking it makes an ffmpeg build GPL.
SwarmAI's repository is public and its code is not GPL. This is a record of the reasoning behind the choice, not
legal advice.

### Options

**B1, chosen (2026-11-30). SwarmAI redistributes the unmodified builds with their corresponding source, the
publisher second.**

- *How it works:* `backend/scripts/mirror_media_tools.py` (run by a maintainer or a CI workflow, never by the
  product) downloads every pinned archive from its publisher, refuses any SHA-256 mismatch, and builds the GitHub
  Release `media-tools-ffmpeg-<version>` holding the same files under the same names, together with their
  corresponding source in that release: the FFmpeg source of each build (the ffmpeg.org release tarball with its
  `.asc` signature checked against FFmpeg's release signing key, or GitHub's archive of the FFmpeg commit a build
  was made from), the x264 source at the revision the build carries, each binary's build configuration (the text
  `-buildconf` prints, read from the binary), the GPL texts, the publisher's build-script repository and revision
  where it names one, and `MEDIA-TOOLS-SOURCES.md`, which says what each archive is, its licence and where its
  source is. Sources are uploaded before the binaries. A release asset is never replaced.
- *Why:* first-use downloads from the publishers failed in two measured ways. osxexperts.net keeps only its newest
  build, so the pinned Apple-silicon URL dies at the next ffmpeg release. evermeet.cx redirects every download to
  port 4242 (`https://e.deolaha.ca:4242/...`), which corporate networks block: on the person's office network the
  Intel-Mac pin could not be downloaded at all. A versioned GitHub Release on https/443 is reachable where the
  product itself is, and stays.
- *What redistribution brings:* SwarmAI now conveys GPL object code, so it must offer the corresponding source from
  the same place (GPL-3.0 section 6(d), GPL-2.0 section 3(a)); the source sits in the same release, next to the
  binaries. SwarmAI's own code still only starts the programs and talks to them through arguments and pipes, so it is
  not a work based on them (https://www.gnu.org/licenses/gpl-faq.html#MereAggregation). SwarmAI also becomes a
  distributor of H.264 encoder implementations (libx264; evermeet's build also links OpenH264 built from source),
  which the H.264 patent pool (Via LA, https://www.via-la.com/licensing-2/avc-h-264/) concerns; the person decided to
  redistribute with that known.
- *Not complete yet, and what the script does about it:*
  - The Apple-silicon build (osxexperts.net) reports no x264 revision, and its publisher names none (its page points
    to a stale FFmpeg 6.1 tree; its x264 says 2003-2023). Its x264 source cannot be named, so the script refuses to
    redistribute it; `--skip-unsourced` leaves it out of the release and records why in `MEDIA-TOOLS-SOURCES.md`.
    Its pin keeps both sources: the release answers 404 for it and the install takes osxexperts.net's file, as before.
    So the osxexperts.net risk stays open for Apple silicon until a pin whose x264 source can be named replaces it.
  - The builds link other libraries (x265, xvid, vid.stab, rubberband and more, listed per build in
    `MEDIA-TOOLS-SOURCES.md`); the release carries the FFmpeg and x264 source and names BtbN's build scripts, which
    pin every library, but does not carry those libraries' source. gyan.dev and evermeet.cx name no build scripts.
- *Encoder:* unchanged (libx264) on every platform.

**A1, the previous choice. Download only from the publishers; SwarmAI never conveys a build.**

- *Rejected now because:* of the two measured failures above (osxexperts.net replaces its file; evermeet.cx's port
  4242 is blocked on corporate networks). It stays as the second source.

**Redistribute the builds without their source**, or only point to the publishers' source pages.

- *Rejected because:* the GPL asks a distributor of object code for the corresponding source, and a publisher's
  page can move (osxexperts.net's source link already points to an older FFmpeg).

**Build ffmpeg in SwarmAI's own CI for every platform.**

- *Rejected because:* SwarmAI would maintain five static build pipelines (two of them macOS) and their dependency
  updates, and its builds would have checksums no publisher serves, so the publisher could not be the second source.

**A2. LGPL builds with a platform or BSD H.264 encoder.** The encoder would be h264_videotoolbox on macOS, h264_mf
(Media Foundation) on Windows, and libopenh264 elsewhere (https://ffmpeg.org/ffmpeg-codecs.html,
https://www.openh264.org/).

- *Rejected because:* it changes the encoder on every platform.
  - VideoToolbox and Media Foundation output depends on the chip and the driver, so it is not reproducible.
  - Media Foundation has no CRF mode and weak rate control.
  - OpenH264 implements only the constrained baseline and a subset of main. It needs far higher bitrates to stay
    within PSNR 40 dB of libx264 at CRF 18. Cisco's patent coverage applies only to Cisco's own binary
    (https://www.openh264.org/BINARY_LICENSE.txt).
  - No publisher ships pinned LGPL + OpenH264 builds for all five platforms.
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

- *Rejected because:* every package would grow by 80 to 200 MB for a tool many people never use, and a new pin would
  need a new app release. The first-use install stays.

**A6. Prefer an ffmpeg already on PATH.**

- *Rejected because:* it is not deterministic across machines (see above). PATH stays only as a reported fallback.

Also looked at:

- **johnvansickle.com** (Linux, GPLv3, https://johnvansickle.com/ffmpeg/). Its release URL moves to `old-releases/`
  when a new release appears, and the release has not changed since 7.0.2 (2024).
- **BtbN's daily builds.** Only the last 14 dailies are kept; the month-end builds are kept for two years.

Licences of the chosen builds:

- FFmpeg is LGPL-2.1-or-later. Built with `--enable-gpl --enable-version3`, it is GPL-3.0-or-later
  (https://ffmpeg.org/legal.html).
- x264 is GPL-2.0-or-later (https://www.videolan.org/developers/x264.html).
- The H.264 patent pool (Via LA, https://www.via-la.com/licensing-2/avc-h-264/) concerns implementations of the
  codec; with B1 SwarmAI distributes the publishers' builds, encoder included (see B1).

Every pinned build was checked with `strings` (configure line) or `-buildconf`: none has `--enable-nonfree`, and all
have `--enable-libx264`. The linux-arm64 build was also run here (libx264 listed, an H.264 + AAC encode read back).

### Publishers and pins

| Platform | Publisher (why) | Version | Licence |
|---|---|---|---|
| Linux x86_64, arm64 | BtbN/FFmpeg-Builds (https://github.com/BtbN/FFmpeg-Builds), its month-end build `autobuild-2026-10-31-12-59`, kept two years by its retention policy; static except glibc (needs glibc 2.28+) | n9.0.2-39-g7adfbe40dc | GPL-3.0-or-later |
| Windows x86_64 | gyan.dev (https://www.gyan.dev/ffmpeg/builds/), the "essentials" release build on its GitHub mirror GyanD/codexffmpeg, which keeps every release | 9.1 | GPL-3.0-or-later (its README.txt) |
| macOS x86_64 | evermeet.cx (https://evermeet.cx/ffmpeg/), versioned URLs that stay up for older releases, GPG signatures beside them | 9.1 | GPL-3.0-or-later |
| macOS arm64 | osxexperts.net (https://www.osxexperts.net/), the only native Apple-silicon static build found without `--enable-nonfree` | 9.1 | GPL-3.0-or-later |

Pin ids (folder names): `ffmpeg-9.0.2-btbn-linux-x64`, `ffmpeg-9.0.2-btbn-linux-arm64`, `ffmpeg-9.1-gyan-win32-x64`,
`ffmpeg-9.1-evermeet-darwin-x64`, `ffmpeg-9.1-osxexperts-darwin-arm64`.

Each URL and its SHA-256 was read on 2026-11-30 from the downloaded file. The GitHub release assets also match the
digest GitHub lists. Each archive has two sources with that one SHA-256: SwarmAI's release first (the second table),
the publisher second (the first table). `backend/tests/test_media_tools.py` checks that both tables and the code
agree.

| Pin | URL | SHA-256 |
|---|---|---|
| linux x64 | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linux64-gpl-9.0.tar.xz | 73e29a56974ae5a651133a04584c7483b21afe941e17dc91d79814a758b608d3 |
| linux arm64 | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linuxarm64-gpl-9.0.tar.xz | 6cad88ae5bcec356cfc5d7979a036cc4007128201928a0cf243df3db483276cc |
| win32 x64 | https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip | b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd |
| darwin x64 ffmpeg | https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip | 9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a |
| darwin x64 ffprobe | https://evermeet.cx/ffmpeg/ffprobe-9.1.zip | fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918 |
| darwin arm64 ffmpeg | https://www.osxexperts.net/ffmpeg91arm.zip | 2d645bb619ba294ae7a4f7a01aa251d549610bfdcd82c7ec03fc963afcb59d5a |
| darwin arm64 ffprobe | https://www.osxexperts.net/ffprobe91arm.zip | 32e8c86f5373dacdfddb30724342b11ef07dfdbfaa2f8062912e8d719f979c7e |

SwarmAI's release, the first source of every archive above (same file name, same SHA-256):

| Pin | URL |
|---|---|
| linux x64 | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.0.2/ffmpeg-n9.0.2-39-g7adfbe40dc-linux64-gpl-9.0.tar.xz |
| linux arm64 | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.0.2/ffmpeg-n9.0.2-39-g7adfbe40dc-linuxarm64-gpl-9.0.tar.xz |
| win32 x64 | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/ffmpeg-9.1-essentials_build.zip |
| darwin x64 ffmpeg | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/ffmpeg-9.1.zip |
| darwin x64 ffprobe | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/ffprobe-9.1.zip |
| darwin arm64 ffmpeg | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/ffmpeg91arm.zip |
| darwin arm64 ffprobe | https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/ffprobe91arm.zip |

The darwin arm64 assets are absent while that build's x264 source cannot be named (B1); its install then takes the
publisher's file.

The source each build is matched to, held in its pin and checked by the mirror script against the strings the binary
embeds:

| Pin | FFmpeg source | x264 source |
|---|---|---|
| linux x64, arm64 | FFmpeg commit 7adfbe40dc (release/9.0 branch; the binaries report `n9.0.2-39-g7adfbe40dc-20261031`), GitHub's archive of the commit | 0480cb05 (r3223), named by BtbN's `scripts.d/50-x264.sh` at `autobuild-2026-10-31-12-59` |
| win32 x64 | ffmpeg-9.1.tar.xz from ffmpeg.org, signature checked (gyan's README names commit 74e4393595, the `n9.1` tag) | 0480cb0 (r3223), reported by the binary |
| darwin x64 | ffmpeg-9.1.tar.xz from ffmpeg.org, signature checked | 0480cb0 (r3223), reported by the binary |
| darwin arm64 | ffmpeg-9.1.tar.xz from ffmpeg.org, signature checked | not reported, not named: not redistributed |

Download sizes: Linux 129 to 153 MB, Windows 119 MB, macOS about 53 to 57 MB for the two zips.

### Building and publishing the release

`backend/scripts/mirror_media_tools.py` builds one release per pin version from `core.media_tools.PINS`:

```
cd backend
python scripts/mirror_media_tools.py --dry-run --skip-unsourced --out /tmp/media-tools   # everything but the upload
python scripts/mirror_media_tools.py --skip-unsourced --out /tmp/media-tools             # and the gh upload
```

`--dry-run` never calls gh. Without it, `gh` must be authenticated for `xg-gh-25/SwarmAI` with permission to write
releases (`contents: write`); the release is created when missing and never marked latest. A re-run keeps every
asset already there with the same SHA-256 and refuses one that differs; a source file the release already holds is
taken from the release, so an archive host that regenerates its archive does not make a re-run fail. Without
`--skip-unsourced` a build whose x264 source cannot be named stops the run. Measured on a Hive (Linux arm64): the dry
run against the real publishers downloads about 700 MB and builds both releases (11 and 13 files).

The workflow that runs it is set up on the person's machine (CI configuration does not land from an agent's run). It
should: run on `workflow_dispatch` and on a push to `main` that changes `backend/core/media_tools.py`; check out,
set up Python 3.11 and the backend environment as `media-tools.yml` does; give the job `permissions: contents: write`
and `GH_TOKEN: ${{ github.token }}`; then run, in `backend/`,
`python scripts/mirror_media_tools.py --skip-unsourced --out "$RUNNER_TEMP/media-tools"`. The weekly check
(`media-tools.yml`) runs `MEDIA_TOOLS_REAL_DOWNLOAD=1 pytest tests/test_media_tools.py -k real_download_every_pin`,
which now covers both sources of every pin (deselect `darwin-arm64-swarmai-release` while that build is not
redistributed).

## Risks and what watches them

- **A publisher removes or replaces a pinned file.** osxexperts.net keeps only its newest build, and gyan's and
  evermeet's files could in principle change.
  - *If it is removed:* SwarmAI's release still serves it (except the Apple-silicon build, see B1). With neither
    source, the download fails with a one-line reason, and a machine with its own ffmpeg still works through the PATH
    fallback.
  - *If it is replaced:* the checksum refuses it.
  - *What watches it:* the opt-in test `MEDIA_TOOLS_REAL_DOWNLOAD=1 pytest tests/test_media_tools.py -k real`
    downloads every pin from each of its sources and checks it, and installs and encodes on the host platform.
  - *The fix:* a new pin in `core/media_tools.py` and in this table, changed together, then the mirror script for its
    version.
- **SwarmAI's release is missing an asset** (not yet published, or a build left out). Its URL answers 404 and the
  install takes the publisher's file; ready.json says so in `fallback_reason`.
- **macOS Gatekeeper.** A file written by Python's urllib carries no quarantine attribute, so the binaries start
  without a prompt. This was not observed on a Mac in this change.
- **Windows.** The essentials build needs the UCRT, which Windows 10 and later include. This was not run on Windows
  in this change.

## Verification status

- **Run here (Linux arm64):**
  - the mirror script's dry run against the real publishers, ffmpeg.org, GitHub and code.videolan.org: every pinned
    archive matched its SHA-256, the FFmpeg 9.1 signature verified against FFmpeg's release key, the linux-arm64
    binaries' `-buildconf` matched their embedded configuration, and the Apple-silicon build was refused for its
    unnamed x264 source;
  - the install, the libx264 check and an H.264 + AAC encode;
  - the motion-video join and final render with no ffmpeg on PATH;
  - the Hive smoke step;
  - every pin's download and checksum, for all five platforms.
- **Not run:**
  - the macOS (arm64, x86_64), Windows x86_64 and Linux x86_64 binaries were not started. Their configure lines were
    read from the downloaded binaries;
  - the PSNR comparison against today's libx264 output was not needed, because the encoder did not change on any
    platform.
