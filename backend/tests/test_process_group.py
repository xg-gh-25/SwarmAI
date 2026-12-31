"""core/process_group: a command and everything it starts end together, on every exit path.

Each test forces one exit path and checks a grandchild the command started (a ``sleep`` it put
in the background, its pid written to a file) is gone afterwards: the timeout, an exception in
the caller, a cancelled asyncio caller, a normal end that left something running, the owner's
shutdown (``end_all``), and an owner that died without ending its groups (the ledger swept at
the next start). The Windows branch is checked by what it calls (``taskkill /T``).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from core import process_group as pg

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")


def _gone(pid: int, within: float = 5.0) -> bool:
    import psutil
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False


def _pid_from(f: Path, within: float = 5.0) -> int:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if f.exists() and f.read_text().strip():
            return int(f.read_text().strip())
        time.sleep(0.02)
    raise AssertionError(f"{f} never got a pid")


def _bg(f: Path, then: str = "sleep 60") -> list[str]:
    """A shell that starts a background sleep (its pid written to *f*), then runs *then*."""
    return ["sh", "-c", f"sleep 60 & echo $! > '{f}'; {then}"]


def _stubborn(f: Path) -> list[str]:
    """As ``_bg``, but the shell and its sleep ignore SIGTERM: only the SIGKILL that follows
    the grace period ends them."""
    return ["sh", "-c", f"trap '' TERM; sleep 60 & echo $! > '{f}'; wait"]


@pytest.fixture(autouse=True)
def _no_leaks():
    yield
    left = sorted(pg._LIVE)
    pg.end_all(grace=0.5)
    assert left == [], f"a helper left groups registered: {left}"


def test_run_matches_subprocess_run():
    r = pg.run([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"],
               input="hi", capture_output=True, text=True, timeout=30)
    assert (r.returncode, r.stdout.strip()) == (0, "HI")
    with pytest.raises(subprocess.CalledProcessError):
        pg.run([sys.executable, "-c", "raise SystemExit(3)"], check=True, timeout=30)
    with pytest.raises(ValueError):
        pg.run(["true"], capture_output=True, stdout=subprocess.PIPE)


@posix
def test_run_timeout_ends_the_whole_group(tmp_path):
    f = tmp_path / "pid"
    with pytest.raises(subprocess.TimeoutExpired):
        pg.run(_bg(f), timeout=1, grace=0.5)
    assert _gone(_pid_from(f))


@posix
def test_run_normal_end_ends_what_the_command_left(tmp_path):
    f = tmp_path / "pid"
    # the shell exits at once; its background sleep would run on for a minute
    r = pg.run(["sh", "-c", f"sleep 60 >/dev/null 2>&1 & echo $! > '{f}'"], timeout=30)
    assert r.returncode == 0
    assert _gone(_pid_from(f))


@posix
def test_run_exception_in_caller_ends_the_group(tmp_path, monkeypatch):
    f = tmp_path / "pid"
    real = subprocess.Popen.communicate

    def interrupted(self, *a, **kw):
        _pid_from(f)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        pg.run(_bg(f), timeout=30, grace=0.5)
    monkeypatch.setattr(subprocess.Popen, "communicate", real)
    assert _gone(_pid_from(f))


@posix
def test_end_all_ends_every_spawned_group(tmp_path):
    f = tmp_path / "pid"
    proc = pg.spawn(_stubborn(f), stdout=subprocess.DEVNULL)
    grandchild = _pid_from(f)
    assert proc.pid in sorted(pg._LIVE)
    assert pg.end_all(grace=0.5) == 1
    assert _gone(proc.pid) and _gone(grandchild)
    assert sorted(pg._LIVE) == []
    proc.wait(timeout=5)


@posix
def test_kill_group_unregisters(tmp_path):
    proc = pg.spawn(["sleep", "60"])
    pg.kill_group(proc, grace=0.2)
    assert proc.pid not in sorted(pg._LIVE) and proc.returncode is not None


@posix
def test_run_async_timeout_and_cancel_end_the_group(tmp_path):
    async def main():
        f1 = tmp_path / "a"
        with pytest.raises(asyncio.TimeoutError):
            await pg.run_async(*_bg(f1), timeout=1, grace=0.5)
        assert _gone(_pid_from(f1))

        f2 = tmp_path / "b"
        task = asyncio.ensure_future(pg.run_async(*_stubborn(f2), grace=0.5))
        await asyncio.sleep(0)
        while not f2.exists():
            await asyncio.sleep(0.05)
        grandchild = _pid_from(f2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert _gone(grandchild)

        f3 = tmp_path / "c"
        # what the shell left (a sleep ignoring SIGTERM) is ended after its grace period
        rc, out, _ = await pg.run_async(
            "sh", "-c", f"sleep 60 >/dev/null 2>&1 & echo $! > '{f3}'; echo ok",
            stdout=asyncio.subprocess.PIPE, timeout=30)
        assert (rc, out.strip()) == (0, b"ok")
        assert _gone(_pid_from(f3))
    asyncio.run(main())


@pytest.fixture
def _orphans_stay_ours():
    """The dead owner's group is re-parented when it dies: to the nearest subreaper (a check
    runner above pytest, say). The test session's kill guard protects that runner's other
    children, so the sweep's kill would be refused there. Making this process the subreaper
    (Linux) keeps the orphan in its own tree, as a daemon's would be under launchd/systemd."""
    import ctypes
    import ctypes.util
    libc = None
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(ctypes.util.find_library("c") or None, use_errno=True)
        libc.prctl(36, 1, 0, 0, 0)                 # PR_SET_CHILD_SUBREAPER
    yield
    if libc is not None:
        libc.prctl(36, 0, 0, 0, 0)


@posix
@pytest.mark.usefixtures("_orphans_stay_ours")
def test_ledger_of_a_dead_owner_is_swept_and_a_live_ones_kept(tmp_path):
    ledger = tmp_path / "ledger"
    f = tmp_path / "pid"
    backend = Path(__file__).resolve().parents[1]
    # an owner that starts a group and dies without ending it (os._exit: no shutdown path)
    code = textwrap.dedent(f"""
        import os, sys, time
        sys.path.insert(0, {str(backend)!r})
        from core import process_group as pg
        pg.enable_ledger({str(ledger)!r})
        pg.spawn(["sh", "-c", "trap '' TERM; sleep 60 & echo $! > '{f}'; wait"])
        while not os.path.exists({str(f)!r}):
            time.sleep(0.02)
        os._exit(0)
    """)
    subprocess.run([sys.executable, "-c", code], timeout=60, check=True)
    grandchild = _pid_from(f)
    files = list(ledger.glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text())["groups"]

    # an owner still alive (this test process): its ledger and group are left alone
    mine = pg.spawn(["sleep", "60"])
    me = {"pid": os.getpid(), "start": pg._start_time(os.getpid())}
    live_file = ledger / "live.json"
    live_file.write_text(json.dumps(
        {"owner": me, "groups": [{"pgid": mine.pid, "start": pg._start_time(mine.pid)}]}))
    # a dead owner's entry whose pid now belongs to a different process: not its group
    reused = ledger / "reused.json"
    reused.write_text(json.dumps({"owner": {"pid": 999999, "start": 1.0},
                                  "groups": [{"pgid": mine.pid, "start": 1.0}]}))

    assert pg.sweep_ledgers(ledger, grace=0.5) == 1
    assert _gone(grandchild)
    assert live_file.exists() and not files[0].exists() and not reused.exists()
    assert mine.poll() is None
    pg.kill_group(mine, grace=0.2)


@posix
def test_enable_ledger_records_and_disable_removes(tmp_path):
    path = pg.enable_ledger(tmp_path)
    try:
        assert path is not None and path.exists()
        proc = pg.spawn(["sleep", "60"])
        assert [g["pgid"] for g in json.loads(path.read_text())["groups"]] == [proc.pid]
        pg.kill_group(proc, grace=0.2)
        assert json.loads(path.read_text())["groups"] == []
    finally:
        pg.disable_ledger()
    assert not path.exists()


def test_windows_kill_ends_the_tree_with_taskkill(monkeypatch):
    calls = []
    monkeypatch.setattr(pg.sys, "platform", "win32")
    monkeypatch.setattr(pg, "_taskkill", lambda pid: calls.append(pid))

    class P:
        pid, returncode = 4242, None
        def poll(self): return None
        def kill(self): pass
        def wait(self, timeout=None): return 1

    p = P()
    pg._LIVE[p.pid] = p
    pg.kill_group(p)
    assert calls == [4242] and 4242 not in sorted(pg._LIVE)
    pg._LIVE[p.pid] = p
    assert pg.end_all(grace=0) == 1 and calls == [4242, 4242]



@posix
def test_a_waited_for_leader_whose_pid_another_group_took_is_never_signalled(monkeypatch):
    """Once a leader was waited for its pid is free: a later kill_group / release of it must not
    reach a new group that took the pid (a shell, an app). Its start time tells them apart."""
    other = subprocess.Popen(["sleep", "60"], start_new_session=True)   # the group now at that pid
    try:
        class Reaped:
            pid, returncode = other.pid, 0
            def poll(self): return 0
            def wait(self, timeout=None): return 0
            def kill(self): pass
        r = Reaped()
        pg._LIVE[r.pid] = r
        pg._STARTS[r.pid] = 1.0                    # the leader started here began long before
        pg.kill_group(r, grace=0.2)
        assert other.poll() is None
        pg._LIVE[r.pid] = r
        pg._STARTS[r.pid] = 1.0
        pg.release(r)
        assert other.poll() is None and r.pid not in sorted(pg._LIVE)
    finally:
        other.kill()
        other.wait()


# ── review round: every exit path, also the rare ones ──────────────────────────────────────

@posix
def test_end_all_ends_what_an_exited_unreleased_leader_left(tmp_path):
    """A spawned command that ended on its own while its owner never called ``release``: what
    it left in its group still ends at the owner's shutdown, and is not just forgotten."""
    f = tmp_path / "pid"
    proc = pg.spawn(["sh", "-c", f"sleep 60 >/dev/null 2>&1 & echo $! > '{f}'"])
    proc.wait(timeout=10)
    grandchild = _pid_from(f)
    assert not _gone(grandchild, within=0.2)
    assert pg.end_all(grace=0.5) == 1
    assert _gone(grandchild) and sorted(pg._LIVE) == []


@posix
def test_a_leftover_holding_the_pipes_does_not_hold_run(tmp_path):
    """The command exits at once; its background child keeps stdout open. ``communicate``
    alone would wait for that child (a minute here, or the timeout)."""
    f = tmp_path / "pid"
    t0 = time.monotonic()
    r = pg.run(["sh", "-c", f"sleep 60 & echo $! > '{f}'; echo done"], capture_output=True,
               text=True, timeout=30)
    assert time.monotonic() - t0 < 10
    assert r.returncode == 0 and r.stdout.strip() == "done"
    assert _gone(_pid_from(f))
    r = pg.run([sys.executable, "-c", "import sys; print(sys.stdin.read())"], input="x" * 200_000,
               capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "x" * 200_000         # input sent once across the slices


@posix
def test_a_leftover_holding_the_pipes_does_not_hold_run_async(tmp_path):
    f = tmp_path / "pid"

    async def main():
        t0 = time.monotonic()
        rc, out, _err = await pg.run_async(
            "sh", "-c", f"sleep 60 & echo $! > '{f}'; echo done",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, timeout=30)
        assert time.monotonic() - t0 < 10
        assert rc == 0 and out.strip() == b"done"
    asyncio.run(main())
    assert _gone(_pid_from(f))


@posix
def test_exec_async_cancelled_while_registering_ends_the_command(tmp_path, monkeypatch):
    f = tmp_path / "pid"
    real = pg._register

    def slow(proc):
        time.sleep(0.5)
        real(proc)
    monkeypatch.setattr(pg, "_register", slow)

    async def main():
        task = asyncio.ensure_future(pg.exec_async(*_bg(f)))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(1.0)                     # the registration finishes, then is undone
    asyncio.run(main())
    assert _gone(_pid_from(f))
    assert sorted(pg._LIVE) == []


@posix
def test_a_second_interrupt_during_the_grace_wait_still_kills(tmp_path, monkeypatch):
    f = tmp_path / "pid"
    proc = pg.spawn(_stubborn(f))
    grandchild = _pid_from(f)
    real = proc.wait
    calls = []

    def wait(timeout=None):
        calls.append(timeout)
        if len(calls) == 1:
            raise KeyboardInterrupt               # the person presses Ctrl-C again
        return real(timeout=timeout)
    monkeypatch.setattr(proc, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        pg.kill_group(proc, grace=5)
    assert _gone(grandchild, within=3) and _gone(proc.pid, within=3)
    pg._unregister(proc)
    real(timeout=5)


def test_kill_group_async_on_windows_never_raises_from_taskkill(monkeypatch):
    monkeypatch.setattr(pg.sys, "platform", "win32")

    def hung(pid):
        raise subprocess.TimeoutExpired(["taskkill"], 30)
    monkeypatch.setattr(pg, "_taskkill", hung)

    class P:
        pid, returncode = 4243, None
        def kill(self): pass
        async def wait(self): return 1

    p = P()
    pg._LIVE[p.pid] = p
    asyncio.run(pg.kill_group_async(p))
    assert 4243 not in sorted(pg._LIVE)


@posix
def test_end_all_does_not_wait_out_the_grace_for_a_leader_that_went():
    proc = pg.spawn(["sleep", "60"])
    t0 = time.monotonic()
    assert pg.end_all(grace=3.0) == 1
    assert time.monotonic() - t0 < 2.0           # its zombie was reaped, not waited out
    assert proc.poll() is not None


@posix
def test_a_forked_child_owns_none_of_its_parents_groups():
    proc = pg.spawn(["sleep", "60"])
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:                                  # the child: nothing of the parent's is its own
        os.write(w, str(len(sorted(pg._LIVE))).encode())
        os._exit(0)
    os.close(w)
    try:
        assert os.read(r, 16) == b"0"
    finally:
        os.close(r)
        os.waitpid(pid, 0)
        pg.kill_group(proc, grace=0.2)


@posix
def test_a_ledger_of_an_earlier_boot_is_dropped_without_a_signal(tmp_path):
    """After a reboot every pid is anyone's: a group recorded then is not signalled, even
    when a process now at its pid matches the recorded start."""
    mine = pg.spawn(["sleep", "60"])
    try:
        stale = tmp_path / "old.json"
        stale.write_text(json.dumps({
            "owner": {"pid": 999999, "start": 1.0, "token": "999999:1.0@deadbeef"},
            "groups": [{"pgid": mine.pid, "start": pg._start_time(mine.pid)}]}))
        assert pg.sweep_ledgers(tmp_path, grace=0.2) == 0
        assert mine.poll() is None and not stale.exists()
    finally:
        pg.kill_group(mine, grace=0.2)


@posix
@pytest.mark.parametrize("marked", [False, True])
def test_a_group_whose_leader_left_is_ended_only_when_it_carries_the_owner_mark(tmp_path, marked):
    """The leader is gone and members remain: the group id could be a later group's whose own
    leader took the pid and left. Only a member carrying the dead owner's mark proves it."""
    f = tmp_path / "pid"
    # a dead owner of THIS boot: Linux counts a start from the boot, macOS in Unix seconds, where
    # 1.0 is before the boot and the ledger is (rightly) dropped as an earlier boot's
    start = 1.0 if sys.platform.startswith("linux") else round(time.time() - 5, 1)
    owner = f"999999:{start}"
    env = {**os.environ, pg.MARK: owner} if marked else dict(os.environ)
    env.pop(pg.MARK, None) if not marked else None
    # the member is this Python, not /bin/sleep: macOS shows no other process the environment
    # of a platform binary, so a sleep there could never carry a readable mark
    sleeper = f"'{sys.executable}' -c 'import time; time.sleep(60)'"
    leader = subprocess.Popen(["sh", "-c", f"{sleeper} >/dev/null 2>&1 & echo $! > '{f}'"],
                              start_new_session=True, env=env)
    leader.wait(timeout=10)                       # reaped: the group lives on in its member
    member = _pid_from(f)
    led = tmp_path / "ledger"
    led.mkdir()
    (led / "dead.json").write_text(json.dumps({
        "owner": {"pid": 999999, "start": start, "token": owner},
        "groups": [{"pgid": leader.pid, "start": start}]}))
    try:
        assert pg.sweep_ledgers(led, grace=0.5) == (1 if marked else 0)
        assert _gone(member) is marked
    finally:
        try:
            os.killpg(leader.pid, 9)
        except OSError:
            pass


@posix
def test_malformed_ledgers_do_not_stop_the_sweep(tmp_path):
    (tmp_path / "list.json").write_text("[1, 2]")
    (tmp_path / "start.json").write_text(json.dumps(
        {"owner": {"pid": 999999, "start": "x"}, "groups": [{"pgid": 999998, "start": "x"}]}))
    (tmp_path / "groups.json").write_text(json.dumps(
        {"owner": {"pid": 999999, "start": 1.0}, "groups": {"pgid": 5}}))
    (tmp_path / "pid.json").write_text(json.dumps(
        {"owner": {"pid": True}, "groups": [{"pgid": True}]}))
    assert pg.sweep_ledgers(tmp_path, grace=0.1) == 0
    assert list(tmp_path.glob("*.json")) == []


@posix
def test_commands_started_under_a_ledger_carry_its_mark(tmp_path):
    from core import owner_id
    pg.enable_ledger(tmp_path)
    try:
        r = pg.run([sys.executable, "-c", f"import os; print(os.environ.get({pg.MARK!r}))"],
                   capture_output=True, text=True, timeout=30)
        assert r.stdout.strip() == owner_id.token()
        r = pg.run([sys.executable, "-c", f"import os; print(os.environ.get({pg.MARK!r}))"],
                   capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"]})
        assert r.stdout.strip() == owner_id.token()
    finally:
        pg.disable_ledger()
    r = pg.run([sys.executable, "-c", f"import os; print(os.environ.get({pg.MARK!r}))"],
               capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"]})
    assert r.stdout.strip() == "None"


def _script(tmp_path: Path, then: str) -> Path:
    backend = Path(__file__).resolve().parents[1]
    code = tmp_path / "owner.py"
    code.write_text(textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(backend)!r})
        from core import process_group as pg
        p = pg.spawn(["sleep", "60"])
        open({str(tmp_path / 'pid')!r}, "w").write(str(p.pid))
        {then}
    """))
    return code


@posix
@pytest.mark.parametrize("how", ["sigterm", "sighup", "exit"])
def test_a_script_that_ends_ends_its_groups(tmp_path, how):
    """A script (an eval run, a skill) that starts its own groups: they are outside the group
    its caller ends, so its own end has to end them. SIGTERM / SIGHUP with no handler of its
    own, and the interpreter's normal exit, do."""
    import signal
    then = "sys.exit(0)" if how == "exit" else "time.sleep(60)"
    child = subprocess.Popen([sys.executable, str(_script(tmp_path, then))])
    try:
        sleep = _pid_from(tmp_path / "pid", within=20)
        if how != "exit":
            child.send_signal(signal.SIGTERM if how == "sigterm" else signal.SIGHUP)
        rc = child.wait(timeout=20)
        if how == "sigterm":
            assert rc == -signal.SIGTERM               # it still dies of the signal
        assert _gone(sleep), f"the script's group outlived its {how}"
    finally:
        child.kill()
        child.wait()


@posix
def test_a_leader_not_yet_marked_waited_whose_pid_was_taken_is_never_signalled():
    """An asyncio leader is reaped by a watcher thread before ``returncode`` is set: in that
    window its pid is free. A process now at the pid with another start time is not ours."""
    other = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        class Unwaited:
            pid, returncode = other.pid, None
            def poll(self): return None
            def wait(self, timeout=None): return 0
            def kill(self): pass
        r = Unwaited()
        pg._LIVE[r.pid] = r
        pg._STARTS[r.pid] = 1.0                    # the leader started here began long before
        pg.kill_group(r, grace=0.2)
        assert other.poll() is None
    finally:
        pg._unregister(r)
        other.kill()
        other.wait()


@posix
def test_a_command_that_exited_in_time_is_not_reported_timed_out_while_its_leftovers_end(tmp_path):
    """The command exits well within its timeout; what it left ignores SIGTERM, so ending it
    takes the whole grace and crosses the deadline. The call returns the command's result."""
    f = tmp_path / "pid"
    r = pg.run(["sh", "-c", f"trap '' TERM; sleep 60 & echo $! > '{f}'; sleep 0.3; echo done"],
               capture_output=True, text=True, timeout=1.2)
    assert r.returncode == 0 and r.stdout.strip() == "done"
    assert _gone(_pid_from(f))


@posix
def test_a_forked_child_does_not_register_the_exit_hook_again():
    import atexit
    pg.kill_group(pg.spawn(["true"]), grace=0)       # armed in this process
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        before = atexit._ncallbacks()
        pg._arm()
        os.write(w, str(atexit._ncallbacks() - before).encode())
        os._exit(0)
    os.close(w)
    try:
        assert os.read(r, 16) == b"0"
    finally:
        os.close(r)
        os.waitpid(pid, 0)


@posix
@pytest.mark.parametrize("text", [False, True], ids=["bytes", "text"])
def test_a_large_input_reaches_a_command_that_reads_it_late(text):
    """More than the pipe holds, and the command begins to read after ``run`` has looked at it
    more than once (every ``_PIPE_POLL_S``): the rest was never sent, and it hung to its timeout."""
    slow = f"import sys, time; time.sleep({3 * pg._PIPE_POLL_S}); print(len(sys.stdin.read()))"
    data = "x" * 1_000_000
    r = pg.run([sys.executable, "-c", slow], input=data if text else data.encode(), text=text,
               capture_output=True, timeout=15)
    assert r.returncode == 0 and int(r.stdout) == len(data)


@posix
def test_a_command_that_ends_without_reading_its_input_is_no_error():
    r = pg.run([sys.executable, "-c", "print('done')"], input=b"x" * 1_000_000, capture_output=True, timeout=15)
    assert r.returncode == 0 and r.stdout.strip() == b"done"
