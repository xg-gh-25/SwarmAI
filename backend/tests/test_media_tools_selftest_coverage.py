"""scripts/media-tools/selftest.py covers the product: every product file that runs ffmpeg or ffprobe has
self-test cases, and the commands it writes out itself are the skill document's.

Repo files only (no ffmpeg build, no network, no file written), so these run in the CI BVT: a new ffmpeg call
without a self-test case fails at push, not on a person's first video with SwarmAI's FFmpeg + x264 build. The
self-test's own behaviour (fixture programs, a local server) is tested in test_media_tools_build.py.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
SELFTEST = REPO / "scripts" / "media-tools" / "selftest.py"


def _load_selftest():
    spec = importlib.util.spec_from_file_location("media_tools_selftest", SELFTEST)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load_selftest()


RUNS_FFMPEG = re.compile(r'''tool\(\s*["']ff(mpeg|probe)["']|\bffmpeg\(\)|ffprobe_path\(\)|tools\.ffmpeg|'''
                         r'''\.ffmpeg\b\)|str\(ffmpeg\)|"\$FF(MPEG|PROBE)"''')


def test_selftest_covers_every_file_that_runs_ffmpeg():
    """every product file that runs ffmpeg or ffprobe has self-test cases, and every case exists"""
    found = set()
    for path in sorted(BACKEND.rglob("*")):
        if path.suffix not in (".py", ".md", ".sh", ".mjs") or not path.is_file():
            continue
        rel = path.relative_to(BACKEND).parts
        if rel[0] in (".venv", "node_modules", "build", "dist") or "tests" in rel or "node_modules" in rel:
            continue
        if RUNS_FFMPEG.search(path.read_text(encoding="utf-8", errors="replace")):
            found.add(path.relative_to(REPO).as_posix())
    assert found == set(S.PRODUCT_FILES), (sorted(found - set(S.PRODUCT_FILES)), sorted(set(S.PRODUCT_FILES) - found))
    names = [n for n, _ in S.CASES]
    assert len(names) == len(set(names))
    for path, cases in S.PRODUCT_FILES.items():
        assert cases and set(cases) <= set(names), path


def test_whisper_commands_are_the_skill_documents():
    """the self-test runs the whisper-transcribe commands exactly as its INSTRUCTIONS.md writes them, and the
    document asks for nothing outside FFmpeg + x264 (no MP3 encoder)"""
    doc = S.WHISPER_DOC.read_text(encoding="utf-8")
    for name, cmd in S.WHISPER_COMMANDS.items():
        assert cmd in doc, name
    assert "libmp3lame" not in doc
    mp3 = S.MP3_FIXTURE.read_bytes()
    assert len(mp3) < 20_000 and (mp3[:3] == b"ID3" or mp3[0] == 0xFF)


def test_review_frames_need_no_zlib():
    """review_evidence.py extracts frames in a format FFmpeg writes without zlib (no PNG in an FFmpeg + x264 build)"""
    text = (BACKEND / "skills" / "s_motion-video" / "scripts" / "review_evidence.py").read_text(encoding="utf-8")
    assert '"%05d.bmp"' in text and ".png" not in text


def test_frame_stills_need_no_png_encoder():
    """frame.py asks ffmpeg for one BMP on a pipe and leaves PNG and JPEG to Pillow (SwarmAI's FFmpeg + x264 build
    has no PNG encoder)"""
    text = (BACKEND / "skills" / "s_motion-video" / "scripts" / "frame.py").read_text(encoding="utf-8")
    assert '"-f", "image2pipe", "-c:v", "bmp", "-"' in text
    assert re.findall(r'"-c:v",\s*"(\w+)"', text) == ["bmp"]       # the one encoder frame.py asks ffmpeg for
