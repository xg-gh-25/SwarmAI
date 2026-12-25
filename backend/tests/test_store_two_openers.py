"""Two openers of one SQLite store at the same moment: creating, migrating and isolating it
happen once, under ``utils.file_lock.store_lock``.

Questions: (1) two threads, and two processes, that both read an old version, or both find no
store, both get an open store; one migration ran, one complete backup is left, no row is lost;
(2) a store found corrupt by two openers is isolated once, and the one made in its place is never
moved away; (3) a current store opens while another opener holds the lock; (4) a creator that
died half-way, or a lock file a dead process left, stops nobody; (5) the main store's (data.db)
first seed copy and its corruption recovery never replace a store another backend made;
(6) a waiter asks again while the lock is held, on Windows too, and one on a budget gives up
in time; (7) a migration that keeps failing keeps one backup, not one more each time.

The openers are held at the read both decide on, and again inside the step only one may take
(there with a short timeout: under the lock the second one never comes).
"""
from __future__ import annotations

import asyncio
import errno
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from core.ingestion import store

BACKEND = Path(__file__).resolve().parents[1]
ROWS = 40
#: how long the one inside waits for a second one that must not come
ALONE_S = 0.7


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    return tmp_path


def _old_store(path: Path, rows: int = ROWS) -> None:
    """A v1 store with *rows* inbox rows."""
    from core.ingestion.api import PRAGMAS, SCHEMA_DDL, SCHEMA_VERSION
    conn = sqlite3.connect(path, isolation_level=None)
    for name, value in PRAGMAS:
        conn.execute(f"PRAGMA {name}={value}")
    conn.executescript(f"BEGIN IMMEDIATE;\n{SCHEMA_DDL}\nPRAGMA user_version={SCHEMA_VERSION};\nCOMMIT;")
    for i in range(rows):
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at) "
                     "VALUES(?,?,'remember','r','immediate','{}','v','h','{}','{}','t')", (f"c{i}", f"k{i}"))
    conn.close()


def _check(path: Path, rows: int, backups: int) -> None:
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == store.SCHEMA_V2_VERSION
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0] == rows
    conn.close()
    found = list(path.parent.glob("ingestion.db.pre-v*.bak"))
    assert len(found) == backups, found
    for backup in found:
        copy = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copy.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0] == rows
        copy.close()


def _soft(barrier: threading.Barrier) -> None:
    try:
        barrier.wait(ALONE_S)
    except threading.BrokenBarrierError:
        pass


def _two(open_one) -> list:
    """*open_one* in two threads: what each returned or raised."""
    got: list = [None, None]

    def run(i):
        try:
            got[i] = open_one()
        except BaseException as exc:  # noqa: BLE001 — the test asks what each one got
            got[i] = exc
    threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads)
    return got


def _open_and_count() -> int:
    conn = store.connect_rw()
    try:
        return conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0]
    finally:
        conn.close()


def test_two_threads_migrate_an_old_store_once(data, monkeypatch):
    _old_store(data / "ingestion.db")
    both_read, inside = threading.Barrier(2), threading.Barrier(2)
    look, backup, backups = store._open_current, store._backup_before_migration, []

    def looks(*a):
        assert look(*a) is None            # it read the old version
        both_read.wait(10)

    def backs_up(*a):
        backups.append(a)
        _soft(inside)
        return backup(*a)
    monkeypatch.setattr(store, "_open_current", looks)
    monkeypatch.setattr(store, "_backup_before_migration", backs_up)
    assert _two(_open_and_count) == [ROWS, ROWS]
    assert len(backups) == 1
    _check(data / "ingestion.db", ROWS, backups=1)


def test_two_threads_create_a_missing_store_once(data, monkeypatch):
    inside, first, creators = threading.Barrier(2), threading.local(), []
    check = store._assert_one_pragma

    def checks(conn, name):
        if not getattr(first, "done", False):
            first.done = True
            creators.append(threading.get_ident())
            _soft(inside)
        return check(conn, name)
    monkeypatch.setattr(store, "_assert_one_pragma", checks)
    assert _two(_open_and_count) == [0, 0]
    assert len(creators) == 1
    _check(data / "ingestion.db", 0, backups=0)


# A second process: held like the threads, on files both can see.
_CHILD = """
import os, sys, time
from pathlib import Path
sys.path.insert(0, {backend!r})
from core.ingestion import store
here, me = Path({here!r}), sys.argv[1]
def meet(name, wait):
    (here / f"{{name}}.{{me}}").touch()
    end = time.monotonic() + wait
    while time.monotonic() < end and len(list(here.glob(name + ".*"))) < 2:
        time.sleep(0.005)
    return len(list(here.glob(name + ".*")))
real = {{n: getattr(store, n) for n in ("_open_current", "_backup_before_migration", "_assert_one_pragma")}}
seen = set()
def once(name, wait):
    if name not in seen:
        seen.add(name)
        meet(name, wait)
def looks(*a):
    conn = real["_open_current"](*a)
    once("read", 20)
    return conn
def backs_up(*a):
    once("inside", {alone})
    return real["_backup_before_migration"](*a)
def checks(*a):
    once("inside", {alone})
    return real["_assert_one_pragma"](*a)
store._open_current, store._backup_before_migration, store._assert_one_pragma = looks, backs_up, checks
meet("up", 40)
conn = store.connect_rw()
print("rows", conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0])
conn.close()
"""


@pytest.mark.parametrize("old", [True, False], ids=["old-store", "no-store"])
def test_two_processes_open_a_store_once(data, tmp_path_factory, old):
    if old:
        _old_store(data / "ingestion.db")
    here = tmp_path_factory.mktemp("meet")
    code = textwrap.dedent(_CHILD).format(backend=str(BACKEND), here=str(here), alone=ALONE_S)
    env = {**os.environ, "SWARM_DATA_DIR": str(data)}
    procs = [subprocess.Popen([sys.executable, "-c", code, str(i)], env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(2)]
    out = [p.communicate(timeout=50) for p in procs]
    rows = ROWS if old else 0
    assert [p.returncode for p in procs] == [0, 0], out
    assert [o[0].strip() for o in out] == [f"rows {rows}"] * 2, out
    assert len(list(here.glob("inside.*"))) == 1, "one of them migrated or created, the other waited"
    _check(data / "ingestion.db", rows, backups=1 if old else 0)


def test_two_openers_isolate_a_corrupt_store_once(data, monkeypatch):
    (data / "ingestion.db").write_bytes(b"this is no database " * 400)
    both_found, inside = threading.Barrier(2), threading.Barrier(2)
    look, isolate, isolated = store._open_current, store._isolate_corrupt, []

    def looks(*a):
        assert look(*a) is None            # it found the store corrupt
        both_found.wait(10)

    def isolates(path):
        isolated.append(path.read_bytes()[:4])
        _soft(inside)
        return isolate(path)
    monkeypatch.setattr(store, "_open_current", looks)
    monkeypatch.setattr(store, "_isolate_corrupt", isolates)
    assert _two(_open_and_count) == [0, 0]
    assert isolated == [b"this"], "the corrupt file, once; never the store made in its place"
    assert len(list(data.glob("ingestion.db.corrupt-*"))) == 1
    conn = sqlite3.connect(data / "ingestion.db")
    assert conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind='restored_orphan'").fetchone()[0] == 1
    conn.close()


def test_a_current_store_opens_while_the_lock_is_held(data):
    from utils.file_lock import store_lock
    store.connect_rw().close()
    with store_lock(data / "ingestion.db"):
        got: list = []
        t = threading.Thread(target=lambda: got.append(_open_and_count()), daemon=True)
        t.start()
        t.join(5)
        assert got == [0]


def test_a_dead_holder_and_a_half_made_store_stop_nobody(data):
    """A creator killed inside its creation: its lock file and a store with a header but no
    schema are left."""
    code = ("import os, sqlite3, sys\n"
            f"sys.path.insert(0, {str(BACKEND)!r})\n"
            "from utils.file_lock import store_lock\n"
            "p = sys.argv[1]\n"
            "with store_lock(p):\n"
            "    c = sqlite3.connect(p)\n"
            "    c.execute('PRAGMA auto_vacuum=INCREMENTAL'); c.execute('PRAGMA journal_mode=WAL')\n"
            "    os._exit(9)\n")
    path = data / "ingestion.db"
    assert subprocess.run([sys.executable, "-c", code, str(path)], timeout=30).returncode == 9
    assert path.stat().st_size > 0 and (data / "ingestion.db.migration-lock").exists()
    got: list = []
    t = threading.Thread(target=lambda: got.append(_open_and_count()), daemon=True)
    t.start()
    t.join(10)
    assert got == [0]
    _check(path, 0, backups=0)


def test_a_store_of_a_newer_version_says_what_to_do(data):
    store.connect_rw().close()
    conn = sqlite3.connect(data / "ingestion.db")
    conn.execute("PRAGMA user_version=99")
    conn.close()
    with pytest.raises(sqlite3.DatabaseError, match="unsupported ingestion schema 99.*update SwarmAI"):
        store.connect_rw()
    assert not list(data.glob("ingestion.db.corrupt-*")) and not list(data.glob("*.bak"))


_OTHER = """
import sys
sys.path.insert(0, {backend!r})
from core.ingestion import store
conn = store.connect_rw()
print("made", flush=True)
sys.stdin.read()
conn.close()
"""


def _at_first_read(monkeypatch, act) -> None:
    """*act* once, when an opener has connected to the file and has not read it yet."""
    read, done = store._pragma_value, []

    def reads(conn, name):
        if not done:
            done.append(1)
            act()
        return read(conn, name)
    monkeypatch.setattr(store, "_pragma_value", reads)


def test_an_opener_that_connected_before_the_isolation_never_joins_the_new_store(data, monkeypatch):
    """It holds the corrupt file open and reads for the first time once another process isolated
    the store and made it again: with the new store's -wal under the old file, its checkpoint
    would empty the new store and write over the isolated one."""
    path = data / "ingestion.db"
    corrupt = b"this is no database " * 400
    path.write_bytes(corrupt)
    other: list = []

    def remake():
        p = subprocess.Popen([sys.executable, "-c", _OTHER.format(backend=str(BACKEND))], text=True,
                             env={**os.environ, "SWARM_DATA_DIR": str(data)}, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
        other.append(p)
        assert p.stdout.readline() == "made\n"      # it stays open, its -wal in use
    _at_first_read(monkeypatch, remake)
    conn = store.connect_rw()
    conn.execute("INSERT INTO ingestion_events(at, kind, detail) VALUES('t', 'late', '{}')")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    conn.close()
    other[0].communicate(timeout=30)
    conn = sqlite3.connect(path)
    assert [r[0] for r in conn.execute("SELECT kind FROM ingestion_events ORDER BY rowid")] == \
        ["restored_orphan", "late"]
    conn.close()
    (isolated,) = [p for p in data.glob("ingestion.db.corrupt-*") if p.name[-1].isdigit()]
    assert isolated.read_bytes() == corrupt, "the evidence is as it was found"


@pytest.mark.parametrize("moved", [("",), ("", "-wal"), ("", "-wal", "-shm")], ids=["main", "wal", "shm"])
@pytest.mark.parametrize("damaged", [True, False], ids=["damaged", "whole"])
def test_an_opener_that_meets_an_isolation_half_way_goes_to_the_lock(data, monkeypatch, moved, damaged):
    """Whatever its first read says once the file is gone from under it, it is no error."""
    path = data / "ingestion.db"
    holder = store.connect_rw()
    holder.execute("INSERT INTO ingestion_events(at, kind, detail) VALUES('t', 'x', '{}')")
    if damaged:
        with open(path, "r+b") as f:
            f.seek(100)
            f.write(b"\xff" * 200)

    def move():
        for suffix in moved:
            Path(str(path) + suffix).rename(f"{data / 'moved'}{suffix}")
    _at_first_read(monkeypatch, move)
    assert store._open_current(path, 1000) is None
    holder.close()


def test_the_store_is_not_moved_while_an_opener_of_this_process_looks_at_it(data, monkeypatch):
    """Closing a connection to the old file with the new store's -shm would drop the locks this
    process holds on the new store: the isolation waits for the look to end. The look begins
    when the other opener has found the store corrupt and is about to move it."""
    (data / "ingestion.db").write_bytes(b"this is no database " * 400)
    judge, isolate, read = store._is_corruption, store._isolate_corrupt, store._pragma_value
    looking, looks, at_isolation, got = threading.Event(), [], [], []

    def reads(conn, name):
        if threading.current_thread() in looks and not looking.is_set():
            looks.append("in")
            looking.set()
            threading.Event().wait(0.5)
            looks.append("out")
        return read(conn, name)

    def judges(exc):
        if threading.current_thread() is threading.main_thread() and store_locked() and not looks:
            looks.append(threading.Thread(target=lambda: got.append(_open_and_count()), daemon=True))
            looks[0].start()
            assert looking.wait(10)
        return judge(exc)

    def store_locked() -> bool:             # judged under the store's lock, not at the first look
        from utils.file_lock import flock_exclusive_nb
        with open(data / "ingestion.db.migration-lock", "a") as fd:
            try:
                flock_exclusive_nb(fd)
            except OSError:
                return True
        return False

    def isolates(path):
        at_isolation.append(looks[-1])
        return isolate(path)
    monkeypatch.setattr(store, "_pragma_value", reads)
    monkeypatch.setattr(store, "_is_corruption", judges)
    monkeypatch.setattr(store, "_isolate_corrupt", isolates)
    assert _open_and_count() == 0
    looks[0].join(20)
    assert got == [0] and at_isolation == ["out"], "moved only once the look had ended"


def test_a_reader_of_a_store_moved_away_reads_the_new_one_or_none(data, monkeypatch):
    path = data / "ingestion.db"
    store.connect_rw().close()
    new = data / "new"
    new.write_bytes(path.read_bytes())
    _at_first_read(monkeypatch, lambda: (path.rename(data / "moved"), new.rename(path)))
    conn = store.connect_ro()
    assert conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0] == 0
    conn.close()
    monkeypatch.undo()
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    _at_first_read(monkeypatch, lambda: path.rename(data / "moved again"))
    with pytest.raises(FileNotFoundError):
        store.connect_ro()


@pytest.mark.skipif(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
                    reason="needs a file this user may not open")
def test_a_store_that_cannot_be_opened_is_not_reported_as_missing(data):
    """Its readers take "no store" for an answer: the external-content fence would fence nothing."""
    from core.ingestion.untrusted_fence import external_ids
    store.connect_rw().close()
    path = data / store.DB_FILENAME
    path.chmod(0)
    try:
        with pytest.raises(sqlite3.OperationalError, match="unable to open"):
            store.connect_ro()
        assert external_ids(["cand-1.u1"]) is None
    finally:
        path.chmod(0o600)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        store.connect_ro()
    assert external_ids(["cand-1.u1"]) == frozenset()


def test_a_store_moved_away_at_the_connect_is_decided_again_under_the_lock(data, monkeypatch):
    """The file goes between the look at it and the connect, and is back before the error is
    judged: the opener gets the new store, not "unable to open database file"."""
    path = data / "ingestion.db"
    store.connect_rw().close()
    connect, moved = sqlite3.connect, []

    def connects(target, **kw):
        if "mode=rw" in str(target) and not moved:
            moved.append(1)
            path.rename(data / "away")
            try:
                return connect(target, **kw)
            finally:
                (data / "away").rename(path)
        return connect(target, **kw)
    monkeypatch.setattr(store.sqlite3, "connect", connects)
    assert _open_and_count() == 0 and moved


def test_a_caller_on_a_budget_does_not_wait_for_a_migration(data):
    from utils.file_lock import store_lock
    path = data / "ingestion.db"
    _old_store(path)
    with store_lock(path):
        began = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            store.connect_rw(busy_timeout_ms=200)
        assert time.monotonic() - began < 3
        got: list = []
        t = threading.Thread(target=lambda: got.append(_open_and_count()), daemon=True)
        t.start()
        t.join(0.5)
        assert got == [], "one with the default timeout waits"
    t.join(20)
    assert got == [ROWS]


def test_a_migration_that_keeps_failing_keeps_one_backup(data, monkeypatch):
    path = data / "ingestion.db"
    _old_store(path)
    good = store._V12_DDL
    monkeypatch.setattr(store, "_V12_DDL", good + "\nINSERT INTO no_such_table VALUES(1);\n")
    for _ in range(3):
        with pytest.raises(sqlite3.OperationalError, match="no_such_table"):
            store.connect_rw()
        assert len(list(data.glob("ingestion.db.pre-v*.bak"))) == 1
    monkeypatch.setattr(store, "_V12_DDL", good)
    assert _open_and_count() == ROWS
    _check(path, ROWS, backups=1)
    # a copy that could not be made leaves nothing
    other = sqlite3.connect(path)
    broken = sqlite3.connect(":memory:")
    broken.close()
    with pytest.raises(store.MigrationBackupFailed):
        store._backup_before_migration(broken, data / "x.db", 1)
    other.close()
    assert not list(data.glob("x.db*"))


def test_space_that_cannot_be_given_back_now_does_not_fail_the_open(data, monkeypatch):
    """The migration is committed and another opener writes: the vacuum meets its lock."""
    path = data / "ingestion.db"
    _old_store(path)
    drop, writers = store._drop_older_migration_backups, []

    def drops(p, keep, *step):
        if not step:
            writers.append(sqlite3.connect(p, isolation_level=None))
            writers[0].execute("BEGIN IMMEDIATE")
        return drop(p, keep, *step)
    monkeypatch.setattr(store, "_drop_older_migration_backups", drops)
    conn = store.connect_rw(busy_timeout_ms=100)
    assert conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0] == ROWS
    conn.close()
    assert len(writers) == 1
    writers[0].close()


@pytest.mark.parametrize("held", [errno.EAGAIN, errno.EACCES, errno.EDEADLK])
def test_the_lock_is_tried_again_while_it_is_held(tmp_path, monkeypatch, held):
    """What a held lock raises on POSIX and on Windows; any other error is raised at once."""
    from utils import file_lock
    tries: list = []

    def third_time(fd):
        tries.append(fd)
        if len(tries) < 3:
            raise OSError(held, "held")
    monkeypatch.setattr(file_lock, "flock_exclusive_nb", third_time)
    monkeypatch.setattr(file_lock, "flock_unlock", lambda fd: tries.append("unlocked"))
    with file_lock.store_lock(tmp_path / "x.db"):
        assert len(tries) == 3
    assert tries[-1] == "unlocked"

    def no_locks(fd):
        raise OSError(errno.ENOLCK, "no locks available")
    monkeypatch.setattr(file_lock, "flock_exclusive_nb", no_locks)
    with pytest.raises(OSError, match="no locks"):
        with file_lock.store_lock(tmp_path / "x.db"):
            pass


# -- data.db: the first seed copy and the corruption recovery --------------------------------

def _seed(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE app_settings(id TEXT)")
    conn.commit()
    conn.close()
    return path


def test_two_backends_copy_the_seed_once(data, tmp_path_factory, monkeypatch):
    """The second one never copies the seed over the store the first one already writes to."""
    import main
    seed = _seed(tmp_path_factory.mktemp("seed") / "seed.db")
    monkeypatch.setattr(main, "_get_seed_database_path", lambda: seed)
    both_looked, inside, first = threading.Barrier(2), threading.Barrier(2), threading.local()
    looks, copy = main._get_seed_database_path, main._reseed_from_seed
    exists = Path.stat

    def stats(self, **kw):
        if self.name == "data.db" and not getattr(first, "done", False):
            first.done = True
            both_looked.wait(10)
        return exists(self, **kw)

    def copies(path):
        _soft(inside)
        return copy(path)
    monkeypatch.setattr(Path, "stat", stats)
    monkeypatch.setattr(main, "_reseed_from_seed", copies)
    assert looks() == seed

    def start():
        assert main._ensure_database_initialized() is True
        conn = sqlite3.connect(data / "data.db", timeout=10)
        conn.execute("INSERT INTO app_settings VALUES(?)", (str(threading.get_ident()),))
        conn.commit()
        conn.close()
        return "started"
    assert _two(start) == ["started", "started"]
    conn = sqlite3.connect(data / "data.db")
    assert conn.execute("SELECT COUNT(*) FROM app_settings").fetchone()[0] == 2, "what both wrote is there"
    conn.close()


@pytest.mark.parametrize("with_seed", [True, False], ids=["seed", "no-seed"])
def test_two_backends_recover_a_corrupt_main_store_once(data, tmp_path_factory, monkeypatch, with_seed):
    """Both found data.db corrupt: one isolates and records it, and the store seeded in its
    place is never moved away. With no seed both fail, and what is recorded is the real file."""
    import main
    seed = _seed(tmp_path_factory.mktemp("seed") / "seed.db") if with_seed else None
    monkeypatch.setattr(main, "_get_seed_database_path", lambda: seed)
    db = data / "data.db"
    db.write_bytes(b"torn " * 2000)
    both_found, inside, first = threading.Barrier(2), threading.Barrier(2), threading.local()
    purge, purged = main._purge_corrupt_db, []

    async def initialize(skip_schema=False):
        if not getattr(first, "done", False):
            first.done = True
            both_found.wait(10)
            raise sqlite3.DatabaseError("database disk image is malformed")

    def purges(path, reason):
        purged.append(path)
        _soft(inside)
        return purge(path, reason)
    monkeypatch.setattr(main, "initialize_database", initialize)
    monkeypatch.setattr(main, "_purge_corrupt_db", purges)
    got = _two(lambda: asyncio.run(main._init_db_bounded(skip_schema=True)))
    assert len(purged) == 1
    (isolated,) = data.glob("data.db.corrupt-*")
    from core.data_safety import read_recovery_marker
    marker = read_recovery_marker(data)
    assert marker["isolated_path"] == str(isolated) and len(marker["pending"]) == 1
    if with_seed:
        assert got == [None, None]
        assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM app_settings").fetchone()[0] == 0
    else:
        assert [type(g) for g in got] == [sqlite3.DatabaseError] * 2 and not db.exists()
