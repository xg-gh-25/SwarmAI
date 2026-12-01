"""A still from a video with SwarmAI's ffmpeg, which has no PNG encoder: scripts/frame.py writes PNG, JPEG or BMP
(ffmpeg writes a BMP to a pipe, PIL the rest), and no doc of the skill asks that ffmpeg for a .png.
The frame tests need SwarmAI's media tools already installed (conftest.py; they never install them).
Run: python3 -m pytest tests/test_frame_grab.py -q   (from the skill directory)"""
import os
import re
import subprocess
import sys

import pytest

from mv_fixtures import MEDIA_WHY, SKILL, ff  # noqa: F401  (also puts scripts/ on sys.path)
import frame  # noqa: E402

FPS = 10


@pytest.fixture
def ramp(tmp_path):
    """a 2 s grey ramp, 64x48 at 10 fps, lossless: frame n has luma 10 n (limited range: grey level luma_rgb(n))"""
    if MEDIA_WHY is not None:
        pytest.skip(f"SwarmAI's media tools: {MEDIA_WHY}")
    out = str(tmp_path / "ramp.mp4")
    subprocess.run([ff("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    f"color=black:s=64x48:r={FPS}:d=2,format=yuv444p,geq=lum='N*10':cb=128:cr=128",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", out], check=True)
    return out


def luma_rgb(n):
    """the full-range grey of frame n's limited-range luma 10 n"""
    return (10 * n - 16) * 255 / 219


def grey(path):
    from PIL import Image, ImageStat
    im = Image.open(path)
    return im.format, im.size, ImageStat.Stat(im.convert("L")).mean[0]


def run(*args):
    return subprocess.run([sys.executable, os.path.join(SKILL, "scripts", "frame.py"), *args],
                          capture_output=True, text=True, timeout=120)


def test_the_build_has_no_png_encoder(ramp, tmp_path):
    """why frame.py exists: SwarmAI's ffmpeg refuses a .png (if a later build gains one, this says so)"""
    r = subprocess.run([ff("ffmpeg"), "-v", "error", "-i", ramp, "-frames:v", "1", str(tmp_path / "x.png")],
                       capture_output=True, text=True)
    if r.returncode == 0:
        pytest.skip("this ffmpeg encodes PNG; frame.py still works, the docs' warning is only for SwarmAI's build")
    assert "Encoder not found" in r.stderr or "encoder" in r.stderr.lower()


def test_frame_py_writes_png_jpg_bmp(ramp, tmp_path):
    for ext, fmt in ((".png", "PNG"), (".jpg", "JPEG"), (".bmp", "BMP")):
        out = str(tmp_path / f"f7{ext}")
        r = run("--video", ramp, "--frame", "7", "--out", out)
        assert r.returncode == 0, r.stderr
        got_fmt, size, mean = grey(out)
        assert (got_fmt, size) == (fmt, (64, 48)), out
        assert abs(mean - luma_rgb(7)) <= 3, (ext, mean)
    for at, n in (("1.2", 12), ("1.25", 13)):                     # the first frame starting at or after --at
        out = str(tmp_path / f"t{at}.png")
        r = run("--video", ramp, "--at", at, "--out", out)
        assert r.returncode == 0 and "wrote" in r.stdout, r.stderr
        assert abs(grey(out)[2] - luma_rgb(n)) <= 3, (at, grey(out))
    assert not any(n.endswith(".part") for n in os.listdir(tmp_path))


def test_frame_py_errors(ramp, tmp_path):
    r = run("--video", ramp, "--frame", "500", "--out", str(tmp_path / "late.png"))
    assert r.returncode == 1 and "no frame" in r.stderr and not os.path.exists(tmp_path / "late.png")
    r = run("--video", ramp, "--at", "0", "--out", str(tmp_path / "x.webp"))
    assert r.returncode == 2 and ".png" in r.stderr
    r = run("--video", str(tmp_path / "none.mp4"), "--at", "0", "--out", str(tmp_path / "x.png"))
    assert r.returncode == 2 and "no video" in r.stderr
    with pytest.raises(ValueError):
        frame.grab(ramp, str(tmp_path / "x.gif"), at=0)


DOC_EXT = (".md", ".py", ".html", ".json", ".mjs", ".js")


def doc_lines():
    """(file, line number, line) of every text file of the skill except the tests"""
    for root, dirs, files in os.walk(SKILL):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__", "fonts")]
        for name in files:
            if name.endswith(DOC_EXT) and name != "gsap.min.js":
                rel = os.path.relpath(os.path.join(root, name), SKILL)
                for i, line in enumerate(open(os.path.join(root, name), encoding="utf-8"), 1):
                    yield rel, i, line


def test_no_doc_asks_ffmpeg_for_png():
    """a line that runs ffmpeg writes a format the build encodes (or leaves the still to frame.py); and SKILL.md
    says how to grab a still and why"""
    bad = [f"{rel}:{i}: {line.strip()}" for rel, i, line in doc_lines()
           if re.search(r"ffmpeg", line, re.I) and re.search(r"\S\.png\b", line, re.I)
           and re.search(r"\s-(?:i|vf|frames:v|ss|f|c:v|vcodec)\s", line)]
    assert not bad, "ffmpeg asked for a PNG (it has no PNG encoder; use scripts/frame.py or .bmp/.jpg):\n" + "\n".join(bad)
    skill = open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8").read()
    assert "scripts/frame.py" in skill and "no PNG encoder" in skill
    assert "frame.py" in open(os.path.join(SKILL, "references", "stylegen.md"), encoding="utf-8").read()
