"""The safe-area check and the film layer's camera push agree: check.py measures text with the camera at rest (the
push is a whole-frame camera move, not layout), the probe leaves the rendered frames alone, and the push is capped
at 1.05 (film.py for film.json, the layer for a scene's own option).
Run: python3 -m pytest tests/test_camera_safe_area.py -q   (from the skill directory). The browser tests need
SwarmAI's pinned browser runtime (conftest.py; MV_REQUIRE_BROWSER=1 turns a missing one into a failure)."""
import asyncio
import json
import os
import re
import shutil

import pytest

from mv_fixtures import SKILL, save_sb, scene, storyboard, write_cues, write_voice

import check  # noqa: E402
import film  # noqa: E402
import render as R  # noqa: E402

NARRATION = "Cloud bill down forty percent: rightsizing, spot capacity, storage tiers, in one quarter."
CUES = [{"id": "title", "at": "Cloud bill", "show": "Cloud bill -40%"}, {"id": "rightsizing", "at": "rightsizing"},
        {"id": "spot", "at": "spot capacity"}, {"id": "storage", "at": "storage tiers"},
        {"id": "stat", "at": "one quarter", "show": "90 days"}]


def template_project(tmp_path, edit=None, film_json=None):
    """templates/scene.html as S01 of a 1920x1080 exec-brief film with the default push (true: 1.03 over 6 s, 1.035 at
    this 7 s scene's end); `edit` changes the
    page text first"""
    p = str(tmp_path / "film")
    os.makedirs(os.path.join(p, "scenes"))
    html = open(os.path.join(SKILL, "templates", "scene.html"), encoding="utf-8").read()
    open(os.path.join(p, "scenes", "S01.html"), "w", encoding="utf-8").write(edit(html) if edit else html)
    sb = storyboard([scene("S01", "Cloud bill", NARRATION, 7.0)], fps=30, width=1920, height=1080)
    sb["scenes"][0]["cues"] = CUES
    save_sb(p, sb)
    write_voice(p, "S01", re.sub(r"[,:.]", "", NARRATION))
    write_cues(p, sb["scenes"][0])
    if film_json is not None:
        json.dump(film_json, open(os.path.join(p, "film.json"), "w"))
    assert film.main(["--project", p]) == 0
    return p


def outside(res):
    return {st["tag"]: [x["text"] for x in st["outside"]] for st in res["stills"]}


def test_browser_margin_layout_with_default_push_is_inside_safe_area(pinned_browser, tmp_path, capsys):
    """the template's text sits at var(--eb-margin) = 120u; pushed to 1.035 at the scene end it would reach
    960 + (120 - 960) * 1.035 = 90.6 px, left of the 96 px safe area. At rest it is inside: no warning."""
    p = template_project(tmp_path)
    res = R.preview_scenes(p, ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    assert res["errors"] == [], res["errors"]
    assert outside(res) == {"a": [], "b": [], "c": []}
    assert all(st["cameraAtRest"] for st in res["stills"])
    check.main(["--project", p, "--scene", "S01"])
    assert "safe area" not in capsys.readouterr().out


def test_browser_text_beyond_the_safe_area_at_rest_is_still_reported(pinned_browser, tmp_path, capsys):
    p = template_project(tmp_path, edit=lambda h: h.replace(
        ".title { position: absolute; left: var(--eb-margin);", ".title { position: absolute; left: calc(60 * var(--u));"))
    res = R.preview_scenes(p, ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    assert any(t.startswith("Cloud bill") for t in outside(res)["c"])
    check.main(["--project", p, "--scene", "S01"])
    line = next(ln for ln in capsys.readouterr().out.splitlines() if "safe area" in ln)
    assert line.startswith("WARN") and "'Cloud bill" in line and "measured with the camera at rest" in line


def test_browser_probe_leaves_the_frame_alone(pinned_browser, tmp_path):
    """the probe neutralises #camera only while it measures: the camera's transform and the frame are the same
    after it as before"""
    p = template_project(tmp_path)
    sb = R.load_storyboard(p)
    data = R.scene_data(p, sb, 0, warn=lambda m: None)
    t_end = (data["frames"] - 1) / data["fps"]
    cam = "document.getElementById('camera').style.transform"

    async def run(browser):
        sp = R.ScenePage(browser, server, data)
        try:
            await sp.open()
            before = await sp.frame(t_end)
            tf0 = await sp.evaluate(cam)
            probe = await sp.evaluate("(" + R.PROBE_JS + ")()")
            tf1 = await sp.evaluate(cam)
            after = await sp.jpeg()
            return before, tf0, probe, tf1, after
        finally:
            await sp.close()

    with R.Server(p) as server:
        before, tf0, probe, tf1, after = asyncio.run(R.with_browser(run))
    assert "scale(1.0" in tf0 and tf1 == tf0
    assert probe["outside"] == [] and probe["cameraAtRest"] is True
    assert after == before


# ---------------------------------------------------------------- the push cap

def test_film_py_refuses_push_above_cap(tmp_path, capsys):
    p = str(tmp_path / "f")
    os.makedirs(p)
    save_sb(p, storyboard([scene("S01", "One", "alpha", 2.0)]))
    json.dump({"push": 1.06}, open(os.path.join(p, "film.json"), "w"))
    assert film.main(["--project", p]) == 2
    err = capsys.readouterr().err
    assert '"push"' in err and "at most 1.05" in err and "crop text" in err and "1.06" in err
    assert "an older film: lower it in film.json" in err
    json.dump({"push": 1.05}, open(os.path.join(p, "film.json"), "w"))
    assert film.main(["--project", p]) == 0
    json.dump({"push": False}, open(os.path.join(p, "film.json"), "w"))
    assert film.main(["--project", p]) == 0


def test_push_cap_is_the_same_in_film_py_and_the_layer():
    js = open(os.path.join(SKILL, "runtime", "film-layer.js"), encoding="utf-8").read()
    assert float(re.search(r"PUSH_MAX = ([0-9.]+)", js).group(1)) == film.PUSH_MAX == 1.05
    contract = " ".join(open(os.path.join(SKILL, "references", "project-contract.md"), encoding="utf-8").read().split())
    assert "1.05" in contract and "camera at rest" in contract


def test_browser_layer_refuses_a_scene_push_above_cap(pinned_browser, tmp_path):
    p = template_project(tmp_path, edit=lambda h: h.replace('FL.setup(tl, { origin: "50% 45%" });',
                                                             'FL.setup(tl, { origin: "50% 45%", push: 1.06 });'))
    res = R.preview_scenes(p, ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    assert res["errors"] and "FL: push 1.06 must be false or the camera scale at the scene end, at most 1.05" in res["errors"][0]
    shutil.rmtree(p)
    p = template_project(tmp_path, edit=lambda h: h.replace('FL.setup(tl, { origin: "50% 45%" });',
                                                             'FL.setup(tl, { origin: "50% 45%", push: 1.05 });'))
    assert R.preview_scenes(p, ["S01"], 1, probe=True, log=lambda m: None)["S01"]["errors"] == []
