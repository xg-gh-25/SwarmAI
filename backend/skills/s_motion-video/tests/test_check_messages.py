"""check.py's messages say what to do and agree with the comparison behind them: the add-narration hint of a late
cue always asks for some narration when it says the scene grows, and the flat-colour warning prints the number it
compares.
Run: python3 -m pytest tests/test_check_messages.py -q   (from the skill directory)"""
import math
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import check  # noqa: E402
import length as LEN  # noqa: E402

M = check.SPEECH.model("zh-CN-YunxiNeural", "zh-CN")
ADD = re.compile(r"add about (\d+) (?:characters?|words?) of narration after it \(([\d.]+)s\): "
                 r"the scene grows to ([\d.]+)s")


def advice(speech, pause, over, fps=30):
    """hold_advice for a text that lands so it misses the scene end by `over` seconds; the cue starts on the
    first word, so adding narration or revealing it earlier are what is left"""
    d = LEN.scene_duration(speech, fps)
    need = 2.3
    land = d + over - need
    start = land - check.CUE_LAND_S
    return d, land, need, check.hold_advice(start=start, land=land, duration=d, need=need, cjk=3, other=2,
                                            first=start, cue_id="k", show="达标率 85%", rate=M.units_per_s(),
                                            speech=speech, film=(30.0, 30), pause=pause, fps=fps)


def test_hint_never_asks_for_zero_narration():
    """the trial's case: the narration's final pause alone would cover the shortfall, but that pause exists only
    once something is said after it; the hint asked for 0 characters while saying the scene grows"""
    d, land, need, (msg, add_s, _) = advice(speech=8.57, pause=0.3, over=0.1)
    m = ADD.search(msg)
    assert m, msg
    n, grown = int(m.group(1)), float(m.group(3))
    assert n >= 1, msg
    assert d + add_s >= land + need - 1e-6, msg       # following it holds the text
    assert abs(grown - (d + add_s)) <= 0.005           # the length it prints, to the 0.01 s shown


def test_every_add_hint_asks_for_something_and_holds():
    """over a grid of voices, pauses and shortfalls: whenever the hint says the scene grows, it asks for at least
    one unit, and the scene it names holds the text"""
    for speech in (3.1, 5.47, 8.57, 10.9):
        for pause in (0.0, 0.12, 0.3, 0.55):
            for over in (0.01, 0.05, 0.1, 0.3, 0.8, 2.0):
                d, land, need, (msg, add_s, _) = advice(speech, pause, over)
                m = ADD.search(msg)
                assert m, msg
                n, grown = int(m.group(1)), float(m.group(3))
                assert n >= 1 and add_s > 0, (speech, pause, over, msg)
                assert d + add_s >= land + need - 1e-6 and abs(grown - (d + add_s)) <= 0.005, (speech, pause, over, msg)
                assert math.isclose(float(m.group(2)), round(n / M.units_per_s()[0], 1), abs_tol=0.05)


def test_flat_colour_message_agrees_with_comparison(monkeypatch, tmp_path):
    """at the threshold the printed std and the printed threshold agree with the decision: a message says
    'std X < Y' only when X < Y as printed, and no message means the printed value is not below it"""
    still = tmp_path / "S01-b.jpg"
    still.write_bytes(b"")
    for v in (3.9, 3.95, 3.96, 3.994, 3.995, 3.996, 3.9999, 4.0, 4.004, 4.05):
        monkeypatch.setattr(check, "pixel_std", lambda path, v=v: v)
        res = {"tweens": [], "errors": [], "missing": [], "blocked": [], "console": [],
               "stills": [{"path": str(still), "tag": "b", "t": 1.0}]}
        items = check.still_checks(str(tmp_path), {"S01": res}, durations={"S01": 5.0})
        flat = [x["msg"] for x in items if "flat colour" in x["msg"]]
        if flat:
            m = re.search(r"std ([\d.]+) < ([\d.]+)", flat[0])
            assert m and float(m.group(1)) < float(m.group(2)), (v, flat[0])
            assert res["stills"][0]["std"] == float(m.group(1))       # the report keeps the number the message shows
        else:
            assert res["stills"][0]["std"] >= check.BLANK_STD, v
    monkeypatch.setattr(check, "pixel_std", lambda path: 3.5)
    res = {"tweens": [], "errors": [], "missing": [], "blocked": [], "console": [],
           "stills": [{"path": str(still), "tag": "b", "t": 1.0}]}
    assert any("flat colour" in x["msg"] for x in check.still_checks(str(tmp_path), {"S01": res}))
