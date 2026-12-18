"""Every claim records an owner that dies with it, and a reader releases one whose owner is gone.

A claim (a lease, a lock directory, an "in progress" marker, a row that says "X is doing this")
holds a core/owner_id token: the pid and start time of the process holding it. A reader asks
whether that process still runs; a pid another process took after the owner died is not the
owner. Each test forces the dead-owner path of one store, and checks a live owner's claim is
kept: the owner_id token itself, the CDF health lease, the install lock (media tools and the
browser runtime), the Elastic Workers transient rows, the eval in-flight marker, the Hive work
order claim, the Swarm Out tell claim, the daemon intent sentinel and backend.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import owner_id


def _dead_token() -> str:
    """The token of a process that ran and is gone."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    tok = owner_id.token(p.pid)
    p.wait()
    return tok


@pytest.fixture
def live_other():
    """A token of another process that is alive for the test."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        yield owner_id.token(p.pid)
    finally:
        p.kill()
        p.wait()


# ── owner_id ────────────────────────────────────────────────────────────────────────

def test_a_token_is_alive_while_its_process_runs_and_not_after(live_other):
    assert owner_id.alive(owner_id.token()) is True
    assert owner_id.alive(live_other) is True
    assert owner_id.alive(_dead_token()) is False


def test_a_pid_with_another_start_time_is_not_the_owner():
    me = os.getpid()
    assert owner_id.alive(f"{me}:1.0") is False          # our pid, a process from 1970
    assert owner_id.alive(f"{me}:") is True              # no start recorded: the pid decides


def test_what_is_not_a_token_is_unknown():
    for value in (None, "", "abc", "12", "x:1", "-4:1.0", 0, {"pid": 1}):
        assert owner_id.alive(value) is None, value
    assert owner_id.parse("42:1.5") == (42, 1.5)


# ── the CDF health lease ────────────────────────────────────────────────────────────

@pytest.fixture
def lease_db(tmp_path, monkeypatch):
    import sqlite3
    from core.ingestion import health
    conn = sqlite3.connect(tmp_path / "h.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE lease(name TEXT PRIMARY KEY, holder TEXT, until TEXT)")
    conn.commit()
    monkeypatch.setattr(health, "health_db_path", lambda: tmp_path / "h.db")
    monkeypatch.setattr(health, "connect_health", lambda: _conn(tmp_path / "h.db"))
    yield conn
    conn.close()


def _conn(path):
    import sqlite3
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


def _hold(conn, holder: str) -> None:
    until = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    conn.execute("INSERT OR REPLACE INTO lease VALUES('run', ?, ?)", (holder, until))
    conn.commit()


def test_a_lease_of_a_dead_pass_is_free_at_once_and_a_live_ones_held(lease_db, live_other):
    from core.ingestion import health
    now = datetime.now(timezone.utc)
    _hold(lease_db, f"{_dead_token()}/abc")
    assert health.is_running() is False
    assert health._acquire(lease_db, health._new_holder(), now) is True
    _hold(lease_db, f"{live_other}/abc")
    assert health.is_running() is True
    assert health._acquire(lease_db, health._new_holder(), now) is False
    _hold(lease_db, "0123456789abcdef")                  # a holder from before: its timer decides
    assert health.is_running() is True


# ── the install lock (media tools, the browser runtime) ─────────────────────────────

def test_an_install_lock_of_a_dead_installer_is_taken_over_at_once(tmp_path, monkeypatch, live_other):
    from core import media_tools as M
    folder = tmp_path / "media_tools" / "pin"
    folder.parent.mkdir(parents=True)
    lock = folder.with_name(folder.name + ".lock")
    lock.mkdir()
    (lock / "owner").write_text(f"{_dead_token()}/old")          # fresh mtime, owner gone
    got, token = M._lock(folder)
    assert (got / "owner").read_text() == token
    M._unlock(got, token)

    lock.mkdir()
    (lock / "owner").write_text(f"{live_other}/busy")            # a live installer
    monkeypatch.setattr(M, "INSTALL_TIMEOUT_S", -59.5)           # wait about half a second
    with pytest.raises(M.MediaToolsUnavailable, match="did not finish"):
        M._lock(folder, stale_s=60)
    assert (lock / "owner").read_text() == f"{live_other}/busy"


# ── Elastic Workers transient rows ──────────────────────────────────────────────────

def test_an_elastic_change_is_settled_only_when_no_live_task_holds_it(live_other, monkeypatch):
    from hive import agentcore_provisioner as ap
    monkeypatch.setattr(ap, "_WORKING", set())
    row = {"id": "e1", "status": ap.ENABLING}
    assert ap._abandoned({**row, "claim_owner": live_other}) is False       # another live backend
    assert ap._abandoned({**row, "claim_owner": _dead_token()}) is True
    assert ap._abandoned({**row, "claim_owner": None}) is True              # from before owners
    assert ap._abandoned({**row, "claim_owner": owner_id.token()}) is True  # ours, no task left
    ap._WORKING.add("e1")
    assert ap._abandoned({**row, "claim_owner": owner_id.token()}) is False
    assert ap._abandoned({"id": "e1", "status": ap.READY, "claim_owner": _dead_token()}) is False


# ── the eval in-flight marker ───────────────────────────────────────────────────────

def test_an_eval_marker_of_a_dead_run_reads_as_failed_not_running(tmp_path):
    from core.eval_service import EvalService
    svc = EvalService.__new__(EvalService)
    svc._runs = []
    svc._history_dir = tmp_path
    svc._write_inflight_marker("r1", "manual", "2026-12-18T00:00:00Z")
    assert svc.get_run("r1")["status"] == "running"                         # this process runs it
    marker = tmp_path / ".inflight" / "r1.json"
    data = json.loads(marker.read_text())
    marker.write_text(json.dumps({**data, "owner": _dead_token()}))
    got = svc.get_run("r1")
    assert got["status"] == "failed" and "interrupted" in got["error"]


# ── the Hive work order claim ───────────────────────────────────────────────────────

def test_a_work_order_claim_left_by_a_dead_start_is_taken_over(tmp_path, monkeypatch, live_other):
    from core import hive_workspace as hw
    monkeypatch.setattr(hw, "_state", lambda: tmp_path)
    (tmp_path / "orders").mkdir()
    wid = "so_" + "a" * 12
    (tmp_path / "orders" / f"{wid}.json").write_text(json.dumps({"work_id": wid}))
    claim = tmp_path / "orders" / f"{wid}.claim"

    assert hw.claim(wid) is True and claim.read_text() == owner_id.token()
    assert hw.claim(wid) is False                                          # a live start holds it

    claim.write_text(live_other)
    assert hw.claim(wid) is False
    assert hw.order_state(tmp_path, wid)["claimed"] is True

    claim.write_text(_dead_token())                       # the start died before binding a session
    assert hw.order_state(tmp_path, wid)["claimed"] is False
    assert hw.claim(wid) is True and claim.read_text() == owner_id.token()

    claim.write_text(_dead_token())                       # a session was bound: it ran, keep it
    (tmp_path / "orders" / f"{wid}.json").write_text(json.dumps({"work_id": wid, "session_id": "s1"}))
    assert hw.claim(wid) is False
    assert hw.order_state(tmp_path, wid)["claimed"] is True


# ── the Swarm Out tell claim ────────────────────────────────────────────────────────

def test_a_tell_handed_to_a_dead_process_is_due_at_once(live_other):
    from core import swarm_out_settle as st
    later = time.time() + st.CLAIM_S
    assert st._due({"next_try_at": later, "told_by": _dead_token()}) is True
    assert st._due({"next_try_at": later, "told_by": live_other}) is False
    assert st._due({"next_try_at": later}) is False                        # its backoff decides
    assert st._due({"next_try_at": time.time() - 1, "told_by": live_other}) is True


# ── the daemon intent sentinel ──────────────────────────────────────────────────────

def test_a_reload_sentinel_whose_shell_is_gone_is_stale_at_once(tmp_path, live_other):
    from core import daemon_guard as dg
    path = tmp_path / "sentinel"
    pid = int(live_other.split(":")[0])
    dg.write_sentinel("plist reload", "reload", sentinel_path=path, owner_pid=pid)
    s = dg.read_sentinel(path)
    assert s["owner"].startswith(f"{pid}:") and dg.sentinel_is_stale(s) is False
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    dg.write_sentinel("plist reload", "reload", sentinel_path=path, owner_pid=p.pid)
    p.wait()
    assert dg.sentinel_is_stale(dg.read_sentinel(path)) is True
    dg.write_sentinel("manual stop", "stop", sentinel_path=path, permanent=True, owner_pid=p.pid)
    assert dg.sentinel_is_stale(dg.read_sentinel(path)) is False           # stop stays until start


def test_a_reload_waits_only_for_a_live_young_sentinel(tmp_path, live_other):
    """A reload after a manual stop is not refused for ever: a permanent stop sentinel holds it
    only within the stale window (as the shell's age check did), and one whose op is gone not
    at all."""
    from core import daemon_guard as dg
    path = tmp_path / "sentinel"
    dg.write_sentinel("manual stop", "stop", sentinel_path=path, permanent=True)
    s = dg.read_sentinel(path)
    assert dg.sentinel_held_for_reload(s) is True
    assert dg.sentinel_held_for_reload(s, now=s["written_at"] + 600) is False
    pid = int(live_other.split(":")[0])
    dg.write_sentinel("plist reload", "reload", sentinel_path=path, owner_pid=pid)
    assert dg.sentinel_held_for_reload(dg.read_sentinel(path)) is True
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    dg.write_sentinel("plist reload", "reload", sentinel_path=path, owner_pid=p.pid)
    p.wait()
    assert dg.sentinel_held_for_reload(dg.read_sentinel(path)) is False


def test_daemon_guard_owner_check_needs_only_the_stdlib(monkeypatch):
    """The installed guardian runs daemon_guard.py as a standalone stdlib script: its own
    owner check works without psutil, reading starts as core/owner_id does (Linux: seconds
    since boot from /proc; elsewhere the epoch start, from ``ps -o etime=`` without psutil)."""
    import builtins
    import psutil
    from core import daemon_guard as dg
    if sys.platform == "win32":
        pytest.skip("the guardian is macOS-only")
    expected = owner_id.start_time(os.getpid())
    epoch = psutil.Process().create_time()
    real = builtins.__import__

    def no_psutil(name, *a, **k):
        if name == "psutil":
            raise ImportError("no psutil here")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_psutil)
    start = dg._proc_start(os.getpid())
    assert start is not None and abs(start - expected) <= 2.0
    assert dg._owner_gone(owner_id.token()) is False
    assert dg._owner_gone(f"{os.getpid()}:{start}") is False
    assert dg._owner_gone(f"{os.getpid()}:1.0") is True
    monkeypatch.setattr(dg, "_LINUX", False)                  # the macOS reading: ps etime
    start = dg._proc_start(os.getpid())
    assert start is not None and abs(start - epoch) <= 2.0


def test_daemon_guard_reads_ps_elapsed_time_and_the_boot():
    from core import daemon_guard as dg
    assert dg._parse_etime("05:03") == 303
    assert dg._parse_etime("02:03:04") == 7384
    assert dg._parse_etime("1-02:03:04") == 93784
    assert dg._parse_etime("") is None and dg._parse_etime("x") is None
    if owner_id.boot():
        assert dg._boot() == owner_id.boot()
        pid, _ = owner_id.parse(owner_id.token())
        assert dg._owner_gone(f"{pid}:{owner_id.start_time(pid)}@00000000") is True


def test_sentinel_held_answers_held_or_not_held_and_nothing_else(tmp_path):
    """0 held, 3 not held: the reload's shell takes any other exit as no answer."""
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path)}
    r = subprocess.run([sys.executable, "-m", "core.daemon_guard", "sentinel-held"],
                       cwd=str(backend), env=env, capture_output=True, timeout=60)
    assert r.returncode == 3
    from core import daemon_guard as dg
    path = tmp_path / ".swarm-ai" / ".daemon-intentional-down"
    dg.write_sentinel("stop", "stop", sentinel_path=path, permanent=True)
    r = subprocess.run([sys.executable, "-m", "core.daemon_guard", "sentinel-held"],
                       cwd=str(backend), env=env, capture_output=True, timeout=60)
    assert r.returncode == 0


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
@pytest.mark.parametrize("rc, refused", [(0, True), (3, False), (1, True), (127, True)])
def test_a_reload_with_no_answer_from_python_falls_back_to_the_sentinels_age(tmp_path, rc, refused):
    """A fresh sentinel and a guard Python that crashes (a traceback, the macOS stub python3):
    the reload must not take over the down window another op holds."""
    root = Path(__file__).resolve().parents[2]
    fakepy = tmp_path / "fakepy"
    fakepy.write_text(f"#!/bin/sh\nexit {rc}\n")
    fakepy.chmod(0o755)
    (tmp_path / "repo" / "backend").mkdir(parents=True)
    (tmp_path / ".swarm-ai").mkdir()
    (tmp_path / ".swarm-ai" / ".daemon-intentional-down").write_text("{}")
    script = f"""
export HOME="{tmp_path}"
PROJECT_ROOT="{tmp_path}/repo"; LOG_DIR="{tmp_path}/logs"; DAEMON_PORT=1
_log() {{ :; }}; _ok() {{ :; }}; _warn() {{ :; }}; _err() {{ echo "ERR $*"; }}
source "{root / 'scripts' / 'daemon-lib.sh'}"
_reexec_detached_if_descendant() {{ return 1; }}
_guard_python() {{ echo "{fakepy}"; }}
stat() {{ date +%s; }}
launchctl() {{ echo "launchctl $*"; }}
_wait_port_free() {{ :; }}
_daemon_wait_healthy() {{ :; }}
sleep() {{ :; }}
set -e                                    # as dev.sh and prod.sh run it
cmd_daemon reload
"""
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60).stdout
    assert ("not reloading" in out) is refused, out
    assert ("launchctl kill" in out) is not refused, out


def test_a_token_names_its_boot_and_one_of_an_earlier_boot_is_gone():
    if not owner_id.boot():
        pytest.skip("boot ids are read on Linux")
    tok = owner_id.token()
    assert tok.endswith("@" + owner_id.boot()) and owner_id.boot_of(tok) == owner_id.boot()
    pid, start = owner_id.parse(tok)
    assert pid == os.getpid() and start == owner_id.start_time(pid)
    assert owner_id.alive(tok) is True
    assert owner_id.alive(f"{pid}:{start}@00000000") is False    # same pid and start, other boot


def test_on_linux_a_start_is_read_since_boot_so_a_clock_step_does_not_move_it():
    import psutil
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux reads /proc")
    start = owner_id.start_time(os.getpid())
    assert start < time.time() - 1e9 or start < 1e9            # seconds since boot, not epoch
    assert abs(psutil.boot_time() + start - psutil.Process().create_time()) < 2.0


# ── review round: claim stores ──────────────────────────────────────────────────────

def test_a_cdf_owner_on_windows_is_judged_by_its_start_when_its_handle_is_not_listed(monkeypatch):
    """psutil on Windows does not list every open handle: no match is no answer there; the
    process must have started before the owner row was written."""
    import psutil
    from core.ingestion import status

    class P:
        def __init__(self, created, files):
            self._created, self._files = created, files
        def status(self): return psutil.STATUS_RUNNING
        def open_files(self): return self._files
        def create_time(self): return self._created

    row_at = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    early, late = row_at.timestamp() - 60, row_at.timestamp() + 600
    monkeypatch.setattr(status, "_windows", lambda: True)
    monkeypatch.setattr(psutil, "Process", lambda pid: P(early, []))
    assert status._owner_alive(1234, row_at.isoformat()) is True
    monkeypatch.setattr(psutil, "Process", lambda pid: P(late, []))
    assert status._owner_alive(1234, row_at.isoformat()) is False     # a pid taken later
    monkeypatch.setattr(status, "_windows", lambda: False)
    monkeypatch.setattr(psutil, "Process", lambda pid: P(early, []))
    assert status._owner_alive(1234, row_at.isoformat()) is False     # POSIX lists every file


def test_a_lock_taken_again_meanwhile_is_not_removed_as_abandoned(tmp_path):
    """A waiter judged a lock with no owner file abandoned by its age; meanwhile another
    waiter removed it and locked it again, its owner file not written yet."""
    from core import media_tools as M
    lock = tmp_path / "pin.lock"
    lock.mkdir()
    seen = lock.stat()
    os.utime(lock, (seen.st_atime, seen.st_mtime - 3600))
    seen = lock.stat()
    lock.rmdir()
    lock.mkdir()                                  # another waiter's fresh lock, no owner yet
    M._take_over(lock, "", seen)
    assert lock.is_dir(), "a fresh lock was taken for the abandoned one"
    os.utime(lock, (seen.st_atime, seen.st_mtime))
    M._take_over(lock, "", lock.stat())
    assert not lock.exists()


def test_a_lock_that_cannot_be_moved_aside_is_waited_on_not_spun_on(tmp_path, monkeypatch):
    """Windows refuses to rename a directory with a handle open inside it: a takeover that
    cannot move the lock leaves the waiter to its sleep and deadline."""
    from core import media_tools as M
    folder = tmp_path / "media_tools" / "pin"
    folder.parent.mkdir(parents=True)
    lock = folder.with_name(folder.name + ".lock")
    lock.mkdir()
    (lock / "owner").write_text(f"{_dead_token()}/old")
    monkeypatch.setattr(M.os, "rename", lambda a, b: (_ for _ in ()).throw(PermissionError(a)))
    monkeypatch.setattr(M, "INSTALL_TIMEOUT_S", -59.5)
    t0 = time.monotonic()
    with pytest.raises(M.MediaToolsUnavailable, match="did not finish"):
        M._lock(folder, stale_s=60)
    assert time.monotonic() - t0 < 10


def test_a_finished_sign_in_nobody_asked_about_is_released_at_the_next(monkeypatch):
    from core import aws_signin as si
    released = []

    class Done:
        pid, returncode = 4244, 0
        def poll(self): return 0
    old = Done()
    monkeypatch.setattr(si, "login_support", lambda: {"available": True})
    monkeypatch.setattr(si, "find_aws_cli", lambda: "aws")
    monkeypatch.setattr(si, "_login_env", lambda region, profile: {})
    monkeypatch.setattr(si.process_group, "release", lambda p: released.append(p))
    monkeypatch.setattr(si.process_group, "spawn", lambda *a, **k: Done())
    monkeypatch.setattr(si, "_login_proc", {"proc": old, "started": 0, "profile": "x"})
    si.login_start("us-east-1")
    assert released == [old]


def test_only_one_of_two_takers_of_an_abandoned_elastic_row_moves_it(tmp_path, monkeypatch):
    """Disable on a row a stopped SwarmAI left 'disabling' moves it to 'disabling' again: the
    status alone does not tell two takers apart; the owner they read does."""
    import asyncio
    from hive import agentcore_provisioner as ap
    from tests import _ssh_machine_store as store
    db = store.make(tmp_path, monkeypatch)
    dead = _dead_token()
    store.add(db, "e1", "elastic", carrier=ap.AGENTCORE, status=ap.DISABLING, claim_owner=dead)
    monkeypatch.setattr(ap, "_WORKING", set())
    hive = ap.ElasticHive(db)

    async def main():
        stale = await hive._row("e1")                     # what the second taker read
        await hive._claim("e1", ap.DISABLING, (ap.READY,))
        ap._WORKING.discard("e1")
        monkeypatch.setattr(hive, "_row", lambda lid: _ret(stale))
        with pytest.raises(ap.ElasticRefused):
            await hive._claim("e1", ap.DISABLING, (ap.READY,))

    async def _ret(v):
        return v
    asyncio.run(main())


def test_a_fleet_hive_queued_by_this_boot_keeps_its_claim(tmp_path, monkeypatch):
    """A fleet row is created 'pending' (a claim until its deploy ends): it records this boot,
    so a release run while this backend runs (a hive_idle round) leaves it alone."""
    import asyncio
    import sqlite3
    from core.boot_id import BOOT_ID
    from hive import claims, fleet
    from tests import _ssh_machine_store as store
    db = store.make(tmp_path, monkeypatch)
    row = fleet.new_row(name="f1", account_ref="acct", region="us-east-1",
                        instance_type="t3.small")
    assert row["claim_boot"] == BOOT_ID

    async def insert():
        import aiosqlite
        async with aiosqlite.connect(str(db)) as conn:
            await fleet.insert_rows(conn, [row])
            await conn.commit()
    asyncio.run(insert())
    asyncio.run(claims.release_other_boots(db))
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT status FROM hive_instances WHERE id = ?",
                         (row["id"],)).fetchone()[0] == "pending"
# ── backend.json ────────────────────────────────────────────────────────────────────

def test_backend_json_of_a_dead_backend_whose_pid_was_taken_is_stale(tmp_path, live_other):
    import main
    path = tmp_path / "backend.json"
    pid = int(live_other.split(":")[0])
    path.write_text(json.dumps({"pid": pid, "owner": live_other, "port": 1}))
    assert main._other_live_backend(str(path)) == pid
    path.write_text(json.dumps({"pid": pid, "owner": f"{pid}:1.0", "port": 1}))   # pid reused
    assert main._other_live_backend(str(path)) is None
    assert main.read_backend_json(str(path)) is None
    path.write_text(json.dumps({"pid": pid, "port": 1}))                          # from before
    assert main._other_live_backend(str(path)) == pid
