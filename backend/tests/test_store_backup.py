"""Local versioned snapshots of the workspace stores (core/store_backup)."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import store_backup as sb

T0 = datetime(2026, 12, 3, 0, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(tmp_path):
    ws = tmp_path / "SwarmWS"
    (ws / ".context").mkdir(parents=True)
    (ws / ".context" / "MEMORY.md").write_text("memory v1\n")
    (ws / "Projects" / "Alpha").mkdir(parents=True)
    (ws / "Projects" / "Alpha" / "PROJECT.md").write_text("project v1\n")
    (ws / "Projects" / "Alpha" / "notes.md").write_text("notes v1\n")
    (ws / "Knowledge" / "Library").mkdir(parents=True)
    (ws / "Knowledge" / "Library" / "ref.md").write_text("ref v1\n")
    (ws / "Knowledge" / "Pollinate").mkdir(parents=True)
    (ws / "Knowledge" / "Pollinate" / "not-backed-up.md").write_text("x\n")
    root = tmp_path / "data" / "backups" / "stores"
    bindings = tmp_path / "data" / "bindings"
    bindings.mkdir(parents=True)

    def snap(now, **kw):
        kw.setdefault("min_free", 0)
        return sb.take_snapshot(root=root, workspace=ws, now=now, bindings=bindings, **kw)

    return {"ws": ws, "root": root, "snap": snap, "tmp": tmp_path, "bindings": bindings}


def _data(env, result):
    return env["root"] / result.snapshot / "data"


def _bump(path: Path, text: str, seconds: int = 10) -> None:
    path.write_text(text)
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + seconds * 1_000_000_000))


# ── dedup ──────────────────────────────────────────────────────────────────

def test_unchanged_files_are_hard_links_changed_files_are_new_copies(env):
    r1 = env["snap"](T0)
    assert r1.status == "complete", r1.reason
    assert r1.copied == 4 and r1.linked == 0
    _bump(env["ws"] / "Projects" / "Alpha" / "PROJECT.md", "project v2 longer\n")
    r2 = env["snap"](T0 + timedelta(hours=1))
    assert r2.status == "complete", r2.reason
    assert (r2.copied, r2.linked) == (1, 3)
    d1, d2 = _data(env, r1), _data(env, r2)
    same = "Projects/Alpha/notes.md"
    assert os.stat(d1 / same).st_ino == os.stat(d2 / same).st_ino
    changed = "Projects/Alpha/PROJECT.md"
    assert os.stat(d1 / changed).st_ino != os.stat(d2 / changed).st_ino
    assert (d1 / changed).read_text() == "project v1\n"
    assert (d2 / changed).read_text() == "project v2 longer\n"
    assert not (d1 / "Knowledge" / "Pollinate").exists()


def test_no_hard_links_on_the_file_system_falls_back_to_copies(env, monkeypatch):
    r1 = env["snap"](T0)

    def no_link(*_a, **_k):
        raise OSError(1, "Operation not permitted")
    monkeypatch.setattr(sb.os, "link", no_link)
    r2 = env["snap"](T0 + timedelta(hours=1))
    assert r2.status == "complete", r2.reason
    assert (r2.copied, r2.linked) == (4, 0)
    rel = "Projects/Alpha/notes.md"
    assert os.stat(_data(env, r1) / rel).st_ino != os.stat(_data(env, r2) / rel).st_ino
    assert (_data(env, r2) / rel).read_text() == "notes v1\n"


def test_every_folder_of_the_persons_own_files_is_in_it_and_what_chats_point_to(env):
    """The folders the first version left out, and the files data.db's chats refer to, which are
    beside the database: under a name of their own, and restored to where they were."""
    ws, data = env["ws"], env["root"].parent.parent
    for rel in ("Knowledge/Notes/n.md", "Knowledge/DailyActivity/d.md", "Attachments/2026-12-01/a.png"):
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(rel)
    (data / "attachments").mkdir()
    (data / "attachments" / "ab12").write_text("picture")
    r = env["snap"](T0)
    held = _data(env, r)
    assert (held / "Knowledge/Notes/n.md").is_file() and (held / "Knowledge/DailyActivity/d.md").is_file()
    assert (held / "Attachments/2026-12-01/a.png").is_file()
    assert (held / "chat-attachments/ab12").read_text() == "picture"
    rel = sb._workspace_rel("chat-attachments/ab12", ws)
    assert sb.live_path(env["root"], ws, rel) == data / "attachments" / "ab12"
    second = env["snap"](T0 + timedelta(hours=1))
    assert second.copied == 0, "files that do not change cost nothing again"
    assert not [s for s in sb.SOURCES if s in sb.PRODUCED_MEDIA]


# ── retention ──────────────────────────────────────────────────────────────

def _fake(root: Path, when: datetime, complete: bool = True, partial: bool = False) -> str:
    name = sb._ts(when) + (".partial" if partial else "")
    d = root / name
    (d / "data").mkdir(parents=True)
    if complete and not partial:
        (d / "manifest.json").write_text(json.dumps({"entries": {}}))
        (d / "COMPLETE").write_text("{}")
    return name


def test_retention_keeps_24_hourly_plus_the_last_of_14_days(env):
    root = env["root"]
    now = T0 + timedelta(days=20)
    names = [(_fake(root, now - timedelta(hours=h)), now - timedelta(hours=h))
             for h in range(0, 20 * 24)]
    removed = sb.prune(root, now)
    left = {s.name for s in sb.list_snapshots(root)}
    hourly = {n for n, _ in names[:24]}
    daily = set()
    for d in range(14):
        day = (now - timedelta(days=d)).date()
        on_day = [(w, n) for n, w in names if w.date() == day]
        daily.add(max(on_day)[1])
    assert left == hourly | daily
    assert len(left) == len(hourly | daily) and len(removed) == len(names) - len(left)


def test_retention_with_a_fake_clock_over_real_snapshots(env):
    for h in range(72):                                   # three UTC days, hourly
        assert env["snap"](T0 + timedelta(hours=h)).status == "complete"
    done = [s for s in sb.list_snapshots(env["root"]) if s.complete]
    names = [s.name for s in done]
    expected = {sb._ts(T0 + timedelta(hours=h)) for h in range(48, 72)}
    expected |= {sb._ts(T0 + timedelta(hours=23)), sb._ts(T0 + timedelta(hours=47))}
    assert set(names) == expected


def test_incomplete_snapshots_are_not_counted_and_cost_no_complete_one(env):
    root = env["root"]
    day = T0
    complete = [_fake(root, day + timedelta(hours=h)) for h in range(24)]
    partial = _fake(root, day + timedelta(hours=23, minutes=30), partial=True)
    no_marker = _fake(root, day + timedelta(hours=23, minutes=40), complete=False)
    removed = sb.prune(root, day + timedelta(hours=23, minutes=50))
    assert removed == []
    left = {s.name for s in sb.list_snapshots(root)}
    assert left == set(complete) | {partial, no_marker}


def test_a_failed_snapshot_is_not_complete_and_removes_nothing(env, monkeypatch):
    r1 = env["snap"](T0)
    monkeypatch.setattr(sb, "verify_snapshot", lambda *_a: ["size differs: x"])
    r2 = env["snap"](T0 + timedelta(hours=1))
    assert r2.status == "failed" and "verification failed" in r2.reason
    names = [s.name for s in sb.list_snapshots(env["root"])]
    assert names == [r1.snapshot]
    assert (env["root"] / r1.snapshot / "COMPLETE").is_file()


def test_a_crash_leftover_partial_is_discarded_by_the_next_run(env):
    leftover = _fake(env["root"], T0 - timedelta(hours=1), partial=True)
    r = env["snap"](T0)
    assert r.status == "complete"
    assert not (env["root"] / leftover).exists()


# ── cleanup only under backups/stores ──────────────────────────────────────

def test_prune_removes_nothing_outside_backups_stores(env):
    other = env["tmp"] / "data" / "backups" / "other"
    for h in range(40):
        _fake(other, T0 + timedelta(hours=h))
    assert sb.prune(other, T0 + timedelta(days=30)) == []
    assert len(os.listdir(other)) == 40


def test_prune_leaves_links_and_foreign_entries_in_stores_alone(env):
    root = env["root"]
    root.mkdir(parents=True)
    outside = env["tmp"] / "precious"
    _fake(outside, T0)                                         # looks like a snapshot
    (outside / sb._ts(T0) / "data" / "keep.txt").write_text("keep")
    link = root / sb._ts(T0 - timedelta(days=60))
    os.symlink(outside / sb._ts(T0), link)
    (root / "README.txt").write_text("mine")
    sibling = root.parent / "manual"
    sibling.mkdir()
    (sibling / "x").write_text("x")
    for h in range(30):
        _fake(root, T0 + timedelta(hours=h))
    sb.prune(root, T0 + timedelta(days=1, hours=6))
    assert (outside / sb._ts(T0) / "data" / "keep.txt").read_text() == "keep"
    assert link.is_symlink()
    assert (root / "README.txt").exists() and (sibling / "x").exists()


def test_removal_guard_refuses_everything_but_a_snapshot_dir(env):
    root = env["root"]
    root.mkdir(parents=True)
    with pytest.raises(ValueError):
        sb._removable_snapshot_dir(root, "../other")
    with pytest.raises(ValueError):
        sb._removable_snapshot_dir(root, "README")
    with pytest.raises(ValueError):
        sb._removable_snapshot_dir(env["tmp"], sb._ts(T0))


# ── symlinks and the skip list ─────────────────────────────────────────────

def test_symlinks_are_recorded_not_followed_and_skip_dirs_are_left_out(env):
    ws = env["ws"]
    outside = env["tmp"] / "outside"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"x" * 1000)
    os.symlink(outside, ws / "Projects" / "Alpha" / "linked-dir")
    os.symlink("PROJECT.md", ws / "Projects" / "Alpha" / "alias.md")
    for name in (".git", "node_modules", ".venv", "__pycache__"):
        (ws / "Projects" / "Alpha" / name).mkdir()
        (ws / "Projects" / "Alpha" / name / "f").write_text("skip me")
    mirror = env["bindings"] / "repo"
    mirror.mkdir()
    (mirror / "code.py").write_text("x")
    os.symlink(mirror, ws / "Projects" / "Alpha" / "repo-link")
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    d = _data(env, r) / "Projects" / "Alpha"
    assert (d / "linked-dir").is_symlink()
    assert os.readlink(d / "linked-dir") == str(outside)
    assert os.readlink(d / "alias.md") == "PROJECT.md"
    for name in (".git", "node_modules", ".venv", "__pycache__"):
        assert not os.path.lexists(d / name)
    m = sb.read_manifest(env["root"] / r.snapshot)
    assert m["skipped"] == {".git": 1, "node_modules": 1, ".venv": 1, "__pycache__": 1}
    assert not any("big.bin" in k for k in m["entries"])


def test_a_directory_in_the_bindings_mirror_is_skipped(env):
    mirror = env["ws"] / "Projects" / "Alpha" / "mirror"
    mirror.mkdir()
    (mirror / "f.py").write_text("x")
    r = sb.take_snapshot(root=env["root"], workspace=env["ws"], now=T0, bindings=mirror,
                         min_free=0)
    assert r.status == "complete"
    assert not (_data(env, r) / "Projects" / "Alpha" / "mirror").exists()
    assert sb.read_manifest(env["root"] / r.snapshot)["skipped"] == {"bindings mirror": 1}


# ── SQLite ─────────────────────────────────────────────────────────────────

def test_sqlite_goes_through_the_backup_api_including_its_wal(env):
    db = env["ws"] / "Projects" / "Alpha" / "store.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.executemany("INSERT INTO t VALUES (?)", [(f"row{i}",) for i in range(50)])
    conn.commit()
    assert (db.parent / "store.db-wal").exists()
    r1 = env["snap"](T0)
    assert r1.status == "complete", r1.reason
    copy = _data(env, r1) / "Projects" / "Alpha" / "store.db"
    assert not (copy.parent / "store.db-wal").exists()
    c2 = sqlite3.connect(copy)
    assert c2.execute("SELECT count(*) FROM t").fetchone() == (50,)
    c2.close()
    m = sb.read_manifest(env["root"] / r1.snapshot)
    assert m["entries"]["Projects/Alpha/store.db"]["t"] == "sqlite"
    r2 = env["snap"](T0 + timedelta(hours=1))                  # unchanged: a hard link
    copy2 = _data(env, r2) / "Projects" / "Alpha" / "store.db"
    assert os.stat(copy).st_ino == os.stat(copy2).st_ino
    conn.execute("INSERT INTO t VALUES ('late')")             # only the WAL changes
    conn.commit()
    r3 = env["snap"](T0 + timedelta(hours=2))
    copy3 = _data(env, r3) / "Projects" / "Alpha" / "store.db"
    assert os.stat(copy3).st_ino != os.stat(copy2).st_ino
    c3 = sqlite3.connect(copy3)
    assert c3.execute("SELECT count(*) FROM t").fetchone() == (51,)
    c3.close()
    conn.close()


# ── source changing during the backup ──────────────────────────────────────

def test_a_source_deleted_during_the_backup_is_left_out(env, monkeypatch):
    victim = env["ws"] / "Projects" / "Alpha" / "notes.md"
    real = sb._copy_file

    def deleting(src, dst):
        if Path(src) == victim:
            victim.unlink()
        real(src, dst)
    monkeypatch.setattr(sb, "_copy_file", deleting)
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    m = sb.read_manifest(env["root"] / r.snapshot)
    assert "Projects/Alpha/notes.md" not in m["entries"]
    assert m["counts"]["vanished"] == 1
    assert sb.verify_snapshot(env["root"] / r.snapshot, m) == []


def test_a_source_that_keeps_changing_is_not_captured_and_not_torn(env, monkeypatch):
    victim = env["ws"] / "Projects" / "Alpha" / "notes.md"
    real = sb._copy_file
    n = {"i": 0}

    def changing(src, dst):
        real(src, dst)
        if Path(src) == victim:
            n["i"] += 1
            _bump(victim, "notes " + "x" * n["i"] + "\n", seconds=n["i"])
    monkeypatch.setattr(sb, "_copy_file", changing)
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    assert r.not_captured == {"Projects/Alpha/notes.md": "changed while copying"}
    assert not (_data(env, r) / "Projects" / "Alpha" / "notes.md").exists()
    m = sb.read_manifest(env["root"] / r.snapshot)
    assert sb.verify_snapshot(env["root"] / r.snapshot, m) == []


def test_a_source_changed_once_is_captured_at_its_new_version(env, monkeypatch):
    victim = env["ws"] / "Projects" / "Alpha" / "notes.md"
    real = sb._copy_file
    n = {"i": 0}

    def once(src, dst):
        real(src, dst)
        if Path(src) == victim and n["i"] == 0:
            n["i"] = 1
            _bump(victim, "notes v2 changed\n")
    monkeypatch.setattr(sb, "_copy_file", once)
    r = env["snap"](T0)
    assert r.status == "complete" and r.not_captured == {}
    assert (_data(env, r) / "Projects" / "Alpha" / "notes.md").read_text() == "notes v2 changed\n"


def test_a_torn_copy_fails_verification(env):
    r = env["snap"](T0)
    snap = env["root"] / r.snapshot
    m = sb.read_manifest(snap)
    victim = snap / "data" / "Projects" / "Alpha" / "notes.md"
    victim.unlink()
    victim.write_text("torn")
    (snap / "data" / "Projects" / "extra.md").write_text("extra")
    problems = sb.verify_snapshot(snap, m)
    assert "size differs: Projects/Alpha/notes.md" in problems
    assert "unexpected: Projects/extra.md" in problems


# ── restore ────────────────────────────────────────────────────────────────

def test_restore_renames_the_existing_file_and_writes_a_fresh_copy(env):
    r1 = env["snap"](T0)
    target = env["ws"] / "Projects" / "Alpha" / "PROJECT.md"
    _bump(target, "a mistaken overwrite\n")
    out = sb.restore(env["root"], r1.snapshot, "Projects/Alpha/PROJECT.md", target,
                     now=T0 + timedelta(hours=2))
    assert target.read_text() == "project v1\n"
    aside = target.with_name("PROJECT.md.before-restore-20261203T020000Z")
    assert aside.read_text() == "a mistaken overwrite\n"
    assert out["moved_aside"] == [str(aside)]
    snap_copy = _data(env, r1) / "Projects" / "Alpha" / "PROJECT.md"
    assert os.stat(target).st_ino != os.stat(snap_copy).st_ino
    target.write_text("edited after restore")
    assert snap_copy.read_text() == "project v1\n"


def test_restore_of_a_deleted_directory_and_to_another_destination(env):
    r1 = env["snap"](T0)
    import shutil
    shutil.rmtree(env["ws"] / "Projects" / "Alpha")
    sb.restore(env["root"], r1.snapshot, "Projects/Alpha", env["ws"] / "Projects" / "Alpha")
    assert (env["ws"] / "Projects" / "Alpha" / "notes.md").read_text() == "notes v1\n"
    dest = env["tmp"] / "elsewhere" / "ref.md"
    sb.restore(env["root"], r1.snapshot, "Knowledge/Library/ref.md", dest)
    assert dest.read_text() == "ref v1\n"


def test_restore_moves_a_database_and_its_sidecars_aside(env):
    db = env["ws"] / "Projects" / "Alpha" / "store.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (v)")
    c.execute("INSERT INTO t VALUES (1)")
    c.commit()
    c.close()
    r1 = env["snap"](T0)
    (db.parent / "store.db-wal").write_bytes(b"stale wal")
    out = sb.restore(env["root"], r1.snapshot, "Projects/Alpha/store.db", db, now=T0)
    assert not (db.parent / "store.db-wal").exists()
    assert any(p.endswith("store.db-wal.before-restore-20261203T000000Z")
               for p in out["moved_aside"])
    c = sqlite3.connect(db)
    assert c.execute("SELECT v FROM t").fetchall() == [(1,)]
    c.close()


def test_restore_refuses_unsafe_requests(env):
    r1 = env["snap"](T0)
    with pytest.raises(ValueError):
        sb._workspace_rel("Projects/../../etc/passwd", env["ws"])
    with pytest.raises(ValueError):
        sb._workspace_rel("Knowledge/Pollinate/x.md", env["ws"])
    with pytest.raises(ValueError):
        sb.restore(env["root"], r1.snapshot, "Projects/Alpha/PROJECT.md",
                   env["root"] / r1.snapshot / "data" / "x.md")
    partial = _fake(env["root"], T0 + timedelta(hours=1), partial=True)
    with pytest.raises(ValueError):
        sb.restore(env["root"], partial, "Projects/Alpha/PROJECT.md", env["tmp"] / "y")


def test_versions_lists_a_path_across_snapshots(env):
    env["snap"](T0)
    env["snap"](T0 + timedelta(hours=1))
    _bump(env["ws"] / ".context" / "MEMORY.md", "memory v2\n")
    env["snap"](T0 + timedelta(hours=2))
    rows = sb.versions(env["root"], ".context/MEMORY.md")
    assert [r["changed"] for r in rows] == [True, False, True]
    assert sb.versions(env["root"], "Projects/Alpha")[0]["kind"] == "dir"


def test_cli_list_and_restore(env, monkeypatch, capsys):
    monkeypatch.setattr(sb, "stores_root", lambda: env["root"])
    monkeypatch.setattr(sb, "workspace_root", lambda: env["ws"])
    r1 = env["snap"](T0)
    assert sb.main(["list"]) == 0
    assert r1.snapshot in capsys.readouterr().out
    assert sb.main(["list", ".context/MEMORY.md", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["snapshot"] == r1.snapshot
    (env["ws"] / ".context" / "MEMORY.md").unlink()
    assert sb.main(["restore", r1.snapshot, str(env["ws"] / ".context" / "MEMORY.md")]) == 0
    assert (env["ws"] / ".context" / "MEMORY.md").read_text() == "memory v1\n"
    assert sb.main(["restore", "nope", ".context/MEMORY.md"]) == 2
    assert sb.main(["list", "--skips"]) == 0


# ── schedule ───────────────────────────────────────────────────────────────

def test_runs_in_every_backend_form_that_owns_backend_json():
    assert sb.should_run(True) is True
    assert sb.should_run(False) is False
    assert sb.should_run(True, "agentcore") is False


def test_a_second_snapshot_is_skipped_while_one_runs(env):
    gate, entered = threading.Event(), threading.Event()

    def slow():
        entered.set()
        gate.wait(10)
        return sb.Result(status="complete")
    assert sb.start_background_snapshot(slow) is True
    entered.wait(5)
    try:
        assert sb.start_background_snapshot(slow) is False
    finally:
        gate.set()
        sb._worker.join(5)


def test_a_take_that_waited_past_its_second_names_the_snapshot_that_is_there(env, monkeypatch):
    """Two takes at one start: the second waits for the first, whose name is of the second both began in."""
    there = env["snap"](T0).snapshot
    ticks = iter([T0, *(T0 + timedelta(seconds=n) for n in range(1, 50))])
    monkeypatch.setattr(sb, "datetime", type("Clock", (datetime,), {"now": classmethod(lambda _c, _tz=None: next(ticks))}))
    taken = sb.take("x", stores=(), data_dir=env["root"].parent.parent, workspace=env["ws"], min_free=0)
    assert taken.snapshot == there


def test_another_process_holding_the_lock_skips_the_snapshot(env):
    env["root"].mkdir(parents=True)
    with sb._StoresLock(env["root"]) as got:
        assert got
        r = env["snap"](T0)
    assert r.status == "skipped" and "another snapshot" in r.reason
    assert sb.list_snapshots(env["root"]) == []


def test_low_disk_skips_without_leaving_a_partial(env):
    r = env["snap"](T0, min_free=1 << 62)
    assert r.status == "skipped" and r.reason.startswith("low disk")
    assert sb.list_snapshots(env["root"]) == []


def test_a_large_attachment_does_not_end_the_backup_of_what_matters_most(env, monkeypatch):
    """Too little room for all: memory, Brains and the library are complete, what the larger
    folders held before stays by its link, and it is said."""
    ws = env["ws"]
    (ws / "Attachments").mkdir()
    (ws / "Attachments" / "old.bin").write_text("o" * 50)
    env["snap"](T0)
    (ws / "Attachments" / "new.bin").write_bytes(b"n" * 5000)
    _bump(ws / ".context" / "MEMORY.md", "memory v2\n")
    usage = type("U", (), {"free": 1000})
    monkeypatch.setattr(sb.shutil, "disk_usage", lambda _p: usage)
    r = env["snap"](T0 + timedelta(hours=1))
    held = _data(env, r)
    assert r.status == "complete" and r.reason.startswith("low disk") and list(r.not_captured) == ["Attachments"]
    assert (held / ".context" / "MEMORY.md").read_text() == "memory v2\n"
    assert (held / "Attachments" / "old.bin").is_file() and not (held / "Attachments" / "new.bin").exists()
    # a file changed while there is no room stays in its earlier version, however long that lasts
    _bump(ws / "Attachments" / "old.bin", "edited" * 500, 30)
    third = env["snap"](T0 + timedelta(minutes=90))
    assert (_data(env, third) / "Attachments" / "old.bin").read_text() == "o" * 50
    with pytest.raises(sb.NotTaken, match="low disk"):
        sb.take("x", stores=(), data_dir=env["root"].parent.parent, workspace=ws, min_free=0)
    from core import store_restore
    assert store_restore.overview(env["root"], ws)["last_error"] == "low_disk_part"
    _bump(ws / ".context" / "MEMORY.md", "memory v3\n", 20)
    usage.free = 5
    assert env["snap"](T0 + timedelta(hours=2)).status == "skipped"


def test_default_reserve_is_fixed_not_a_share_of_a_large_disk(env, monkeypatch):
    """A 460 GB disk with 11 GB free still takes a small snapshot: the reserve keeps the
    disk from filling, it is not 5% of the disk (that stopped every snapshot for 13 h)."""
    import collections
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(sb.shutil, "disk_usage",
                        lambda _p: usage(460 << 30, 449 << 30, 11 << 30))
    r = env["snap"](T0, min_free=None)
    assert r.status == "complete", r.reason


def test_default_reserve_still_skips_when_the_copy_would_fill_the_disk(env, monkeypatch):
    import collections
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(sb.shutil, "disk_usage",
                        lambda _p: usage(460 << 30, (460 << 30) - (1 << 30), 1 << 30))
    r = env["snap"](T0, min_free=None)
    assert r.status == "skipped" and r.reason.startswith("low disk")


def test_due_time_follows_the_newest_complete_snapshot(env):
    assert sb.seconds_until_due(env["root"], T0) == 0
    env["snap"](T0)
    assert sb.seconds_until_due(env["root"], T0 + timedelta(minutes=20)) == 40 * 60
    assert sb.seconds_until_due(env["root"], T0 + timedelta(hours=2)) == 0


def test_run_loop_starts_a_snapshot_off_the_event_loop(env, monkeypatch):
    monkeypatch.setattr(sb, "stores_root", lambda: env["root"])
    started = []

    def fake_start(*_a, **_k):
        started.append(threading.current_thread().name)
        raise asyncio.CancelledError
    monkeypatch.setattr(sb, "start_background_snapshot", fake_start)

    async def go():
        with pytest.raises(asyncio.CancelledError):
            await sb.run_loop(first_delay=0)
    asyncio.run(go())
    assert started


def test_the_lifespan_starts_the_loop_in_every_form_and_cancels_it():
    main = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    start = main.index("_store_backup.should_run(_bjson_written,")
    line = main[main.rindex("\n", 0, start) + 1: main.index("\n", start)]
    assert line.startswith("    if _store_backup.should_run(")   # not nested under a mode check
    assert 'os.environ.get("SWARMAI_CARRIER")' in line
    assert "_store_backup.run_loop()" in main
    assert "_store_backup_task.cancel()" in main


# ── review round 1 fixes ───────────────────────────────────────────────────

def test_a_snapshot_dated_after_the_clock_does_not_stop_the_schedule(env):
    root = env["root"]
    _fake(root, T0 + timedelta(days=365 * 4))                 # taken while the clock was ahead
    assert sb.seconds_until_due(root, T0) == 0
    _fake(root, T0 - timedelta(minutes=30))
    assert sb.seconds_until_due(root, T0) == 30 * 60
    _fake(root, T0 + timedelta(minutes=30))                   # clock put back a little
    assert sb.seconds_until_due(root, T0) == 3600             # never more than an interval


def test_a_future_snapshot_is_kept_but_takes_no_hourly_slot(env):
    root = env["root"]
    future = _fake(root, T0 + timedelta(days=30))
    hourly = [_fake(root, T0 - timedelta(hours=h)) for h in range(24)]
    sb.prune(root, T0)
    left = {s.name for s in sb.list_snapshots(root)}
    assert left == set(hourly) | {future}


def test_a_locked_database_is_given_up_after_the_deadline(env, monkeypatch):
    db = env["ws"] / "Projects" / "Alpha" / "busy.db"
    c = sqlite3.connect(db, isolation_level=None)
    c.execute("CREATE TABLE t (v)")
    c.execute("INSERT INTO t VALUES (1)")
    c.execute("BEGIN EXCLUSIVE")
    c.execute("INSERT INTO t VALUES (2)")
    monkeypatch.setattr(sb, "DB_DEADLINE_S", 1.0)
    try:
        r = env["snap"](T0)
    finally:
        c.execute("ROLLBACK")
        c.close()
    assert r.status == "complete", r.reason
    assert "locked" in r.not_captured["Projects/Alpha/busy.db"]
    assert r.seconds < 20


def test_a_database_written_during_its_backup_is_still_captured(env, monkeypatch):
    db = env["ws"] / "Projects" / "Alpha" / "hot.db"
    c = sqlite3.connect(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t (v)")
    c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(20)])
    c.commit()
    real = sb._sqlite_backup

    def writing(src, dst):
        real(src, dst)
        c.execute("INSERT INTO t VALUES ('during')")
        c.commit()
    monkeypatch.setattr(sb, "_sqlite_backup", writing)
    r1 = env["snap"](T0)
    assert r1.not_captured == {} and r1.status == "complete"
    monkeypatch.setattr(sb, "_sqlite_backup", real)
    r2 = env["snap"](T0 + timedelta(hours=1))                  # the write is copied next time
    copy = _data(env, r2) / "Projects" / "Alpha" / "hot.db"
    c2 = sqlite3.connect(copy)
    assert c2.execute("SELECT count(*) FROM t").fetchone() == (21,)
    c2.close()
    c.close()
    rows = sb.versions(env["root"], "Projects/Alpha/hot.db")
    assert [x["changed"] for x in rows] == [True, True]


def test_a_journal_named_file_next_to_a_non_database_is_backed_up(env):
    alpha = env["ws"] / "Projects" / "Alpha"
    (alpha / "reading").mkdir()
    (alpha / "reading-journal").write_text("my reading journal")
    (alpha / "notes.md-wal").write_text("not a sidecar")
    r = env["snap"](T0)
    d = _data(env, r) / "Projects" / "Alpha"
    assert (d / "reading-journal").read_text() == "my reading journal"
    assert (d / "notes.md-wal").read_text() == "not a sidecar"


def test_a_store_that_is_itself_a_link_is_backed_up_through_it(env):
    ws = env["ws"]
    import shutil
    moved = env["tmp"] / "other-disk" / "Library"
    shutil.move(str(ws / "Knowledge" / "Library"), str(moved))
    os.symlink(moved, ws / "Knowledge" / "Library")
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    assert (_data(env, r) / "Knowledge" / "Library" / "ref.md").read_text() == "ref v1\n"


def test_the_snapshot_store_is_never_backed_up_into_itself(env):
    ws = env["ws"]
    env["root"].mkdir(parents=True)
    os.symlink(env["root"].parent, ws / ".context-real")
    import shutil
    shutil.rmtree(ws / ".context")
    os.symlink(env["root"].parent, ws / ".context")            # a store pointing at backups/
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    m = sb.read_manifest(env["root"] / r.snapshot)
    assert m["skipped"].get("snapshot store") == 1
    assert not any(k.startswith(".context/stores") for k in m["entries"])


def test_a_removal_cut_short_never_looks_complete(env, monkeypatch):
    root = env["root"]
    old = _fake(root, T0 - timedelta(days=40))
    for h in range(24):
        _fake(root, T0 - timedelta(hours=h))
    monkeypatch.setattr(sb, "_rmtree", lambda p: None)        # killed right after the rename
    sb.prune(root, T0)
    assert old not in {s.name for s in sb.list_snapshots(root) if s.complete}
    assert (root / (old + ".deleting")).is_dir()
    monkeypatch.undo()
    env["snap"](T0 + timedelta(hours=1))
    assert not (root / (old + ".deleting")).exists()


def test_snapshot_directories_are_private_and_database_modes_kept(env):
    db = env["ws"] / "Projects" / "Alpha" / "secret.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (v)")
    c.commit()
    c.close()
    os.chmod(db, 0o600)
    r = env["snap"](T0)
    assert (os.stat(env["root"] / r.snapshot).st_mode & 0o777) == 0o700
    assert (os.stat(_data(env, r) / "Projects" / "Alpha" / "secret.db").st_mode & 0o777) == 0o600


def test_an_unreadable_newest_manifest_does_not_stop_backups(env):
    r1 = env["snap"](T0)
    r2 = env["snap"](T0 + timedelta(hours=1))
    (env["root"] / r2.snapshot / "manifest.json").write_text("{not json")
    r3 = env["snap"](T0 + timedelta(hours=2))
    assert r3.status == "complete", r3.reason
    assert r3.linked == 4                                    # compared with the older one
    rel = "Projects/Alpha/notes.md"
    assert os.stat(_data(env, r1) / rel).st_ino == os.stat(_data(env, r3) / rel).st_ino


def test_a_failed_restore_copy_changes_nothing(env, monkeypatch):
    r1 = env["snap"](T0)
    target = env["ws"] / "Projects" / "Alpha"
    _bump(target / "PROJECT.md", "current\n")

    def broken(_src, dst, **_k):                              # half a copy, then gone
        os.makedirs(dst)
        (Path(dst) / "PROJECT.md").write_text("half")
        raise OSError("snapshot pruned meanwhile")
    monkeypatch.setattr(sb.shutil, "copytree", broken)
    with pytest.raises(OSError):
        sb.restore(env["root"], r1.snapshot, "Projects/Alpha", target, now=T0)
    assert (target / "PROJECT.md").read_text() == "current\n"
    assert sorted(os.listdir(target.parent)) == ["Alpha"]


def test_a_windows_junction_counts_as_a_link():
    class Entry:
        def is_symlink(self):
            return False

        def stat(self, follow_symlinks=True):
            class St:
                st_file_attributes = 0x400
                st_reparse_tag = 0xA0000003        # a junction
            return St()
    import unittest.mock as um
    with um.patch.object(sb, "_WINDOWS", True):
        assert sb._is_link_entry(Entry()) is True


def test_operational_warnings(env, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.WARNING, logger="core.store_backup")
    env["snap"](T0, min_free=1 << 62)
    assert any("low disk" in r.getMessage() for r in caplog.records)
    _fake(env["root"], T0 - timedelta(hours=3), partial=True)
    env["snap"](T0)
    assert any("discarded unfinished snapshot" in r.getMessage() for r in caplog.records)
    assert sb._staleness_warning(env["root"], T0 + timedelta(hours=2), T0) is None
    assert "h old" in sb._staleness_warning(env["root"], T0 + timedelta(days=2), T0)
    assert sb._staleness_warning(env["tmp"] / "none", T0 + timedelta(days=2), T0)
    status = json.loads((env["root"] / ".last-run.json").read_text())
    assert status["status"] == "complete"


# ── review round 2 follow-up (fixes of defects the round-1 fixes introduced) ──

def test_a_long_unlocked_database_backup_is_not_cut_off(env, monkeypatch):
    db = env["ws"] / "Projects" / "Alpha" / "big.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (v)")
    c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(100)])
    c.commit()
    c.close()
    monkeypatch.setattr(sb, "DB_DEADLINE_S", 0.0)              # every step is "past" it
    r = env["snap"](T0)
    assert r.not_captured == {}, r.not_captured
    c2 = sqlite3.connect(_data(env, r) / "Projects" / "Alpha" / "big.db")
    assert c2.execute("SELECT count(*) FROM t").fetchone() == (100,)
    c2.close()


def test_only_symlinks_and_junctions_are_links_on_windows():
    class St:
        def __init__(self, attrs, tag=0):
            self.st_file_attributes, self.st_reparse_tag = attrs, tag
    assert sb._windows_kind(St(0x400, 0xA0000003)) == "link"          # junction
    assert sb._windows_kind(St(0x400, 0xA000000C)) == "link"          # symlink
    assert sb._windows_kind(St(0x400, 0xA0000027)) == "link"          # WCI link
    assert sb._windows_kind(St(0x400, 0xA000001D)) == "link"          # WSL symlink
    assert sb._windows_kind(St(0x400, 0)) == "link"                   # tag unreadable
    assert sb._windows_kind(St(0x400, 0x80000013)) is None            # deduplicated file
    assert sb._windows_kind(St(0x400 | 0x00400000, 0x9000001A)) == "online-only"
    assert sb._windows_kind(St(0x20)) is None


def test_an_unreadable_entry_is_named_not_captured(env, monkeypatch):
    os.symlink("PROJECT.md", env["ws"] / "Projects" / "Alpha" / "alias.md")
    real = os.readlink

    def failing(path, *a, **k):
        if str(path).endswith("alias.md"):
            raise PermissionError(13, "denied")
        return real(path, *a, **k)
    monkeypatch.setattr(sb.os, "readlink", failing)
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    assert r.not_captured["Projects/Alpha/alias.md"].startswith("unreadable")


def test_a_failed_final_rename_puts_the_original_back(env, monkeypatch):
    r1 = env["snap"](T0)
    target = env["ws"] / "Projects" / "Alpha" / "PROJECT.md"
    _bump(target, "current\n")
    real = sb._rename

    def failing(src, dst, attempts=5):
        if ".restoring-" in Path(src).name:
            raise OSError("rename failed")
        return real(src, dst, attempts)
    monkeypatch.setattr(sb, "_rename", failing)
    with pytest.raises(OSError):
        sb.restore(env["root"], r1.snapshot, "Projects/Alpha/PROJECT.md", target, now=T0)
    assert target.read_text() == "current\n"
    assert sorted(os.listdir(target.parent)) == ["PROJECT.md", "notes.md"]


def test_list_and_versions_survive_an_unreadable_manifest(env, monkeypatch, capsys):
    monkeypatch.setattr(sb, "stores_root", lambda: env["root"])
    monkeypatch.setattr(sb, "workspace_root", lambda: env["ws"])
    r1 = env["snap"](T0)
    r2 = env["snap"](T0 + timedelta(hours=1))
    (env["root"] / r1.snapshot / "manifest.json").write_text("{bad")
    assert [x["snapshot"] for x in sb.versions(env["root"], ".context/MEMORY.md")] == [r2.snapshot]
    assert sb.main(["list"]) == 0
    assert "manifest unreadable" in capsys.readouterr().out


def test_an_unlistable_directory_is_named_not_kept_empty(env, monkeypatch):
    locked = env["ws"] / "Projects" / "Alpha" / "locked"
    locked.mkdir()
    (locked / "x.md").write_text("x")
    real = os.scandir

    def scandir(path):
        if Path(path) == locked:
            raise PermissionError(13, "denied")
        return real(path)
    monkeypatch.setattr(sb.os, "scandir", scandir)
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    assert r.not_captured["Projects/Alpha/locked"].startswith("unreadable directory")
    assert not (_data(env, r) / "Projects" / "Alpha" / "locked").exists()


def test_an_online_only_file_on_windows_is_named_not_read(env, monkeypatch):
    big = env["ws"] / "Projects" / "Alpha" / "cloud.bin"
    big.write_bytes(b"c" * 4242)
    monkeypatch.setattr(sb, "_WINDOWS", True)
    monkeypatch.setattr(sb, "_windows_kind",
                        lambda st: "online-only" if st.st_size == 4242 else None)
    r = env["snap"](T0)
    assert r.status == "complete", r.reason
    assert r.not_captured["Projects/Alpha/cloud.bin"].startswith("online-only")
    assert not (_data(env, r) / "Projects" / "Alpha" / "cloud.bin").exists()
