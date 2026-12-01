"""A global look change is declared as the shared files; every other slide stays guarded.

From a clean-room trial: cards/revise.md mapped 「整体字再大一点」 (a shared.css change) to
"all slides plus --shared", so the guard had nothing to compare, and a slide split in the
same revision was never guarded. A revision is now "shared + these slides": --shared lets
the shared files change, --scope names only the slides whose content changes, the guard
still compares every other slide's source with the base, and cut names the slides the
shared change made look different (render_changed). open says so when --shared comes with
every slide in the scope.

Real scripts and the real browser; the built-in probe.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import (adopt_small, env, need_browser, replace_in_slide, run,  # noqa: E402
                              section_of, deck_text, set_deck_text)

__all__ = ["env"]

SKILL = Path(__file__).resolve().parent.parent


def test_a_global_change_keeps_every_other_slide_guarded(env, capsys):
    need_browser()
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    # 「整体字再大一点，再把第 2 页拆成两页」: shared.css, plus slide 2 and one new slide
    code, opened = run(["open", "--dir", str(d), "--shared", "--scope", ids[1], "--add", "1",
                        "--note", "larger type; split slide 2"], capsys)
    assert code == 0, opened
    assert "scope_note" not in opened
    css = d / ".pollinate-draft" / "shared.css"
    css.write_text(css.read_text(encoding="utf-8").replace("font:12px", "font:15px"), encoding="utf-8")
    text = deck_text(d)
    two = section_of(text, ids[1])
    set_deck_text(d, text.replace(two, two + "<section>\n  <h2>Bravo, part two</h2>\n</section>\n"))
    # a slip in the same revision: slide 4's own source, outside the scope
    replace_in_slide(d, ids[3], "Slide Delta text", "Slide Delta text, edited")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 1, out
    assert [(v["slide"], v["kind"]) for v in out["guard"]["violations"]] == [(ids[3], "modified")]

    replace_in_slide(d, ids[3], "Slide Delta text, edited", "Slide Delta text")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    # every slide outside the scope looks different (larger type) and is named, not slide 2
    assert [c["slide"] for c in out["render_changed"]] == [ids[0], ids[2], ids[3]]


def test_open_says_when_shared_names_every_slide(env, capsys):
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    code, out = run(["open", "--dir", str(d), "--shared", "--scope", ",".join(ids)], capsys)
    assert code == 0, out
    assert "guard checks no slide" in out["scope_note"]
    # declared as the shared files only: no note, and the scope is empty
    run(["close", "--dir", str(d)], capsys)
    code, out = run(["open", "--dir", str(d), "--shared"], capsys)
    assert code == 0 and out["open"]["scope"] == [] and out["open"]["shared"] is True, out
    assert "scope_note" not in out


def test_open_without_scope_needs_something_to_change(env, capsys):
    d = env["tmp"] / "deck"
    adopt_small(d, capsys)
    code, out = run(["open", "--dir", str(d)], capsys)
    assert code == 2 and out is None


def test_revise_card_declares_a_look_change_as_shared_files():
    card = (SKILL / "cards" / "revise.md").read_text(encoding="utf-8")
    row = next(line for line in card.splitlines() if "整体字再大一点" in line)
    scope = row.rsplit("|", 2)[-2]
    assert "--shared" in scope and "no slide" in scope, row
    assert not re.search(r"\ball slides\b|\bevery slide\b|the slides, and", scope), row
    assert "render_changed" in card
