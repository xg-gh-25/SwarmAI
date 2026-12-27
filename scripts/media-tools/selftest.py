"""selftest — run every ffmpeg/ffprobe invocation SwarmAI makes against one ffmpeg build.

A missing filter, codec, demuxer or muxer must fail the build, never a person's first video. So this
self-test does not keep its own copy of the product's commands: it imports the product's own code
(the motion-video scripts, voice transcription, core.media_tools) and calls
the functions that run ffmpeg, with SWARM_MEDIA_TOOLS pointing at the build under test, so the
product's resolver hands them exactly these binaries. The only commands written here are the
whisper-transcribe skill's (its INSTRUCTIONS.md is followed by an agent, not run as code; a backend
test checks the two stay the same) and the ones that make the inputs.

    python scripts/media-tools/selftest.py --bin DIR      # DIR holds ffmpeg[.exe] and ffprobe[.exe]
      [--work DIR]      keep the work files there (default: a temporary folder, removed)

It runs on the backend's Python environment (``cd backend && uv sync``): the product scripts it calls
import numpy, Pillow and amazon_transcribe. ``build_ffmpeg.py`` starts it with that interpreter.

Order: every component in REQUIRED is checked first (``-h filter=<name>`` and the like), so a build
without one fails naming it and the product code that needs it; then the cases run in order, each a
real product call on small inputs (320x180, a few seconds). Exit 0 when every case passed, 1 when one
failed (its name, the product function and why, on stderr and in the JSON), 2 on bad use. The last
stdout line is one JSON object.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BACKEND = REPO / "backend"
MV = BACKEND / "skills" / "s_motion-video" / "scripts"
WHISPER_DOC = BACKEND / "skills" / "s_whisper-transcribe" / "INSTRUCTIONS.md"
MP3_FIXTURE = HERE / "fixtures" / "tone-then-silence-24k-mono.mp3"
RUN_TIMEOUT_S = 300

# Every component a product invocation uses -> where. Checked before any case runs, so the failure names
# the component; the cases then prove the combinations work.
REQUIRED: dict[str, dict[str, str]] = {
    "filter": {
        "scale": "s_motion-video render.py encode_args (JPEG full range -> BT.709 limited), defects.py frames, core/artifact_thumbs.py",
        "format": "s_motion-video render.py encode_args, JOIN_CHAIN; defects.py frames",
        "setparams": "s_motion-video render.py SETPARAMS",
        "setpts": "s_motion-video render.py JOIN_CHAIN",
        "fps": "s_motion-video render.py JOIN_CHAIN",
        "settb": "s_motion-video render.py JOIN_CHAIN",
        "trim": "s_motion-video render.py join_split",
        "xfade": "s_motion-video render.py join_split, join_reencode",
        "concat": "s_motion-video render.py join_reencode",
        "select": "s_motion-video review_evidence.py extract, frame.py grab (--frame)",
        "ebur128": "s_motion-video mix.py measure and mix_audio, bgm.py measure_lufs",
        "silencedetect": "s_motion-video mix.py mix_audio, tts.py trim_tail (also calibrate.py's voicings)",
        "aresample": "s_motion-video mix.py bus, graph, limiter_chain",
        "aformat": "s_motion-video mix.py bus, graph",
        "volume": "s_motion-video mix.py bus, graph, limiter_chain",
        "adelay": "s_motion-video mix.py bus",
        "apad": "s_motion-video mix.py bus, graph",
        "amix": "s_motion-video mix.py bus, graph",
        "atrim": "s_motion-video mix.py graph",
        "asplit": "s_motion-video mix.py graph",
        "afade": "s_motion-video mix.py graph (music fade in/out)",
        "sidechaincompress": "s_motion-video mix.py graph (music ducked under the voice)",
        "anull": "s_motion-video mix.py graph",
        "anullsink": "s_motion-video mix.py graph",
        "alimiter": "s_motion-video mix.py limiter_chain",
        "anullsrc": "s_motion-video mix.py mix_audio (a silent film)",
        "testsrc2": "core/media_tools.py check",
        "sine": "core/media_tools.py check",
    },
    "encoder": {
        "libx264": "every H.264 encode: render.py x264_args, core/media_tools.py check",
        "aac": "render.py final, core/media_tools.py check, whisper-transcribe extraction",
        "pcm_s16le": "mix.py mix_audio (mix.wav), voice_transcribe.py convert_audio_to_pcm",
        "bmp": "review_evidence.py extract, frame.py grab, core/artifact_thumbs.py (frames read by Pillow)",
        "rawvideo": "defects.py frames",
        "mjpeg": "this self-test's input (the JPEG frames the renderer pipes in)",
        "opus": "this self-test's input (a WebM/Opus voice recording)",
    },
    "decoder": {
        "h264": "every read of a rendered scene or film",
        "mjpeg": "render.py encode_args (-c:v mjpeg from the renderer's JPEG pipe)",
        "mp3float": "tts.py trim_tail, mix.py voice clips (edge-tts and Polly write MP3)",
        "aac": "voice_transcribe.py (Safari records audio/mp4), whisper-transcribe",
        "opus": "voice_transcribe.py (WebView2 and Chrome record WebM/Opus)",
        "pcm_s16le": "mix.py (WAV sound effects and music), bgm.py",
    },
    "demuxer": {
        "image2pipe": "render.py encode_args (-f image2pipe)",
        "mov": "every read of an MP4",
        "concat": "render.py join_split (-f concat)",
        "wav": "mix.py, bgm.py",
        "mp3": "tts.py, mix.py, whisper-transcribe split",
        "matroska": "voice_transcribe.py (WebM)",
        "lavfi": "core/media_tools.py check, mix.py mix_audio (-f lavfi)",
    },
    "muxer": {
        "mp4": "every rendered scene and film",
        "null": "render.py verify_picture, mix.py measure, bgm.py, tts.py (-f null)",
        "rawvideo": "defects.py frames (-f rawvideo)",
        "image2": "review_evidence.py extract (numbered frames)",
        "wav": "mix.py mix_audio",
        "s16le": "voice_transcribe.py convert_audio_to_pcm (-f s16le)",
        "mp3": "tts.py trim_tail (stream copy), whisper-transcribe split",
        "segment": "whisper-transcribe split (-f segment)",
        "ipod": "whisper-transcribe extraction (.m4a)",
        "webm": "this self-test's input (a WebM/Opus voice recording)",
        "image2pipe": "frame.py grab, core/artifact_thumbs.py (one BMP on a pipe); this self-test's input (the JPEG frame pipe)",
    },
}

# Every product file that runs ffmpeg or ffprobe -> the cases below that run its invocations. A backend
# test (tests/test_media_tools_selftest_coverage.py, in the CI BVT) finds every such file and fails when one is
# missing here.
PRODUCT_FILES: dict[str, tuple[str, ...]] = {
    "backend/core/media_tools.py": ("media-tools-check",),
    "backend/core/artifact_thumbs.py": ("output-picture",),
    "backend/core/voice_transcribe.py": ("voice-webm-opus", "voice-mp4-aac"),
    "backend/skills/s_motion-video/scripts/render.py": ("render-scenes", "join-stream-copy", "join-reencode", "final-mux"),
    "backend/skills/s_motion-video/scripts/mix.py": ("mix", "mix-silent"),
    "backend/skills/s_motion-video/scripts/bgm.py": ("bgm-loudness",),
    "backend/skills/s_motion-video/scripts/tts.py": ("tts-trim",),
    "backend/skills/s_motion-video/scripts/review_evidence.py": ("review-evidence",),
    "backend/skills/s_motion-video/scripts/defects.py": ("defects",),
    "backend/skills/s_motion-video/scripts/frame.py": ("frame",),
    "backend/skills/s_motion-video/scripts/calibrate.py": ("calibrate",),
    "backend/skills/s_whisper-transcribe/INSTRUCTIONS.md": ("whisper-duration", "whisper-split", "whisper-extract"),
}

# The whisper-transcribe skill's commands, as its INSTRUCTIONS.md writes them ("$FFMPEG"/"$FFPROBE" and
# the file names are filled in per run). tests/test_media_tools_selftest_coverage.py checks each is in the document.
WHISPER_COMMANDS = {
    "whisper-duration": '"$FFPROBE" -v quiet -show_entries format=duration -of csv=p=0 "/path/to/file"',
    "whisper-split": '"$FFMPEG" -i input.mp3 -f segment -segment_time 600 -c copy chunk_%03d.mp3',
    "whisper-extract": '"$FFMPEG" -i input.mp4 -vn -ac 1 -c:a aac -b:a 64k /tmp/audio_extract.m4a',
}

FPS = 30
W, H = 320, 180
# the self-test film: S01 fades into S02, S02 cuts to S03 (the join's stream-copy path takes both)
SCENES = [("S01", 1.0, "fade"), ("S02", 1.0, "cut"), ("S03", 0.8, None)]


class SelfTestFailed(Exception):
    """One component is missing or one case failed; str() says which, where the product uses it, and why."""


def _one_line(text: object, limit: int = 400) -> str:
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[-limit:]


def _exe(name: str) -> str:
    return name + ".exe" if os.name == "nt" else name


# ---------------------------------------------------------------- components

_HEADER = {"filter": "Filter", "encoder": "Encoder", "decoder": "Decoder", "muxer": "Muxer", "demuxer": "Demuxer"}


def has_component(ffmpeg: Path, kind: str, name: str) -> bool:
    """Whether *ffmpeg* has this filter / encoder / decoder / muxer / demuxer: ``ffmpeg -h <kind>=<name>``
    prints a block starting ``<Kind> <name>[,<alias>...]`` for one it has (any other answer: it has not)."""
    proc = subprocess.run([str(ffmpeg), "-hide_banner", "-h", f"{kind}={name}"], capture_output=True, text=True,
                          timeout=RUN_TIMEOUT_S)
    for line in (proc.stdout or "").splitlines():
        m = re.match(rf"^{_HEADER[kind]}\s+(\S+)", line)
        if m and name in m.group(1).rstrip(":").split(","):
            return True
    return False


def check_components(ffmpeg: Path) -> int:
    missing = [f"{kind} {name} ({where})" for kind, names in REQUIRED.items() for name, where in names.items()
               if not has_component(ffmpeg, kind, name)]
    if missing:
        raise SelfTestFailed("the build lacks what SwarmAI uses: " + "; ".join(missing))
    return sum(len(v) for v in REQUIRED.values())


# ---------------------------------------------------------------- the product's code

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SelfTestFailed(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except ImportError as exc:
        raise SelfTestFailed(f"{path.relative_to(REPO)} needs {exc.name or exc}: run the self-test with the backend's "
                             "Python (cd backend && uv sync; build_ffmpeg.py finds backend/.venv itself)") from exc
    return mod


class Product:
    """The product modules whose functions run ffmpeg, loaded once with SWARM_MEDIA_TOOLS set."""

    def __init__(self):
        if str(BACKEND) not in sys.path[1:]:
            # sys.path[1:]: the motion-video resolver client (media.py) takes a backend on the import path, never
            # the first entry (the script's own folder)
            sys.path.insert(1, str(BACKEND))
        self.render = _load("mv_render", MV / "render.py")
        self.mix = _load("mv_mix", MV / "mix.py")
        self.tts = _load("mv_tts", MV / "tts.py")
        self.bgm = _load("mv_bgm", MV / "bgm.py")
        self.defects = _load("mv_defects", MV / "defects.py")
        self.review = _load("mv_review_evidence", MV / "review_evidence.py")
        self.frame = _load("mv_frame", MV / "frame.py")
        self.calibrate = _load("mv_calibrate", MV / "calibrate.py")
        from core import artifact_thumbs, media_tools, voice_transcribe   # noqa: E402 — the backend is on the path now
        self.thumbs = artifact_thumbs
        self.media_tools = media_tools
        self.voice = voice_transcribe


# ---------------------------------------------------------------- inputs

def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    kw.setdefault("timeout", RUN_TIMEOUT_S)
    return subprocess.run([str(c) for c in cmd], **kw)


def _must(cmd: list[str], what: str, **kw) -> subprocess.CompletedProcess:
    r = _run(cmd, **kw)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace") if isinstance(r.stderr, bytes) else r.stderr
        raise SelfTestFailed(f"{what}: exit {r.returncode}: {_one_line(err)}")
    return r


def _jpeg_frames(ffmpeg: Path, n: int, offset: int) -> bytes:
    """*n* JPEG frames, full range, one after another, as Chromium's screenshots reach render.py's encoder"""
    r = _must([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
               "-i", f"testsrc2=size={W}x{H}:rate={FPS},trim=start_frame={offset},setpts=PTS-STARTPTS",
               "-frames:v", str(n), "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "image2pipe", "-"],
              "making the JPEG frames")
    return r.stdout


def _write_wav(path: Path, seconds: float, freq: float, rate: int = 48000, channels: int = 2) -> None:
    """a WAV the way bgm.py and sfx.py write theirs (Python's wave module, 16-bit)"""
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            v = int(0.3 * 32767 * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<h", v) * channels
        w.writeframes(bytes(frames))


def _voice_recordings(ffmpeg: Path, work: Path) -> dict[str, Path]:
    """what the desktop app's recorder sends: WebM/Opus (WebView2, Chrome) and MP4/AAC (Safari's WKWebView)"""
    src = ["-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=1.5"]
    webm, m4a = work / "voice.webm", work / "voice.mp4"
    _must([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *src, "-c:a", "opus", "-strict", "-2", "-ac", "2",
           "-b:a", "48k", str(webm)], "making the WebM/Opus recording")
    _must([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *src, "-c:a", "aac", "-b:a", "96k", str(m4a)],
          "making the MP4/AAC recording")
    return {"webm": webm, "mp4": m4a}


# ---------------------------------------------------------------- the cases

class Ctx:
    def __init__(self, ffmpeg: Path, ffprobe: Path, work: Path):
        self.ffmpeg, self.ffprobe, self.work = ffmpeg, ffprobe, work
        self.p: Product | None = None
        self.project = work / "film"
        self.frames = [max(1, int(round(d * FPS))) for _id, d, _t in SCENES]
        self.final: Path | None = None
        self.log: list[str] = []


def case_media_tools_check(c: Ctx) -> str:
    tools = c.p.media_tools.ensure(install=False)
    if tools.source != "override" or Path(tools.ffmpeg).resolve() != c.ffmpeg.resolve():
        raise SelfTestFailed(f"core.media_tools resolved {tools.ffmpeg} ({tools.source}), not the build under test")
    got = c.p.media_tools.check(tools)
    return f"{got['codecs']} {got['pix_fmt']}"


def case_render_scenes(c: Ctx) -> str:
    """render.py's scene encode (encode_args, fed JPEGs on stdin as encode_frames does), with the keyframe at the
    fade length, and the frozen-last-frame tail of a scene that fades out"""
    R = c.p.render
    build = c.project / "build"
    build.mkdir(parents=True)
    sb = {"width": W, "height": H, "fps": FPS, "slug": "selftest",
          "scenes": [{"id": sid, "duration": d, **({"transition": t} if t else {})} for sid, d, t in SCENES]}
    (c.project / "storyboard.json").write_text(json.dumps(sb), encoding="utf-8")
    k = R.fade_frames(FPS)
    offset = 0
    for (sid, _d, transition), n in zip(SCENES, c.frames):
        out = build / f"{sid}.mp4"
        _must(R.encode_args(FPS, str(out), k if n > k else None), f"encode_args {sid}",
              input=_jpeg_frames(c.ffmpeg, n, offset))
        offset += n
        if transition == "fade":
            last = _jpeg_frames(c.ffmpeg, 1, offset - 1)
            _must(R.encode_args(FPS, str(build / f"{sid}.tail.mp4")), f"encode_args {sid} tail", input=last * k)
        if R.probe_frames(str(out)) != n:
            raise SelfTestFailed(f"{sid}: probe_frames says {R.probe_frames(str(out))} frames, expected {n}")
    st = R.probe_stream(str(build / "S01.mp4"))
    if st.get("codec_name") != "h264" or st.get("pix_fmt") != "yuv420p" or st.get("color_space") != "bt709" \
            or not st.get("extradata_hash"):
        raise SelfTestFailed(f"probe_stream of a scene: {st}")
    keys = R.keyframe_times(str(build / "S02.mp4"), FPS)
    if k not in keys:
        raise SelfTestFailed(f"S02 has no keyframe at frame {k} (keyframes {sorted(keys)})")
    return f"{sum(c.frames)} frames in {len(SCENES)} scenes, keyframe at {k}"


def case_join_stream_copy(c: Ctx) -> str:
    """render.py join(): the stream-copy join (fade segment encoded with xfade, the rest concatenated with -c copy)
    and its verify_picture check; a fall back to the full re-encode fails this case"""
    lines: list[str] = []
    out = c.p.render.join(str(c.project), log=lines.append)
    said = " | ".join(lines)
    if "full re-encode" in said or "via concat" not in said:
        raise SelfTestFailed(f"join did not take the stream-copy path: {said}")
    total = sum(c.frames)
    if c.p.render.probe_frames(out) != total:
        raise SelfTestFailed(f"picture.mp4 has {c.p.render.probe_frames(out)} frames, expected {total}")
    return said.split(" via ", 1)[-1][:120]


def case_join_reencode(c: Ctx) -> str:
    """render.py join_reencode(): the fallback join, every frame through concat + xfade in one graph"""
    R = c.p.render
    build = c.project / "build"
    clips = [(str(build / f"{sid}.mp4"), str(build / f"{sid}.tail.mp4") if t == "fade" else None)
             for sid, _d, t in SCENES]
    out = c.work / "reencode.mp4"
    R.join_reencode(clips, c.frames, FPS, str(out))
    ref = R.probe_stream(clips[0][0])
    problem = R.verify_picture(str(out), sum(c.frames), FPS, ref)
    if problem:
        raise SelfTestFailed(f"the re-encoded join fails verify_picture: {problem}")
    return f"{R.probe_frames(str(out))} frames"


def case_mix(c: Ctx) -> str:
    """mix.py mix_audio(): voice (MP3, as tts.py writes it) and a sound effect on their buses, music looped, faded
    and ducked under the voice, measured with ebur128 + silencedetect, limited, written as 48 kHz WAV"""
    M = c.p.mix
    audio = c.project / "audio"
    audio.mkdir(exist_ok=True)
    voice = audio / "S01.mp3"
    shutil.copyfile(MP3_FIXTURE, voice)
    sfx = audio / "click.wav"
    bgm = audio / "bgm.wav"
    _write_wav(sfx, 0.2, 2000)
    _write_wav(bgm, 1.5, 220)
    total = sum(c.frames) / FPS
    out = c.project / "build" / "mix.wav"
    rep = M.mix_audio(str(out), total, [(str(voice), 0.3)], [(str(sfx), 1.2, 0.22)], str(bgm), 0.32)
    got = M.probe_seconds(str(out))
    if abs(got - total) > 1.0 / FPS:
        raise SelfTestFailed(f"mix.wav is {got:.3f}s, the film {total:.3f}s")
    if rep.get("pass1_lufs") is None:
        raise SelfTestFailed(f"ebur128 gave no loudness: {rep}")
    return f"{got:.2f}s, pass 1 {rep['pass1_lufs']} LUFS, gain {rep.get('gain_db')} dB"


def case_mix_silent(c: Ctx) -> str:
    """mix.py mix_audio() for a film with no sound at all (anullsrc)"""
    out = c.work / "silent.wav"
    c.p.mix.mix_audio(str(out), 1.0, [], [], None, 0.32)
    return f"{c.p.mix.probe_seconds(str(out)):.2f}s"


def case_final_mux(c: Ctx) -> str:
    """render.py final(): picture stream-copied, mix.wav to AAC 192k, +faststart"""
    out = c.p.render.final(str(c.project), log=c.log.append)
    c.final = Path(out)
    streams = json.loads(_must([c.ffprobe, "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", out],
                               "probing the final film", text=True).stdout)["streams"]
    if sorted(s["codec_name"] for s in streams) != ["aac", "h264"]:
        raise SelfTestFailed(f"the final film holds {streams}")
    return Path(out).name


def case_review_evidence(c: Ctx) -> str:
    """review_evidence.py evidence(): frames picked with select, written as images, read by Pillow"""
    starts, acc = [], 0
    for (sid, _d, _t), n in zip(SCENES, c.frames):
        starts.append((sid, acc, n))
        acc += n
    out = c.work / "review"
    got = c.p.review.evidence(str(c.final), starts, FPS, str(out))
    if got["missing_frames"] or len(got["sheets"]) != len(SCENES) or len(got["fulls"]) != len(SCENES) \
            or not got["strip"] or len(got["seams"]) != len(SCENES) - 1:
        raise SelfTestFailed(f"evidence wrote {got}")
    return f"{len(got['sheets'])} sheets, {len(got['seams'])} seams"


def case_frame(c: Ctx) -> str:
    """frame.py grab(): one frame by time (fast seek) and by number (select), one BMP on a pipe, written by Pillow
    as PNG, JPEG and BMP; a frame past the end is a FrameError"""
    from PIL import Image
    F = c.p.frame
    total = sum(c.frames)
    out = c.work / "frames"
    asked = [(out / "at-1.2.png", {"at": 1.2}, "PNG"), (out / f"f{total - 1}.jpg", {"frame": total - 1}, "JPEG"),
             (out / "f0.bmp", {"frame": 0}, "BMP")]
    for path, where, fmt in asked:
        size = F.grab(str(c.final), str(path), **where)
        with Image.open(path) as im:
            if size != (W, H) or im.size != (W, H) or im.format != fmt:
                raise SelfTestFailed(f"grab {where} wrote {path.name} as {im.format} {im.size} (said {size}), "
                                     f"expected {fmt} {W}x{H}")
    try:
        F.grab(str(c.final), str(out / "past.png"), frame=total)
    except F.FrameError:
        pass
    else:
        raise SelfTestFailed(f"grab of frame {total} of a {total}-frame film wrote an image")
    return f"{len(asked)} stills ({', '.join(fmt for _p, _w, fmt in asked)})"


def case_output_picture(c: Ctx) -> str:
    """artifact_thumbs.py video_frame(): one BMP on a pipe; the film is shorter than the time asked for first"""
    import io
    from PIL import Image
    tools = c.p.media_tools.ensure(install=False)
    with Image.open(io.BytesIO(c.p.thumbs.video_frame(tools, c.final))) as im:
        if im.format != "BMP" or im.size != (W, H):
            raise SelfTestFailed(f"video_frame gave {im.format} {im.size}, expected BMP {W}x{H}")
    return "one frame"


def case_defects(c: Ctx) -> str:
    """defects.py analyze() (frames(): scaled grey raw video on a pipe) and probe_fps()"""
    D = c.p.defects
    f = D.frames(str(c.final))
    if len(f) != sum(c.frames):
        raise SelfTestFailed(f"defects.frames read {len(f)} frames, expected {sum(c.frames)}")
    fps = D.probe_fps(str(c.final))
    if fps is None or abs(fps - FPS) > 0.01:
        raise SelfTestFailed(f"defects.probe_fps read {fps}")
    scenes, acc = [], 0
    for (sid, _d, _t), n in zip(SCENES, c.frames):
        scenes.append((sid, acc, n))
        acc += n
    got = D.analyze(str(c.final), FPS, scenes)
    if got["film"]["frames"] != sum(c.frames) or set(got["scenes"]) != {sid for sid, _d, _t in SCENES}:
        raise SelfTestFailed(f"defects.analyze read {got['film']['frames']} frames, scenes {sorted(got['scenes'])}")
    return f"{len(f)} frames at {fps:g} fps"


def case_bgm_loudness(c: Ctx) -> str:
    """bgm.py measure_lufs() (ebur128) on a WAV"""
    wav = c.work / "bgm-measure.wav"
    _write_wav(wav, 2.0, 220)
    lufs = c.p.bgm.measure_lufs(str(wav))
    if lufs is None:
        raise SelfTestFailed("bgm.measure_lufs read no loudness")
    return f"{lufs} LUFS"


def case_tts_trim(c: Ctx) -> str:
    """tts.py trim_tail(): silencedetect on an MP3 voice clip, ffprobe for its length, then a stream-copy cut"""
    T = c.p.tts
    mp3 = c.work / "S09.mp3"
    shutil.copyfile(MP3_FIXTURE, mp3)
    before = T.probe_seconds(str(mp3))
    removed = T.trim_tail(str(mp3))
    after = T.probe_seconds(str(mp3))
    if not removed or after >= before - 0.3:
        raise SelfTestFailed(f"trim_tail removed {removed}s ({before:.2f}s -> {after:.2f}s); the fixture ends in 1 s of "
                             "silence")
    return f"{before:.2f}s -> {after:.2f}s"


def case_calibrate(c: Ctx) -> str:
    """calibrate.py: its tool checks resolve the build, and voice_all() measures each voicing as tts.py does (tail
    trim with silencedetect, length with ffprobe); only edge-tts's synthesis is a stand-in that writes the MP3 fixture"""
    C = c.p.calibrate
    T = C.tts                                   # the tts module calibrate.py imported, whose functions it calls
    for name, want in (("ffmpeg", c.ffmpeg), ("ffprobe", c.ffprobe)):
        if Path(T.tool(name)).resolve() != want:
            raise SelfTestFailed(f"calibrate.py's tts.tool({name!r}) resolved {T.tool(name)}, not the build under test")

    folders = set()

    async def synth(text, voice, rate, mp3, boundary):          # the network step: no ffmpeg in it
        folders.add(Path(mp3).parent)
        shutil.copyfile(MP3_FIXTURE, mp3)
        return [{"type": boundary, "text": text, "start": 0.1, "end": 1.0}]
    real = T.synth
    T.synth = synth
    try:
        got = asyncio.run(C.voice_all(["one", "two"], "edge", "en-US-AriaNeural", "+0%", "en-US"))
    finally:
        T.synth = real
    full = T.probe_seconds(str(MP3_FIXTURE))
    if len(got) != 2 or any(not (0.3 < s < full - 0.3) or first != 0.1 for s, first in got):
        raise SelfTestFailed(f"voice_all measured {got} from a {full:.2f}s fixture ending in 1 s of silence")
    if [f for f in folders if f.exists()]:
        raise SelfTestFailed(f"voice_all left its voicings in {sorted(map(str, folders))}")
    return f"{full:.2f}s -> {got[0][0]:.2f}s per voicing"


def _voice(c: Ctx, kind: str) -> str:
    rec = _voice_recordings(c.ffmpeg, c.work)[kind]
    try:
        pcm = asyncio.run(c.p.voice.convert_audio_to_pcm(rec.read_bytes()))
    except RuntimeError as exc:
        raise SelfTestFailed(f"convert_audio_to_pcm: {exc}") from exc
    seconds = len(pcm) / (2 * c.p.voice.SAMPLE_RATE * c.p.voice.CHANNELS)
    if abs(seconds - 1.5) > 0.1:
        raise SelfTestFailed(f"convert_audio_to_pcm gave {seconds:.2f}s of PCM from 1.5 s of {kind}")
    return f"{seconds:.2f}s of 16 kHz PCM"


def case_voice_webm(c: Ctx) -> str:
    """voice_transcribe.py convert_audio_to_pcm() on WebM/Opus"""
    return _voice(c, "webm")


def case_voice_mp4(c: Ctx) -> str:
    """voice_transcribe.py convert_audio_to_pcm() on MP4/AAC"""
    return _voice(c, "mp4")


def _whisper(c: Ctx, name: str, args: dict[str, str]) -> subprocess.CompletedProcess:
    """the skill's command *name* with "$FFMPEG"/"$FFPROBE" set to the build and each word in *args* replaced
    (the document's example file names, and the chunk length)"""
    tool = {"$FFMPEG": str(c.ffmpeg), "$FFPROBE": str(c.ffprobe)}
    argv = [tool.get(a, args.get(a, a)) for a in shlex.split(WHISPER_COMMANDS[name])]
    return _must(argv, f"whisper-transcribe {name}", text=True, cwd=str(c.work))


def case_whisper_duration(c: Ctx) -> str:
    """whisper-transcribe's duration check (ffprobe format=duration)"""
    r = _whisper(c, "whisper-duration", {"/path/to/file": str(c.final)})
    return f"{float(r.stdout.strip()):.2f}s"


def case_whisper_split(c: Ctx) -> str:
    """whisper-transcribe's split of a long MP3 (segment muxer, stream copy)"""
    split = c.work / "split"
    split.mkdir()
    long_mp3 = split / "input.mp3"
    shutil.copyfile(MP3_FIXTURE, long_mp3)
    _whisper(c, "whisper-split", {"input.mp3": str(long_mp3), "chunk_%03d.mp3": str(split / "chunk_%03d.mp3"),
                                  "600": "1"})       # 1 s chunks of the 2.2 s fixture instead of 10 minutes
    chunks = sorted(split.glob("chunk_*.mp3"))
    if len(chunks) < 2:
        raise SelfTestFailed(f"the segment split wrote {len(chunks)} chunk(s) from a 2.2 s file cut every 1 s")
    return f"{len(chunks)} chunks"


def case_whisper_extract(c: Ctx) -> str:
    """whisper-transcribe's audio extraction from a video (AAC .m4a)"""
    out = c.work / "audio_extract.m4a"
    _whisper(c, "whisper-extract", {"input.mp4": str(c.final), "/tmp/audio_extract.m4a": str(out)})
    streams = json.loads(_must([c.ffprobe, "-v", "error", "-show_entries", "stream=codec_name,channels", "-of",
                                "json", str(out)], "probing the extracted audio", text=True).stdout)["streams"]
    if [(s.get("codec_name"), s.get("channels")) for s in streams] != [("aac", 1)]:
        raise SelfTestFailed(f"the extracted audio holds {streams}")
    return out.name


CASES = [
    ("media-tools-check", case_media_tools_check),
    ("render-scenes", case_render_scenes),
    ("join-stream-copy", case_join_stream_copy),
    ("join-reencode", case_join_reencode),
    ("mix", case_mix),
    ("mix-silent", case_mix_silent),
    ("final-mux", case_final_mux),
    ("review-evidence", case_review_evidence),
    ("frame", case_frame),
    ("output-picture", case_output_picture),
    ("defects", case_defects),
    ("bgm-loudness", case_bgm_loudness),
    ("tts-trim", case_tts_trim),
    ("calibrate", case_calibrate),
    ("voice-webm-opus", case_voice_webm),
    ("voice-mp4-aac", case_voice_mp4),
    ("whisper-duration", case_whisper_duration),
    ("whisper-split", case_whisper_split),
    ("whisper-extract", case_whisper_extract),
]


def run(bin_dir: Path, work: Path | None = None, log=lambda msg: print(msg, file=sys.stderr, flush=True)) -> dict:
    """Every component check, then every case, against ``bin_dir/ffmpeg[.exe]`` and ``ffprobe[.exe]``.
    Raises ``SelfTestFailed`` at the first failure; returns {"components": n, "cases": [{name, detail, s}]}."""
    ffmpeg, ffprobe = (bin_dir / _exe("ffmpeg")).resolve(), (bin_dir / _exe("ffprobe")).resolve()
    for p in (ffmpeg, ffprobe):
        if not p.is_file():
            raise SelfTestFailed(f"no {p.name} in {bin_dir}")
    n = check_components(ffmpeg)
    log(f"selftest: {n} components present")
    own = work is None
    work = Path(tempfile.mkdtemp(prefix="ffmpeg-selftest-")) if own else work
    work.mkdir(parents=True, exist_ok=True)
    saved = {k: os.environ.get(k) for k in ("SWARM_MEDIA_TOOLS", "SWARM_DATA_DIR")}
    os.environ["SWARM_MEDIA_TOOLS"] = str(ffmpeg.parent)      # the product's resolver hands out this build only
    os.environ["SWARM_DATA_DIR"] = str(work / "data")
    done = []
    try:
        c = Ctx(ffmpeg, ffprobe, work)
        c.p = Product()
        for name, fn in CASES:
            t0 = time.monotonic()
            try:
                detail = fn(c)
            except SelfTestFailed as exc:
                raise SelfTestFailed(f"{name} ({(fn.__doc__ or '').strip().splitlines()[0] if fn.__doc__ else name}): "
                                     f"{exc}") from exc
            except Exception as exc:                       # noqa: BLE001 — a product function's own error is a failure
                raise SelfTestFailed(f"{name}: {type(exc).__name__}: {_one_line(exc)}") from exc
            dt = round(time.monotonic() - t0, 2)
            done.append({"name": name, "detail": detail, "s": dt})
            log(f"selftest: {name} ok ({dt}s): {detail}")
        return {"components": n, "cases": done}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if own:
            shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="selftest.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--bin", required=True, help="the folder holding ffmpeg and ffprobe")
    ap.add_argument("--work", help="keep the work files in this folder")
    a = ap.parse_args(argv)
    try:
        result = run(Path(a.bin), Path(a.work) if a.work else None)
    except SelfTestFailed as exc:
        print(f"selftest: FAILED: {exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **result}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
