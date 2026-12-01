"""The first version's fix loop, failed cuts as tries, and work.py close.

From a clean-room trial: after the first cut failed, the next cut refused ("no revision is
open") although no draft exists before the first good version, and the failed attempt
took v001. A failed cut is now a try of the version it would have been (``v001-try1``),
and the agent fixes src/ and cuts again. ``close`` drops an open revision: the draft goes,
the agent's own edits in src/ are put back as the base version has them, and the person's
edits stay.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import (  # noqa: E402
    adopt_small, env, meta, need_browser, run, section_of,
)

__all__ = ["env"]

_DECK = ('<!doctype html>\n<html><head><meta charset="utf-8"><title>T</title>\n'
         '<style>section{width:320px;height:180px;background:#eef;font:12px sans-serif}</style>\n'
         '</head><body>\n<section>\n  <h2>One</h2>\n  {img}\n</section>\n</body></html>\n')


def test_failed_first_cut_is_fixed_and_cut_again(env, capsys):
    need_browser()
    d = env["tmp"] / "first"
    assert run(["init", "--dir", str(d), "--kind", "deck", "--title", "T", "--size", "320x180"], capsys)[0] == 0
    src = d / "src" / "deck.html"
    src.write_text(_DECK.replace("{img}", '<img src="assets/missing.png">'), encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 1 and out["status"] == "failed"
    assert out["version"] == "v001-try1" and out["current"] is None
    assert [f["check"] for f in out["failed_checks"]] == ["local_file"]
    assert (d / ".versions" / "v001-try1" / "checks.json").is_file()
    # the fix goes into src/ (there is no draft before the first good version)
    src.write_text(_DECK.replace("{img}", ""), encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    assert out["version"] == "v001" and out["current"] == "v001"
    m = meta(d)
    assert [(v["id"], v["status"]) for v in m["versions"]] == [("v001-try1", "failed"), ("v001", "ok")]
    # once a version exists, a cut needs an open revision again
    code, _ = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 2


def test_a_second_failed_try_and_the_next_number(env, capsys):
    """Tries count up and never take a version number."""
    import work
    m = {"versions": [{"id": "v001"}, {"id": "v002-try1"}, {"id": "v002-try2"}, {"id": "v001-user"}]}
    assert work.next_version_id(m) == "v002"
    assert work.try_version_id(m, None, "v002") == "v002-try3"


def _edit(path: Path, sid: str, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    sec = section_of(text, sid)
    assert old in sec
    path.write_text(text.replace(sec, sec.replace(old, new)), encoding="utf-8")


def test_close_keeps_person_edits_and_drops_the_agents(env, capsys):
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    src = d / "src" / "deck.html"
    # the agent edited src/ before it opened, and says so (--mine): the revision's own edit
    _edit(src, ids[0], "Alpha", "Alpha by the agent")
    code, opened = run(["open", "--dir", str(d), "--scope", ids[0], "--mine"], capsys)
    assert code == 0
    draft = Path(opened["edit"])
    _edit(draft, ids[1], "Bravo", "Bravo in the draft")
    # the person keeps editing their source
    _edit(src, ids[2], "Charlie", "Charlie by the person")
    code, out = run(["close", "--dir", str(d)], capsys)
    assert code == 0, out
    text = src.read_text(encoding="utf-8")
    assert "Alpha by the agent" not in text and "<h2>Alpha</h2>" in text
    assert "Charlie by the person" in text
    assert "Bravo in the draft" not in text
    assert ids[0] in out["put_back"] and ids[2] in out["kept_person"]
    assert meta(d)["open"] is None and not draft.parent.exists()
    kept = list((d / "review").glob("closed-*/deck.html"))
    assert kept and "Alpha by the agent" in kept[0].read_text(encoding="utf-8")
    # the next open stores the person's edit as theirs, and nothing of the agent's
    code, again = run(["open", "--dir", str(d), "--scope", ""], capsys)
    assert code == 0 and again["changed_by_user"] == [ids[2]]


def test_close_keeps_the_persons_version_of_a_slide_both_changed(env, capsys):
    """The agent's pre-open edit of a slide the person then edited again: the person's."""
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    src = d / "src" / "deck.html"
    _edit(src, ids[0], "Alpha", "Alpha by the agent")
    run(["open", "--dir", str(d), "--scope", ids[0], "--mine"], capsys)
    _edit(src, ids[0], "Alpha by the agent", "Alpha by the person")
    code, out = run(["close", "--dir", str(d)], capsys)
    assert code == 0, out
    assert "Alpha by the person" in src.read_text(encoding="utf-8")
    assert ids[0] in out["kept_person"]


def test_close_puts_back_an_agent_write_to_the_source(env, capsys):
    """A write SwarmAI's record names during the revision is put back by close too."""
    from test_work_agent_writes import agent_write, edited
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    src = d / "src" / "deck.html"
    agent_write(src, edited(src.read_text(encoding="utf-8"), ids[3], "Delta", "Delta injected"))
    code, out = run(["close", "--dir", str(d)], capsys)
    assert code == 0, out
    assert "Delta injected" not in src.read_text(encoding="utf-8")
    assert out["put_back"] == [ids[3]]


def test_close_refuses_an_agent_write_it_cannot_tell_apart(env, capsys, monkeypatch):
    """An unsure entry (its call waited or ran long) may hold the person's save: close
    asks instead of putting anything back."""
    from core import work_write_record
    from test_work_agent_writes import agent_write, edited
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    src = d / "src" / "deck.html"
    monkeypatch.setattr(work_write_record, "UNSURE_AFTER_S", 0.0)
    agent_write(src, edited(src.read_text(encoding="utf-8"), ids[3], "Delta", "Delta maybe theirs"))
    before = src.read_bytes()
    code, _ = run(["close", "--dir", str(d)], capsys)
    assert code == 2 and src.read_bytes() == before and meta(d)["open"] is not None


def test_close_without_an_open_revision_is_refused(env, capsys):
    d = env["tmp"] / "deck"
    adopt_small(d, capsys)
    before = (d / "work.json").read_bytes()
    code, _ = run(["close", "--dir", str(d)], capsys)
    assert code == 2 and (d / "work.json").read_bytes() == before
    assert json.loads(before)["open"] is None
