# Notice

Third-party work this skill builds on:

- the HTML + GSAP frame-seek authoring model, and ideas in the explainer and ad playbooks:
  heygen-com/hyperframes (Apache-2.0);
- most visual style designs: an MIT-licensed public style set (lemomo-ai/lemo-opuscar); no font
  data or texture images were copied (textures are drawn procedurally; the fonts are described
  under Fonts below);
- the anatomy style's design: an MIT-licensed public project (wheresryan22/anatomy, commit
  e6600ffc4e8e6620eeb45bf49bcdbd5e4b84163f, 2026-10-13, Copyright (c) 2026 Ryan), rebuilt for this
  engine from its documents and examples; none of its code, tools or examples were copied.

blueprint, hologram-hud, ink-wash, pictogram-motion and game-show were ported directly from the
style set at commit 227e00a (see the licence pin below), on 2026-11-25: each rewritten as this
skill's style file pair; no source code, fonts, pictures or sounds were copied, and pictogram-motion
uses its own palette. MIT licence texts: Copyright (c) 2026 LemoLab (style set) and Copyright (c)
2026 Ryan (anatomy); the full texts are in
`references/styles/MIT-LICENSES.txt`.

GSAP (`runtime/gsap.min.js`) is distributed under its own license, not under this repository's: the GreenSock
"Standard No Charge" license (https://gsap.com/standard-license). Why vendoring it here is allowed, clause by
clause, is recorded in `runtime/GSAP-LICENSE.txt`.

**Upstream licence pin.** The style set's licence changed after the commit these styles come from.
At `227e00adfbbec1ef4b7065a4189c2e1c8be2fef4` (2026-10-12) the whole repository was plain MIT.
From release 2.0.0 (2026-11-12) only its code stays MIT; every Markdown file (each STYLE.md and
DEMO.md, the guides) is CC BY-NC 4.0 (non-commercial), demo films and stills are CC BY 4.0, and a
separate commercial licence is offered. So port or rebuild styles only from the 2026-10-12 commit
(or earlier), never from a later one, and check the licence of each font, sound or picture a demo
bundles on its own.

## Media tools (ffmpeg, ffprobe)

Every audio and video step runs ffmpeg/ffprobe, which SwarmAI installs on first use (`core.media_tools`); this skill
ships no ffmpeg binary.

**What SwarmAI distributes.** SwarmAI builds ffmpeg and ffprobe itself for macOS (Apple silicon and Intel), Linux
(x86_64 and arm64) and Windows (x86_64), from the FFmpeg release source and the x264 source at one commit, and from
nothing else outside FFmpeg (`--enable-gpl --enable-libx264 --disable-autodetect`, static; on Linux the musl C
library, built from its source, is linked in). Each build is published on SwarmAI's GitHub Release
`media-tools-ffmpeg-<release>` (https://github.com/xg-gh-25/SwarmAI/releases), and the install accepts it only if its
SHA-256 equals the one in SwarmAI's manifest (`backend/core/media_tools_data/manifest.json`). The build script is
`scripts/media-tools/build_ffmpeg.py` in SwarmAI's repository.

**Licence.** These builds are licensed under the GNU General Public License, version 2 or later: FFmpeg is
LGPL-2.1-or-later and becomes GPL when built with libx264 (https://ffmpeg.org/legal.html), x264 is GPL-2.0-or-later
(https://www.videolan.org/developers/x264.html), musl is MIT. The GPL texts are inside every archive and installed
beside the binaries (`LICENSE.txt`), with `BUILD-INFO.txt`, which records how that binary was built.

**Where the source is.** The same release holds the complete corresponding source of every build: the FFmpeg
tarball and its signature, the x264 source archive, the musl source, the build script, its self-test and the pins
file at the commit that built them, the GPL texts, and `MEDIA-TOOLS-SOURCES.md`, which says what each file is and
which sources each binary came from.

SwarmAI runs these builds only as separate programs (arguments and pipes), so its own code is not a work based on
them. No build is configured with `--enable-nonfree`.

**Until a platform's build is published**, and afterwards only when SwarmAI's release cannot serve it (gone or
changed), that platform installs an unmodified GPL static build from its publisher instead, downloaded from the
publisher's own URL and accepted only by the SHA-256 in SwarmAI's code: BtbN/FFmpeg-Builds (Linux x86_64 and arm64),
gyan.dev (Windows x86_64), evermeet.cx (macOS Intel) and osxexperts.net (macOS Apple silicon). SwarmAI does not
redistribute these; their licence (FFmpeg GPL-3.0-or-later) and source are their publishers', and their licence
texts sit beside the binaries when their archives carry one.

**H.264.** x264 implements H.264, which patents licensed through Via LA's AVC/H.264 pool concern
(https://www.via-la.com/licensing-2/avc-h-264/). SwarmAI distributes its builds, encoder included, and grants no
patent licence. The decision, the rejected options, the pinned sources and checksums:
`docs/design/2026-11-30-media-tools.md` in SwarmAI's repository.

## Fonts

The style stacks name macOS system families first; none of those fonts is shipped. Where they are absent
(Windows, Linux) the stacks reach fonts bundled in `references/styles/fonts/`, all under the SIL Open Font
License 1.1, shipped as subsets with their licence texts: Noto Sans SC, Noto Serif SC, Noto Sans Mono, Roboto
Condensed, Jost, Nunito, Great Vibes and Patrick Hand (google/fonts, https://github.com/google/fonts) and LXGW
WenKai (https://github.com/lxgw/LxgwWenKai). Sources, pinned versions, sha256 and the subset recipe:
`references/styles/fonts/FONTS.md`.

## Voice engines (`scripts/tts.py`)

**edge-tts** (https://github.com/rany2/edge-tts, version 7.3.1 when read on 2026-11-27) is a Python client for
the online text-to-speech service that Microsoft Edge's Read Aloud uses. What is known from public sources:
- The library is LGPL-3.0 (srt_composer.py MIT) per its LICENSE and PyPI metadata
  (https://pypi.org/project/edge-tts/). SwarmAI ships it (7.3.1) unmodified as ordinary Python files inside
  the backend, so a user can replace or remove it; SwarmAI's own code only imports it. Its licence text, as
  the package ships it: `references/licenses/edge-tts-LICENSE.txt`.
- The service has no public API, documentation or terms of its own for third-party clients; edge-tts reaches it
  by presenting itself as the Edge browser. Its README notes that Microsoft rejects any SSML Edge itself would
  not send. The service has broken old clients before (an outdated edge-tts gets HTTP 403).
- Microsoft's consumer services are governed by the Microsoft Services Agreement
  (https://www.microsoft.com/en-us/servicesagreement, published 2026-07-30, effective 2026-09-30). Its software
  licence (section 8) grants use "as part of your use of the Services", forbids to "circumvent or bypass any
  technological protection measures", to "disassemble, decompile, decrypt, hack, emulate, exploit, or reverse
  engineer any software or other aspect of the Services", and to "enable access to the Services ... by
  unauthorized third-party applications"; its Code of Conduct forbids circumventing "restrictions on access to,
  usage, or availability of the Services".
- So no public source authorises edge-tts's use of the endpoint, and a reasonable reading of the agreement is
  that a third-party client emulating Edge is not authorised. Use it for personal, non-commercial work at the
  person's own risk; for a product, a commercial film or anything published, use an official service: Amazon
  Polly (below), or Microsoft's own paid Azure AI Speech, which serves the same neural voices under its terms
  (https://learn.microsoft.com/azure/ai-services/speech-service/).
- Choice made for this skill (2026-11-27): a Chinese film still defaults to edge-tts's Yunxi voice, and the
  person running it carries the risk above; when edge-tts fails, tts.py voices the whole film with Amazon
  Polly instead. Anyone publishing a film, or shipping this skill in a paid product, should voice it with
  Polly (`--engine polly`) or Azure AI Speech.

**Amazon Polly** (https://aws.amazon.com/polly/) is called through boto3 on the AWS account set in SwarmAI's Settings (the same account as its Bedrock)
and is billed to their account per character (two requests per scene: audio and word speech marks). Under the
AWS Service Terms (https://aws.amazon.com/service-terms/, section 50 "AI Services") the generated audio is the
customer's content, and AWS may use the submitted text to improve the service unless the account opts out
(AWS Organizations AI services opt-out policy).
