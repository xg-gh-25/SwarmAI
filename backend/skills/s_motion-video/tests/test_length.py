"""The film's length before and after voicing: the estimate uses the measured speaking rate of the film's own voice
(scripts/speech.py, data/voice-rates.json from real voicings), so a storyboard whose estimate passes lands within its
target band once voiced; and tts.py and check.py report one film length, computed once (scripts/length.py).
Run: python3 -m pytest tests/test_length.py -q   (from the skill directory). No network, no ffmpeg."""
import asyncio
import argparse
import json
import os
import re
import sys
import types

import pytest

from mv_fixtures import SKILL

import calibrate  # noqa: E402  (mv_fixtures puts scripts/ on the path)
import check  # noqa: E402
import length as LEN  # noqa: E402
import speech as SP  # noqa: E402
import tts  # noqa: E402

VOICED = json.load(open(os.path.join(SKILL, "tests", "fixtures", "voiced-films.json"), encoding="utf-8"))


def storyboard(voice, lang, narrations, target=30, durations=None, fps=30):
    scenes = []
    for i, n in enumerate(narrations):
        s = {"id": f"S{i + 1:02d}", "title": "测试" if lang.startswith("zh") else "Test", "narration": n,
             "visual": "v", "shot_type": "statement", "transition": "cut"}
        if durations is not None:
            s["duration"] = durations[i]
        scenes.append(s)
    return {"title": "Length", "lang": lang, "width": 1920, "height": 1080, "fps": fps, "style": "exec-brief",
            "method": "principle", "mode": "explainer", "voice": {"name": voice, "rate": "+0%"}, "bgm": None,
            "captions": True, "target_seconds": target, "scenes": scenes}


# ---------- the measured rates are data, reproducible from their samples

def test_rates_are_reproducible_from_their_samples():
    """every stored voice says how, when and on what it was measured, and refitting its stored samples gives its
    stored model and error (calibrate.py --check)"""
    data = SP.rates()
    assert data["defaults"] == {"zh": "zh-CN-YunxiNeural", "en": "en-US-AndrewNeural"}
    for name, v in data["voices"].items():
        assert v["measured_on"] and "calibrate.py" in v["by"] and "tts.py" in v["by"], name
        texts, _kinds = calibrate.samples(v["lang"])
        assert len(v["samples"]["seconds"]) == len(texts), name
        assert v["corpus"] == SP.corpus_hash(SP.corpus()[v["lang"]]), name
        assert 0 < v["error"]["film"] <= 0.1, name
    assert calibrate.check_stored() == []
    for voice in data["defaults"].values():
        assert voice in data["voices"]


def test_numbers_pauses_and_acronyms_are_read_out():
    """what made the old flat rate wrong: digits are read as words, % as 百分之, an acronym letter by letter, and
    commas and sentence breaks are pauses (only between words: a final mark is no pause)"""
    f = SP.features
    assert f("一千二百", "zh-CN")["syl"] == f("1200", "zh-CN")["syl"] == 4
    assert f("2026 年", "zh-CN")["syl"] == 5 and f("14 天", "zh-CN")["syl"] == 3          # 二零二六年, 十四天
    assert f("85%", "zh-CN")["syl"] == 6 and f("1.5 轮", "zh-CN")["syl"] == 4             # 百分之八十五, 一点五轮
    assert f("GPU 利用率", "zh-CN") == {"syl": 3, "letters": 3, "minor": 0, "major": 0}
    assert f("先查资料，再回答。", "zh-CN") == {"syl": 7, "letters": 0, "minor": 1, "major": 0}
    assert f("先查。再答", "zh-CN")["major"] == 1 and f("先查，", "zh-CN", trailing=True)["minor"] == 1
    assert f("1,200 changes", "en-US")["syl"] == 6 + 2                                      # one thousand two hundred
    assert f("In 2026, it fell.", "en-US") == {"syl": 1 + 5 + 1 + 1, "letters": 0, "minor": 1, "major": 0}


def test_estimate_uses_the_voice_the_film_will_use():
    """two films with the same narration and different voices get their own voice's estimate, and the message
    names the voice and its measurement"""
    text = ["我们只做了三件事：换小规格，用竞价实例，把冷数据挪到便宜的存储。"] * 3
    a = LEN.film(storyboard("zh-CN-YunxiNeural", "zh-CN", text), SP.model("zh-CN-YunxiNeural", "zh-CN"))
    b = LEN.film(storyboard("zh-CN-XiaoxiaoNeural", "zh-CN", text), SP.model("zh-CN-XiaoxiaoNeural", "zh-CN"))
    assert a.seconds != b.seconds
    assert "zh-CN-YunxiNeural's rate measured" in a.message and "zh-CN-XiaoxiaoNeural's rate measured" in b.message
    m = SP.model_of(storyboard("zh-CN-XiaoxiaoNeural", "zh-CN", text))
    assert m.measured and m.source == "zh-CN-XiaoxiaoNeural"


def test_unmeasured_voice_uses_language_default_with_wider_error():
    """a Chinese voice never measured (Xiaohan): the estimate is Yunxi's, with the measured spread between Chinese
    voices added to its error, and says so; a language with no measured voice at all borrows a related one, wider
    still"""
    yunxi = SP.model("zh-CN-YunxiNeural", "zh-CN")
    other = SP.model("zh-CN-XiaohanNeural", "zh-CN")
    assert not other.measured and other.source == "zh-CN-YunxiNeural"
    assert other.error == pytest.approx(yunxi.error + SP.spread("zh")) and SP.spread("zh") > 0
    assert "zh-CN-XiaohanNeural not measured" in other.label() and "spread" in other.label()
    ja = SP.model("ja-JP-NanamiNeural", "ja-JP")
    assert ja.source == "zh-CN-YunxiNeural" and ja.error > other.error - SP.spread("zh")
    assert "no ja voice measured" in ja.label()


def test_polly_zhiyu_is_measured():
    """the Polly fallback voice is measured on Polly itself, not borrowed from an edge voice"""
    zhiyu = SP.model("Zhiyu", "zh-CN")
    assert zhiyu.measured and zhiyu.source == "Zhiyu"
    assert SP.rates()["voices"]["Zhiyu"]["engine"] == "polly"


def test_voice_rate_scales_the_estimate():
    """voice.rate +20 % speaks every term but the clip's fixed part 1/1.2 as long (calibrate.py --rate measured how
    well that holds: kept under rate_checks)"""
    text = "所以我们加了一步：先写验收标准，再让 AI 动手。"
    base, fast = SP.model("zh-CN-YunxiNeural", "zh-CN"), SP.model("zh-CN-YunxiNeural", "zh-CN", "+20%")
    const = base.coef["const"]
    assert fast.seconds(text) - const == pytest.approx((base.seconds(text) - const) / 1.2, abs=0.002)
    checks = SP.rates()["rate_checks"]
    assert abs(checks["zh-CN-YunxiNeural +20%"]["mean"]) < 0.03 and abs(checks["zh-CN-YunxiNeural -20%"]["mean"]) < 0.03


# ---------- a storyboard that passes before voicing lands in its band after

@pytest.mark.parametrize("film", VOICED["films"], ids=lambda f: f["voice"])
def test_passing_storyboard_lands_in_band_after_voicing(film):
    """films voiced for real (never part of the corpus the rates were fitted on): the estimate before voicing is
    within the voice's stored error of the voiced length; with the target at the estimate the pre-voice check
    passes, and the voiced film lands inside the target band"""
    narr = [s["narration"] for s in film["scenes"]]
    model = SP.model(film["voice"], film["lang"])
    durations = [LEN.scene_duration(s["voice_seconds"], film["fps"]) for s in film["scenes"]]
    voiced = LEN.film(storyboard(film["voice"], film["lang"], narr, durations=durations), model).seconds
    before = LEN.film(storyboard(film["voice"], film["lang"], narr), model)
    assert abs(voiced / before.seconds - 1) <= model.error, (voiced, before.seconds, model.error)
    assert before.low <= voiced <= before.high
    target = round(before.seconds)
    before = LEN.film(storyboard(film["voice"], film["lang"], narr, target=target), model)
    after = LEN.film(storyboard(film["voice"], film["lang"], narr, target=target, durations=durations), model)
    assert before.level == "ok" and after.level == "ok", (before.message, after.message)


def test_pre_voice_check_warns_when_the_voiced_film_may_leave_the_band():
    """an estimate inside the band whose measured error reaches past it warns before voicing; one far over fails"""
    narr = [s["narration"] for s in VOICED["films"][0]["scenes"]]
    model = SP.model("zh-CN-YunxiNeural", "zh-CN")
    est = LEN.film(storyboard("zh-CN-YunxiNeural", "zh-CN", narr), model).seconds
    edge = LEN.film(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=est / 1.09), model)
    assert edge.level == "warn" and "once voiced it may land over" in edge.message
    under = LEN.film(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=est / 0.91), model)
    assert under.level == "warn" and "once voiced it may land under" in under.message
    far = LEN.film(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=est / 1.25), model)
    assert far.level == "fail" and "never speed up the voice" in far.message


def test_film_length_counts_pads_holds_and_frames():
    """the length render.py joins: frame-rounded durations, a hand-set hold scene, fades change nothing"""
    sb = storyboard("zh-CN-YunxiNeural", "zh-CN", ["一二三", "", "四五六"], durations=[2.5, 3.0, 4.016], fps=30)
    sb["scenes"][0]["transition"] = "fade"
    L = LEN.film(sb, SP.model_of(sb))
    assert L.seconds == pytest.approx(2.5 + 3.0 + round(4.016 * 30) / 30) and L.estimated == 0 and L.low == L.high


# ---------- tts.py and check.py: one length, one verdict

def _fake_voice(monkeypatch, seconds):
    """tts.run with an edge-tts stand-in and the measured lengths given per spoken text (no network, no ffmpeg)"""
    class Communicate:
        def __init__(self, text, voice, rate="+0%", boundary="WordBoundary"):
            self.text = text

        async def stream(self):
            yield {"type": "audio", "data": self.text.encode("utf-8")}
            yield {"type": "WordBoundary", "offset": int(0.1 * 1e7), "duration": int(0.3 * 1e7), "text": self.text[:2]}
    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate, __version__="test"))
    monkeypatch.setattr(tts, "trim_tail", lambda mp3, keep=tts.TAIL_KEEP: 0.0)
    monkeypatch.setattr(tts, "probe_seconds", lambda mp3: seconds[open(mp3, "rb").read().decode("utf-8")])


def test_tts_and_check_report_the_same_film_length(tmp_path, monkeypatch, capsys):
    """the trial's case: the narration alone is +5 % on a 30 s target, the film with its pads +12 %. tts.py says
    so (never 'ok'), and check.py prints the same line"""
    narr = [f"第{k}段讲解，说清楚一件事。" for k in "一二三四五"]
    secs = {n: 6.3 for n in narr}                                   # 31.5 s of voice, +5 %
    proj = tmp_path / "film"
    proj.mkdir()
    (proj / "storyboard.json").write_text(json.dumps(storyboard("zh-CN-YunxiNeural", "zh-CN", narr), ensure_ascii=False),
                                          encoding="utf-8")
    _fake_voice(monkeypatch, secs)
    rc = asyncio.run(tts.run(argparse.Namespace(project=str(proj), scene=None, force=False, engine=None)))
    out = capsys.readouterr()
    line = next(ln for ln in out.out.splitlines() if ln.startswith("length: "))[len("length: "):]
    assert rc == 0 and "film length 33.50 s vs target_seconds 30 s (+12 %): over the target band" in line, line
    assert "outside its target band" in out.err
    check.main(["--project", str(proj), "--storyboard"])
    rep = json.load(open(proj / "review" / "check-storyboard.json", encoding="utf-8"))
    got = [x for x in rep["storyboard"] if x["msg"].startswith("film length")]
    assert [(x["level"], x["msg"]) for x in got] == [("warn", line)]


def test_tts_fails_a_film_far_over_target(tmp_path, monkeypatch, capsys):
    narr = ["一段很长的讲解。"] * 3
    proj = tmp_path / "film"
    proj.mkdir()
    (proj / "storyboard.json").write_text(json.dumps(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=12),
                                                     ensure_ascii=False), encoding="utf-8")
    _fake_voice(monkeypatch, {narr[0]: 4.8})
    assert asyncio.run(tts.run(argparse.Namespace(project=str(proj), scene=None, force=False, engine=None))) == 1
    assert re.search(r"film length 15\.\d+ s vs target_seconds 12 s \(\+30 %\): more than \+20 % over",
                     capsys.readouterr().out)


# ---------- review: scenes with no narration, no voice chosen yet, a broken rates file

def test_scene_without_narration_or_duration_is_missing_not_estimated():
    """after voicing, a scene with no narration still waits for a hand-set duration: it counts the minimum scene,
    is named as missing, and widens no range (it is not an estimate of a voice)"""
    sb = storyboard("zh-CN-YunxiNeural", "zh-CN", ["一二三四五六七八九十", ""], target=6, durations=[4.0, None])
    del sb["scenes"][1]["duration"]
    L = LEN.film(sb, lambda: pytest.fail("no scene needs the speech model"))
    assert L.estimated == 0 and L.missing == 1 and L.low == L.high == L.seconds == pytest.approx(6.0)
    assert "1 scene(s) without narration have no duration yet" in L.message and "estimated" not in L.message


def test_no_voice_chosen_yet_says_so():
    m = SP.model(None, "zh-CN")
    assert not m.measured and m.source == "zh-CN-YunxiNeural" and m.error > SP.model("zh-CN-YunxiNeural", "zh-CN").error
    assert m.label().startswith("no voice chosen yet") and "spread" in m.label()


def test_broken_rates_file_is_one_line_and_a_voiced_film_does_not_need_it(tmp_path, monkeypatch, capsys):
    """data/voice-rates.json unreadable or incomplete: check.py stops with one line (exit 2); tts.py still reports a
    fully voiced film, which needs no estimate"""
    bad = tmp_path / "voice-rates.json"
    for content in ("{not json", json.dumps({"defaults": {"zh": "nobody", "en": "nobody"}, "voices": {}})):
        bad.write_text(content, encoding="utf-8")
        monkeypatch.setattr(SP, "RATES", str(bad))
        SP.rates.cache_clear()
        SP.spread.cache_clear()
        with pytest.raises(SP.RatesError):
            SP.rates()
        proj = tmp_path / "film"
        proj.mkdir(exist_ok=True)
        narr = ["第一段讲解。", "第二段讲解。"]
        (proj / "storyboard.json").write_text(json.dumps(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=12),
                                                         ensure_ascii=False), encoding="utf-8")
        assert check.main(["--project", str(proj), "--storyboard"]) == 2
        err = capsys.readouterr().err.strip()
        assert len(err.splitlines()) == 1 and err.startswith("error: ") and "voice-rates.json" in err
        _fake_voice(monkeypatch, {n: 5.0 for n in narr})
        assert asyncio.run(tts.run(argparse.Namespace(project=str(proj), scene=None, force=False, engine=None))) == 0
        assert "film length 10.80 s vs target_seconds 12 s" in capsys.readouterr().out
    SP.rates.cache_clear()
    SP.spread.cache_clear()


def test_incomplete_rates_entry_is_refused(tmp_path, monkeypatch):
    """an entry without its measured error or language, or a default that is not measured: RatesError, never a
    KeyError later in the estimate"""
    good = json.load(open(SP.RATES, encoding="utf-8"))
    cases = []
    no_error = json.loads(json.dumps(good))
    del no_error["voices"]["zh-CN-YunxiNeural"]["error"]["film"]
    cases.append((no_error, "no lang or no measured error"))
    no_lang = json.loads(json.dumps(good))
    del no_lang["voices"]["en-US-AndrewNeural"]["lang"]
    cases.append((no_lang, "no lang or no measured error"))
    no_default = json.loads(json.dumps(good))
    no_default["defaults"]["zh"] = "zh-CN-NobodyNeural"
    cases.append((no_default, "is not one of its measured voices"))
    for data, why in cases:
        p = tmp_path / "voice-rates.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(SP, "RATES", str(p))
        SP.rates.cache_clear()
        with pytest.raises(SP.RatesError, match=why):
            SP.rates()
    SP.rates.cache_clear()
    SP.spread.cache_clear()


def test_tts_main_with_a_broken_rates_file_is_one_line(tmp_path, monkeypatch, capsys):
    """tts.py --scene voices one scene and must estimate the other for the film's length: an unreadable rates file is
    then one line and exit 2, never a traceback"""
    bad = tmp_path / "voice-rates.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(SP, "RATES", str(bad))
    SP.rates.cache_clear()
    narr = ["第一段讲解。", "第二段讲解。"]
    proj = tmp_path / "film"
    proj.mkdir()
    (proj / "storyboard.json").write_text(json.dumps(storyboard("zh-CN-YunxiNeural", "zh-CN", narr, target=12),
                                                     ensure_ascii=False), encoding="utf-8")
    _fake_voice(monkeypatch, {n: 5.0 for n in narr})
    monkeypatch.setattr(tts, "tool", lambda name: name)
    monkeypatch.setattr(sys, "argv", ["tts.py", "--project", str(proj), "--scene", "S01"])
    with pytest.raises(SystemExit) as e:
        tts.main()
    err = capsys.readouterr().err.strip().splitlines()
    assert e.value.code == 2 and err[-1].startswith("error: ") and "voice-rates.json" in err[-1]
    assert not any("Traceback" in ln for ln in err)
    SP.rates.cache_clear()
    SP.spread.cache_clear()
