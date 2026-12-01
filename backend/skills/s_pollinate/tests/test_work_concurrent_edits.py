"""The person edits the deck while a revision is open (the agent works on its own draft).

E1: a slide the person edited outside the scope was reported by cut as the agent's
out-of-scope change, and the skill told the agent to undo it. E2: a slide the person edited
inside the scope was replaced by the agent's version with nothing saying so.

The agent writes where ``open`` tells it to (``edit`` in open's output: its draft); a work
opened by an older work.py has no ``edit`` and the agent writes the source itself. The
person always writes the source (``src/deck.html``).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import (  # noqa: E402
    adopt_small, env, meta, run, section_of, version, work,
)

__all__ = ["env"]


@pytest.fixture
def stub_render(monkeypatch):
    """Render nothing: make the output folders cut moves, and record the calls."""
    calls = []

    def fake(src_root, rel, kind, size, out, review, formats, **kwargs):
        calls.append((Path(src_root), rel, (Path(src_root) / rel).read_bytes()))
        Path(out).mkdir(parents=True, exist_ok=True)
        if review is not None:
            Path(review).mkdir(parents=True, exist_ok=True)
        return {"outputs": {}, "findings": [], "probe": {}, "measure": []}

    monkeypatch.setattr(work.work_render, "render", fake)
    return calls


@pytest.fixture
def deck(env, capsys):
    d = env["tmp"] / "deck"
    ids = adopt_small(d, capsys)
    return d, ids


def deck_text(d: Path) -> str:
    """The person's file (the work's source), whatever is open."""
    return (d / "src" / "deck.html").read_text(encoding="utf-8")


def set_deck_text(d: Path, text: str) -> None:
    (d / "src" / "deck.html").write_text(text, encoding="utf-8")


def _agent_file(d: Path, opened: dict) -> Path:
    return Path(opened["edit"]) if opened.get("edit") else d / "src" / "deck.html"


def _edit(path: Path, sid: str, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    sec = section_of(text, sid)
    assert old in sec
    path.write_text(text.replace(sec, sec.replace(old, new)), encoding="utf-8")


def _cut(d: Path, capsys, *extra):
    return run(["cut", "--dir", str(d), "--formats", "png", *extra], capsys)


def _current_source(d: Path) -> str:
    m = meta(d)
    return (d / ".versions" / m["current"] / "src" / "deck.html").read_text(encoding="utf-8")


# ── E1 ─────────────────────────────────────────────────────────────────────

def test_person_edit_outside_scope_is_kept_not_a_violation(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1], "--note", "reword"], capsys)
    assert code == 0, opened
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    _edit(d / "src" / "deck.html", ids[3], "Delta", "Delta, by the person")    # the person, meanwhile
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert out["guard"]["violations"] == []
    for text in (deck_text(d), _current_source(d)):
        assert "Delta, by the person" in text and "Bravo, by the agent" in text
    v = version(d, meta(d)["current"])
    assert v["by"] == "agent" and v["folded"] == [ids[3]]


def test_agents_own_out_of_scope_change_still_fails_and_leaves_the_source(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    assert code == 0, opened
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    _edit(_agent_file(d, opened), ids[2], "Charlie", "Charlie tidied by the agent")
    before = deck_text(d)
    code, out = _cut(d, capsys)
    assert code == 1
    assert [(v["slide"], v["kind"]) for v in out["guard"]["violations"]] == [(ids[2], "modified")]
    assert meta(d)["current"] == "v001" and meta(d)["open"] is not None
    if opened.get("edit"):
        assert deck_text(d) == before            # a failed cut never writes the person's file


def test_person_edits_shared_file_without_shared_flag_is_folded(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[0]], capsys)
    assert code == 0, opened
    _edit(_agent_file(d, opened), ids[0], "Alpha", "Alpha, by the agent")
    css = d / "src" / "shared.css"
    css.write_text(css.read_text(encoding="utf-8") + "h2{color:#c00}\n", encoding="utf-8")
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert "h2{color:#c00}" in css.read_text(encoding="utf-8")
    assert "Alpha, by the agent" in deck_text(d)


def test_person_moves_a_slide_while_the_agent_edits_content(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    assert code == 0, opened
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    text = deck_text(d)
    last = section_of(text, ids[3])
    set_deck_text(d, text.replace(last, "").replace(section_of(text, ids[0]), last + section_of(text, ids[0])))
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert meta(d)["slides"] == [ids[3], ids[0], ids[1], ids[2]]
    assert "Bravo, by the agent" in deck_text(d)


# ── E2 ─────────────────────────────────────────────────────────────────────

def _agent_rewrites(path: Path, sid: str, read_before: str, new_title: str) -> None:
    """The agent replaces the whole slide with its version, made from the text it read."""
    text = path.read_text(encoding="utf-8")
    mine = read_before.replace("<h2>Bravo</h2>", f"<h2>{new_title}</h2>")
    path.write_text(text.replace(section_of(text, sid), mine), encoding="utf-8")


def test_person_edit_inside_scope_stops_the_cut_and_is_kept(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    assert code == 0, opened
    agent_file = _agent_file(d, opened)
    read = section_of(agent_file.read_text(encoding="utf-8"), ids[1])          # the agent reads
    _edit(d / "src" / "deck.html", ids[1], "Slide Bravo text", "the person's own words")   # the person
    _agent_rewrites(agent_file, ids[1], read, "Bravo, new title")              # the agent writes
    code, out = _cut(d, capsys)
    assert code == 1, out
    assert out["status"] == "conflict" and [c["slide"] for c in out["conflicts"]] == [ids[1]]
    assert "the person's own words" in deck_text(d)
    m = meta(d)
    assert m["current"] == "v001" and m["open"] is not None and len(m["versions"]) == 1


def test_override_after_the_person_chose_the_revision(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    agent_file = _agent_file(d, opened)
    read = section_of(agent_file.read_text(encoding="utf-8"), ids[1])
    _edit(d / "src" / "deck.html", ids[1], "Slide Bravo text", "the person's own words")
    _agent_rewrites(agent_file, ids[1], read, "Bravo, new title")
    assert _cut(d, capsys)[0] == 1
    code, out = _cut(d, capsys, "--override", ids[1])
    assert code == 0, out
    assert "Bravo, new title" in deck_text(d) and "the person's own words" not in deck_text(d)
    assert version(d, meta(d)["current"])["overrode"] == [ids[1]]


def test_same_change_on_both_sides_is_not_a_conflict(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo fixed")
    _edit(d / "src" / "deck.html", ids[1], "Bravo", "Bravo fixed")
    code, out = _cut(d, capsys)
    assert code == 0, out


def test_override_names_only_known_ids(deck, capsys, stub_render):
    d, ids = deck
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png", "--override", "s-nope"]) == 2


def test_source_changed_during_cut_is_not_overwritten(deck, capsys, stub_render, monkeypatch):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    real = work.guard

    def guard_then_person_saves(*a, **k):
        _edit(d / "src" / "deck.html", ids[2], "Charlie", "Charlie saved mid-cut")
        return real(*a, **k)

    monkeypatch.setattr(work, "guard", guard_then_person_saves)
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png"]) == 2
    assert "Charlie saved mid-cut" in deck_text(d) and "Bravo, by the agent" not in deck_text(d)
    assert meta(d)["current"] == "v001"


# ── the draft itself ───────────────────────────────────────────────────────

def test_render_while_open_renders_the_draft(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    assert code == 0 and opened["edit"]
    capsys.readouterr()
    Path(opened["edit"]).write_text(Path(opened["edit"]).read_text(encoding="utf-8")
                                    .replace("Bravo", "Bravo in the draft"), encoding="utf-8")
    assert work.main(["render", "--dir", str(d), "--formats", "png"]) == 0
    _root, _rel, rendered = stub_render[-1]
    assert rendered == Path(opened["edit"]).read_bytes()      # the draft, not the source
    assert b"Bravo in the draft" not in (d / "src" / "deck.html").read_bytes()


def test_passing_cut_removes_the_draft_and_new_slide_ids_are_assigned(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", "", "--add", "1"], capsys)
    draft = Path(opened["edit"])
    text = draft.read_text(encoding="utf-8")
    draft.write_text(text.replace("</body>", "<section>\n  <h2>Echo</h2>\n</section>\n</body>"),
                     encoding="utf-8")
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert len(meta(d)["slides"]) == 5 and "Echo" in deck_text(d)
    assert not draft.exists() and meta(d)["open"] is None
    assert ".pollinate-draft/" in (d / ".gitignore").read_text(encoding="utf-8").splitlines()


# ── order, layouts and older revisions ─────────────────────────────────────

def test_agent_adds_a_slide_while_the_person_deletes_one(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", "", "--add", "1"], capsys)
    draft = Path(opened["edit"])
    draft.write_text(draft.read_text(encoding="utf-8").replace(
        "</body>", '<section data-slide-id="s-e0e0">\n  <h2>Echo</h2>\n</section>\n</body>'),
        encoding="utf-8")
    text = deck_text(d)
    set_deck_text(d, text.replace(section_of(text, ids[0]), ""))              # the person
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert meta(d)["slides"] == ids[1:] + ["s-e0e0"]
    assert out["folded"] == [ids[0]]


def test_both_moving_slides_differently_is_an_order_conflict(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ",".join(ids)], capsys)
    draft = Path(opened["edit"])
    t = draft.read_text(encoding="utf-8")
    a, b = section_of(t, ids[0]), section_of(t, ids[1])
    draft.write_text(t.replace(a + b, b + a), encoding="utf-8")                # the agent swaps 1 and 2
    t = deck_text(d)
    c, e = section_of(t, ids[2]), section_of(t, ids[3])
    set_deck_text(d, t.replace(c + e, e + c))                                  # the person swaps 3 and 4
    before = deck_text(d)
    code, out = _cut(d, capsys)
    assert code == 1 and out["status"] == "conflict"
    assert [x["slide"] for x in out["conflicts"]] == ["order"]
    assert deck_text(d) == before


def test_adopted_folder_person_edit_is_kept_and_new_image_travels(env, capsys, stub_render):
    d = env["tmp"] / "assets"
    d.mkdir()
    (d / "talk.html").write_text('<section><img src="a.png"></section>\n<section>two</section>\n')
    (d / "a.png").write_bytes(b"a")
    (d / "b.png").write_bytes(b"b")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "talk.html"], capsys)
    s1, s2 = out["slides"]
    code, opened = run(["open", "--dir", str(d), "--scope", s1], capsys)
    assert Path(opened["edit"]) == d / ".pollinate-draft" / "talk.html"
    draft = Path(opened["edit"])
    draft.write_text(draft.read_text().replace('src="a.png"', 'src="b.png"'))   # the agent
    (d / "talk.html").write_text((d / "talk.html").read_text().replace("two", "two, the person's"))
    code, out = _cut(d, capsys)
    assert code == 0, out
    text = (d / "talk.html").read_text()
    assert 'src="b.png"' in text and "two, the person's" in text
    snap = d / ".versions" / meta(d)["current"] / "src"
    assert (snap / "b.png").read_bytes() == b"b" and (snap / "a.png").read_bytes() == b"a"


def test_revision_opened_by_an_older_work_py_keeps_the_old_guard(deck, capsys, stub_render):
    d, ids = deck
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    m = meta(d)
    for key in ("draft", "start"):
        m["open"].pop(key)
    (d / "work.json").write_text(__import__("json").dumps(m), encoding="utf-8")
    _edit(d / "src" / "deck.html", ids[2], "Charlie", "Charlie changed")
    code, out = _cut(d, capsys)
    assert code == 1
    assert [(v["slide"], v["kind"]) for v in out["guard"]["violations"]] == [(ids[2], "modified")]
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png", "--override", ids[2]]) == 2


# ── review round 1: the draft's lifecycle, layouts and the person's file ───

def test_open_never_deletes_a_folder_it_did_not_make(deck, capsys, stub_render):
    d, ids = deck
    mine = d / ".pollinate-draft"
    mine.mkdir()
    (mine / "notes.txt").write_text("the person's notes")
    capsys.readouterr()
    assert work.main(["open", "--dir", str(d), "--scope", ids[1]]) == 2
    assert "was not made by work.py" in capsys.readouterr().err
    assert (mine / "notes.txt").read_text() == "the person's notes"


def test_lost_draft_after_open_mine_is_rebuilt_as_it_was_at_open(deck, capsys, stub_render):
    d, ids = deck
    _edit(d / "src" / "deck.html", ids[1], "Bravo", "Bravo, mine before open")
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1], "--mine"], capsys)
    assert code == 0, opened
    __import__("shutil").rmtree(d / ".pollinate-draft")
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png"]) == 2      # the draft is missing
    code, again = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    assert code == 0 and "restored" in again["note"]
    assert "Bravo, mine before open" in Path(again["edit"]).read_text(encoding="utf-8")
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert "Bravo, mine before open" in deck_text(d)


def test_lost_draft_is_not_rebuilt_from_the_persons_later_edits(deck, capsys, stub_render):
    d, ids = deck
    _edit(d / "src" / "deck.html", ids[1], "Bravo", "Bravo, mine before open")
    run(["open", "--dir", str(d), "--scope", ids[1], "--mine"], capsys)
    __import__("shutil").rmtree(d / ".pollinate-draft")
    _edit(d / "src" / "deck.html", ids[3], "Delta", "Delta, the person's")
    capsys.readouterr()
    assert work.main(["open", "--dir", str(d), "--scope", ids[1]]) == 2
    assert "cannot be rebuilt" in capsys.readouterr().err
    assert not (d / ".pollinate-draft").exists() and "Delta, the person's" in deck_text(d)


def test_person_moves_slides_in_a_deck_with_comments_between_slides(env, capsys, stub_render):
    d = env["tmp"] / "talk"
    d.mkdir()
    (d / "talk.html").write_text("<body>\n<section>one</section>\n<!-- two -->\n<section>two</section>\n"
                                 "<!-- three -->\n<section>three</section>\n</body>\n")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "talk.html"], capsys)
    s1, s2, s3 = out["slides"]
    code, opened = run(["open", "--dir", str(d), "--scope", s1], capsys)
    _edit(Path(opened["edit"]), s1, "one", "one, by the agent")
    t = (d / "talk.html").read_text()
    b, c = section_of_any(t, s2), section_of_any(t, s3)
    (d / "talk.html").write_text(t.replace(b, "@@").replace(c, b).replace("@@", c))   # the person swaps 2 and 3
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert meta(d)["slides"] == [s1, s3, s2]
    assert "one, by the agent" in (d / "talk.html").read_text()


def section_of_any(text: str, sid: str) -> str:
    import re
    m = re.search(r'<section data-slide-id="%s".*?</section>' % re.escape(sid), text, re.S)
    assert m, sid
    return m.group(0)


def test_render_of_an_adopted_draft_sees_a_newly_used_folder_file(env, capsys, stub_render):
    d = env["tmp"] / "assets"
    d.mkdir()
    (d / "talk.html").write_text('<section><img src="a.png"></section>\n')
    (d / "a.png").write_bytes(b"a")
    (d / "b.png").write_bytes(b"b")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "talk.html"], capsys)
    code, opened = run(["open", "--dir", str(d), "--scope", out["slides"][0]], capsys)
    draft = Path(opened["edit"])
    draft.write_text(draft.read_text().replace('src="a.png"', 'src="b.png"'))
    seen = {}
    real = stub_render_fn = work.work_render.render

    def look(src_root, rel, *a, **k):
        seen["b"] = (Path(src_root) / "b.png").is_file()
        return stub_render_fn(src_root, rel, *a, **k)

    work.work_render.render = look
    try:
        capsys.readouterr()
        assert work.main(["render", "--dir", str(d), "--formats", "png"]) == 0
    finally:
        work.work_render.render = real
    assert seen["b"] is True


def test_half_saved_person_source_is_named_and_left_alone(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    broken = deck_text(d).replace("</section>", "", 1)
    set_deck_text(d, broken)
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png"]) == 2
    err = capsys.readouterr().err
    assert "the person's source" in err and "Do not edit it yourself" in err
    assert deck_text(d) == broken and meta(d)["current"] == "v001"


def test_a_save_between_the_temp_write_and_the_swap_stops_the_write(deck, capsys, stub_render, monkeypatch):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    real = work.os.chmod

    def chmod_then_person_saves(path, mode):
        real(path, mode)
        if str(path).endswith(".pollinate-tmp"):
            _edit(d / "src" / "deck.html", ids[2], "Charlie", "Charlie saved now")

    monkeypatch.setattr(work.os, "chmod", chmod_then_person_saves)
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png"]) == 2
    assert "Charlie saved now" in deck_text(d) and "Bravo, by the agent" not in deck_text(d)
    assert not list((d / "src").glob("*.pollinate-tmp"))


def test_agent_writing_src_instead_of_its_draft_is_stopped(deck, capsys, stub_render):
    d, ids = deck
    run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(d / "src" / "deck.html", ids[1], "Bravo", "Bravo, written to src by mistake")
    before = deck_text(d)
    capsys.readouterr()
    assert work.main(["cut", "--dir", str(d), "--formats", "png"]) == 2
    assert "has no changes since open" in capsys.readouterr().err
    assert deck_text(d) == before and meta(d)["current"] == "v001"


def test_a_passing_cut_keeps_the_source_files_mode(deck, capsys, stub_render):
    d, ids = deck
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    (d / "src" / "deck.html").chmod(0o640)
    assert _cut(d, capsys)[0] == 0
    assert (d / "src" / "deck.html").stat().st_mode & 0o777 == 0o640


def test_a_defect_on_a_folded_slide_fails_the_cut_and_writes_nothing(deck, capsys, monkeypatch):
    """Who wrote src/ is known by protocol only, so a folded slide is judged like any other."""
    d, ids = deck

    def fake(src_root, rel, kind, size, out, review, formats, **kwargs):
        Path(out).mkdir(parents=True, exist_ok=True)
        if review is not None:
            Path(review).mkdir(parents=True, exist_ok=True)
        text = (Path(src_root) / rel).read_text(encoding="utf-8")
        bad = [{"slide": ids[3], "check": "overflow", "level": "fail", "msg": "runs off", "where": ""}]
        return {"outputs": {}, "findings": bad if "by the person" in text else [], "probe": {},
                "measure": []}

    monkeypatch.setattr(work.work_render, "render", fake)
    code, opened = run(["open", "--dir", str(d), "--scope", ids[1]], capsys)
    _edit(_agent_file(d, opened), ids[1], "Bravo", "Bravo, by the agent")
    _edit(d / "src" / "deck.html", ids[3], "Delta", "Delta, by the person, far too long")
    before = deck_text(d)
    code, out = _cut(d, capsys)
    assert code == 1, out
    assert [f["slide"] for f in out["failed_checks"]] == [ids[3]] and out["folded"] == [ids[3]]
    assert deck_text(d) == before and meta(d)["current"] == "v001"


def test_deleting_a_symlinked_shared_file_removes_the_link_not_its_target(env, capsys, stub_render):
    from test_work_common import make_small_deck
    d = env["tmp"] / "deck"
    make_small_deck(d)
    (d / "src" / "real.css").write_text("h2{color:#123}\n")
    (d / "src" / "alias.css").symlink_to("real.css")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)
    assert code == 0, out
    code, opened = run(["open", "--dir", str(d), "--scope", "", "--shared"], capsys)
    (Path(opened["edit"]).parent / "alias.css").unlink()                     # the agent drops it
    code, out = _cut(d, capsys)
    assert code == 0, out
    assert not (d / "src" / "alias.css").is_symlink() and not (d / "src" / "alias.css").exists()
    assert (d / "src" / "real.css").read_text() == "h2{color:#123}\n"


def test_a_render_that_fails_to_stage_leaves_no_temp_folder(env, capsys, stub_render, monkeypatch):
    d = env["tmp"] / "assets"
    d.mkdir()
    (d / "talk.html").write_text('<section><img src="a.png"></section>\n')
    (d / "a.png").write_bytes(b"a")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "talk.html"], capsys)
    run(["open", "--dir", str(d), "--scope", out["slides"][0]], capsys)
    real = Path.write_bytes

    def fail_in_stage(self, data):
        if ".render-tmp-" in str(self):
            raise OSError("disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", fail_in_stage)
    capsys.readouterr()
    assert work.main(["render", "--dir", str(d), "--formats", "png"]) == 2
    assert not list(d.glob(".render-tmp-*"))
