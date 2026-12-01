"""Small fixes from a clean-room trial: the page language at init, a registry that keeps
works whose folder is gone, the font cache the docs name, and what the docs say a
conflict is."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import SKILL, env, run, work, work_render  # noqa: E402

__all__ = ["env"]


@pytest.mark.parametrize("title, lang", [("SwarmAI 年度回顾", "zh"), ("プレゼン資料", "ja"),
                                         ("발표 자료", "ko"), ("Quarterly review", "en")])
def test_init_sets_the_page_language_from_the_title(env, capsys, title, lang):
    d = env["tmp"] / lang
    assert run(["init", "--dir", str(d), "--kind", "deck", "--title", title], capsys)[0] == 0
    assert f'<html lang="{lang}">' in (d / "src" / "deck.html").read_text(encoding="utf-8")


def test_the_registry_drops_works_whose_folder_is_gone(env, capsys):
    a, b = env["tmp"] / "a", env["tmp"] / "b"
    run(["init", "--dir", str(a), "--kind", "poster", "--title", "A"], capsys)
    run(["init", "--dir", str(b), "--kind", "poster", "--title", "B"], capsys)
    shutil.rmtree(b)
    c = env["tmp"] / "c"
    run(["init", "--dir", str(c), "--kind", "poster", "--title", "C"], capsys)
    stored = json.loads(work.registry_path().read_text(encoding="utf-8"))
    assert [w["path"] for w in stored["works"]] == [str(a.resolve()), str(c.resolve())]   # register prunes
    shutil.rmtree(c)
    code, out = run(["list"], capsys)
    assert code == 0 and [w["path"] for w in out["works"]] == [str(a.resolve())]
    stored = json.loads(work.registry_path().read_text(encoding="utf-8"))
    assert [w["path"] for w in stored["works"]] == [str(a.resolve())]


def test_the_font_cache_the_instructions_name(monkeypatch, tmp_path):
    monkeypatch.delenv("POLLINATE_FONT_CACHE", raising=False)
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    assert work_render.font_cache_dir() == tmp_path / "data" / "cache" / "fonts"
    monkeypatch.setenv("POLLINATE_FONT_CACHE", str(tmp_path / "fonts"))
    assert work_render.font_cache_dir() == tmp_path / "fonts"
    text = (SKILL / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "POLLINATE_FONT_CACHE" in text and "$SWARM_DATA_DIR/cache/fonts" in text


def test_the_docs_say_a_conflict_is_per_slide_and_why():
    """Item 4 of the trial: no merge inside one slide; the cards say so, with the reason."""
    cut = (SKILL / "cards" / "cut.md").read_text(encoding="utf-8")
    assert "per slide" in cut and "no merge inside a slide" in cut
