"""What a failed cut and a render preview leave for review, as INSTRUCTIONS § 2 says.

From a clean-room trial: review/failed-v001-try1/ was deleted by the next passing cut,
though INSTRUCTIONS says the last failed cut's outputs are kept, and a render preview kept
no measure.json, so a reviewer had nothing to read the measurements from. The last failed
cut's outputs (and the checks, guard and measure it was judged by) now stay until the next
failed cut replaces them; a preview keeps its measure.json and checks.json until the next
render or a passing cut.

Real scripts and the real browser; the built-in probe.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import adopt_small, env, need_browser, replace_in_slide, run  # noqa: E402

__all__ = ["env"]

SKILL = Path(__file__).resolve().parent.parent


def _cut(d, capsys):
    return run(["cut", "--dir", str(d), "--formats", "png"], capsys)


def test_the_last_failed_cut_outputs_outlive_a_passing_cut(env, capsys):
    need_browser()
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    replace_in_slide(d, ids[2], "Charlie", "Charlie changed")           # outside the scope
    assert _cut(d, capsys)[0] == 1
    failed = d / "review" / "failed-v002-try1"
    assert list((failed / "slides").glob("*.png"))
    judged = {n: json.loads((failed / n).read_text(encoding="utf-8")) for n in ("checks.json", "guard.json", "measure.json")}
    assert judged["guard.json"]["ok"] is False and len(judged["measure.json"]["slides"]) == 4

    replace_in_slide(d, ids[2], "Charlie changed", "Charlie")
    replace_in_slide(d, ids[1], "Bravo text", "Bravo text, better")
    code, out = _cut(d, capsys)
    assert code == 0 and out["version"] == "v002", out
    assert list((failed / "slides").glob("*.png")) and (failed / "measure.json").is_file()

    # the next failed cut replaces it
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    replace_in_slide(d, ids[3], "Delta", "Delta changed")
    assert _cut(d, capsys)[0] == 1
    assert [p.name for p in (d / "review").glob("failed-*")] == ["failed-v003-try1"]


def test_render_keeps_its_measure(env, capsys):
    need_browser()
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    replace_in_slide(d, ids[1], "Bravo text", "Bravo text, better")
    code, out = run(["render", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    preview = d / "review" / "render"
    measure = json.loads((preview / "measure.json").read_text(encoding="utf-8"))
    checks = json.loads((preview / "checks.json").read_text(encoding="utf-8"))
    assert [m["slide"] for m in measure["slides"]] == ids and checks["ok"] is True
    # a passing cut replaces the preview with the version's own evidence
    assert _cut(d, capsys)[0] == 0
    assert not preview.exists()


def test_instructions_say_what_review_keeps_and_how_long():
    text = (SKILL / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    block = text[text.index("  review/"):text.index("```", text.index("  review/"))]
    assert "failed-<id>/" in block and "until the next failed cut" in block, block
    assert "measure.json" in block and "render/" in block, block
