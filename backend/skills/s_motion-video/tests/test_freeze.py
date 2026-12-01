"""The freeze check and the film layer's default push agree on what a viewer sees as motion.

defects.py measures motion as a viewer perceives it (how far edges move per second, as a share of the frame width,
from block optical flow: independent of the picture's contrast and resolution) and calls a stretch frozen when nothing
moves as fast as PERCEIVED_SPEED; the default push (film.json "push": true) moves content at the style margins faster
than that in every scene up to the 12 s cap. A scene built from templates/scene.html is rendered in the pinned browser
with the default push, with the push off and with a push too slow to see.
Run: python3 -m pytest tests/test_freeze.py -q   (from the skill directory). The video tests need SwarmAI's media tools
and the browser tests its pinned browser runtime; they skip without them (MV_REQUIRE_BROWSER=1: fail instead)."""
import json
import math
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from mv_fixtures import MEDIA_WHY, SKILL, ff, need_browser, save_sb, scene, storyboard, write_cues, write_voice

import defects as D  # noqa: E402  (mv_fixtures puts scripts/ on the path)
import film  # noqa: E402
import render  # noqa: E402

FPS = 30
needs_ffmpeg = pytest.mark.skipif(MEDIA_WHY is not None, reason=f"SwarmAI's media tools: {MEDIA_WHY}")


def moving_pattern(speed_pct, amplitude, w=D.W, h=D.H, secs=4.0, fps=FPS, start=0.0, shift_at=None):
    """a band-limited texture translating right at speed_pct % of the frame width per second, at a given contrast
    (shift_at(t) -> px at 192 wide: any other motion)"""
    x = np.arange(w)[None, :] / w * D.W
    y = np.arange(h)[:, None] / h * D.H
    out = []
    for i in range(int(secs * fps)):
        shift = start + (shift_at(i / fps) if shift_at else speed_pct / 100 * D.W * i / fps)
        img = 128 + amplitude * np.sin(2 * np.pi * (x - shift) / 9.0) * np.cos(2 * np.pi * (y + 0.3 * x) / 13.0)
        out.append(img)
    return np.stack(out)


def as_frames(a):
    return np.round(a).astype(np.int16)


def test_freeze_measure_is_independent_of_contrast_and_resolution(tmp_path):
    """the same motion reads the same speed at full and at a tenth of the contrast (a per-frame difference reads ten
    times less), and as a share of the frame width it does not depend on the video's resolution"""
    for amp in (60.0, 6.0):
        speed, _, _ = D.perceived_motion(as_frames(moving_pattern(0.3, amp)), FPS, 1.0)
        assert np.median(speed) == pytest.approx(0.3, rel=0.2), amp
        assert D.still(as_frames(moving_pattern(0.3, amp)), FPS) == []
    if MEDIA_WHY is None:
        speeds = []
        for w, h in ((640, 360), (1280, 720)):
            video = encode(tmp_path / f"m{w}.mp4", moving_pattern(0.3, 60.0, w=w, h=h), w, h)
            speed, _, _ = D.perceived_motion(D.frames(str(video)), FPS, 1.0)
            speeds.append(float(np.median(speed)))
        assert speeds[0] == pytest.approx(0.3, rel=0.25) and speeds[1] == pytest.approx(speeds[0], rel=0.15), speeds


def encode(path, frames, w, h):
    p = subprocess.run([ff("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                        "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(path)],
                       input=np.clip(frames, 0, 255).astype(np.uint8).tobytes(), capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-500:]
    return path


def test_motion_below_perceived_speed_is_frozen():
    """no motion, and motion slower than PERCEIVED_SPEED, are frozen; a motion that comes back within one lag is not"""
    still = as_frames(moving_pattern(0.0, 60.0))
    assert D.still(still, FPS) == [{"from": 0.0, "to": 4.0}]
    slow = as_frames(moving_pattern(D.PERCEIVED_SPEED * 0.4, 60.0))
    assert D.still(slow, FPS) == [{"from": 0.0, "to": 4.0}]
    seen = as_frames(moving_pattern(D.PERCEIVED_SPEED * 2, 60.0))
    assert D.still(seen, FPS) == []
    # a frozen stretch between two moves is found at its own edges, not shortened by the measuring lag
    a = moving_pattern(0.5, 60.0, secs=1.0)
    hold = np.repeat(a[-1:], 3 * FPS, axis=0)
    c = moving_pattern(0.5, 60.0, secs=1.0, start=0.5 / 100 * D.W * (FPS - 1) / FPS)
    runs = D.still(as_frames(np.concatenate([a, hold, c])), FPS)
    # (within a quarter second: the last moments of a move, averaged over a lag, read slower than a viewer sees)
    assert len(runs) == 1 and runs[0]["from"] == pytest.approx(1.0, abs=0.25) and runs[0]["to"] == pytest.approx(4.0, abs=0.25)
    # a breathing drift with a 1 s period looks the same 1 s apart; the other lag sees it move
    breathe = moving_pattern(0, 60.0, shift_at=lambda t: 1.5 * math.sin(2 * math.pi * t))
    assert D.still(as_frames(breathe), FPS) == []


def layer_constants():
    js = open(os.path.join(SKILL, "runtime", "film-layer.js"), encoding="utf-8").read()
    m = re.search(r"var PUSH_RATE = Math\.log\(([\d.]+)\) / ([\d.]+);", js)
    cap = float(re.search(r"var PUSH_MAX = ([\d.]+)", js).group(1))
    return math.log(float(m.group(1))) / float(m.group(2)), cap


def test_default_push_is_faster_than_the_freeze_threshold_for_every_scene_length():
    """content at the template's margin (120u, origin 50 %: 43.75 % of the frame width from the push origin) moves at
    least PERCEIVED_SPEED under the default push in every scene from 2 s to the 12 s scene cap"""
    rate, cap = layer_constants()
    assert cap == film.PUSH_MAX and film.DEFAULTS["push"] is True
    assert json.load(open(os.path.join(SKILL, "templates", "film.json"), encoding="utf-8"))["push"] is True
    margin = (960 - 120) / 1920
    for tenth in range(20, 121):
        t = tenth / 10
        end = min(cap, math.exp(rate * t))                    # film-layer.js: Math.min(PUSH_MAX, exp(PUSH_RATE * T))
        speed = margin * math.log(end) / t * 100
        assert speed >= D.PERCEIVED_SPEED * 1.15, (t, speed)
    # an end scale, the old default, slows down as the scene gets longer
    assert margin * math.log(1.03) / 12 * 100 < D.PERCEIVED_SPEED


NARRATION = "Cloud bill down forty percent: rightsizing, spot capacity, storage tiers, in one quarter."
CUES = [{"id": "title", "at": "Cloud bill", "show": "Cloud bill -40%"}, {"id": "rightsizing", "at": "rightsizing"},
        {"id": "spot", "at": "spot capacity"}, {"id": "storage", "at": "storage tiers"},
        {"id": "stat", "at": "one quarter", "show": "90 days"}]


SETUP = 'FL.setup(tl, { origin: "50% 45%" });'


def push_only_page():
    """templates/scene.html with every tween of its own taken out: everything is on screen from frame 0, and the only
    motion is what FL.setup adds (the film layer's camera push)"""
    html = open(os.path.join(SKILL, "templates", "scene.html"), encoding="utf-8").read()
    head, rest = html.split(SETUP, 1)
    page = head + SETUP + "\n  " + rest[rest.index("MV.register(tl);"):]
    assert "tl.fromTo" not in page and "FL.at" not in page and page.count("FL.setup(") == 1
    return page


def template_scene(tmp_path, name, seconds, film_json=None, page=None):
    """templates/scene.html as the one scene of a 1920x1080 exec-brief film: its reveals land in the first 5 s, the
    rest of the scene is held by the camera push alone (page: another page to render instead)"""
    p = str(tmp_path / name)
    os.makedirs(os.path.join(p, "scenes"))
    shutil.copy(os.path.join(SKILL, "templates", "scene.html"), os.path.join(p, "scenes", "S01.html"))
    if page is not None:
        open(os.path.join(p, "scenes", "S01.html"), "w", encoding="utf-8").write(page)
    open(os.path.join(p, "scenes", "shared.css"), "w").write("")
    sb = storyboard([scene("S01", "Cloud bill", NARRATION, seconds)], fps=FPS, width=1920, height=1080)
    sb["scenes"][0]["cues"] = CUES
    save_sb(p, sb)
    write_voice(p, "S01", re.sub(r"[,:.]", "", NARRATION))
    write_cues(p, sb["scenes"][0])
    if film_json is not None:
        json.dump(film_json, open(os.path.join(p, "film.json"), "w"))
    assert film.main(["--project", p]) == 0
    assert render.main(["--project", p]) == 0
    assert render.main(["--project", p, "--join"]) == 0
    D.main(["--project", p])
    return json.load(open(os.path.join(p, "review", "defects.json"), encoding="utf-8"))["scenes"]["S01"]


def test_browser_template_scene_with_default_push_is_not_frozen(tmp_path):
    """the default push holds a template scene at the 12 s cap, the longest a default push gets slowest; with the
    push off, or a push too slow to see, the same picture is reported frozen after its last reveal"""
    need_browser()
    assert template_scene(tmp_path, "default", 12.0)["still"] == []
    for name, cfg in (("off", {"push": False}), ("slow", {"push": 1.005})):
        runs = template_scene(tmp_path, name, 12.0, cfg)["still"]
        assert len(runs) == 1 and runs[0]["from"] < 6.0 and runs[0]["to"] == pytest.approx(12.0, abs=0.25), (name, runs)


def test_browser_default_push_alone_is_not_frozen(tmp_path):
    """the template scene with no motion of its own, only the default push (no film.json: the layer's defaults, push
    on, no plate drift), at the 12 s cap where the default push is slowest: defects.py finds no freeze; with the push
    off the same picture is frozen from its first frame to its last"""
    need_browser()
    page = push_only_page()
    assert template_scene(tmp_path, "push", 12.0, page=page)["still"] == []
    runs = template_scene(tmp_path, "nopush", 12.0, {"push": False}, page=page)["still"]
    assert len(runs) == 1 and runs[0]["from"] == pytest.approx(0.0, abs=0.1) and \
        runs[0]["to"] == pytest.approx(12.0, abs=0.25), runs
