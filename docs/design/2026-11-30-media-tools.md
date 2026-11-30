---
title: Media tools (ffmpeg / ffprobe) provided by the product
date: 2026-11-30
created: 2026-11-30
updated: 2026-11-30
project: SwarmAI
status: built
---
# Media tools (ffmpeg / ffprobe) provided by the product

**Status:** built (`backend/core/media_tools.py`). **Decision:** GPL static builds with libx264, downloaded on first
use from their own publishers, pinned by SHA-256 in code, never bundled, hosted or mirrored by SwarmAI, and run only
as separate programs. The encoder stays libx264 on every platform, so the motion-video encode arguments and quality
bar are unchanged.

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
   fails (offline) or a checksum mismatch. The result carries the pinned reason, and an offline machine that has its
   own ffmpeg keeps working as before.
4. Otherwise `MediaToolsUnavailable`, with one line saying why.

The pinned build comes first because it is the only source whose version and encoders are known on every machine.
A distribution's ffmpeg may lack libx264 (Fedora's `ffmpeg-free` does), and the stream-copy join depends on
identical encoder behaviour across segments.

The install follows the browser runtime's pattern (`core/feature_map/runtime.py`):

- **Folder.** One versioned folder per pin, `<app data>/media_tools/<pin id>/`, holding `ffmpeg[.exe]`,
  `ffprobe[.exe]`, the build's licence text when its archive carries one, and `ready.json`.
- **Builds.** A pin is one or more builds of the same version, tried in order: the pin's own build, then its
  fallbacks (`Pin.builds`). Each build has its own archives and SHA-256 constants and is installed whole or not at
  all, in its own staged folder.
  - *Next build:* a build that cannot be had leaves nothing behind and the next one is tried. That is when its
    archive is gone (an HTTP client error such as 404 or 410), its checksum does not match, its archive cannot be
    read, its binary does not run here or has no libx264, or it needs Rosetta 2 and Rosetta is missing.
  - *End of the install:* a temporary download failure (offline, a host name that does not resolve, a timeout, a
    server error, HTTP 408 or 429, a connection cut short) ends the install instead. The build may still be there,
    so the next install tries it again rather than leaving the machine on a slower fallback for good. An offline
    Mac reports a name that does not resolve, so that is not taken as a dead publisher; a host that is really gone
    shows up in the weekly workflow. The install deadline, or a data folder that cannot be written, also ends the
    whole install.
  - *Report:* `ready.json` and the result name the build installed (`build`, with its own publisher, licence and
    source pointer) and why the earlier ones failed (`fallback_reason`). The person sees a second one-line notice
    before a fallback download. When every build fails, the one-line reason names each one's failure.
- **Download.** Every archive of the build is downloaded over https into the staged folder next to the final one.
  Each is accepted only if its SHA-256 equals the constant in code, before anything is extracted. Only the named
  members are read, each is written under a fixed name, and each is capped in size. Nothing else in an archive is
  unpacked.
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

**A1, chosen. GPL static builds downloaded on first use from their publishers.**

- *How it works:* the person's machine fetches the publisher's own file, checked by SHA-256. SwarmAI never conveys
  the binary: it is not in the app, not in the Hive package, and not on any SwarmAI server or mirror. SwarmAI's code
  only starts it as a separate program and talks to it through command-line arguments and pipes. The GNU GPL FAQ
  treats that as communication between separate programs, not a combined work
  (https://www.gnu.org/licenses/gpl-faq.html#MereAggregation). Each publisher distributes its build under the GPL
  with its own source pointer.
- *Encoder:* unchanged (libx264) on every platform.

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

- *Rejected because:* SwarmAI would then distribute GPL binaries itself, with the source-offer duties that brings,
  and every package would grow by 80 to 200 MB.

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
  codec. SwarmAI distributes no encoder; each publisher distributes its own build.

Every pinned build was checked with `strings` (configure line) or `-buildconf`: none has `--enable-nonfree`, and all
have `--enable-libx264`. The linux-arm64 build was also run here (libx264 listed, an H.264 + AAC encode read back).

### Publishers and pins

| Platform | Publisher (why) | Version | Licence |
|---|---|---|---|
| Linux x86_64, arm64 | BtbN/FFmpeg-Builds (https://github.com/BtbN/FFmpeg-Builds), its month-end build `autobuild-2026-10-31-12-59`, kept two years by its retention policy; static except glibc (needs glibc 2.28+) | n9.0.2-39-g7adfbe40dc | GPL-3.0-or-later |
| Windows x86_64 | gyan.dev (https://www.gyan.dev/ffmpeg/builds/), the "essentials" release build on its GitHub mirror GyanD/codexffmpeg, which keeps every release | 9.1 | GPL-3.0-or-later (its README.txt) |
| macOS x86_64 | evermeet.cx (https://evermeet.cx/ffmpeg/), versioned URLs that stay up for older releases, GPG signatures beside them | 9.1 | GPL-3.0-or-later |
| macOS arm64 | 1. osxexperts.net (https://www.osxexperts.net/), the only native Apple-silicon static build found without `--enable-nonfree`; 2. evermeet.cx's versioned x86_64 build (the macOS x86_64 pin's archives), run through Rosetta 2 (see below) | 9.1 | GPL-3.0-or-later |

Pin ids (folder names): `ffmpeg-9.0.2-btbn-linux-x64`, `ffmpeg-9.0.2-btbn-linux-arm64`, `ffmpeg-9.1-gyan-win32-x64`,
`ffmpeg-9.1-evermeet-darwin-x64`, `ffmpeg-9.1-osxexperts-darwin-arm64`.

Each URL and its SHA-256 was read on 2026-11-30 from the downloaded file (the four macOS archives were downloaded
and hashed again that day, when the Apple-silicon fallback was added: all four still match). The GitHub release
assets also match the digest GitHub lists. One row per archive of every build, in the order an install tries the
builds; `backend/tests/test_media_tools.py` checks that this table and the code agree row for row.

| Pin | Build | URL | SHA-256 |
|---|---|---|---|
| linux x64 | 1. BtbN/FFmpeg-Builds | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linux64-gpl-9.0.tar.xz | 73e29a56974ae5a651133a04584c7483b21afe941e17dc91d79814a758b608d3 |
| linux arm64 | 1. BtbN/FFmpeg-Builds | https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-linuxarm64-gpl-9.0.tar.xz | 6cad88ae5bcec356cfc5d7979a036cc4007128201928a0cf243df3db483276cc |
| win32 x64 | 1. gyan.dev (GitHub GyanD/codexffmpeg) | https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip | b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd |
| darwin x64 | 1. evermeet.cx | https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip | 9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a |
| darwin x64 | 1. evermeet.cx | https://evermeet.cx/ffmpeg/ffprobe-9.1.zip | fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918 |
| darwin arm64 | 1. osxexperts.net | https://www.osxexperts.net/ffmpeg91arm.zip | 2d645bb619ba294ae7a4f7a01aa251d549610bfdcd82c7ec03fc963afcb59d5a |
| darwin arm64 | 1. osxexperts.net | https://www.osxexperts.net/ffprobe91arm.zip | 32e8c86f5373dacdfddb30724342b11ef07dfdbfaa2f8062912e8d719f979c7e |
| darwin arm64 | 2. evermeet.cx x86_64 (Rosetta 2) | https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip | 9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a |
| darwin arm64 | 2. evermeet.cx x86_64 (Rosetta 2) | https://evermeet.cx/ffmpeg/ffprobe-9.1.zip | fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918 |

Download sizes: Linux 129 to 153 MB, Windows 119 MB, macOS about 53 to 57 MB for the two zips.

### Apple silicon: a native build first, the versioned Intel build second

osxexperts.net keeps only its newest build, so the native arm64 URLs stop working the day it publishes the next
release, and every new Apple-silicon user's first video would then fail until SwarmAI ships a new pin. The arm64
pin therefore has a second build: evermeet.cx's x86_64 9.1 build, the same archives and checksums as the macOS
x86_64 pin, run through Rosetta 2.

- **Why this order.** The native build runs at full speed and needs nothing else installed; the Intel build needs
  Rosetta 2 and is slower. So the native build is tried first, and the Intel one only when the native one cannot be
  had. The two are the same FFmpeg release with libx264, so the output contract and the encode arguments do not
  change.
- **Why evermeet's URLs stay.** Its release index (https://evermeet.cx/ffmpeg/, files served from its download
  host, `/pub/ffmpeg/`) listed on 2026-11-30 versioned zips of fifteen releases from 6.1 (2023) to 9.1 (6.1, 6.1.1,
  7.0.1, 7.0.2, 7.1, 7.1.1, 8.0, 8.0.1, 8.1, 8.1.1, 8.1.2, 9.0, 9.0.1, 9.0.2, 9.1), each with a GPG signature, and
  dmgs back to 3.3.2 (2017). An older release stays downloadable for years after newer ones appear (the 6.0 and
  7.0 zips are not there, so it is not forever; the weekly checksum job sees the day 9.1 goes). Its page also says it
  does not plan native Apple-silicon builds, which is why it is the second build and not the first.
- **Rosetta 2.** Before it downloads an x86_64 build, SwarmAI runs `arch -x86_64 /usr/bin/true`, which starts the
  x86_64 slice of a system binary and fails without Rosetta. It never installs Rosetta: when it is missing, that
  build fails with one line, "it is an x86_64 build and Rosetta 2 is not installed on this Mac; install it with
  `softwareupdate --install-rosetta --agree-to-license`, then try again", and nothing is downloaded. Installing
  system software is the person's own action.
- **Speed under Rosetta (an estimate, not measured here).** Rosetta 2 translates the x86_64 code ahead of time, and
  x264's hand-written x86 SIMD runs translated instead of its native NEON paths. An encode is expected to take
  noticeably longer than with the native build, on the order of 1.5 to 3 times. The weekly CI job prints both
  times on an Apple-silicon runner; replace this estimate with that measurement.
- **Folder.** A fallback install goes into the pin's own folder, and `ready.json` records which build it is. It
  stays there until the next release changes the pin: a new pin id is a new folder, so the native build is tried
  again then. Only a failure that says the native build is gone leads there; a temporary one (a timeout, a server
  error) fails that install, and the next one tries the native build again.
- **Licence.** The same as the macOS x86_64 pin: FFmpeg built with `--enable-gpl --enable-version3` and libx264,
  GPL-3.0-or-later, no `--enable-nonfree` (the configure line was read again from the downloaded binary on
  2026-11-30; `file` reports a Mach-O 64-bit x86_64 executable). It is downloaded from evermeet.cx on the person's
  machine and run as a separate program; SwarmAI never bundles, hosts or mirrors it.

**Other platforms get no second build.** A second build is worth adding only where its publisher keeps it longer
than the first one's, and only with a URL and checksum verified from the download.

- *Windows:* GyanD/codexffmpeg keeps every release on GitHub. The one other candidate, BtbN's win64 build at the
  same month-end tag, is kept for two years only, so it would vanish before the first build, and it is a different
  version (9.0.2).
- *Linux:* BtbN's month-end builds are kept for two years. No second durable publisher was found:
  johnvansickle.com moves its release URL when a new release appears, and Martin Riedl's builds are
  `--enable-nonfree`.
- *macOS x86_64:* evermeet.cx is already the durable publisher. osxexperts.net's Intel build keeps only its newest
  file.

## Risks and what watches them

- **A publisher removes or replaces a pinned file.** osxexperts.net keeps only its newest build, and gyan's and
  evermeet's files could in principle change.
  - *If it is removed:* the pin's next build is installed (Apple silicon: the Intel build through Rosetta 2). With
    no build left, the install fails with a one-line reason naming each build's failure, and a machine with its own
    ffmpeg still works through the PATH fallback.
  - *If it is replaced:* the checksum refuses it, and the next build is tried.
  - *What watches it:* the weekly workflow `.github/workflows/media-tools.yml` installs every platform's pin from
    an empty folder and fails when the result names a fallback (`fallback_reason`), so a dead first build is still
    seen. On the Apple-silicon runner it also installs and encodes through the Rosetta fallback, with the first
    build's downloads answered by a simulated 404. Its other job, like the opt-in test
    `MEDIA_TOOLS_REAL_DOWNLOAD=1 pytest tests/test_media_tools.py -k real`, downloads every archive of every build
    and checks its checksum.
  - *The fix:* a new pin in `core/media_tools.py` and in this table, changed together.
- **macOS Gatekeeper.** A file written by Python's urllib carries no quarantine attribute, so the binaries start
  without a prompt. This was not observed on a Mac in this change.
- **Windows.** The essentials build needs the UCRT, which Windows 10 and later include. This was not run on Windows
  in this change.

## Verification status

- **Run here (Linux arm64):**
  - the install, the libx264 check and an H.264 + AAC encode;
  - the motion-video join and final render with no ffmpeg on PATH;
  - the Hive smoke step;
  - every pin's download and checksum, for all five platforms;
  - the fallback between builds and the Rosetta check, with fixture archives from a local server and a simulated
    probe (a Mac with and without Rosetta 2).
- **Not run:**
  - nothing in the Apple-silicon fallback was run on a Mac: neither the Rosetta probe on real hardware nor the
    x86_64 build under Rosetta 2. The weekly workflow's Apple-silicon step is the first place it runs;
  - the macOS (arm64, x86_64), Windows x86_64 and Linux x86_64 binaries were not started. Their configure lines were
    read from the downloaded binaries;
  - the PSNR comparison against today's libx264 output was not needed, because the encoder did not change on any
    platform.
