"""Storyboard cues: declared once in the storyboard, resolved once by tts.py (scripts/cues.py, its own word
alignment), looked up by id in the page (MV.cue). A scene without cues keeps MV.cue's keyword search.
Run: python3 -m pytest tests/test_cues.py -q   (from the skill directory). The browser tests need SwarmAI's pinned
browser runtime and ffmpeg (conftest.py; MV_REQUIRE_BROWSER=1 turns a missing one into a failure)."""
import argparse
import asyncio
import json
import os
import subprocess
from pathlib import Path
import sys
import types

import pytest

from mv_fixtures import MEDIA_WHY, ff, load_sb, make_project, save_sb, write_cues

import check  # noqa: E402
import cues as C  # noqa: E402
import derive  # noqa: E402
import render as R  # noqa: E402
import tts  # noqa: E402

# the repro: the scene meant 先配好音 (2.3 s) but a keyword search binds 先 to 先行 (0.5 s)
REPRO = "声音先行：做视频，先配好音，再让画面跟着声音走。"
REPRO_TIMED = [("声音", 0.10), ("先行", 0.50), ("做", 1.00), ("视频", 1.20), ("先", 2.30), ("配好", 2.50), ("音", 2.80),
               ("再", 3.20), ("让", 3.40), ("画面", 3.55), ("跟着", 3.90), ("声音", 4.20), ("走", 4.50)]


def mapped_words(narration, timed):
    """tts.py's own alignment for a synthetic voice: boundaries -> words with original-text offsets (map_words)"""
    text = C.strip_markup(narration)
    spoken, s2o = tts.apply_pronounce(text, {})
    bounds = [{"text": w, "start": st, "end": round(st + 0.2, 3)} for w, st in timed]
    return tts.map_words(text, spoken, s2o, bounds)


def scene(cues, narration=REPRO, sid="S01", duration=5.0):
    return {"id": sid, "title": "声音先行", "narration": narration, "visual": "three flow boxes", "shot_type": "flowchart",
            "duration": duration, "transition": "cut", "cues": cues}


# ---------------------------------------------------------------- the resolver

def test_repro_cue_resolves_to_the_declared_phrase():
    words = mapped_words(REPRO, REPRO_TIMED)
    table = C.resolve(scene([{"id": "steps", "at": "先配好音"}]), words)
    assert table == {"steps": 2.3}                                  # 先配好音, not the 先 of 先行 (0.5 s)
    assert C.occurrences(C.strip_markup(REPRO), "先") == [2, 9]     # what a keyword search would have bound to first


def test_nth_picks_the_occurrence_and_a_repeat_without_it_is_refused():
    words = mapped_words(REPRO, REPRO_TIMED)
    assert C.resolve(scene([{"id": "x", "at": "先", "nth": 2}]), words) == {"x": 2.3}
    assert C.resolve(scene([{"id": "x", "at": "先", "nth": 1}]), words) == {"x": 0.5}
    with pytest.raises(C.CueError) as e:
        C.resolve(scene([{"id": "x", "at": "先"}]), words)
    msg = str(e.value)
    assert "cue 'x'" in msg and "occurs 2 times" in msg and "声音[先]行" in msg and "，[先]配好" in msg and "nth" in msg
    with pytest.raises(C.CueError, match="'nth' 3 but"):
        C.resolve(scene([{"id": "x", "at": "声音", "nth": 3}]), words)


def test_at_inside_a_word_is_interpolated_and_latin_matches_whole_words():
    words = mapped_words(REPRO, REPRO_TIMED)
    assert C.resolve(scene([{"id": "x", "at": "配好音"}]), words) == {"x": 2.5}
    assert C.resolve(scene([{"id": "x", "at": "好音"}]), words) == {"x": 2.6}        # half way through 配好
    en = "Costs fell, so the cost of a query fell too."
    assert C.occurrences(en, "cost") == [19]                                         # not inside "Costs"
    assert C.occurrences(en, "fell") == [6, 35]


def test_cue_shapes_are_checked():
    bad = [{"id": "1x", "at": "声音先行"}, {"id": "a", "at": ""}, {"id": "a", "at": "做视频"},
           {"id": "a", "at": "做视频", "nth": 0}, {"id": "b", "at": "做", "when": 1}]
    errs = C.check_scene(scene(bad))[1]
    text = " | ".join(errs)
    for need in ("id '1x'", "cue 2: 'at'", "cue 'a' is declared twice", "'nth' must be", "unknown key(s) when"):
        assert need in text, need
    assert C.check_scene(scene("steps"))[1] == ["cues must be a list of {id, at, show?, nth?}"]
    assert C.check_scene(scene([{"id": "a", "at": "x"}], narration=""))[1] == ["cues need narration: the scene has no words to cue"]
    assert C.check_scene({"id": "S01", "narration": REPRO}) == ({}, [])              # no cues: nothing to resolve


def test_storyboard_schema_accepts_cues():
    pytest.importorskip("jsonschema")
    sb = {"title": "t", "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
          "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural"}, "bgm": None,
          "captions": True, "scenes": [scene([{"id": "steps", "at": "先配好音", "show": "配音", "nth": 1}])]}
    items = check.storyboard_checks("/nonexistent", sb, None, need_scenes=False)
    assert not [x for x in items if x["msg"].startswith("schema")], items
    sb["scenes"][0]["cues"][0]["colour"] = "red"
    items = check.storyboard_checks("/nonexistent", sb, None, need_scenes=False)
    assert any(x["msg"].startswith("schema") and "colour" in x["msg"] for x in items)


# ---------------------------------------------------------------- tts.py

class FakeEdge:
    """edge_tts stand-in: the repro's word boundaries for any text, counting synthesis calls"""

    def __init__(self, audio, timed):
        self.calls, outer = [], self

        class Communicate:
            def __init__(self, text, voice, rate="+0%", boundary="WordBoundary"):
                outer.calls.append(text)

            async def stream(self):
                yield {"type": "audio", "data": audio}
                for w, st in timed:
                    yield {"type": "WordBoundary", "offset": int(st * 1e7), "duration": int(0.2 * 1e7), "text": w}
        self.module = types.SimpleNamespace(Communicate=Communicate, __version__="test")


def tts_project(tmp_path, cues, narration=REPRO):
    proj = tmp_path / "film"
    proj.mkdir()
    sb = {"title": "t", "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
          "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural", "rate": "+0%"},
          "bgm": None, "captions": True, "scenes": [dict(scene(cues, narration), duration=None)]}
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    return proj


def ns(project):
    return argparse.Namespace(project=str(project), scene=None, force=False, engine=None)


def test_ambiguous_at_fails_tts_with_both_occurrences(tmp_path, monkeypatch):
    fake = FakeEdge(b"", REPRO_TIMED)
    monkeypatch.setitem(sys.modules, "edge_tts", fake.module)
    proj = tts_project(tmp_path, [{"id": "steps", "at": "先"}])
    with pytest.raises(tts.UsageError) as e:
        asyncio.run(tts.run(ns(proj)))
    msg = str(e.value)
    assert msg.startswith("storyboard cues: S01: cue 'steps'") and "occurs 2 times" in msg
    assert "#1 声音[先]行" in msg and "#2 …行：做视频，[先]配好音" in msg and '"nth": 1..2' in msg
    assert fake.calls == [] and not (proj / "audio" / "voice" / "S01.mp3").exists()      # refused before voicing


def test_missing_at_fails_tts(tmp_path, monkeypatch):
    fake = FakeEdge(b"", REPRO_TIMED)
    monkeypatch.setitem(sys.modules, "edge_tts", fake.module)
    proj = tts_project(tmp_path, [{"id": "steps", "at": "先配音"}])
    with pytest.raises(tts.UsageError, match="S01: cue 'steps': 'at' \"先配音\" does not occur in the narration"):
        asyncio.run(tts.run(ns(proj)))
    assert fake.calls == []


def test_tts_main_exits_2_on_a_bad_cue(tmp_path, monkeypatch, capsys):
    proj = tts_project(tmp_path, [{"id": "steps", "at": "先"}])
    monkeypatch.setattr(tts, "tool", lambda name: name)
    monkeypatch.setattr(sys, "argv", ["tts.py", "--project", str(proj)])
    with pytest.raises(SystemExit) as e:
        tts.main()
    assert e.value.code == 2
    err = capsys.readouterr().err.strip()
    assert "\n" not in err and err.startswith("error: storyboard cues: S01: cue 'steps'")


@pytest.mark.skipif(MEDIA_WHY is not None, reason=f"SwarmAI's media tools: {MEDIA_WHY}")
def test_tts_writes_the_cue_table_and_resolves_edits_without_revoicing(tmp_path, monkeypatch):
    # 4.8 s of tone as a real MP3: checked in, since SwarmAI's own ffmpeg has no MP3 encoder
    audio = Path(__file__).resolve().parent / "fixtures" / "voice" / "tone-4.8s.mp3"
    fake = FakeEdge(audio.read_bytes(), REPRO_TIMED)
    monkeypatch.setitem(sys.modules, "edge_tts", fake.module)
    proj = tts_project(tmp_path, [{"id": "steps", "at": "先配好音", "show": "配音 → 画面"}, {"id": "end", "at": "走"}])
    assert asyncio.run(tts.run(ns(proj))) == 0
    vdir = proj / "audio" / "voice"
    assert json.loads((vdir / "S01.cues.json").read_text()) == {"steps": 2.3, "end": 4.5}
    meta = json.loads((vdir / "S01.tts.json").read_text())
    sb = load_sb(str(proj))
    assert meta["cues_key"] == C.cues_key(sb["scenes"][0]) and len(fake.calls) == 1
    # render.py hands the page exactly that table
    data = R.scene_data(str(proj), R.load_storyboard(str(proj)), 0, warn=lambda m: None)
    assert data["cues"] == {"steps": 2.3, "end": 4.5} and "cuesEstimated" not in data

    # a cue edit: resolved again from the cached voice, never re-voiced; the key follows the cues
    sb["scenes"][0]["cues"] = [{"id": "steps", "at": "先", "nth": 2}, {"id": "lead", "at": "声音", "nth": 1}]
    save_sb(str(proj), sb)
    assert asyncio.run(tts.run(ns(proj))) == 0
    assert len(fake.calls) == 1
    assert json.loads((vdir / "S01.cues.json").read_text()) == {"steps": 2.3, "lead": 0.1}
    assert json.loads((vdir / "S01.tts.json").read_text())["cues_key"] == C.cues_key(load_sb(str(proj))["scenes"][0])

    # the scene drops its cues: the stale table goes with them
    sb = load_sb(str(proj))
    del sb["scenes"][0]["cues"]
    save_sb(str(proj), sb)
    assert asyncio.run(tts.run(ns(proj))) == 0
    assert not (vdir / "S01.cues.json").exists() and "cues_key" not in json.loads((vdir / "S01.tts.json").read_text())


# ---------------------------------------------------------------- render.py's table

def cue_project(tmp_path, cues, voiced=True, html=None):
    """a one-scene synthetic project (mv_fixtures) whose scene declares `cues`"""
    root = make_project(str(tmp_path / "film"), n=1)
    sb = load_sb(root)
    sb["scenes"][0]["cues"] = cues
    save_sb(root, sb)
    if voiced:
        write_cues(root, sb["scenes"][0])
    else:
        for ext in (".mp3", ".words.json", ".captions.json", ".tts.json"):
            os.remove(os.path.join(root, "audio", "voice", "S01" + ext))
    if html is not None:
        open(os.path.join(root, "scenes", "S01.html"), "w", encoding="utf-8").write(html)
    return root


def test_scene_data_gets_the_table_only_for_a_scene_with_cues(tmp_path):
    root = cue_project(tmp_path, [{"id": "num", "at": "number"}])          # narration: "alpha line number 1"
    sb = R.load_storyboard(root)
    data = R.scene_data(root, sb, 0, warn=lambda m: None)
    assert data["cues"] == {"num": 0.75}                                     # words_for: 0.15 + 2 * 0.3
    legacy = make_project(str(tmp_path / "legacy"), n=1)
    ld = R.scene_data(legacy, R.load_storyboard(legacy), 0, warn=lambda m: None)
    assert "cues" not in ld and "cuesEstimated" not in ld                    # its data (and fingerprint) unchanged


def test_scene_data_estimates_before_any_voice(tmp_path):
    root = cue_project(tmp_path, [{"id": "num", "at": "number"}], voiced=False)
    data = R.scene_data(root, R.load_storyboard(root), 0, warn=lambda m: None)
    sb = R.load_storyboard(root)
    m = C.SPEECH.model_of(sb)            # the storyboard's voice (not measured: its language's default voice)
    assert data["cues"] == {"num": m.at("alpha line number 1", len("alpha line "))} and data["cuesEstimated"] is True
    assert 0.3 < data["cues"]["num"] < 1.2                                   # two words in


def test_stale_cue_table_names_tts(tmp_path):
    root = cue_project(tmp_path, [{"id": "num", "at": "number"}])
    sb = load_sb(root)
    sb["scenes"][0]["cues"][0]["at"] = "line"
    save_sb(root, sb)
    with pytest.raises(R.UsageError, match="S01: audio/voice/S01.cues.json is missing or was written for other cues"):
        R.scene_data(root, R.load_storyboard(root), 0, warn=lambda m: None)
    a, before = sb["scenes"][0]["cues"][0], C.cues_key(sb["scenes"][0])
    a["at"] = "number"
    assert C.cues_key(sb["scenes"][0]) != before                             # the key covers each cue's at


def test_fingerprint_changes_when_a_cue_time_changes(tmp_path):
    root = cue_project(tmp_path, [{"id": "num", "at": "number"}])
    sb = R.load_storyboard(root)
    roots = derive.roots_of(root)
    fp1 = R.fingerprint(root, roots, R.scene_data(root, sb, 0, warn=lambda m: None), None)
    sb2 = load_sb(root)
    sb2["scenes"][0]["cues"][0]["at"] = "line"
    save_sb(root, sb2)
    write_cues(root, sb2["scenes"][0])
    fp2 = R.fingerprint(root, roots, R.scene_data(root, R.load_storyboard(root), 0, warn=lambda m: None), None)
    assert fp1 != fp2


# ---------------------------------------------------------------- check.py: undeclared names

def test_check_fails_undeclared_cue_name(tmp_path, capsys):
    """a scene WITH cues that asks MV.cue for a keyword (MV.cue("先") in the repro) fails check.py; the same call in a
    scene without cues is today's keyword search and passes"""
    root = cue_project(tmp_path, [{"id": "num", "at": "number"}])
    page = os.path.join(root, "scenes", "S01.html")
    html = open(page, encoding="utf-8").read()
    assert 'FL.at("alpha", 0.5)' in html
    assert check.main(["--project", root, "--scene", "S01", "--no-render"]) == 1
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "undeclared-cue" in ln)
    assert line.startswith("FAIL") and "S01 declares storyboard cues, so FL.at takes a cue id: 'alpha' is not one" in line
    assert "(declared: num)" in line
    open(page, "w", encoding="utf-8").write(html.replace('FL.at("alpha", 0.5)', 'FL.at("num", 0.5)'))
    assert check.main(["--project", root, "--scene", "S01", "--no-render"]) == 0

    legacy = make_project(str(tmp_path / "legacy"), n=1)                     # no cues: MV.cue("alpha") is a keyword
    assert check.main(["--project", legacy, "--scene", "S01", "--no-render"]) == 0
    assert "undeclared-cue" not in capsys.readouterr().out


# ---------------------------------------------------------------- derive.py

def test_derive_keeps_cues_and_reports_one_the_new_narration_lost(tmp_path, capsys):
    old = make_project(str(tmp_path / "old"), n=2)
    sb = load_sb(old)
    for s in sb["scenes"]:
        s["cues"] = [{"id": "num", "at": "number", "show": "N"}]
        write_cues(old, s)
    save_sb(old, sb)
    plan = {"scenes": [{"reuse": "S01"}, {"reuse": "S02", "narration": "bravo line two"},
                       {"title": "New", "narration": "golf new line", "visual": "a card", "shot_type": "statement",
                        "cues": [{"id": "g", "at": "golf"}]}]}
    path = str(tmp_path / "plan.json")
    json.dump(plan, open(path, "w"))
    new = str(tmp_path / "new")
    assert derive.main(["--from", old, "--to", new, "--plan", path]) == 0
    out = capsys.readouterr().out
    nsb = load_sb(new)
    assert nsb["scenes"][0]["cues"] == nsb["scenes"][1]["cues"] == [{"id": "num", "at": "number", "show": "N"}]
    assert nsb["scenes"][2]["cues"] == [{"id": "g", "at": "golf"}]          # a new scene's plan entry carries its cues
    # same narration: the resolved table comes along with the voice and matches the storyboard
    assert open(os.path.join(new, "audio", "voice", "S01.cues.json")).read() == \
        open(os.path.join(old, "audio", "voice", "S01.cues.json")).read()
    assert C.load_table(new, nsb["scenes"][0], "en-US") == ({"num": 0.75}, False, None)
    # changed narration: the cue is kept and reported, not dropped
    rec = json.load(open(os.path.join(new, "derive.json")))
    row = rec["scenes"][1]
    assert row["status"] == "revoice" and row["cues"] and "cue 'num'" in row["cues"][0] and "does not occur" in row["cues"][0]
    assert "S02: cue 'num'" in out and "tts.py refuses it" in out


# ---------------------------------------------------------------- in the browser

CUE_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<script src="/skill/runtime/gsap.min.js"></script>
<script src="/skill/runtime/scene-runtime.js"></script>
</head><body><div id="stage"><div id="camera"><div id="t" style="position:absolute;left:200px;top:200px">配音</div></div></div>
<script>
  const tl = gsap.timeline({ paused: true });
  tl.fromTo("#t", { opacity: 0 }, { opacity: 1, duration: 0.5 }, MV.cue("steps"));
  window.__probeCue = MV.cue("steps", 0);
  MV.register(tl);
</script></body></html>
"""


def repro_project(tmp_path, html=CUE_PAGE, cues=({"id": "steps", "at": "先配好音"},)):
    root = str(tmp_path / "repro")
    os.makedirs(os.path.join(root, "scenes"))
    os.makedirs(os.path.join(root, "audio", "voice"))
    s = dict(scene(list(cues)), duration=5.0)
    sb = {"title": "t", "lang": "zh-CN", "width": 640, "height": 360, "fps": 10, "style": "exec-brief",
          "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural"}, "bgm": None,
          "captions": True, "scenes": [s]}
    json.dump(sb, open(os.path.join(root, "storyboard.json"), "w", encoding="utf-8"), ensure_ascii=False)
    v = os.path.join(root, "audio", "voice")
    json.dump([{"text": w, "start": st, "end": round(st + 0.2, 3)} for w, st in REPRO_TIMED],
              open(os.path.join(v, "S01.words.json"), "w", encoding="utf-8"), ensure_ascii=False)
    write_cues(root, s)
    open(os.path.join(root, "scenes", "S01.html"), "w", encoding="utf-8").write(html)
    return root


def open_page(root, body):
    sb = R.load_storyboard(root)
    data = R.scene_data(root, sb, 0, warn=lambda m: None)

    async def run(browser):
        sp = R.ScenePage(browser, server, data)
        try:
            await sp.open()
            return await asyncio.wait_for(body(sp), 60)
        finally:
            await sp.close()

    with R.Server(root) as server:
        return asyncio.run(R.with_browser(run))


def test_browser_page_gets_the_declared_cue_time(pinned_browser, tmp_path):
    root = repro_project(tmp_path)

    async def body(sp):
        return await sp.evaluate("[window.__probeCue, MV.cue('steps'), MV.estimated]")

    assert open_page(root, body) == [2.3, pytest.approx(2.2), False]


def test_browser_undeclared_cue_name_is_a_page_error(pinned_browser, tmp_path):
    root = repro_project(tmp_path, html=CUE_PAGE.replace('MV.cue("steps"));', 'MV.cue("先"));'))
    with pytest.raises(R.RenderError) as e:
        open_page(root, lambda sp: None)
    msg = str(e.value)
    assert 'MV.cue: "先" is not a cue of S01 (declared in storyboard cues: steps)' in msg
    res = R.preview_scenes(root, ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    items = check.still_checks(root, {"S01": res}, durations={"S01": 5.0}, fps=10)
    assert any(x["level"] == "fail" and 'MV.cue: "先" is not a cue' in x["msg"] for x in items)


def test_browser_a_stale_cue_table_fails_only_its_own_scene(pinned_browser_ffmpeg, tmp_path):
    """S02's cues were edited after tts.py: S02 fails with a message naming tts.py, while S01 still gets its stills
    (check.py --project) and still renders (S01 cuts into S02, so it never needs S02's data)"""
    root = make_project(str(tmp_path / "film"), n=2)
    sb = load_sb(root)
    sb["scenes"][1]["cues"] = [{"id": "num", "at": "number"}]               # declared, never resolved by tts.py
    save_sb(root, sb)
    res = R.preview_scenes(root, None, 2, probe=True, log=lambda m: None)
    assert list(res) == ["S01", "S02"]
    assert res["S01"]["errors"] == [] and len(res["S01"]["stills"]) == 3
    assert res["S02"]["stills"] == [] and "S02: audio/voice/S02.cues.json is missing" in res["S02"]["errors"][0]
    assert "run tts.py" in res["S02"]["errors"][0]
    assert R.render_scenes(root, "S01", log=lambda m: None)
    with pytest.raises(R.UsageError, match="run tts.py"):
        R.render_scenes(root, "S02", log=lambda m: None)


def framemd5(path):
    r = subprocess.run([ff("ffmpeg"), "-v", "error", "-i", path, "-f", "framemd5", "-"],
                       capture_output=True, text=True, check=True, timeout=120)
    return [ln.split(",")[-1].strip() for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]


def test_browser_legacy_scene_frames_unchanged(pinned_browser_ffmpeg, tmp_path):
    """a fixture scene without cues (mv_fixtures: FL.at("alpha", 0.5), the keyword search) renders the very frames of
    the same page with that call replaced by the number the keyword search always gave: the start of the first
    word containing "alpha" (0.15 s in words.json) minus the 0.1 s lead. Its data carries no cue keys."""
    legacy = make_project(str(tmp_path / "legacy"), n=1)
    pinned = make_project(str(tmp_path / "pinned"), n=1)
    page = os.path.join(pinned, "scenes", "S01.html")
    html = open(page, encoding="utf-8").read()
    assert html.count('FL.at("alpha", 0.5)') == 1
    open(page, "w", encoding="utf-8").write(html.replace('FL.at("alpha", 0.5)', "Math.max(0, 0.15 - 0.1)"))
    d = R.scene_data(legacy, R.load_storyboard(legacy), 0, warn=lambda m: None)
    assert not {"cues", "cuesEstimated"} & set(d)
    for root in (legacy, pinned):
        assert R.render_scenes(root, log=lambda m: None)
    a = framemd5(os.path.join(legacy, "build", "S01.mp4"))
    b = framemd5(os.path.join(pinned, "build", "S01.mp4"))
    assert len(a) == 20 and a == b
    assert len(set(a)) > 2                                                   # the text really animates
