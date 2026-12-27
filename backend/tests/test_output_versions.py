"""core/output_versions: the versions of a session's outputs.

Methodology: real files under tmp_path, the real store under conftest's tmp data dir, real
git repositories. Clocks are moved by back-dating files (``_age``) or passing ``now``.

Questions:
- does a turn's end version a listed file whose content changed with no file_changed event,
  skip an unchanged one without reading it, and catch a change that kept size and mtime;
- do two sessions listing one file share its versions, also when their passes overlap;
- a file deleted and written again, a 20 MB and a 21 MB file, code in a git repository;
- are a person's saves with no turn between them one version, and closed by a turn, a batch
  of comments or somebody else's write;
- do the limits drop the oldest, never an ``n`` twice, and never a safety copy of
  core/preserve; does a crash between copy and index leave no half version;
- is a restore undoable, refused on a changed file, and all or nothing?
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from datetime import datetime

import pytest

from core import output_versions as ov
from core import preserve, saved_copies, session_outputs


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    monkeypatch.setattr(ov, "_CACHE", {})
    monkeypatch.setattr(ov, "_SWEPT", set())


@pytest.fixture
def ws(tmp_path):
    return tmp_path / "ws"


def _list(sid, *paths, kind="content"):
    session_outputs.record(sid, [{"path": p.name, "absolutePath": str(p), "kind": kind,
                                  "operation": "written"} for p in paths])


def _age(*paths, seconds=60):
    """Written a while ago (ctime cannot be set: the racy window is what moves)."""
    t = time.time() - seconds
    for p in paths:
        os.utime(p, (t, t))


def _turn(sid, comments=None):
    """What core/canvas_turn does at a turn's end."""
    changed, code = ov.changed_outputs(sid)
    for root, files in code.items():
        changed += ov.untracked(root, files)
    for p in changed:
        ov.save_after_turn(p, (comments or {}).get(p, 0))
    return changed


def _ns(path):
    return [(v["n"], v["by"], v["why"]["kind"]) for v in ov.history(str(path))]


def _text(v):
    return ov.find(v["id"]).content.read_text()


# ── the end of a turn ────────────────────────────────────────────────────────
def test_a_program_wrote_the_file_and_the_turn_end_versions_it(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    f.write_text("two\n")                     # no file_changed event for this
    _turn("s1")
    _turn("s1")                               # nothing changed: nothing added
    h = ov.history(str(f))
    assert _ns(f) == [(2, "swarm", "turn"), (1, "swarm", "created")]
    assert [v["current"] for v in h] == [True, False]
    assert _text(h[1]) == "one\n" and h[0]["revision"] == saved_copies.sha256_file(f)
    assert set(h[0]) == {"id", "n", "by", "why", "at", "size", "revision", "current"}


def test_unchanged_files_are_not_read(ws, monkeypatch):
    monkeypatch.setattr(ov, "_RACY_NS", 0)
    files = [ws / f"{i}.md" for i in range(3)]
    for f in files:
        f.write_text(f.name)
    _list("s1", *files)
    _turn("s1")
    monkeypatch.setattr(ov, "sha256_file", lambda p: pytest.fail(f"read {p}"))
    assert _turn("s1") == []


def test_a_second_write_in_the_same_clock_tick_is_seen(ws, monkeypatch):
    """Same size, mtime put back: a file looked at while fresh is hashed once more."""
    f = ws / "a.md"
    f.write_text("aaa")
    _list("s1", f)
    monkeypatch.setattr(ov, "_sig", lambda s: [s.st_size, s.st_mtime_ns])      # a ctime that did not move
    _turn("s1")
    st = os.stat(f)
    f.write_text("bbb")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    _turn("s1")
    assert _ns(f)[0][0] == 2


def test_the_answer_to_comments_says_so(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    f.write_text("two\n")
    _turn("s1", {str(f): 3})
    assert ov.history(str(f))[0]["why"] == {"kind": "comments", "count": 3}


def test_two_sessions_list_one_file_and_their_passes_overlap(ws):
    f = ws / "a.md"
    f.write_text("x" * 100_000)
    link = ws / "link.md"
    link.symlink_to(f)                        # one file, two spellings
    _list("s1", f)
    _list("s2", link)
    gate = threading.Barrier(2)

    def go(sid):
        gate.wait()
        _turn(sid)
    ts = [threading.Thread(target=go, args=(s,)) for s in ("s1", "s2")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [v["n"] for v in ov.history(str(f))] == [1]
    assert ov.history(str(link)) == ov.history(str(f))


def test_one_writer_at_a_time(ws, monkeypatch):
    """Two processes' passes on one file: the second waits, then finds it current."""
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    real, copies = ov._copy_in, []

    def slow(*a):
        copies.append(a)
        time.sleep(0.2)
        return real(*a)
    monkeypatch.setattr(ov, "_copy_in", slow)
    ts = [threading.Thread(target=ov.save_after_turn, args=(str(f),)) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [v["n"] for v in ov.history(str(f))] == [1] and len(copies) == 1


def test_deleted_then_written_again(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    f.unlink()
    assert _turn("s1") == []
    assert [v["current"] for v in ov.history(str(f))] == [False]
    f.write_text("two\n")
    _turn("s1")
    assert [v["n"] for v in ov.history(str(f))] == [2, 1]


def test_20_mb_is_versioned_and_21_is_not(ws):
    ok, big = ws / "ok.bin", ws / "big.bin"
    ok.write_bytes(b"\1" * (20 * 1024 * 1024))
    big.write_bytes(b"\1" * (21 * 1024 * 1024))
    _list("s1", ok, big)
    _turn("s1")
    assert len(ov.history(str(ok))) == 1 and ov.history(str(big)) == []
    assert ov.save_for_comments(str(big)) is None


def test_tracked_code_outside_the_workspace_gets_none(ws, tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    code, new, doc = repo / "app.py", repo / "new.py", repo / "README.md"
    inside = ws / "tool.py"
    for f in (code, new, doc, inside):
        f.write_text("x\n")
    subprocess.run(["git", "-C", str(repo), "add", "app.py", "README.md"], check=True)
    _list("s1", code, new, doc, inside, kind="external-diff")
    _turn("s1")
    assert [bool(ov.history(str(f))) for f in (code, new, doc, inside)] == [False, True, True, True]
    assert ov.save_for_comments(str(code)) is None


def test_git_cannot_say_means_no_version(ws, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)        # not a repository git can read
    f = repo / "app.py"
    f.write_text("x\n")
    _list("s1", f, kind="external-diff")
    _turn("s1")
    assert ov.history(str(f)) == []


def test_a_file_being_written_is_left_for_the_next_turn(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    real = saved_copies.shutil.copyfile

    def racing(src, dst):
        f.write_text("other\n")
        return real(src, dst)
    monkeypatch.setattr(saved_copies.shutil, "copyfile", racing)
    _turn("s1")
    assert ov.history(str(f)) == []
    monkeypatch.setattr(saved_copies.shutil, "copyfile", real)
    _turn("s1")
    assert _text(ov.history(str(f))[0]) == "other\n"


def test_the_version_of_a_moment_is_the_content_of_that_moment(ws):
    """Not the copy made by then: the last turn's pass, or the batch's own copy, may come
    after the message was read, of a file nobody had touched since before it."""
    f = ws / "a.md"
    f.write_text("v0\n")
    _list("s1", f)
    _turn("s1")
    time.sleep(0.02)                            # past the file system's clock tick
    before_v1 = datetime.now()
    time.sleep(0.02)
    f.write_text("v1\n")
    time.sleep(0.02)
    read = datetime.now()
    time.sleep(0.02)
    _turn("s1")                                 # copied after the message was read
    os.utime(f)                                 # touched after it too, and not changed
    vid = ov.save_for_comments(str(f))
    time.sleep(0.02)
    f.write_text("the agent's\n")
    assert ov.version_at(str(f), read) == vid and _text({"id": vid}) == "v1\n"
    ov.save_for_comments(str(f))
    f.unlink()
    assert ov.version_at(str(f), read) == vid
    assert _text({"id": ov.version_at(str(f), before_v1)}) == "v0\n"
    assert ov.version_at(str(f), datetime(2020, 1, 1)) is None
    assert ov.version_at(str(ws / "none.md"), read) is None


def test_a_moment_whose_content_a_later_save_replaced_has_no_version(ws):
    """The person's second save took the first one's place: not an older version instead."""
    f = ws / "a.md"
    f.write_text("v0\n")
    _list("s1", f)
    _turn("s1")
    moments = []
    for text in ("p1\n", "p2\n", "p3\n"):
        time.sleep(0.02)
        _person(f, text)
        time.sleep(0.02)
        moments.append(datetime.now())
    assert [ov.version_at(str(f), m) for m in moments] == [None, None, ov.history(str(f))[0]["id"]]


# ── a person's saves ─────────────────────────────────────────────────────────
def _person(f, text, sid="s1"):
    ov._user_save(str(f), sid, False)
    f.write_text(text)
    ov._user_save(str(f), sid, True)


def test_consecutive_saves_are_one_version_until_a_turn(ws):
    f = ws / "a.md"
    f.write_text("v1\n")
    _list("s1", f)
    _person(f, "p1\n")
    first = ov.history(str(f))[0]
    _person(f, "p2\n")
    _person(f, "p3\n")
    h = ov.history(str(f))
    assert _ns(f) == [(2, "person", "edit"), (1, "swarm", "created")]
    assert h[0]["why"] == {"kind": "edit", "count": 3} and _text(h[0]) == "p3\n"
    assert h[0]["id"] == first["id"]
    assert len(list((ov.store_dir() / h[0]["id"][:32]).iterdir())) == 3      # index + 2 copies
    _turn("s1")                                # it changed nothing, and still is a turn
    _person(f, "p4\n")
    assert [v["n"] for v in ov.history(str(f))] == [3, 2, 1]


def test_a_turn_closes_the_persons_version_without_a_change_on_disk(ws, monkeypatch):
    monkeypatch.setattr(ov, "_RACY_NS", 0)      # the file's stats alone would skip it
    f = ws / "a.md"
    f.write_text("v1\n")
    _list("s1", f)
    _person(f, "p1\n")
    _turn("s1")
    _person(f, "p2\n")
    assert [v["n"] for v in ov.history(str(f))] == [3, 2, 1]


def test_a_batch_of_comments_closes_the_persons_version(ws):
    """The batch names that version: a later save must not change what it holds."""
    f = ws / "a.md"
    f.write_text("v1\n")
    _list("s1", f)
    _person(f, "p1\n")
    vid = ov.save_for_comments(str(f))
    _person(f, "p2\n")
    assert ov.find(vid).content.read_text() == "p1\n"
    assert [v["n"] for v in ov.history(str(f))] == [3, 2, 1]


def test_somebody_elses_write_between_two_saves_is_kept(ws):
    f = ws / "a.md"
    f.write_text("v1\n")
    _list("s1", f)
    _person(f, "p1\n")
    f.write_text("a program\n")
    _person(f, "p2\n")
    assert [(_text(v), v["by"]) for v in ov.history(str(f))] == [
        ("p2\n", "person"), ("a program\n", "swarm"), ("p1\n", "person"), ("v1\n", "swarm")]


async def test_only_the_persons_saves_of_listed_outputs(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("v1\n")
    await ov.before_user_save(f, None, "user")          # nobody lists it
    await ov.before_user_save(f, "s1", "user")
    assert ov.history(str(f)) == []
    _list("s1", f)
    await ov.before_user_save(f, "s1", "agent:x")
    await ov.before_user_save(f, object(), "user")      # a direct call's Query default
    assert ov.history(str(f)) == []
    await ov.before_user_save(f, "s1", "user")
    assert len(ov.history(str(f))) == 1
    f.write_text("v2\n")
    await ov.after_user_save(f, None, "user")           # it has versions: no session needed
    assert len(ov.history(str(f))) == 2
    monkeypatch.setattr(ov, "_user_save", lambda *a: 1 / 0)
    await ov.after_user_save(f, "s1", "user")           # never raises


# ── limits ───────────────────────────────────────────────────────────────────
def test_the_oldest_go_and_n_is_never_used_again(ws, monkeypatch):
    monkeypatch.setattr(ov, "MAX_PER_FILE", 3)
    f = ws / "a.md"
    _list("s1", f)
    for i in range(5):
        f.write_text(str(i))
        _turn("s1")
    assert [v["n"] for v in ov.history(str(f))] == [5, 4, 3]
    assert len(ov.prune(now=time.time() + 31 * 86400)) == 3
    assert ov.history(str(f)) == []
    f.write_text("new")
    _turn("s1")
    assert _ns(f) == [(6, "swarm", "turn")]


def test_the_default_limits():
    assert (ov.MAX_PER_FILE, ov.MAX_AGE_DAYS, ov.MAX_STORE_BYTES, ov.MAX_FILE_BYTES) == (
        20, 30, 500 * 1024 * 1024, 20 * 1024 * 1024)


def test_the_total_size_limit_takes_the_oldest_of_all_files_and_copies_none_back(ws, monkeypatch):
    monkeypatch.setattr(ov, "MAX_STORE_BYTES", 250)
    files = [ws / f"{i}.md" for i in range(4)]
    for f in files:
        f.write_bytes(f.name[0].encode() * 100)
        _list("s1", f)
        _turn("s1")
    assert [len(ov.history(str(f))) for f in files] == [0, 0, 1, 1]
    _turn("s1")                                # unchanged: a pruned version is not remade
    assert [len(ov.history(str(f))) for f in files] == [0, 0, 1, 1]


def test_no_limit_of_one_store_reaches_the_other(ws, monkeypatch):
    """At every cap of the versions the safety copies stay, and the other way round."""
    f = ws / "a.md"
    f.write_text("irreplaceable\n")
    safety = preserve.preserve_file(f)
    monkeypatch.setattr(ov, "MAX_STORE_BYTES", 1)
    monkeypatch.setattr(ov, "MAX_PER_FILE", 1)
    _list("s1", f)
    for i in range(3):
        f.write_text(f"v{i}\n")
        _turn("s1")
    ov.prune(now=time.time() + 365 * 86400)
    assert [m["id"] for m in preserve.list_entries()] == [safety.id]
    preserve.restore(safety.id)
    assert f.read_text() == "irreplaceable\n"
    monkeypatch.setattr(ov, "MAX_STORE_BYTES", 10**9)
    _turn("s1")
    kept = ov.history(str(f))
    monkeypatch.setattr(preserve, "MAX_ENTRIES", 0)
    monkeypatch.setattr(preserve, "MAX_STORE_BYTES", 0)
    preserve.prune()
    assert preserve.list_entries() == [] and ov.history(str(f)) == kept and kept


def test_a_crash_between_copy_and_index_leaves_no_half_version(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    f.write_text("two\n")

    def crash(*_a):
        raise KeyboardInterrupt
    write = ov._write
    monkeypatch.setattr(ov, "_write", crash)
    with pytest.raises(KeyboardInterrupt):
        _turn("s1")
    monkeypatch.setattr(ov, "_write", write)
    d = ov.store_dir() / ov.history(str(f))[0]["id"][:32]
    assert [_text(v) for v in ov.history(str(f))] == ["one\n"]
    assert len(list(d.iterdir())) == 3         # the index, its copy and the leftover
    monkeypatch.setattr(ov, "_SWEPT", set())   # the next process
    _turn("s1")
    assert [_text(v) for v in ov.history(str(f))] == ["two\n", "one\n"]
    assert len(list(d.iterdir())) == 3         # the leftover is gone


def test_an_index_that_cannot_be_read_now_is_not_replaced(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    f.write_text("two\n")
    real = ov.os.stat

    def eio(p, *a, **k):
        if str(p).endswith("index.json"):
            raise OSError(5, "Input/output error")
        return real(p, *a, **k)
    with monkeypatch.context() as mp:
        mp.setattr(ov.os, "stat", eio)
        with pytest.raises(OSError):
            ov._save(str(f), by="swarm")
        assert ov.history(str(f)) == [] and ov.prune() == []
    assert [_text(v) for v in ov.history(str(f))] == ["one\n"]


def test_an_index_that_cannot_be_written_leaves_no_copy(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")

    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ov, "_write", full)
    assert ov.save_for_comments(str(f)) is None
    assert [p for p in ov.store_dir().rglob("*") if p.is_file() and p.name != ".lock"] == []


def test_a_file_gone_right_after_its_copy_keeps_the_version(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")
    real = ov._copy_in

    def then_gone(*a):
        name = real(*a)
        f.unlink()
        return name
    monkeypatch.setattr(ov, "_copy_in", then_gone)
    ov.save_after_turn(str(f))
    assert [_text(v) for v in ov.history(str(f))] == ["one\n"]


def test_an_unreadable_index_never_reuses_a_number(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    old = ov.history(str(f))[0]["id"]
    (ov.store_dir() / old[:32] / "index.json").write_text("{", encoding="utf-8")
    _turn("s1")
    assert [v["n"] for v in ov.history(str(f))] == [2] and ov.find(old) is None


# ── ids and restore ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad", ["", "../../etc-1", "a" * 32, "a" * 32 + "-0", "a" * 32 + "-1/..",
                                 "A" * 32 + "-1", "a" * 32 + "-1\n", None, 7])
def test_only_an_id_reaches_the_store(bad, monkeypatch):
    monkeypatch.setattr(ov, "_load", lambda k: pytest.fail(f"looked up {k}"))
    assert ov.find(bad) is None


def _two(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    os.chmod(f, 0o640)
    _list("s1", f)
    _turn("s1")
    f.write_text("two\n")
    _turn("s1")
    return f, ov.history(str(f))[1]["id"]


def test_a_restore_is_a_version_and_can_be_undone(ws):
    f, first = _two(ws)
    f.write_text("unsaved by anyone\n")        # not versioned yet: the restore keeps it
    out = ov.restore(first, saved_copies.sha256_file(f))
    assert f.read_text() == "one\n" and os.stat(f).st_mode & 0o777 == 0o640
    assert out["revision"] == saved_copies.sha256_file(f)
    assert out["version"]["why"] == {"kind": "restore", "n": 1} and out["version"]["by"] == "person"
    h = ov.history(str(f))
    assert [_text(v) for v in h] == ["one\n", "unsaved by anyone\n", "two\n", "one\n"]
    assert h[0]["current"] and not h[3]["current"]
    ov.restore(h[1]["id"], out["revision"])
    assert f.read_text() == "unsaved by anyone\n"
    assert [p.name for p in ws.iterdir()] == ["a.md"]


def test_a_restore_of_a_changed_file_is_refused(ws):
    f, first = _two(ws)
    seen = saved_copies.sha256_file(f)
    f.write_text("changed on disk\n")
    with pytest.raises(ov.Stale):
        ov.restore(first, seen)
    with pytest.raises(ov.Stale):
        ov.restore(first, "")
    assert f.read_text() == "changed on disk\n" and len(ov.history(str(f))) == 2


def test_a_change_while_the_restore_runs_is_refused(ws, monkeypatch):
    f, first = _two(ws)
    seen = saved_copies.sha256_file(f)
    real = ov._save

    def then_someone_writes(*a, **k):
        out = real(*a, **k)
        f.write_text("late\n")
        return out
    monkeypatch.setattr(ov, "_save", then_someone_writes)
    with pytest.raises(ov.Stale):
        ov.restore(first, seen)
    assert f.read_text() == "late\n" and [p.name for p in ws.iterdir()] == ["a.md"]


def test_a_restore_whose_new_version_fails_is_still_done(ws, monkeypatch):
    """The file is written by then: "failed" would leave the editor on a stale revision."""
    f, first = _two(ws)

    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ov, "_copy_in", full)
    out = ov.restore(first, saved_copies.sha256_file(f))
    assert out == {"revision": saved_copies.sha256_file(f), "version": None}
    assert f.read_text() == "one\n"


def test_a_private_file_stays_private_while_it_is_restored(ws):
    f, src = ws / "private.md", ws / "src"
    src.write_text("secret\n")
    seen = []
    saved_copies.put_back(src, str(f), mode=0o600, before=lambda: seen.extend(
        os.stat(p).st_mode & 0o777 for p in ws.glob("private.md.swarm-restore-*")))
    assert seen == [0o600] and os.stat(f).st_mode & 0o777 == 0o600


def test_a_restore_that_could_not_be_undone_is_refused(ws, monkeypatch):
    f, first = _two(ws)
    monkeypatch.setattr(ov, "MAX_FILE_BYTES", 10)
    f.write_text("larger than the limit\n")
    with pytest.raises(ov.NotVersioned):
        ov.restore(first, saved_copies.sha256_file(f))
    assert f.read_text() == "larger than the limit\n"


def test_a_deleted_file_comes_back_and_the_restored_version_survives_the_cap(ws, monkeypatch):
    f, first = _two(ws)
    f.unlink()
    ov.restore(first, "")
    assert f.read_text() == "one\n"
    monkeypatch.setattr(ov, "MAX_PER_FILE", 3)
    f.write_text("three\n")
    ov.restore(first, saved_copies.sha256_file(f))       # the oldest, at the cap
    assert f.read_text() == "one\n"
    assert len(ov.history(str(f))) == 3


def test_the_index_holds_what_the_docs_say(ws):
    f = ws / "a.md"
    f.write_text("one\n")
    _list("s1", f)
    _turn("s1")
    d = ov.store_dir() / ov.history(str(f))[0]["id"][:32]
    rec = json.loads((d / "index.json").read_text())
    assert rec["path"] == str(f) and rec["next"] == 2 and rec["seen"]["stat"] is None
    assert os.stat(d / rec["versions"][0]["file"]).st_mode & 0o077 == 0
