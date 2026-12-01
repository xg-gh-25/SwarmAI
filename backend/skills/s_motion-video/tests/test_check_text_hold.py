"""Tests for check.py's key-text hold checks: the exact scene-time check (runtime reveals from the registered
timeline) and the storyboard-time warning for a declared cue whose text would land too late (from tts.py's resolved times, or
estimated before any voice).
Run: python3 -m pytest tests/test_check_text_hold.py -q   (from the skill directory)
The browser tests need SwarmAI's pinned browser runtime (render.py's driver) and skip without it (MV_REQUIRE_BROWSER=1: fail instead)."""
import json
import math
import os
import re
import sys

import pytest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import check  # noqa: E402
import length as LEN  # noqa: E402
import render  # noqa: E402

VOICE = "zh-CN-YunxiNeural"          # the voice base_storyboard names: its measured rate makes the estimates
M = check.SPEECH.model(VOICE, "zh-CN")

KEY = "达标率 85%"          # 3 CJK + 2 other ('%' is punctuation): 3/4.5 + 2/15 + 1.5 = 2.30 s
KEY_NEED = 3 / 4.5 + 2 / 15 + 1.5


def collect():
    items = []
    return items, lambda level, where, msg: items.append({"level": level, "where": where, "msg": msg})


def reveal_tween(at, text=KEY, el="#key"):
    return {"start": at - 0.4, "duration": 0.4, "target": el, "count": 1, "reveals": [{"el": el, "text": text, "at": at}]}


# ---------- the rule's numbers

def test_required_hold_formula():
    need, cjk, other = check.required_hold(KEY)
    assert (cjk, other) == (3, 2) and need == pytest.approx(KEY_NEED)
    need, cjk, other = check.required_hold("Cloud bill -40%")
    assert (cjk, other) == (0, 11) and need == pytest.approx(11 / 15 + 1.5)
    assert check.required_hold("")[0] == pytest.approx(check.HOLD_BASE_S)
    assert (check.HOLD_CJK_PER_S, check.HOLD_OTHER_PER_S, check.HOLD_BASE_S, check.LAST_LAND_S, check.CUE_LAND_S) == \
        (4.5, 15.0, 1.5, 1.2, 0.5)


def test_contract_states_the_numbers():
    text = open(os.path.join(check.SKILL_DIR, "references", "project-contract.md"), encoding="utf-8").read()
    bullet = text[text.index("  - key text hold"):]
    rule = bullet[:bullet.find("\n  - ", 1) if "\n  - " in bullet else len(bullet)]
    for n in ("4.5", "/ 15", "+ 1.5", "1.2 s", "0.5 s"):
        assert n in rule


# ---------- scene time (synthetic runtime records)

def test_late_text_block_fails_with_hold_numbers():
    items, add = collect()
    check.text_hold_checks("S04", [reveal_tween(6.7)], 7.2, add)
    assert len(items) == 1 and items[0]["level"] == "fail" and items[0]["where"] == "S04"
    msg = items[0]["msg"]
    assert "'达标率 85%'" in msg and "6.70s" in msg and "holds 0.50s" in msg and "(7.20s)" in msg
    assert f"needs {KEY_NEED:.2f}s" in msg and "3 CJK / 4.5 + 2 other / 15 + 1.5 s" in msg
    assert "last 1.2 s" in msg


def test_early_text_block_passes():
    items, add = collect()
    check.text_hold_checks("S04", [reveal_tween(7.2 - KEY_NEED - 0.01)], 7.2, add)
    assert items == []


def test_short_hold_outside_last_window_fails_without_late_landing():
    items, add = collect()
    check.text_hold_checks("S04", [reveal_tween(5.6)], 7.2, add)   # hold 1.6 < 2.30, lands before the last 1.2 s
    assert len(items) == 1 and "holds 1.60s" in items[0]["msg"] and "last 1.2 s" not in items[0]["msg"]


def test_long_text_is_truncated_and_records_without_reveals_are_ignored():
    items, add = collect()
    long = "A very long key statement that keeps going on and on"
    check.text_hold_checks("S01", [{"start": 0, "duration": 4, "target": "#camera", "count": 1},
                                   reveal_tween(3.0, long, "#t")], 4.0, add)
    assert len(items) == 1 and "'A very long key stateme…'" in items[0]["msg"] and "(#t)" in items[0]["msg"]


def test_still_checks_runs_the_hold_check_and_main_exits_1(tmp_path, monkeypatch):
    proj = make_project(tmp_path, scene_html(3.1))
    fake = {"S01": {"tweens": [reveal_tween(3.5)], "errors": [], "missing": [], "blocked": [], "console": [], "stills": []}}
    monkeypatch.setattr(check.R, "preview_scenes", lambda *a, **k: fake)
    assert check.main(["--project", str(proj), "--scene", "S01"]) == 1
    rep = json.load(open(proj / "review" / "check-S01.json", encoding="utf-8"))
    assert any("key text" in x["msg"] and "holds 0.50s" in x["msg"] for x in rep["stills"])


# ---------- storyboard time

def words(pairs):
    return [{"text": t, "start": s, "end": round(s + 0.3, 3)} for t, s in pairs]


NARRATION = "今天我们看达标情况"


def make_storyboard(tmp_path, cues, word_list, duration=6.0, narration=NARRATION):
    """a one-scene storyboard with `cues`; word_list None = not voiced yet, else words.json plus the cue table
    tts.py would write for them"""
    from mv_fixtures import write_cues
    proj = tmp_path / "p"
    (proj / "audio" / "voice").mkdir(parents=True)
    sb = base_storyboard(duration, captions=True)
    sb["scenes"][0]["narration"] = narration
    if cues is not None:
        sb["scenes"][0]["cues"] = cues
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    if word_list is not None:
        (proj / "audio" / "voice" / "S01.words.json").write_text(json.dumps(word_list, ensure_ascii=False), encoding="utf-8")
        if cues is not None:
            write_cues(str(proj), sb["scenes"][0])
    return proj


VOICED = words([("今天", 0.2), ("我们", 0.8), ("看", 1.4), ("达标", 3.6), ("情况", 5.0)])


def test_check_has_no_text_cue_parser():
    """the storyboard cue is data: no regex reads `'label' <- cue` arrows back out of the visual, and check.py does
    not search the narration itself (scripts/cues.py is the one resolver)"""
    for gone in ("parse_cues", "spoken_start", "CUE_ARROW", "QUOTED", "CUE_STOP", "CUE_NORM", "cue_norm",
                 "speech_estimate", "ZH_CHARS_PER_S"):
        assert not hasattr(check, gone), gone
    assert check.SPEECH is check.CUES.SPEECH        # one speaking-time model, shared with the cue estimates


def test_storyboard_late_cue_warns_with_resolved_times(tmp_path, capsys):
    cues = [{"id": "rate", "at": "达标", "show": "85 达标"}, {"id": "head", "at": "今天", "show": "今天"}]
    proj = make_storyboard(tmp_path, cues, VOICED, duration=6.0)
    assert check.main(["--project", str(proj), "--storyboard"]) == 0          # warnings only
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    warns = [x for x in rep["storyboard"] if x["level"] == "warn" and "cue 'rate'" in x["msg"]]
    need = check.required_hold("85 达标")[0]
    assert len(warns) == 1 and warns[0]["where"] == "S01" and warns[0]["estimated"] is False
    # starts at 3.6 s: the text lands about 4.1 s and holds 1.9 s < 2.08 s
    msg = warns[0]["msg"]
    assert "starts at 3.60s (resolved by tts.py)" in msg and "lands about 4.10s" in msg and "holds 1.90s" in msg
    assert f"needs {need:.2f}s" in msg and "last 1.2 s" not in msg and "estimated" not in msg
    assert not any("cue 'head'" in x["msg"] for x in rep["storyboard"])      # early cue: no warning
    assert rep["cues"]["checked"] == 2 and rep["cues"]["late"] == 1 and rep["cues"]["estimated"] == 0
    assert "WARN" in capsys.readouterr().out


def test_storyboard_before_voice_estimates_and_says_so(tmp_path, capsys):
    """no voice yet: the cue's start and the scene length are estimated from the narration with the measured rate of
    the storyboard's voice, so the narration can be fixed before anything is voiced; a missing duration is not a
    failure in this mode"""
    narration = "今天我们先看一下整体的情况，最后才说达标率"
    cues = [{"id": "rate", "at": "达标率", "show": "达标率 85%"}, {"id": "head", "at": "今天"}]
    proj = make_storyboard(tmp_path, cues, None, duration=None, narration=narration)
    assert check.main(["--project", str(proj), "--storyboard"]) == 0
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    assert not [x for x in rep["storyboard"] if x["level"] == "fail"]
    warns = [x for x in rep["storyboard"] if x["level"] == "warn" and "cue 'rate'" in x["msg"]]
    assert len(warns) == 1 and warns[0]["estimated"] is True
    d = LEN.scene_duration(M.seconds(narration), 30)
    start = M.at(narration, narration.index("达标率"))
    msg = warns[0]["msg"]
    assert f"starts at {start:.2f}s (estimated: no voice yet, {VOICE}'s rate measured" in msg
    assert f"({d:.2f}s, estimated)" in msg
    assert rep["cues"] == {"checked": 1, "late": 1, "estimated": 1, "no_show": 1, "unresolved": 0}
    assert any(x["level"] == "info" and "duration not set yet: estimated" in x["msg"] for x in rep["storyboard"])
    # the same narration with the key fact said first passes before voicing
    early = "达标率是第一句，今天我们再看一下整体的情况和细节"
    proj2 = make_storyboard(tmp_path / "b", cues, None, duration=None, narration=early)
    assert check.main(["--project", str(proj2), "--storyboard"]) == 0
    rep2 = json.load(open(proj2 / "review" / "check-storyboard.json", encoding="utf-8"))
    assert rep2["cues"]["late"] == 0 and rep2["cues"]["estimated"] == 1


def test_storyboard_target_length_runs_on_the_estimate(tmp_path):
    narration = "一" * 70
    proj = make_storyboard(tmp_path, None, None, duration=None, narration=narration)
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    sb["target_seconds"] = 8
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    assert check.main(["--project", str(proj), "--storyboard"]) == 1
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    fail = [x for x in rep["storyboard"] if x["level"] == "fail"]
    est = LEN.scene_duration(M.seconds(narration), 30)
    assert len(fail) == 1 and f"film length about {est:.1f} s (1 of 1 scene(s) estimated before voicing" in fail[0]["msg"]


def test_storyboard_estimate_reads_the_narration_as_tts_speaks_it(tmp_path):
    """markup (a pause tag) is not counted as words: the length estimate before voicing reads the narration as
    tts.py speaks it, the same text the cue estimates use"""
    plain, marked = "今天我们看一下整体情况然后再说达标率", "今天我们看一下整体情况<#0.5#>然后再说达标率"
    msgs = []
    for k, narration in enumerate((plain, marked)):
        proj = make_storyboard(tmp_path / str(k), None, None, duration=None, narration=narration)
        assert check.main(["--project", str(proj), "--storyboard"]) == 0
        rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
        msgs.append(next(x["msg"] for x in rep["storyboard"] if "duration not set yet" in x["msg"]))
    assert msgs[0] == msgs[1] and f"estimated {LEN.scene_duration(M.seconds(plain), 30):.1f}s" in msgs[0]


def test_storyboard_cue_errors_fail_and_unresolved_are_counted(tmp_path, capsys):
    cues = [{"id": "twice", "at": "我们"}, {"id": "none", "at": "明天"}, {"id": "ok", "at": "情况", "show": "情况"}]
    proj = make_storyboard(tmp_path, None, VOICED)
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    sb["scenes"][0]["narration"] = "今天我们看达标情况，我们再看"
    sb["scenes"][0]["cues"] = cues
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    assert check.main(["--project", str(proj), "--storyboard"]) == 1
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    fails = [x["msg"] for x in rep["storyboard"] if x["level"] == "fail"]
    assert any("cue 'twice'" in m and "occurs 2 times" in m and "nth" in m for m in fails)
    assert any("cue 'none'" in m and "does not occur" in m for m in fails)
    assert rep["cues"]["unresolved"] == 3 and rep["cues"]["checked"] == 0


def test_storyboard_stale_cue_table_is_reported(tmp_path):
    """a voice exists but its cue table was written for other cues: re-run tts.py (it resolves without re-voicing)"""
    cues = [{"id": "rate", "at": "达标", "show": "85 达标"}]
    proj = make_storyboard(tmp_path, cues, VOICED)
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    sb["scenes"][0]["cues"][0]["at"] = "情况"
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    assert check.main(["--project", str(proj), "--storyboard"]) == 0
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    assert any(x["level"] == "warn" and "run tts.py" in x["msg"] for x in rep["storyboard"])
    assert rep["cues"]["unresolved"] == 1


def test_storyboard_mode_skips_missing_scene_files(tmp_path):
    proj = make_storyboard(tmp_path, [{"id": "head", "at": "今天"}], VOICED)
    assert check.main(["--project", str(proj), "--storyboard"]) == 0
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    assert not any("does not exist" in x["msg"] for x in rep["storyboard"])
    assert rep["static"] == [] and rep["stills"] == []
    assert check.main(["--project", str(proj), "--no-render"]) == 1          # the scene mode still requires the pages


# ---------- browser: the runtime measures reveals exactly from the timeline

DUR = 4.0


def base_storyboard(duration, visual="the key text, then the rate", captions=True):
    return {"title": "Hold test", "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
            "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural"}, "bgm": None,
            "captions": captions,
            "scenes": [{"id": "S01", "title": "测试", "narration": "", "visual": visual, "shot_type": "statement",
                        "duration": duration, "transition": "cut"}]}


def scene_html(key_at):
    """A scene with: a static heading (frame 0, emphasised at 3 s), a ghost text (ends at 0.3 opacity), a card whose container fades in
    with a counter inside, three staggered list items, and the key text fading in at key_at (lands key_at + 0.4)."""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<script src="/skill/runtime/gsap.min.js"></script>
<script src="/skill/runtime/scene-runtime.js"></script>
<style>
  body {{ background: #0f172a; color: #fff; font-family: sans-serif; }}
  #bg {{ position: absolute; left: 0; top: 0; width: 50%; height: 100%; background: linear-gradient(#334155, #e2e8f0); }}
  .t {{ position: absolute; font-size: 60px; white-space: nowrap; }}
</style></head><body>
<div id="stage"><div id="camera">
  <div id="bg"></div>
  <div class="t" id="static" style="left:1000px;top:120px">Static heading</div>
  <div class="t" id="ghost" style="left:1000px;top:220px">Ghost words</div>
  <div class="t" id="card" style="left:1000px;top:320px"><span id="num">0</span> days</div>
  <div class="t" style="left:1000px;top:420px"><span id="i1">Rightsizing</span> <span id="i2">Spot</span> <span id="i3">Tiers</span></div>
  <div class="t" id="key" style="left:1000px;top:560px">{KEY}</div>
</div></div>
<script>
  const tl = gsap.timeline({{ paused: true, defaults: {{ ease: "power3.out" }} }});
  tl.fromTo("#camera", {{ scale: 1 }}, {{ scale: 1.03, duration: MV.duration, ease: "none" }}, 0);
  tl.fromTo("#ghost", {{ opacity: 0 }}, {{ opacity: 0.3, duration: 0.5 }}, 0.5);
  tl.fromTo("#card", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.5 }}, 0.5);
  const c = {{ v: 0 }}, num = document.getElementById("num");
  tl.fromTo(c, {{ v: 0 }}, {{ v: 90, duration: 0.6, onUpdate: () => {{ num.textContent = Math.round(c.v); }} }}, 0.5);
  tl.fromTo(["#i1", "#i2", "#i3"], {{ autoAlpha: 0 }}, {{ autoAlpha: 1, duration: 0.5, stagger: 0.2 }}, 1.0);
  tl.fromTo("#key", {{ opacity: 0, y: 30 }}, {{ opacity: 1, y: 0, duration: 0.4 }}, {key_at});
  // an emphasis on text that is already readable is not a reveal
  tl.fromTo("#static", {{ opacity: 0.6 }}, {{ opacity: 1, duration: 0.4, immediateRender: false }}, 3.0);
  MV.register(tl);
</script></body></html>"""


def make_project(tmp_path, html, duration=DUR):
    proj = tmp_path / "film"
    (proj / "scenes").mkdir(parents=True)
    (proj / "audio" / "voice").mkdir(parents=True)
    (proj / "storyboard.json").write_text(json.dumps(base_storyboard(duration), ensure_ascii=False), encoding="utf-8")
    (proj / "audio" / "voice" / "S01.captions.json").write_text(
        json.dumps([{"text": "字幕不算关键文字", "start": 0.0, "end": duration}], ensure_ascii=False), encoding="utf-8")
    (proj / "scenes" / "S01.html").write_text(html, encoding="utf-8")
    return proj


def preview_or_skip(proj):
    """the scene's preview result; skips without the pinned browser runtime unless MV_REQUIRE_BROWSER=1 (then it fails)"""
    required = os.environ.get("MV_REQUIRE_BROWSER") == "1"
    try:
        return render.preview_scenes(str(proj), ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    except render.UsageError as e:   # the runtime missing, or Chromium not launchable here
        if required:
            pytest.fail(f"MV_REQUIRE_BROWSER=1 but the browser is unavailable: {e}")
        pytest.skip(str(e))


def test_browser_reveals_exclude_caption_ghost_and_static(pinned_browser, tmp_path):
    res = preview_or_skip(make_project(tmp_path, scene_html(0.6)))
    assert res["errors"] == []
    got = {rv["el"]: rv for tw in res["tweens"] for rv in tw.get("reveals", [])}
    assert set(got) == {"#card", "#i1", "#i2", "#i3", "#key"}           # no #static, #ghost or caption
    assert {k: v["at"] for k, v in got.items()} == {"#card": 1.0, "#i1": 1.5, "#i2": 1.7, "#i3": 1.9, "#key": 1.0}
    assert got["#card"]["text"] == "90 days" and got["#key"]["text"] == KEY   # final counter text, no nested block
    assert all("字幕" not in v["text"] for v in got.values())


def test_browser_late_key_text_fails_with_hold_numbers(pinned_browser, tmp_path, capsys):
    proj = make_project(tmp_path, scene_html(3.1))                         # lands at 3.5 s, 0.5 s before the end
    preview_or_skip(proj)
    assert check.main(["--project", str(proj), "--scene", "S01"]) == 1
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "key text" in ln)
    assert line.startswith("FAIL") and "'达标率 85%' (#key)" in line and "readable from 3.50s" in line
    assert "holds 0.50s" in line and f"needs {KEY_NEED:.2f}s" in line and "last 1.2 s" in line


def test_browser_early_key_text_passes(pinned_browser, tmp_path, capsys):
    proj = make_project(tmp_path, scene_html(0.6))
    preview_or_skip(proj)
    assert check.main(["--project", str(proj), "--scene", "S01"]) == 0
    assert "key text" not in capsys.readouterr().out


def test_browser_ancestor_reveal_decides_when_text_is_readable(pinned_browser, tmp_path):
    html = scene_html(0.6).replace('<div class="t" id="key"', '<div id="wrap"><div class="t" id="key"').replace(
        f"{KEY}</div>", f"{KEY}</div></div>").replace(
        "MV.register(tl);", 'tl.fromTo("#wrap", { opacity: 0 }, { opacity: 1, duration: 0.5 }, 2.0);\n  MV.register(tl);')
    res = preview_or_skip(make_project(tmp_path, html))
    got = {rv["el"]: rv for tw in res["tweens"] for rv in tw.get("reveals", [])}
    # #key's own fade (lands 1.0 s) happens while the wrapper is still hidden, so it reveals nothing; the wrapper's
    # fade (lands 2.5 s) is what makes the key text readable
    assert got["#wrap"]["at"] == 2.5 and got["#wrap"]["text"] == KEY and "#key" not in got


def test_browser_nested_block_text_is_not_counted_twice(pinned_browser, tmp_path):
    html = scene_html(2.0).replace('<div class="t" id="key"', '<div id="wrap"><div class="t" style="left:1000px;top:660px">Label</div><div class="t" id="key"').replace(
        f"{KEY}</div>", f"{KEY}</div></div>").replace(
        "MV.register(tl);", 'tl.fromTo("#wrap", { opacity: 0 }, { opacity: 1, duration: 0.4 }, 0.2);\n  MV.register(tl);')
    res = preview_or_skip(make_project(tmp_path, html))
    got = {rv["el"]: rv for tw in res["tweens"] for rv in tw.get("reveals", [])}
    assert got["#wrap"]["at"] == 0.6 and got["#wrap"]["text"] == "Label"      # the key text is its own block
    assert got["#key"]["at"] == 2.4 and got["#key"]["text"] == KEY


# ---------- length and advice that agree with the key text hold

def sb_with(tmp_path, scenes, target=None, name="p"):
    """a storyboard of (narration, cues) scenes before any voice; returns the project folder"""
    proj = tmp_path / name
    (proj / "audio" / "voice").mkdir(parents=True)
    sb = base_storyboard(None)
    sb["scenes"] = [{"id": f"S{i + 1:02d}", "title": "测试", "narration": n, "visual": "v", "shot_type": "statement",
                     "duration": None, "transition": "cut", "cues": cues} for i, (n, cues) in enumerate(scenes)]
    if target:
        sb["target_seconds"] = target
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    return proj


def storyboard_report(proj):
    check.main(["--project", str(proj), "--storyboard"])
    return json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))


LATE = "今天我们先看一下整体的情况和细节，然后再看每个团队的进展，最后才说达标率"
LATE_CUE = [{"id": "rate", "at": "达标率", "show": KEY}]


def plain_length(narration):
    return LEN.scene_duration(M.seconds(narration), 30)


CLOSE = "快，不是目的。"                         # the key line on the first word of a short last scene
CLOSE_CUE = [{"id": "end", "at": "快", "show": "对，才是目的"}]


def test_storyboard_length_counts_the_hold_late_cues_need(tmp_path):
    """a key line that nothing but more narration can hold: the length checked against the target is the one the
    film has once it holds, not the narration as written"""
    plain = plain_length(CLOSE)
    proj = sb_with(tmp_path, [(CLOSE, CLOSE_CUE)], target=round(plain * 1.3, 1))     # as written: 23 % under
    rep = storyboard_report(proj)
    warn = [x["msg"] for x in rep["storyboard"] if x["where"] == "storyboard" and x["msg"].startswith("film length")
            and x["level"] in ("warn", "fail")]
    assert len(warn) == 1 and "1 scene(s) must get narration after a late cue" in warn[0], rep["storyboard"]
    with_holds = float(re.search(r"film length (?:about )?([\d.]+) s", warn[0]).group(1))
    assert with_holds > 1.1 * plain * 1.3


def test_every_scene_with_a_late_cue_is_checked_and_counted(tmp_path):
    """three scenes, each with a key line only more narration can hold: all three are warned about and counted"""
    plain = plain_length(CLOSE)
    proj = sb_with(tmp_path, [(CLOSE, CLOSE_CUE)] * 3, target=round(3 * plain * 1.3, 1))
    rep = storyboard_report(proj)
    assert sorted(x["where"] for x in rep["storyboard"] if "cue 'end'" in x["msg"]) == ["S01", "S02", "S03"]
    assert rep["cues"]["checked"] == 3 and rep["cues"]["late"] == 3
    length = next(x["msg"] for x in rep["storyboard"] if x["msg"].startswith("film length") and x["level"] != "info")
    assert "3 scene(s) must get narration after a late cue" in length


def test_length_free_fixes_are_not_counted(tmp_path):
    """a late cue that can be named earlier, revealed before its words or shortened adds no length: no failure for a
    film under its target, and the length if it were fixed with narration is only reported"""
    narration = "云账单这个季度降了四成，我们靠的是三件事，每一件都不难做到"
    cues = [{"id": "three", "at": "三件事", "show": "三件事：规格、竞价、分层存储"}]
    proj = sb_with(tmp_path, [(narration, cues)], target=round(plain_length(narration), 1))
    rep = storyboard_report(proj)
    assert not [x for x in rep["storyboard"] if x["level"] == "fail"], rep["storyboard"]
    assert not any(x["msg"].startswith("film length") and x["level"] != "info" for x in rep["storyboard"])
    assert any(x["level"] == "info" and "if every late cue is fixed by adding narration" in x["msg"]
               for x in rep["storyboard"])
    cue = next(x["msg"] for x in rep["storyboard"] if "cue 'three'" in x["msg"])
    assert "counted in the film length" not in cue


def test_following_the_advice_lands_on_the_estimate(tmp_path):
    """add the narration the warning names after the cue: the cue then holds, and the film is as long as the
    estimate said"""
    plain = plain_length(CLOSE)
    proj = sb_with(tmp_path, [(CLOSE, CLOSE_CUE)], target=round(plain * 1.3, 1))
    rep = storyboard_report(proj)
    cue = next(x["msg"] for x in rep["storyboard"] if "cue 'end'" in x["msg"])
    assert "counted in the film length below" in cue
    n = int(re.search(r"add about (\d+) characters of narration after it", cue).group(1))
    before = float(re.search(r"film length (?:about )?([\d.]+) s", next(
        x["msg"] for x in rep["storyboard"] if x["msg"].startswith("film length") and x["level"] != "info")).group(1))
    fixed = sb_with(tmp_path, [(CLOSE + "好" * n, CLOSE_CUE)], target=round(plain * 1.3, 1), name="fixed")
    rep2 = storyboard_report(fixed)
    assert not any("cue 'end'" in x["msg"] for x in rep2["storyboard"]), rep2["storyboard"]
    after = float(re.search(r"film length (?:about )?([\d.]+) s", next(
        x["msg"] for x in rep2["storyboard"] if x["msg"].startswith("film length"))).group(1))
    assert after == before


def test_cue_at_first_word_advice_is_possible(tmp_path):
    """the cue already starts on the first word: the warning never says to name it earlier, and gives what can be
    done, with numbers"""
    narration = "快不是目的，对才是。"
    proj = sb_with(tmp_path, [(narration, [{"id": "end", "at": "快不是目的", "show": "对，才是目的"}])], target=3)
    rep = storyboard_report(proj)
    msg = next(x["msg"] for x in rep["storyboard"] if "cue 'end'" in x["msg"])
    assert "name it earlier:" not in msg and "naming it earlier cannot help (it already starts on the first word)" in msg
    speech, pause, rate = M.seconds(narration), M.trailing_pause(narration), M.units_per_s()[0]
    need = check.required_hold("对，才是目的")[0]
    land = M.at(narration, 0) + check.CUE_LAND_S          # the first word starts at the voice's measured lead
    n = math.ceil((land + need - check.VOICE_PAD - speech - pause) * rate - 1e-9)
    grown = LEN.scene_duration(speech + pause + n / rate, 30)
    assert f"or add about {check.units(n, 'characters')} of narration after it ({n / rate:.1f}s): the scene grows to " \
           f"{grown:.2f}s" in msg
    assert "the film to about" in msg and "(target 3s)" in msg


def test_movable_cue_names_latest_start(tmp_path):
    narration = "今天我们先看一下整体的情况，最后才说达标率"
    proj = sb_with(tmp_path, [(narration, LATE_CUE)])
    msg = next(x["msg"] for x in storyboard_report(proj)["storyboard"] if "cue 'rate'" in x["msg"])
    d = round(plain_length(narration), 2)
    latest = d - KEY_NEED - check.CUE_LAND_S
    start = check.CUES.estimate({"narration": narration, "cues": LATE_CUE}, M)["rate"]
    k = math.ceil((start - latest) * M.units_per_s()[0] - 1e-9)
    shown = math.floor(latest * 100 + 1e-6) / 100           # rounded down: starting by it holds
    assert f"name it earlier: its words must start by {shown:.2f}s (now {start:.2f}s, about {k} characters earlier)" in msg
    assert "cannot help" not in msg and "or add about" in msg


def test_scene_hold_failure_gives_numbers():
    items, add = collect()
    check.text_hold_checks("S04", [reveal_tween(6.7)], 7.2, add)
    msg = items[0]["msg"]
    assert "say less" not in msg
    assert f"reveal it by {7.2 - KEY_NEED:.2f}s" in msg and f"or add about {6.7 + KEY_NEED - 7.2:.1f}s of narration" in msg
    items, add = collect()
    check.text_hold_checks("S04", [reveal_tween(1.0)], 2.0, add)       # no reveal time holds it in a 2 s scene
    assert "no reveal time in this scene holds it" in items[0]["msg"]


# ---------- half-width punctuation inside Chinese text

def test_halfwidth_punctuation_in_cjk_text_is_flagged(tmp_path):
    marks = check.halfwidth_marks
    assert marks("API 真的存在?") == [("?", "？")]
    assert marks("先配音, 再画面: 然后...") == [(",", "，"), (":", "："), ("...", "……")]
    assert marks("Claude Code, 再看") == [(",", "，")]
    for clean in ("3.5 倍", "10:30 开会", "Hello, world.", "v2.0 版本", "真的存在？", "e.g. 例子".replace("e.g. ", "")):
        assert marks(clean) == [], clean
    proj = sb_with(tmp_path, [("API 真的存在?我们看 3.5 倍", [{"id": "q", "at": "API", "show": "API 真的存在?"}])])
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    sb["title"] = "AI:快不等于对"
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    rep = storyboard_report(proj)
    warns = [x for x in rep["storyboard"] if x["level"] == "warn" and "half-width" in x["msg"]]
    assert {(x["where"], x["msg"][:x["msg"].index(": half-width")].rsplit(" '", 1)[0]) for x in warns} == \
        {("S01", "narration"), ("S01", "cue 'q' show text"), ("storyboard", "title")}
    assert all("write '？'" in x["msg"] for x in warns if x["where"] == "S01")
    assert any("half-width ':'" in x["msg"] and "write '：'" in x["msg"] for x in warns if x["where"] == "storyboard")


# ---------- the hold boundary: FL.at's clamp and check.py agree

def test_reveal_on_the_boundary_passes_within_the_runtimes_millisecond():
    """the runtime reports when a block is readable rounded to the millisecond, so a reveal FL.at clamps exactly onto
    the boundary (duration - hold) reads up to 0.5 ms late: it passes; 2 ms late still fails"""
    need = check.required_hold("ALPHA")[0]                       # 5 other / 15 + 1.5 = 1.8333 s
    for duration in (3.0, 7.6, 5.2):
        items, add = collect()
        on = math.ceil((duration - need) * 1000) / 1000            # what the runtime reports for the clamped reveal
        check.text_hold_checks("S01", [reveal_tween(on, text="ALPHA")], duration, add)
        assert items == [], (duration, items)
        items, add = collect()
        check.text_hold_checks("S01", [reveal_tween(duration - need + 0.002, text="ALPHA")], duration, add)
        assert len(items) == 1 and items[0]["level"] == "fail"


def test_advised_reveal_time_passes():
    """'reveal it by X' is rounded down to what it shows, so a reveal at X holds"""
    for duration, text in ((3.0, "ALPHA"), (7.6, KEY), (5.2, "云账单降了四成")):
        items, add = collect()
        check.text_hold_checks("S01", [reveal_tween(duration - 0.5, text=text)], duration, add)
        x = float(re.search(r"reveal it by ([\d.]+)s", items[0]["msg"]).group(1))
        items, add = collect()
        check.text_hold_checks("S01", [reveal_tween(x, text=text)], duration, add)
        assert items == [], (duration, text, x, items)


@pytest.mark.parametrize("duration", [3.0, 7.6])
def test_browser_reveal_clamped_by_fl_at_passes(pinned_browser, tmp_path, duration, capsys):
    """a late cue clamped by FL.at(cue, move, text) in a real browser render passes the hold check, with no manual
    offset: the clamp lands the text exactly on the boundary"""
    import film
    from mv_fixtures import PAGE, load_sb, save_sb, write_voice
    from mv_fixtures import make_project as make_film
    root = str(tmp_path / "film")
    make_film(root, n=1, duration=duration)
    sb = load_sb(root)
    sb["width"], sb["height"], sb["fps"] = 1920, 1080, 30
    narration = " ".join(f"w{k}" for k in range(1, 30))           # w20 is spoken at 5.85 s: later than the clamp
    sb["scenes"][0]["narration"] = narration
    save_sb(root, sb)
    write_voice(root, "S01", narration)
    film.write(root)
    page = PAGE.format(sid="S01", text="ALPHA", kw="w20").replace('FL.at("w20", 0.5)', 'FL.at("w20", 0.5, "ALPHA")')
    open(os.path.join(root, "scenes", "S01.html"), "w", encoding="utf-8").write(page)
    res = render.preview_scenes(root, ["S01"], 1, probe=True, log=lambda m: None)["S01"]
    at = next(rv["at"] for tw in res["tweens"] for rv in tw.get("reveals", []) if rv["text"] == "ALPHA")
    assert at == pytest.approx(duration - check.required_hold("ALPHA")[0], abs=0.001)    # clamped onto the boundary
    assert check.main(["--project", root, "--scene", "S01"]) == 0
    assert "key text" not in capsys.readouterr().out
