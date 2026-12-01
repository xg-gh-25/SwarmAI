"""render runs the checks cut runs, and never touches the current version's outputs.

From a clean-room trial: ``render`` reported ``"failed_checks": []`` for a draft that
``cut`` then failed (a nowrap), and ``render --formats png`` wiped out/, so the current
version's PDF and PPTX were gone. render now judges with cut's own check set (the craft
checks, the carry-over from the base, the guard) and writes its preview to
``review/render/``; out/ is written only by a passing cut.

Real scripts, the real browser and the real craft_checks.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import env, need_browser, run, tree_hashes, work  # noqa: E402

__all__ = ["env"]

_SLIDE = ('<section data-slide-id="s-{n}" style="width:960px;height:540px;box-sizing:border-box;'
          'padding:40px 60px;background:#fff;font-family:sans-serif">\n'
          '  <h2 style="font-size:44px;margin:0 0 12px">Title {n}</h2>\n'
          '  <p class="subtitle" style="font-size:26px;margin:0 0 20px;width:{w}px">{sub}</p>\n'
          '  <div style="display:flex;gap:40px;font-size:24px;line-height:1.5">'
          '<div style="flex:1;height:300px;background:#dde">left column text</div>'
          '<div style="flex:1;height:300px;background:#edd">right column text</div></div>\n'
          '</section>\n')


def _deck(d: Path, wrap: bool) -> None:
    sub = "A subtitle that is long enough to wrap onto a second line here" if wrap else "Short subtitle"
    body = "".join(_SLIDE.format(n=f"a{i}", w=420 if wrap and i == 1 else 820, sub=sub if i == 1 else "Short subtitle")
                   for i in range(3))
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "src" / "deck.html").write_text(
        '<!doctype html><html><head><meta charset="utf-8"><title>R</title>'
        '<style>body{margin:0}</style></head><body>\n' + body + '</body></html>\n', encoding="utf-8")


def _real_craft(monkeypatch):
    import craft_checks
    monkeypatch.setattr(work, "_load_craft", lambda: craft_checks)


def _keys(findings):
    return sorted((f["slide"], f["check"], f["where"]) for f in findings)


def test_render_reports_the_checks_cut_runs(env, capsys, monkeypatch):
    need_browser()
    _real_craft(monkeypatch)
    d = env["tmp"] / "deck"
    _deck(d, wrap=False)
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "960x540"], capsys)
    assert code == 0, out
    run(["open", "--dir", str(d), "--scope", "s-a1"], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    _deck(env["tmp"] / "wrapped", wrap=True)
    draft.write_text((env["tmp"] / "wrapped" / "src" / "deck.html").read_text(encoding="utf-8"),
                     encoding="utf-8")
    code_r, rendered = run(["render", "--dir", str(d), "--formats", "png"], capsys)
    code_c, cut = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code_c == 1 and [f["check"] for f in cut["failed_checks"]] == ["nowrap"]
    assert code_r == 1 and _keys(rendered["failed_checks"]) == _keys(cut["failed_checks"])
    assert rendered["guard"]["ok"] is True


def test_render_leaves_the_current_outputs_alone(env, capsys):
    need_browser()
    d = env["tmp"] / "deck"
    _deck(d, wrap=False)
    run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "960x540"], capsys)
    run(["open", "--dir", str(d), "--scope", ""], capsys)
    code, out = run(["cut", "--dir", str(d), "--formats", "html,pdf,png"], capsys)
    assert code == 0, out
    before = tree_hashes(d / "out")
    assert "deck.pdf" in before and "deck.html" in before
    run(["open", "--dir", str(d), "--scope", "s-a0"], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    draft.write_text(draft.read_text(encoding="utf-8").replace("Title a0", "Title a0 new"), encoding="utf-8")
    code, out = run(["render", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    assert tree_hashes(d / "out") == before                       # the current version untouched
    preview = d / "review" / "render"
    assert Path(out["out"]) == preview and len(list((preview / "slides").glob("*.png"))) == 3
    # a passing cut replaces out/ and removes the stale preview
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0 and not preview.exists()
