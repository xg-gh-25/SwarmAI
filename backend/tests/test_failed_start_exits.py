"""A backend whose startup fails ends, with a non-zero code, within seconds: its supervisor
(launchd, systemd, docker, the desktop app) can only act on a process that ended.

Questions: (1) does the real backend end after a real startup failure (a worker whose CDF store a
newer version migrated), as uvicorn's command runs it (Hive, SSH container) and as desktop_main
does (macOS daemon, desktop child); (2) does it end when something the cleanup does not know
still holds the exit, or when even the log flush blocks; (3) is a start that succeeded, and a
lifespan that failed inside another program (a test), left alone?
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
FAILED = "Application startup failed"
#: from the failure to the exit: the cleanup, then nothing left to wait for
SECONDS = 8


def _run(cmd: list, home: Path, start_cap: float = 80) -> tuple[int, float, str]:
    """The exit code of *cmd*, the seconds from its startup's failure to its exit, its output."""
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "TMPDIR": str(home),
           "SWARM_DATA_DIR": str(data), "SWARMAI_MODE": "hive", "SWARMAI_NO_CLI_SWEEP": "1",
           "SWARMAI_PORT": "1", "PYTHONUNBUFFERED": "1"}
    out: list[str] = []
    failed_at: list[float] = []
    p = subprocess.Popen(cmd, cwd=BACKEND, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def read():
        for line in p.stdout:
            out.append(line)
            if FAILED in line and not failed_at:
                failed_at.append(time.monotonic())
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        end = time.monotonic() + start_cap
        while p.poll() is None and not failed_at and time.monotonic() < end:
            time.sleep(0.05)
        code = p.wait(timeout=SECONDS)
        took = time.monotonic() - (failed_at[0] if failed_at else time.monotonic())
    except subprocess.TimeoutExpired:
        pytest.fail(f"still running {SECONDS}s after its startup failed:\n" + "".join(out)[-3000:])
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    reader.join(5)
    text = "".join(out)
    assert failed_at or FAILED in text, text[-3000:]
    return code, took, text


@pytest.mark.parametrize("cmd", [["-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "1"],
                                 ["desktop_main.py", "--host", "127.0.0.1", "--port", "1"]],
                         ids=["uvicorn", "desktop_main"])
@pytest.mark.timeout(100)
def test_a_real_backend_whose_startup_fails_exits(tmp_path, cmd):
    (tmp_path / "data").mkdir()
    conn = sqlite3.connect(tmp_path / "data" / "ingestion.db")
    conn.execute("CREATE TABLE t(x)")
    conn.execute("PRAGMA user_version=99")
    conn.commit()
    conn.close()
    code, _, text = _run([sys.executable, *cmd], tmp_path)
    assert "unsupported ingestion schema 99" in text
    assert code == 3
    assert "did not end by itself" not in text, "the cleanup ended what held it, not the forced exit"


_HELD = """
import sys, threading, time
sys.path.insert(0, ".")
import main, uvicorn
from contextlib import asynccontextmanager
main._FAILED_START_EXIT_S, main._FAILED_START_KILL_S = 0.5, 2.0
if {stuck_flush}:
    main._log_listener.stop = lambda: time.sleep(60)
@asynccontextmanager
async def failing(app):
    threading.Thread(target=time.sleep, args=(60,), name="git-call").start()
    raise RuntimeError("the start failed")
    yield
main.lifespan = failing
uvicorn.run(main.app, host="127.0.0.1", port=1)
"""


@pytest.mark.parametrize("stuck_flush", [False, True], ids=["held", "held-and-flush-blocks"])
@pytest.mark.timeout(100)
def test_work_still_in_flight_does_not_hold_the_exit(tmp_path, stuck_flush):
    code, took, text = _run([sys.executable, "-c", _HELD.format(stuck_flush=stuck_flush)], tmp_path)
    assert code == 3 and took < 5
    if not stuck_flush:          # the logs were flushed first, and name what held it
        assert "did not end by itself (threads: git-call)" in text


@pytest.fixture
def ends(monkeypatch):
    import main
    seen: list = []
    monkeypatch.setattr(main, "_bound_failed_start_exit", lambda: seen.append("bounded"))

    async def no_groups(grace):
        seen.append("groups")
    monkeypatch.setattr(main, "_end_child_groups", no_groups)
    return seen


def _lifespan(fail: bool):
    @asynccontextmanager
    async def fake(app):
        if fail:
            raise RuntimeError("the start failed")
        yield
    return fake


@pytest.mark.parametrize("mode, armed", [(None, False), ("daemon", True), ("subprocess", True), ("hive", True)])
async def test_a_failed_start_is_cleaned_up_and_bounded_only_in_a_launched_backend(monkeypatch, ends, mode, armed):
    import main
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    if mode:
        monkeypatch.setenv("SWARMAI_MODE", mode)
    monkeypatch.setattr(main, "lifespan", _lifespan(fail=True))
    with pytest.raises(RuntimeError, match="the start failed"):
        async with main._app_lifespan(main.app):
            pass
    assert ends == (["bounded"] if armed else []) + ["groups"]


async def test_a_pool_that_waits_does_not_leave_the_children(monkeypatch, ends):
    import asyncio

    import main
    monkeypatch.setattr(main, "_FAILED_START_CLEANUP_S", 0.2)

    async def waits():
        await asyncio.sleep(30)
    monkeypatch.setattr("database.sqlite.close_all_pools", waits)
    await asyncio.wait_for(main._end_failed_start(), 5)
    assert "groups" in ends


def test_the_startup_log_of_a_daemon_that_keeps_failing_is_capped(tmp_path, monkeypatch):
    import desktop_main
    monkeypatch.setattr(desktop_main, "get_log_dir", lambda: tmp_path)
    log = tmp_path / "startup.log"
    log.write_text("x" * 1_000_001)
    desktop_main.write_startup_log("starting")
    assert log.read_text().endswith("starting\n") and log.stat().st_size < 200
    assert (tmp_path / "startup.log.1").stat().st_size == 1_000_001


async def test_a_start_that_succeeded_is_left_to_the_normal_shutdown(monkeypatch, ends):
    import main
    monkeypatch.setenv("SWARMAI_MODE", "daemon")
    monkeypatch.setattr(main, "lifespan", _lifespan(fail=False))
    async with main._app_lifespan(main.app):
        pass
    with pytest.raises(ValueError):          # an error while it served is no failed start
        async with main._app_lifespan(main.app):
            raise ValueError
    assert ends == []
