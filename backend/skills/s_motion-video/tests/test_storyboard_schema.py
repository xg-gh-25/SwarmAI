"""scenes[].duration is tts.py's to write: a storyboard checked before voicing may leave it out, and every step after
voicing (film.py, check.py without --storyboard, mix.py) still stops without it and names tts.py.
Run: python3 -m pytest tests/test_storyboard_schema.py -q   (from the skill directory)"""
import json
import os

import pytest

from mv_fixtures import SKILL

import check  # noqa: E402  (mv_fixtures puts scripts/ on the path)
import film  # noqa: E402
import mix  # noqa: E402

jsonschema = pytest.importorskip("jsonschema")
SCHEMA = json.load(open(os.path.join(SKILL, "schemas", "storyboard.schema.json"), encoding="utf-8"))


def storyboard(with_duration):
    scenes = []
    for i, n in enumerate(["先配好音，再画面跟着声音走。", "快，不是目的。", ""]):
        s = {"id": f"S{i + 1:02d}", "title": "测试", "narration": n, "visual": "v", "shot_type": "statement",
             "transition": "cut"}
        if with_duration is not None:
            s["duration"] = with_duration
        scenes.append(s)
    return {"title": "时长", "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
            "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural"}, "bgm": None,
            "captions": True, "target_seconds": 12, "scenes": scenes}


def project(tmp_path, sb):
    p = tmp_path / "film"
    p.mkdir()
    (p / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    return p


def test_schema_takes_a_storyboard_before_voicing():
    """no duration key, or null, before tts.py: the schema accepts both; a number below the minimum is still refused"""
    validator = jsonschema.Draft202012Validator(SCHEMA)
    sb = storyboard(None)
    sb["scenes"][2]["duration"] = 3.0                  # the scene without narration has its hand-set length
    assert list(validator.iter_errors(sb)) == []
    assert list(validator.iter_errors(storyboard(None) | {"scenes": [dict(s, duration=None) for s in sb["scenes"]]})) == []
    bad = storyboard(1.0)
    assert any("minimum" in e.message or "less than" in e.message for e in validator.iter_errors(bad))


def test_storyboard_check_before_voicing_passes_without_durations(tmp_path, capsys):
    sb = storyboard(None)
    sb["scenes"][2]["duration"] = 3.0
    p = project(tmp_path, sb)
    assert check.main(["--project", str(p), "--storyboard"]) == 0
    out = capsys.readouterr().out
    assert "is a required property" not in out and "duration not set yet: estimated" in out


def test_duration_required_after_voicing(tmp_path, capsys):
    """from film.py on, a scene without a duration stops the step, naming tts.py"""
    p = project(tmp_path, storyboard(None))
    assert check.main(["--project", str(p), "--no-render"]) == 1
    rep = json.load(open(p / "review" / "check.json", encoding="utf-8"))
    assert sum("duration is not set: run tts.py" in x["msg"] for x in rep["storyboard"]) == 3
    with pytest.raises(film.UsageError, match="run tts.py"):
        film.write(str(p))
    with pytest.raises(mix.MixError, match="run tts.py"):
        mix.timeline(storyboard(None)["scenes"], 30)
