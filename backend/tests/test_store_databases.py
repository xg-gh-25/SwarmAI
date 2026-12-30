"""The copies of the databases (core/store_databases), the one command (store_backup.take), the
folder they are in (core/store_backup_folder), going back to one (core/store_restore), and the
migrations that need one first. Questions answered here:

1. does a copy hold every row, but for what is filled again after a restore, and is that filled?
2. does a wiped data.db come back with its chats, ToDos and both searches, through the recovery
   at the next start?
3. does a copy that fails (damaged, cut short, full disk, locked) go, with the older ones kept?
4. how many copies and bytes stay after 60 days, and is the last good one ever removed?
5. does a migration that drops or rebuilds stored data not run without a copy?
6. what is put into backups/ by hand: what goes, what never does?
"""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite
import pytest

from core import data_safety
from core import store_backup as sb
from core import store_backup_folder as sf
from core import store_databases as sd
from core import store_restore as sr
from database.sqlite import SQLiteDatabase

T0 = datetime(2026, 12, 7, 1, 0, 0, tzinfo=timezone.utc)        # a Monday
DAY = timedelta(days=1)


def _chat(db: Path, n: int, text: str = "the quick heron 部署 notes") -> None:
    from core.message_search_text import message_content_seg
    conn = sqlite3.connect(db)
    conn.execute("INSERT OR IGNORE INTO agents(id,name,created_at,updated_at) VALUES ('a','A','x','x')")
    conn.execute("INSERT OR IGNORE INTO sessions(id,agent_id,title,created_at,updated_at) VALUES ('s','a','S','x','x')")
    for i in range(n):
        body = json.dumps([{"type": "text", "text": f"{text} {i}"}], ensure_ascii=False)
        conn.execute("INSERT INTO messages(id,session_id,role,content,content_seg,created_at,updated_at) VALUES (?,?,?,?,?,?,'x')",
                     (f"m{time.monotonic_ns()}-{i}", "s", "user", body, message_content_seg(body), "2026-12-01"))
    conn.commit()
    conn.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A data dir with a real data.db (a chat, a ToDo, an indexed Knowledge file and an entry of
    a mounted folder) and an ingestion.db."""
    data, ws = tmp_path / "data", tmp_path / "SwarmWS"
    data.mkdir()
    (ws / "Knowledge" / "Notes").mkdir(parents=True)
    (ws / "Knowledge" / "Notes" / "heron.md").write_text("# Heron\n\nThe kingfisher file says so.\n")
    (ws / ".context").mkdir()
    (ws / ".context" / "MEMORY.md").write_text("memory\n")
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setattr(sb, "workspace_root", lambda: ws)
    asyncio.run(SQLiteDatabase(db_path=data / "data.db").initialize())
    _chat(data / "data.db", 20)
    conn = sqlite3.connect(data / "data.db")
    conn.execute("INSERT INTO todos(id,workspace_id,title,created_at,updated_at) VALUES ('t','w','water the plants','x','x')")
    from core.knowledge_store import KnowledgeStore, sync_knowledge_index
    store = KnowledgeStore(conn)
    store.ensure_tables()
    sync_knowledge_index(store, ws / "Knowledge")
    store.upsert_chunk("mount:1/far.md", 0, "Far", "an osprey on a disk that is away", "h")
    conn.close()
    from core.ingestion.store import connect_rw
    connect_rw().close()
    root = data / "backups" / "databases"
    monkeypatch.setattr(sr, "_going", None)
    return type("Env", (), {"data": data, "ws": ws, "root": root, "db": data / "data.db",
                            "daily": staticmethod(lambda now, **k: sd.daily(data_dir=data, now=now, **{"min_free": 0, **k})),
                            "take": staticmethod(lambda why="a change", **k: sb.take(
                                why, data_dir=data, workspace=ws, **{"min_free": 0, **k}))})


def _q(db: Path, sql: str, *args):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


def _searches(db: Path) -> tuple:
    """(chat, chat in Chinese, Knowledge file, mounted folder) hits, through the product's search."""
    from core.cjk_index import expand_cjk
    from core.knowledge_store import KnowledgeStore
    chat = [_q(db, "SELECT count(*) FROM messages_fts WHERE messages_fts MATCH ?", f'"{expand_cjk(w).strip()}"')
            for w in ("heron", "部署")]
    conn = sqlite3.connect(db)
    try:
        s = KnowledgeStore(conn)
        return (*chat, len(s.fts5_search("kingfisher")), len(s.fts5_search("osprey")))
    finally:
        conn.close()


def _names(env) -> list[str]:
    return [c.name for c in sd.list_copies(env.root)]


# ── one copy ───────────────────────────────────────────────────────────────

def test_a_copy_holds_every_table_and_only_the_owner_reads_it(env):
    assert _searches(env.db) == (20, 20, 1, 1)
    run = env.daily(T0)
    assert run.failed == {} and set(run.made.stores) == {"data.db", "ingestion.db"}
    conn = sqlite3.connect(env.db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    held = set(run.made.stores["data.db"]["rows"])
    not_held = {t for t in tables - held if not t.startswith(("messages_fts", "knowledge_fts"))}
    assert not_held == set(), "every table that is not a search index is in the copy"
    if os.name != "nt":
        assert stat.S_IMODE(run.made.path.stat().st_mode) == 0o700
        assert {stat.S_IMODE(f.stat().st_mode) for f in run.made.path.iterdir()} == {0o600}
        assert stat.S_IMODE(env.root.stat().st_mode) == 0o700
    assert {f.name for f in run.made.path.iterdir()} == {"data.db.gz", "ingestion.db.gz", "manifest.json", "COMPLETE"}


def test_a_row_older_than_its_rule_does_not_end_the_backups(env):
    """quick_check names a row that breaks a CHECK; the store holds it, and so does the copy."""
    conn = sqlite3.connect(env.db)
    conn.execute("CREATE TABLE ruled (x CHECK (x > 0))")
    conn.execute("PRAGMA ignore_check_constraints=ON")
    conn.execute("INSERT INTO ruled VALUES (-1)")
    conn.commit()
    conn.close()
    assert "CHECK" in _q(env.db, "PRAGMA quick_check")
    assert env.daily(T0).failed == {}


def test_a_table_added_later_is_copied_without_being_named_anywhere(env):
    conn = sqlite3.connect(env.db)
    conn.execute('CREATE TABLE "brand new" (x)')
    conn.executemany('INSERT INTO "brand new" VALUES (?)', [(i,) for i in range(7)])
    conn.commit()
    conn.close()
    run = env.daily(T0)
    got = Path(sd.restore(run.made.name, "data.db", env.data / "out.db", root=env.root, workspace=env.ws)["restored"])
    assert _q(got, 'SELECT count(*) FROM "brand new"') == 7


def test_everything_left_out_is_filled_again_after_a_restore(env):
    """The proof the list asks for: with an entry added to LEFT_OUT that nothing fills, the
    searches or this comparison of rows fail."""
    run = env.daily(T0)
    got = env.data / "out.db"
    sd.restore(run.made.name, "data.db", got, root=env.root, workspace=env.ws)
    assert _searches(got) == _searches(env.db) == (20, 20, 1, 1)
    for x in sd.LEFT_OUT["data.db"]:
        assert _q(got, f"SELECT count(*) FROM {x.table}") == _q(env.db, f"SELECT count(*) FROM {x.table}"), x.table
    conn = sqlite3.connect(got)
    for t in ("messages_fts", "knowledge_fts"):       # raises when the index and its rows disagree
        conn.execute(f"INSERT INTO {t}({t}, rank) VALUES('integrity-check', 1)")
    conn.execute("UPDATE messages SET sent = 1")      # its triggers work on the filled index
    conn.commit()
    conn.close()
    assert _searches(got)[0] == 20


def test_what_is_left_out_costs_nothing(env):
    conn = sqlite3.connect(env.db)
    conn.executemany("INSERT INTO knowledge_chunks(source_file,chunk_index,content,content_hash) VALUES (?,0,?,'h')",
                     [(f"Notes/{i}.md", os.urandom(2000).hex()) for i in range(1000)])
    conn.commit()
    conn.close()
    assert env.daily(T0).made.stores["data.db"]["bytes"] < 400_000, "4 MB of index text are not in it"


def test_what_was_deleted_is_not_in_a_copy(env):
    """A freed page keeps its old content until it is used again: a copy must not carry it."""
    import base64
    db = env.data / "data.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA secure_delete=OFF")
    conn.execute("CREATE TABLE gone(b TEXT)")
    conn.executemany("INSERT INTO gone VALUES (?)", (
        ("DELETED-SENTENCE " + base64.b64encode(os.urandom(150_000)).decode(),) for _ in range(40)))
    conn.commit()
    conn.execute("DELETE FROM gone")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    assert db.read_bytes().count(b"DELETED-SENTENCE") > 30          # it is still in the store's file
    made = env.take(files=False)
    raw = gzip.decompress(Path(made.databases["data.db"]["path"]).read_bytes())
    assert raw.count(b"DELETED-SENTENCE") <= 8                      # less than 1 MB may be left
    assert Path(made.databases["data.db"]["path"]).stat().st_size < 2_000_000



def test_the_event_loop_and_a_writing_chat_go_on(env, monkeypatch):
    """The copy is made in the loop's own thread, and a chat can write while it is read."""
    wrote, real = [], sd._empty_left_out

    def meanwhile(conn, store):                       # the source's read transaction is open here
        if store == "data.db":
            _chat(env.db, 1)
            wrote.append(threading.current_thread().name)
        return real(conn, store)
    monkeypatch.setattr(sd, "_empty_left_out", meanwhile)
    assert sb.start_background_snapshot(lambda: env.daily(T0))
    sb._worker.join(60)
    assert wrote == ["store-backup"]
    (c,) = sd.list_copies(env.root)
    assert c.stores["data.db"]["rows"]["messages"] == 20 and _q(env.db, "SELECT count(*) FROM messages") == 21


# ── a copy that fails ──────────────────────────────────────────────────────

def _damage(monkeypatch):
    real = sd._unpack

    def torn(packed, dest):
        real(packed, dest)
        with open(dest, "r+b") as f:
            f.seek(8192)
            f.write(b"\xff" * 4096)
    monkeypatch.setattr(sd, "_unpack", torn)


def _lose_a_row(monkeypatch):
    real = sd._empty_left_out

    def lose(conn, store):
        real(conn, store)
        if store == "data.db":
            conn.execute("DELETE FROM todos")
    monkeypatch.setattr(sd, "_empty_left_out", lose)


def _full(monkeypatch):
    def no_space(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(sd.shutil, "copyfileobj", no_space)


@pytest.mark.parametrize("break_it, error", [(_damage, "failed"), (_lose_a_row, "failed"), (_full, "low_disk")])
def test_a_copy_that_is_not_right_goes_and_the_older_one_stays(env, monkeypatch, break_it, error):
    env.daily(T0)
    break_it(monkeypatch)
    _chat(env.db, 1)
    run = env.daily(T0 + DAY)
    assert "data.db" in run.failed
    held = [c.name for c in sd.list_copies(env.root) if "data.db" in c.stores]
    assert held == [sb._ts(T0)]
    assert sd.last_error(env.root, "data.db") == error
    left = [f.name for d in env.root.iterdir() if d.is_dir() for f in d.iterdir()]
    assert not [n for n in left if n.endswith(".raw")] and not list(env.root.glob("*.partial"))
    with pytest.raises(sb.NotTaken, match="data.db"):
        env.take(now=T0 + DAY)


def test_a_compressed_file_that_does_not_unpack_is_said_and_the_other_copy_kept(env, monkeypatch):
    real = sd._unpack

    def broken(packed, dest):
        if "ingestion" in packed.name:
            raise zlib.error("incorrect data check")
        real(packed, dest)
    monkeypatch.setattr(sd, "_unpack", broken)
    run = env.daily(T0)
    assert list(run.made.stores) == ["data.db"] and sd.last_error(env.root, "ingestion.db") == "failed"


def test_copies_whose_manifest_cannot_be_written_are_said_and_tried_again_later(env, monkeypatch):
    def no(*_a):
        raise OSError(5, "I/O error")
    monkeypatch.setattr(sb, "_rename", no)
    run = env.daily(T0)
    assert run.made is None and set(run.failed) == set(sd.STORES) and sd.list_copies(env.root) == []
    assert not sd.is_due(env.data, T0 + timedelta(hours=1))


def test_one_that_failed_is_tried_again_after_a_while_and_low_disk_every_hour(env, monkeypatch):
    with monkeypatch.context() as m:
        _damage(m)
        env.daily(T0)
        assert not sd._due(env.root, "data.db", [], T0 + timedelta(hours=1))
        assert sd._due(env.root, "data.db", [], T0 + timedelta(hours=7))
        assert sd._due(env.root, "data.db", [], T0 - DAY), "a clock moved back does not hold it up"
    env.daily(T0 + timedelta(hours=8), min_free=1 << 60)
    assert sd.last_error(env.root, "data.db") == "low_disk"
    assert set(env.daily(T0 + timedelta(hours=9)).made.stores) == {"data.db", "ingestion.db"}
    assert sd.last_error(env.root, "data.db") is None


def test_a_small_disk_is_not_filled_and_keeps_what_it_has(env, monkeypatch):
    env.daily(T0)
    usage = type("U", (), {"free": sb.MIN_FREE_BYTES + env.db.stat().st_size})
    monkeypatch.setattr(sd.shutil, "disk_usage", lambda _p: usage)
    run = env.daily(T0 + DAY, min_free=None)
    assert run.failed["data.db"].low_disk and run.failed["data.db"].args[0].startswith("low disk")
    assert "data.db" in sd.list_copies(env.root)[0].stores
    assert sr.overview(env.data / "backups" / "stores", env.ws)["databases"][0]["last_error"] == "low_disk"


def test_a_crash_in_the_middle_leaves_nothing_that_counts(env):
    """The process is killed while the unpacked copy is on the disk; the next run removes it."""
    env.daily(T0)
    _chat(env.db, 1)
    code = ("import os, sys; from datetime import datetime, timezone; from pathlib import Path\n"
            "from core import store_databases as sd\n"
            "sd._check = lambda *a: os._exit(9)\n"
            f"sd.daily(data_dir=Path({str(env.data)!r}), min_free=0, now=datetime(2026,12,8,1,tzinfo=timezone.utc))")
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(sb.__file__).parents[1], timeout=60,
                       env={**os.environ, "SWARM_DATA_DIR": str(env.data)})
    assert r.returncode == 9
    assert [p.name for p in env.root.glob("*.partial/*.raw")] == ["data.db.raw"]
    assert _names(env) == [sb._ts(T0)]
    env.daily(T0 + DAY)
    assert _names(env) == [sb._ts(T0), sb._ts(T0 + DAY)] and not list(env.root.glob("*.partial"))


def test_a_locked_database_is_given_up_and_the_other_one_copied(env, monkeypatch):
    monkeypatch.setattr(sb, "DB_DEADLINE_S", 0.2)
    conn = sqlite3.connect(env.db, isolation_level=None)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("BEGIN EXCLUSIVE")
    try:
        run = env.daily(T0)
    finally:
        conn.execute("ROLLBACK")
        conn.close()
    assert "locked" in str(run.failed["data.db"]) and list(run.made.stores) == ["ingestion.db"]


def test_two_processes_make_one_copy_at_a_time(env):
    """The schedule does not wait; the command waits and then finds that copy current."""
    code = ("import sys; from pathlib import Path\nfrom core import store_backup as sb\n"
            f"with sb._StoresLock(Path({str(env.root)!r})) as got:\n"
            "    print('held' if got else 'no', flush=True); sys.stdin.read()")
    env.daily(T0)
    other = subprocess.Popen([sys.executable, "-c", code], cwd=Path(sb.__file__).parents[1], text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline().strip() == "held"
        assert env.daily(T0 + DAY).made is None
        with pytest.raises(sb.NotTaken, match="another copy"):
            env.take(files=False, wait_s=0.3)
        threading.Timer(0.5, other.stdin.close).start()
        assert env.take(files=False, wait_s=30).databases["data.db"]["reused"] is (os.name != "nt")
    finally:
        other.kill()
        other.wait(10)


# ── before a risky change ──────────────────────────────────────────────────

def test_take_answers_with_the_copy_there_is_when_nothing_changed(env):
    first = env.take("rewrite the ToDos", now=T0)
    assert first.snapshot and not first.databases["data.db"]["reused"]
    assert first.databases["data.db"]["rows"] > 20
    again = env.take("rewrite the ToDos", now=T0 + timedelta(minutes=5))
    assert again.databases["data.db"]["copy"] == first.databases["data.db"]["copy"]
    assert again.databases["data.db"]["reused"] and len(_names(env)) == 1
    _chat(env.db, 1)
    third = env.take("again", now=T0 + timedelta(minutes=9))
    assert third.databases["data.db"]["copy"] == sb._ts(T0 + timedelta(minutes=9))
    assert third.databases["ingestion.db"]["copy"] == sb._ts(T0), "only what changed is copied"
    assert [c.why for c in sd.list_copies(env.root)] == ["rewrite the ToDos", "again"]


def test_the_command_says_how_to_go_back_and_that_works(env, monkeypatch, capsys):
    monkeypatch.setattr(sb, "MIN_FREE_BYTES", 0)
    assert sb.main(["take", "--why", "try the command"]) == 0
    said = capsys.readouterr().out
    line = re.search(r"store_backup (restore \S+ data\.db)", said).group(1)
    assert "Settings > This app" in said
    assert sb.main(line.split()) == 0
    new = Path(json.loads(capsys.readouterr().out)["restored"])
    assert new.parent == env.data / "backups" and _searches(new) == (20, 20, 1, 1)
    assert sb.main(line.split()) == 2, "never over a file that is there"
    assert sb.main(["restore", "20200101T000000Z", "data.db"]) == 2
    assert sb.main(["list"]) == 0 and "try the command" in capsys.readouterr().out


def test_a_restore_never_lands_on_or_beside_another_store(env, monkeypatch):
    run = env.daily(T0)
    go = lambda dest: sd.restore(run.made.name, "ingestion.db", dest, root=env.root, workspace=env.ws)
    with pytest.raises(ValueError, match="Settings"):
        go(env.data / "data.db")
    env.db.unlink()
    with pytest.raises(ValueError, match="Settings"):      # gone, and still the store's place
        go(env.data / "data.db")
    (env.data / "x.db-wal").write_text("another store's")
    with pytest.raises(ValueError, match="x.db-wal"):
        go(env.data / "x.db")
    dest, real = env.data / "y.db", sd._check

    def meanwhile(*a):
        real(*a)
        dest.write_text("made while the copy was unpacked")
    monkeypatch.setattr(sd, "_check", meanwhile)
    with pytest.raises(ValueError, match="meanwhile"):
        go(dest)
    assert dest.read_text().startswith("made while") and not list(env.data.glob("*.restoring*"))


def test_going_back_leaves_the_reserve_free(env, monkeypatch):
    run = env.daily(T0)
    monkeypatch.setattr(sd.shutil, "disk_usage", lambda _p: type("U", (), {"free": sb.MIN_FREE_BYTES + 1000}))
    sr.go_back(run.made.name, "data.db", root=env.data / "backups" / "stores", workspace=env.ws)
    assert _wait_laid_out(env)["code"] == "no_space"


def test_no_files_snapshot_no_take(env, monkeypatch):
    monkeypatch.setattr(sb, "take_snapshot", lambda **k: sb.Result(status="skipped", reason="low disk: 1"))
    with pytest.raises(sb.NotTaken, match="low disk"):
        env.take()


# ── how long ───────────────────────────────────────────────────────────────

def _fake(env, when, why="", stores=("data.db", "ingestion.db"), size=100):
    d = env.root / sb._ts(when)
    d.mkdir(parents=True)
    for s in stores:
        (d / f"{s}.gz").write_bytes(b"x" * size)
    (d / "manifest.json").write_text(json.dumps(
        {"why": why, "stores": {s: {"bytes": size, "raw_bytes": size, "rows": {}, "sig": []} for s in stores}}))
    (d / "COMPLETE").write_text("{}")
    return d.name


def test_sixty_days_stay_bounded_and_a_newer_copy_is_always_there_first(env, monkeypatch, capsys):
    """Sixty days of the real thing: a daily run every hour it is due, a chat every day, and two
    changes a day that ask for a copy. What is removed is removed after the new one is there."""
    real, most, sizes = sb._remove_snapshot, 0, []

    def removing(root, name):
        if not name.endswith((".partial", ".deleting")):
            newest = sd.list_copies(root)[-1]
            assert newest.name > name and set(newest.stores) == {"data.db", "ingestion.db"}
        return real(root, name)
    monkeypatch.setattr(sb, "_remove_snapshot", removing)
    con = sqlite3.connect(env.data / "ingestion.db")
    for day in range(60):
        for hour in (0, 1):
            env.daily(T0 + day * DAY + timedelta(hours=hour))
        for n in (3, 5):
            _chat(env.db, 1)
            con.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES ('x','x','{}')")
            con.commit()
            env.take("a change", files=False, now=T0 + day * DAY + timedelta(hours=n))
        copies = sd.list_copies(env.root)
        most = max(most, len(copies))
        sizes.append(sum(f.stat().st_size for f in env.root.rglob("*") if f.is_file()))
    con.close()
    daily = [c.time for c in copies if not c.why]
    now = T0 + 59 * DAY
    assert [c.date() for c in daily[-7:]] == [(now - i * DAY).date() for i in range(6, -1, -1)]
    assert [(d.isoweekday(), (now - d).days // 7) for d in daily[:-7]] == [(7, w) for w in (4, 3, 2, 1)]
    assert len(daily) == 11 and len([c for c in copies if c.why]) == 3 and most <= 15
    pair = sum(v["bytes"] for v in copies[-2].stores.values()) + sum(v["bytes"] for v in copies[-1].stores.values())
    assert sizes[-1] < (len(copies) + 1) * pair, "what is on the disk is the copies that are kept"
    with capsys.disabled():
        print(f"\n60 days: {len(copies)} copies, {sizes[-1] / 1e6:.2f} MB (a daily one: {pair / 1e6:.2f} MB)")


def test_the_last_good_copy_is_never_removed(env):
    old = _fake(env, T0 - 200 * DAY, why="long ago")
    assert sd._prune(env.root, T0) == [] and _names(env) == [old]
    # ingestion.db has long failed: its last copy stays while data.db's go on
    only = [_fake(env, T0 - d * DAY, stores=("data.db",)) for d in range(40, 0, -1)]
    sd._prune(env.root, T0)
    kept = sd.list_copies(env.root)
    assert kept[0].name == old and "ingestion.db" in kept[0].stores
    assert only[-1] in _names(env) and len(kept) == 1 + 11
    # a machine that was off for months loses none of its days by it
    assert sd._prune(env.root, T0 + 100 * DAY) == []


def test_a_clock_moved_back_loses_nothing_and_goes_on(env):
    ahead = [_fake(env, T0 + d * DAY) for d in (20, 21)]
    run = env.daily(T0)
    assert run.made and set(_names(env)) == {*ahead, run.made.name}
    assert sd._newest(sd.list_copies(env.root), "data.db", T0).name == run.made.name


def test_copies_taken_before_a_change_go_after_two_weeks(env):
    _fake(env, T0 - 15 * DAY, why="old")
    names = [_fake(env, T0 - timedelta(hours=h), why="c") for h in (5, 4, 3, 2)]
    daily = _fake(env, T0)
    sd._prune(env.root, T0)
    assert _names(env) == [*names[1:], daily]


def test_an_unreadable_copy_counts_for_nothing_and_is_left(env):
    bad = _fake(env, T0)
    (env.root / bad / "data.db.gz").write_bytes(b"cut")
    good = _fake(env, T0 - DAY)
    assert [c.name for c in sd.list_copies(env.root) if "data.db" in c.stores] == [good]
    (env.root / bad / "ingestion.db.gz").write_bytes(b"cut")
    sd._prune(env.root, T0 + DAY)
    assert (env.root / good).is_dir() and (env.root / bad).is_dir()
    _fake(env, T0 + 50 * DAY - timedelta(hours=1), stores=("ingestion.db",))
    sd._prune(env.root, T0 + 50 * DAY)
    assert (env.root / bad).is_dir(), "data.db has no readable copy that much newer"
    late = _fake(env, T0 + 50 * DAY)
    sd._prune(env.root, T0 + 50 * DAY)
    assert (env.root / late).is_dir() and not (env.root / bad).exists(), "of no use, and not kept for ever"


# ── back again ─────────────────────────────────────────────────────────────

def _wait_laid_out(env):
    for _ in range(600):
        g = sr.overview(env.data / "backups" / "stores", env.ws)["going_back"]
        if not g or g["state"] != "preparing":
            return g
        time.sleep(0.05)
    raise AssertionError("never ready")


@pytest.mark.parametrize("wiped", ["gone", "empty store", "in use"])
def test_restore_drill_a_wiped_store_comes_back_at_the_next_start(env, wiped):
    run = env.daily(T0)
    if wiped != "in use":
        for s in ("", "-wal", "-shm"):
            Path(f"{env.db}{s}").unlink(missing_ok=True)
    if wiped == "empty store":
        asyncio.run(SQLiteDatabase(db_path=env.db).initialize())
        assert _q(env.db, "SELECT count(*) FROM messages") == 0
    if wiped == "in use":
        _chat(env.db, 5, "written since")
    before = _q(env.db, "SELECT count(*) FROM messages") if wiped != "gone" else None
    stores = env.data / "backups" / "stores"
    assert sr.go_back(run.made.name, "data.db", root=stores, workspace=env.ws)["state"] == "preparing"
    assert _wait_laid_out(env) == {"store": "data.db", "copy": run.made.name, "at": T0.isoformat(),
                                   "state": "waiting", "code": None}
    if before is not None:
        assert _q(env.db, "SELECT count(*) FROM messages") == before, "the store in use is not touched"
    # the next start, before the store is opened (main.lifespan)
    assert data_safety.apply_recovery_choices(env.data, env.db)
    assert _q(env.db, "SELECT count(*) FROM messages") == 20
    assert _q(env.db, "SELECT title FROM todos") == "water the plants"
    assert _searches(env.db) == (20, 20, 1, 1)
    asyncio.run(SQLiteDatabase(db_path=env.db).initialize(skip_init=True))
    aside = [p for p in env.data.glob("data.db.replaced-*") if not p.name.endswith(("-wal", "-shm"))]
    assert len(aside) == (0 if wiped == "gone" else 1)
    if wiped == "in use":
        assert _q(aside[0], "SELECT count(*) FROM messages") == 25
    assert _wait_laid_out(env) is None and not list(env.data.glob("*.restored-*"))


def test_both_databases_can_wait_and_each_goes_to_its_own_place(env):
    run, stores = env.daily(T0), env.data / "backups" / "stores"
    for s in sd.STORES:
        sr.go_back(run.made.name, s, root=stores, workspace=env.ws)
        assert _wait_laid_out(env)["state"] == "waiting"
    assert len(data_safety.apply_recovery_choices(env.data, env.db)) == 1
    assert data_safety.restored_choice(env.data, "ingestion.db"), "the other one still waits"
    assert len(data_safety.apply_recovery_choices(env.data, env.data / "ingestion.db")) == 1
    from core.ingestion.store import connect_rw
    connect_rw().close()


def test_what_the_choice_leaves_in_needs_you(env, monkeypatch):
    """The copy that waits is Settings' to show; what was set aside is asked about, for either store."""
    from core import attention_authority as aa
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: env.data)
    run = env.daily(T0)
    sr.go_back(run.made.name, "ingestion.db", root=env.data / "backups" / "stores", workspace=env.ws)
    _wait_laid_out(env)
    assert aa._collect_db_recovery() == []
    data_safety.apply_recovery_choices(env.data, env.data / "ingestion.db")
    (item,) = aa._collect_db_recovery()
    assert f"since {T0.isoformat()}" in item.detail, "since the copy, not since the click"
    assert item.dispatch["context"]["variant"] == "db" and "ingestion.db" in item.dispatch["message"]


def test_a_stop_in_the_middle_of_the_swap_leaves_the_newest_data_on_record(env, monkeypatch):
    run = env.daily(T0)
    sr.go_back(run.made.name, "data.db", root=env.data / "backups" / "stores", workspace=env.ws)
    _wait_laid_out(env)

    def stopped(*_a):
        raise KeyboardInterrupt
    monkeypatch.setattr(data_safety, "_move_with_sidecars", stopped)
    with pytest.raises(KeyboardInterrupt):
        data_safety.apply_recovery_choices(env.data, env.db)
    pending = [Path(e["isolated_path"]).name for e in data_safety.read_recovery_marker(env.data)["pending"]]
    assert [n for n in pending if n.startswith("data.db.replaced-")]


def test_nothing_is_swapped_while_another_backend_uses_the_store(env, monkeypatch):
    import main
    monkeypatch.setattr(main, "get_app_data_dir", lambda: env.data)
    run = env.daily(T0)
    _chat(env.db, 5)
    sr.go_back(run.made.name, "data.db", root=env.data / "backups" / "stores", workspace=env.ws)
    _wait_laid_out(env)
    monkeypatch.setattr(main, "_other_live_backend", lambda: 4242)
    main._put_chosen_stores_in_place()
    assert _q(env.db, "SELECT count(*) FROM messages") == 25 and _wait_laid_out(env)["state"] == "waiting"
    monkeypatch.setattr(main, "_other_live_backend", lambda: None)
    main._put_chosen_stores_in_place()
    assert _q(env.db, "SELECT count(*) FROM messages") == 20


def test_the_choice_can_be_taken_back_and_nothing_is_left(env):
    run, stores = env.daily(T0), env.data / "backups" / "stores"
    sr.go_back(run.made.name, "data.db", root=stores, workspace=env.ws)
    _wait_laid_out(env)
    assert sr.stay("data.db", root=stores) == {"going_back": None}
    assert not list(env.data.glob("*.restored-*")) and _wait_laid_out(env) is None
    assert data_safety.apply_recovery_choices(env.data, env.db) == []
    # one left by a stop half way goes with the next hourly run; one that is waited for stays
    (env.data / "data.db.restored-1-a.restoring").write_text("half")
    sr.tidy(env.data)
    assert not list(env.data.glob("*.restored-*"))
    sr.go_back(run.made.name, "data.db", root=stores, workspace=env.ws)
    _wait_laid_out(env)
    sr.tidy(env.data)
    assert len(list(env.data.glob("*.restored-*"))) == 1


def test_a_copy_damaged_on_the_disk_is_not_put_back(env):
    run, stores = env.daily(T0), env.data / "backups" / "stores"
    f = run.made.file("data.db")
    raw = bytearray(gzip.decompress(f.read_bytes()))
    raw[8192:12288] = b"\xff" * 4096
    packed = gzip.compress(bytes(raw), 1)
    f.write_bytes(packed)
    m = run.made.path / "manifest.json"
    doc = json.loads(m.read_text())
    doc["stores"]["data.db"]["bytes"] = len(packed)
    m.write_text(json.dumps(doc))
    sr.go_back(run.made.name, "data.db", root=stores, workspace=env.ws)
    assert _wait_laid_out(env)["code"] == "failed"
    assert not list(env.data.glob("*.restored-*"))
    with pytest.raises(sr.BackupRefused):
        sr.go_back("nope", "data.db", root=stores)
    with pytest.raises(sr.BackupRefused):
        sr.go_back(run.made.name, "../x", root=stores)


def test_the_overview_says_what_there_is_and_what_is_in_none(env):
    env.daily(T0)
    for d in ("Knowledge/Pollinate", "Services/motion-video", "Knowledge/Mine", "Outputs", ".git"):
        (env.ws / d).mkdir(parents=True)
    sf.look_after(env.data, T0)
    o = sr.overview(env.data / "backups" / "stores", env.ws)
    assert [(d["store"], d["count"], d["last_error"]) for d in o["databases"]] == [("data.db", 1, None), ("ingestion.db", 1, None)]
    assert o["databases"][0]["last_at"] == T0.isoformat() and o["databases"][0]["copies"][0]["name"] == sb._ts(T0)
    assert o["not_covered"] == [{"path": "Knowledge/Pollinate", "media": True}, {"path": "Services/motion-video", "media": True},
                                {"path": "Knowledge/Mine", "media": False}, {"path": "Outputs", "media": False}]
    there = sum(f.stat().st_size for f in (env.data / "backups").rglob("*") if f.is_file())
    assert abs(o["used_bytes"] - there) < 300, "but for its own record, written after"


# ── migrations ─────────────────────────────────────────────────────────────

def _old_store(path: Path, version: int, *ddl: str) -> None:
    asyncio.run(SQLiteDatabase(db_path=path).initialize())
    conn = sqlite3.connect(path)
    for sql in ddl:
        conn.execute(sql)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    conn.close()


_V16 = ("DROP TABLE session_inputs",
        "CREATE TABLE session_inputs (event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL, trust TEXT NOT NULL,"
        " content_hash TEXT NOT NULL, ref TEXT, created_at TEXT NOT NULL)",
        "INSERT INTO session_inputs VALUES ('e','s','k','user','h',NULL,'x')")
_TODOS = ("DROP TABLE todos",
          "CREATE TABLE todos (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, title TEXT NOT NULL, description TEXT, source TEXT,"
          " source_type TEXT NOT NULL DEFAULT 'manual' CHECK (source_type IN ('manual','email')), status TEXT NOT NULL DEFAULT 'pending',"
          " priority TEXT NOT NULL DEFAULT 'none', due_date TEXT, linked_context TEXT, task_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
          "INSERT INTO todos(id,workspace_id,title,created_at,updated_at) VALUES ('t','w','T','x','x')")
_TRANSCRIPTS = ("CREATE TABLE transcript_chunks (x)", "INSERT INTO transcript_chunks VALUES ('the only copy')")
_SPACES = ("CREATE TABLE swarm_workspaces (id TEXT, file_path TEXT)", "INSERT INTO swarm_workspaces VALUES ('w','')")

_V13 = pytest.param(12, _TRANSCRIPTS, "transcript_chunks", id="v13 drops the transcripts")
DESTRUCTIVE = [pytest.param(16, _V16, "session_inputs", id="v17 rebuilds session_inputs"),
               pytest.param(0, _TODOS, "todos", id="todos rebuilt"),
               pytest.param(41, _SPACES, "swarm_workspaces", id="old workspaces dropped")]


@pytest.mark.parametrize("version, ddl, table", [*DESTRUCTIVE, _V13])
def test_a_migration_that_drops_or_rebuilds_has_a_checked_copy_first(tmp_path, version, ddl, table):
    db = tmp_path / "data.db"
    _old_store(db, version, *ddl)
    asyncio.run(SQLiteDatabase(db_path=db).initialize(skip_init=True))
    (c,) = sd.list_copies(tmp_path / "backups" / "databases")
    assert c.stores["data.db"]["rows"][table] == 1 and c.why.startswith("before the migration: ")
    got = sd.restore(c.name, "data.db", tmp_path / "old.db", root=c.path.parent, workspace=tmp_path)["restored"]
    assert _q(Path(got), f"SELECT count(*) FROM {table}") == 1


@pytest.mark.parametrize("version, ddl, table", DESTRUCTIVE)
def test_without_a_copy_it_does_not_run(tmp_path, monkeypatch, version, ddl, table):
    db = tmp_path / "data.db"
    _old_store(db, version, *ddl)
    before = _q(db, "SELECT sql FROM sqlite_master WHERE name = ?", table)
    _damage(monkeypatch)
    with pytest.raises(sb.NotTaken):
        asyncio.run(SQLiteDatabase(db_path=db).initialize(skip_init=True))
    assert _q(db, f"SELECT count(*) FROM {table}") == 1
    assert _q(db, "SELECT sql FROM sqlite_master WHERE name = ?", table) == before
    assert _q(db, "PRAGMA user_version") == version


def test_a_drop_that_only_gives_space_back_is_left_out_without_a_copy(tmp_path, monkeypatch):
    db = tmp_path / "data.db"
    _old_store(db, 12, *_TRANSCRIPTS)
    _damage(monkeypatch)
    asyncio.run(SQLiteDatabase(db_path=db).initialize(skip_init=True))
    assert _q(db, "SELECT x FROM transcript_chunks") == "the only copy"
    assert _q(db, "PRAGMA user_version") >= 41, "and the start goes on"
    monkeypatch.undo()
    asyncio.run(SQLiteDatabase(db_path=db).initialize(skip_init=True))      # the next one can
    assert _q(db, "SELECT count(*) FROM sqlite_master WHERE name = 'transcript_chunks'") == 0


def _break_a_page(db: Path, table: str) -> None:
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    page, size = (conn.execute("SELECT rootpage FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0],
                  conn.execute("PRAGMA page_size").fetchone()[0])
    conn.close()
    with open(db, "r+b") as f:
        f.seek((page - 1) * size)
        f.write(b"\xff" * size)


async def _start(tmp_path, monkeypatch, db: Path) -> None:
    import main
    seed = tmp_path / "seed.db"
    await asyncio.to_thread(_old_store, seed, 41)
    monkeypatch.setattr(main, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(main, "_get_seed_database_path", lambda: seed)
    monkeypatch.setattr(main, "initialize_database",
                        lambda skip_schema=False: SQLiteDatabase(db_path=db).initialize(skip_init=skip_schema))
    await main._init_db_bounded(skip_schema=True)


@pytest.mark.parametrize("version, ddl", [(12, _TRANSCRIPTS), (16, _V16)])
async def test_a_store_whose_search_index_alone_is_damaged_is_not_set_aside(tmp_path, monkeypatch, version, ddl):
    """The index is made again from its table: the chats stay, the start goes on."""
    db = tmp_path / "data.db"
    index = ("CREATE TABLE src (body TEXT)", "INSERT INTO src VALUES ('heron')",
             "CREATE VIRTUAL TABLE transcript_fts USING fts5(body, content=src)",
             "INSERT INTO transcript_fts(transcript_fts) VALUES('rebuild')")
    await asyncio.to_thread(_old_store, db, version, *ddl, *index)
    await asyncio.to_thread(_chat, db, 3)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE transcript_fts_data SET block = zeroblob(length(block)) WHERE id > 10")
    conn.commit()
    conn.close()
    assert "fts5" in _q(db, "PRAGMA quick_check").lower()
    await _start(tmp_path, monkeypatch, db)
    assert _q(db, "SELECT count(*) FROM messages") == 3 and not list(tmp_path.glob("data.db.corrupt-*"))


async def test_a_full_disk_never_sets_a_store_aside(tmp_path, monkeypatch):
    db = tmp_path / "data.db"
    await asyncio.to_thread(_old_store, db, 16, *_V16)
    _break_a_page(db, "todos")
    monkeypatch.setattr(sd.shutil, "disk_usage", lambda _p: type("U", (), {"free": 10}))
    with pytest.raises(sb.NotTaken, match="low disk"):
        await _start(tmp_path, monkeypatch, db)
    assert not list(tmp_path.glob("data.db.corrupt-*"))


def test_what_may_be_copied_may_be_taken_back(env):
    """The store set aside by going back is judged as its copy was."""
    conn = sqlite3.connect(env.db)
    conn.execute("CREATE TABLE ruled (x CHECK (x > 0))")
    conn.execute("PRAGMA ignore_check_constraints=ON")
    conn.execute("INSERT INTO ruled VALUES (-1)")
    conn.commit()
    conn.close()
    assert data_safety.check_recoverable(env.db) is None
    _break_a_page(env.db, "todos")
    assert data_safety.check_recoverable(env.db)


async def test_a_damaged_store_that_needs_a_migration_is_set_aside_not_failed_for_ever(tmp_path, monkeypatch):
    """The copy cannot be made of it; the start does what it does with any damaged store."""
    db = tmp_path / "data.db"
    await asyncio.to_thread(_old_store, db, 16, *_V16)
    _break_a_page(db, "todos")
    await _start(tmp_path, monkeypatch, db)
    assert len(list(tmp_path.glob("data.db.corrupt-*"))) >= 1
    assert "malformed" in data_safety.read_recovery_marker(tmp_path)["reason"]


def test_a_migration_that_only_adds_takes_none(tmp_path):
    db = tmp_path / "data.db"
    asyncio.run(SQLiteDatabase(db_path=db).initialize())
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA user_version = 30")
    conn.close()
    asyncio.run(SQLiteDatabase(db_path=db).initialize(skip_init=True))
    assert not (tmp_path / "backups").exists()


def test_every_drop_in_the_store_is_behind_a_copy_or_an_index():
    """A step added later that drops a table of data.db without asking for a copy first."""
    import database.sqlite as module
    lines = Path(module.__file__).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if re.search(r'"DROP TABLE|DROP COLUMN|"DELETE FROM (?!\{)', line) and 2200 < i < 4300 \
                and "messages_fts" not in line:
            assert any("checked_copy_first(" in x for x in lines[max(0, i - 60):i]), f"line {i + 1}: {line.strip()}"


async def test_the_start_waits_for_the_copy_but_not_for_a_hang(monkeypatch):
    import main

    async def copying():
        SQLiteDatabase.copying = True
        try:
            await asyncio.sleep(0.5)
        finally:
            SQLiteDatabase.copying = False
            SQLiteDatabase.copies += 1
        await asyncio.sleep(0.05)
        return "done"
    await main._within(copying(), 0.2)
    with pytest.raises(asyncio.TimeoutError):
        await main._within(asyncio.sleep(5), 0.1)


async def test_the_old_skill_tables_stay_without_a_copy(tmp_path, monkeypatch):
    from core.skill_migration import migrate_skill_ids_to_allowed_skills
    db = SQLiteDatabase(db_path=tmp_path / "data.db")
    await db.initialize()
    async with aiosqlite.connect(tmp_path / "data.db") as conn:
        await conn.execute("ALTER TABLE agents DROP COLUMN allowed_skills")
        await conn.execute("ALTER TABLE agents ADD COLUMN skill_ids TEXT DEFAULT '[]'")
        await conn.execute("CREATE TABLE skills (id TEXT, folder_name TEXT, name TEXT)")
        await conn.execute("INSERT INTO skills VALUES ('1','mine','Mine')")
        await conn.commit()
    with monkeypatch.context() as m:
        _damage(m)
        await migrate_skill_ids_to_allowed_skills(db)
    assert _q(tmp_path / "data.db", "SELECT count(*) FROM skills") == 1


# ── the folder ─────────────────────────────────────────────────────────────

def _look(env, first: datetime, days: int) -> list[str]:
    """The folder looked after once a day for *days* days; what was removed."""
    return [n for d in range(days) for n in sf.look_after(env.data, first + d * DAY)]


def test_what_is_put_there_by_hand_goes_after_30_days_and_what_was_there_never(env):
    root = env.data / "backups"
    root.mkdir()
    (root / "before.db").write_text("maybe the only one")
    sf.begin(env.data)
    (root / "by-hand.db").write_text("x" * 100)
    old = T0.timestamp() - 400 * 86400
    os.utime(root / "by-hand.db", (old, old))         # `cp -p`: the file's own time says nothing
    outside = env.data / "outside"
    outside.mkdir()
    (outside / "keep").write_text("k")
    os.symlink(outside, root / "link")
    env.daily(T0 + DAY)
    assert _look(env, T0, 30) == []
    assert sorted(_look(env, T0 + 30 * DAY, 1)) == ["by-hand.db", "link"]
    assert (root / "before.db").is_file() and (outside / "keep").is_file()
    assert {"stores", "databases", "README.txt", ".seen.json", "before.db"} >= {p.name for p in root.iterdir()}
    assert _look(env, T0 + 31 * DAY, 40) == [] and (root / "before.db").is_file()
    assert "30" in (root / "README.txt").read_text(encoding="utf-8")


def test_a_hand_made_copy_stays_while_there_is_no_newer_checked_one(env):
    sf.begin(env.data)
    (env.data / "backups" / "mine.db").write_text("x")
    env.daily(T0 - DAY)
    assert _look(env, T0, 40) == [], "every checked copy is older than it"
    env.daily(T0 + 41 * DAY)
    assert _look(env, T0 + 42 * DAY, 1) == ["mine.db"]


def test_a_clock_wrong_for_one_run_takes_nothing_away(env):
    sf.begin(env.data)
    (env.data / "backups" / "mine.db").write_text("x")
    sf.look_after(env.data, T0 - 2000 * DAY)              # an empty clock battery, then set right
    env.daily(T0)
    assert _look(env, T0, 20) == [] and _look(env, T0 + 9000 * DAY, 1) == []


def test_a_record_that_cannot_be_read_takes_nothing_away(env):
    sf.begin(env.data)
    root = env.data / "backups"
    (root / "mine.db").write_text("x")
    env.daily(T0)
    _look(env, T0 - 60 * DAY, 30)
    (root / ".seen.json").write_text("{")
    env.daily(T0 + DAY)
    assert _look(env, T0 + DAY, 40) == []
    assert (root / "mine.db").is_file()
    with pytest.raises(ValueError):
        sf._remove(root, "stores")


def test_the_hourly_run_does_all_of_it_and_one_failure_stops_none(env, monkeypatch):
    order = []
    monkeypatch.setattr(sb, "_lower_priority", lambda: order.append("lower"))

    def part(name, fail=False):
        def run():
            order.append(name)
            if fail:
                raise RuntimeError(name)
        run.__name__ = name
        return run
    monkeypatch.setattr(sb, "take_snapshot", part("files", True))
    monkeypatch.setattr(sd, "daily", part("databases", True))
    monkeypatch.setattr(sr, "tidy", part("tidy"))
    monkeypatch.setattr(sf, "look_after", part("folder"))
    sb.hourly()
    assert order == ["lower", "files", "databases", "tidy", "folder"]
