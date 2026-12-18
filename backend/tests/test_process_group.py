"""core/process_group.group_alive: a group of ended, unreaped processes (zombies) is not alive.

Questions answered (real processes, POSIX only):
- a group whose only member is a zombie is not alive; one with a running member is, also
  when a zombie sits beside it;
- a process whose main thread exited while another thread runs is running (Linux shows
  its main thread's ``Z``);
- the ``ps`` listing (the path off Linux) sees the same, so it is exercised here as well;
- a member that forks and ends while the members are read cannot hide its child: False
  only when two listings in a row show the same zombies;
- when the members cannot all be listed (no listing, a listing that finds none of them,
  /proc of another pid namespace or mounted hidepid, ps missing, failing or hanging) the
  ``killpg(pgid, 0)`` probe answers, so a group that may run is never reported ended;
- no group, and Windows, are not alive; the call reaps nothing and ends nothing.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

from core import process_group
from core.process_group import group_alive, kill_group

pytestmark = pytest.mark.skipif(os.name == "nt", reason="process groups: POSIX")

_LINUX = sys.platform.startswith("linux")

# Waits until a child of the caller has ended without reaping it. ``os.waitid`` with WNOWAIT
# does that on Linux; macOS has no waitid, so there the child's own state is read until ``ps``
# shows it as a zombie. A string, so a test's forked helper process can use it too.
_UNTIL_ZOMBIE = """
import os, subprocess, time
def until_zombie(pid):
    if hasattr(os, "waitid"):
        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
        return
    end = time.monotonic() + 10
    while time.monotonic() < end:
        got = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        if got.stdout.strip().startswith("Z"):
            return
        time.sleep(0.02)
    raise RuntimeError(f"process {pid} did not become a zombie")
"""
_ns: dict = {}
exec(_UNTIL_ZOMBIE, _ns)
_until_zombie = _ns["until_zombie"]


@pytest.fixture
def zombie_group():
    """A process group whose only member has ended and is not reaped: this test process is
    its parent and waits for its exit without reaping it (WNOWAIT)."""
    proc = subprocess.Popen(["true"], start_new_session=True)
    _until_zombie(proc.pid)
    yield proc
    proc.wait(timeout=10)


@pytest.fixture
def probe_finds(zombie_group, monkeypatch):
    """The zombie group as Linux's ``killpg(pgid, 0)`` sees it: found. macOS answers EPERM for
    a group whose only members are zombies, so ``group_alive`` returns there before it lists
    anything; the tests of what the listing decides make the probe find the group on every
    platform. Every other call goes to the real ``os.killpg``."""
    real = os.killpg

    def killpg(pgid, sig):
        if pgid == zombie_group.pid and sig == 0:
            return None
        return real(pgid, sig)

    monkeypatch.setattr(os, "killpg", killpg)
    return zombie_group


@pytest.fixture
def live_group_with_zombie():
    """A process group with a running leader and a zombie: the leader forks a child that
    exits and is never waited for, then sleeps."""
    code = (_UNTIL_ZOMBIE + "import time\n"
            "pid = os.fork()\n"
            "if pid == 0:\n"
            "    os._exit(0)\n"
            "until_zombie(pid)\n"
            "print(pid, flush=True)\n"
            "time.sleep(60)\n")
    proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True,
                            stdout=subprocess.PIPE, text=True)
    child = int(proc.stdout.readline())
    yield proc, child
    kill_group(proc, grace=0)
    proc.stdout.close()


def test_a_group_of_only_zombies_is_not_alive(zombie_group):
    if _LINUX:
        os.killpg(zombie_group.pid, 0)           # the bare probe still finds the group
    else:
        with pytest.raises(PermissionError):     # macOS: EPERM for a group of only zombies
            os.killpg(zombie_group.pid, 0)
    assert list(process_group._member_states(zombie_group.pid).values()) == ["Z"]
    assert group_alive(zombie_group.pid) is False


def test_a_running_member_beside_a_zombie_keeps_the_group_alive(live_group_with_zombie):
    proc, _child = live_group_with_zombie
    states = list(process_group._member_states(proc.pid).values())
    assert any(s.startswith("Z") for s in states), states
    assert any(not s.startswith("Z") for s in states), states
    assert group_alive(proc.pid) is True


@pytest.mark.skipif(shutil.which("ps") is None, reason="no ps on this machine")
def test_the_ps_listing_sees_zombies_and_running_members(zombie_group, live_group_with_zombie,
                                                         monkeypatch):
    proc, _child = live_group_with_zombie
    zombie_states = process_group._ps_states(zombie_group.pid)
    assert zombie_states is not None and zombie_states[zombie_group.pid].startswith("Z"), \
        zombie_states
    monkeypatch.setattr(sys, "platform", "darwin")      # the path off Linux
    assert group_alive(zombie_group.pid) is False
    assert group_alive(proc.pid) is True


def test_when_members_cannot_be_listed_the_probe_answers(probe_finds, monkeypatch):
    zombie_group = probe_finds
    for listing in (None, {}):                   # not listable; listed, none of them seen
        monkeypatch.setattr(process_group, "_member_states", lambda _pgid, got=listing: got)
        assert group_alive(zombie_group.pid) is True, listing


@pytest.mark.skipif(not _LINUX, reason="/proc: Linux")
def test_hidepid_or_a_foreign_proc_means_the_members_are_not_listed(zombie_group, monkeypatch):
    assert process_group._hides_pids("proc /proc proc rw,nosuid,hidepid=2 0 0\n")
    assert process_group._hides_pids("proc /proc proc rw,hidepid=invisible 0 0\n")
    assert not process_group._hides_pids("proc /proc proc rw,hidepid=0 0 0\n")
    assert not process_group._hides_pids("proc /proc proc rw,nosuid,nodev 0 0\n")
    assert not process_group._hides_pids("proc /proc proc rw,hidepid=2 0 0\n"
                                          "proc /proc proc rw 0 0\n")   # the last mount
    with monkeypatch.context() as m:             # hidepid, caller not root
        m.setattr(process_group, "_hides_pids", lambda _mounts: True)
        m.setattr(os, "geteuid", lambda: 1000)
        assert process_group._proc_states(zombie_group.pid) is None
        assert group_alive(zombie_group.pid) is True
    with monkeypatch.context() as m:             # /proc of another pid namespace
        real = os.readlink
        m.setattr(os, "readlink", lambda p: "1" if p == "/proc/self" else real(p))
        assert process_group._proc_states(zombie_group.pid) is None
        assert group_alive(zombie_group.pid) is True


def test_a_failing_ps_means_the_members_are_not_listed(probe_finds, monkeypatch):
    zombie_group = probe_finds
    def missing(*_a, **_k):
        raise FileNotFoundError("ps")

    def hangs(*_a, **_k):
        raise subprocess.TimeoutExpired("ps", process_group._PS_TIMEOUT_S)

    def fails(*_a, **_k):
        return subprocess.CompletedProcess(["ps"], 1, "", "ps: denied")

    monkeypatch.setattr(sys, "platform", "darwin")
    for fake in (missing, hangs, fails):
        with monkeypatch.context() as m:
            m.setattr(process_group.subprocess, "run", fake)
            assert process_group._ps_states(zombie_group.pid) is None, fake.__name__
            assert group_alive(zombie_group.pid) is True, fake.__name__


def test_no_group_and_windows_are_not_alive(zombie_group, monkeypatch):
    gone = subprocess.Popen(["true"], start_new_session=True)
    gone.wait(timeout=10)
    assert group_alive(gone.pid) is False
    with monkeypatch.context() as m:
        m.setattr(os, "name", "nt")
        on_windows = group_alive(zombie_group.pid)
    assert on_windows is False


def test_group_alive_reaps_and_signals_nothing(zombie_group):
    running = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        assert group_alive(running.pid) is True
        assert running.poll() is None            # still running: nothing ended it
    finally:
        kill_group(running, grace=0)
    assert group_alive(zombie_group.pid) is False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(zombie_group.pid)],
                           capture_output=True, text=True).stdout.strip()
    assert state.startswith("Z"), state                              # not reaped
    assert zombie_group.wait(timeout=10) == 0                        # and never signalled


@pytest.mark.skipif(not _LINUX, reason="/proc task states: Linux")
def test_a_process_whose_main_thread_exited_while_a_thread_runs_is_running():
    code = ("import ctypes, threading, time\n"
            "threading.Thread(target=time.sleep, args=(60,)).start()\n"
            "print('ready', flush=True)\n"
            "ctypes.CDLL(None).pthread_exit(None)\n")
    proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True,
                            stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        deadline = time.monotonic() + 10
        while process_group._stat_fields(f"/proc/{proc.pid}/stat")[0] != "Z":
            assert time.monotonic() < deadline, "the main thread did not exit"
            time.sleep(0.02)
        assert proc.poll() is None                       # the process still runs
        assert process_group._member_states(proc.pid)[proc.pid] != "Z"
        assert group_alive(proc.pid) is True
    finally:
        kill_group(proc, grace=0)
        proc.stdout.close()
    assert process_group._threads_state("0") == "?"     # threads not listable: it may run


def test_false_only_when_two_listings_show_the_same_zombies(probe_finds, monkeypatch):
    zombie_group = probe_finds
    p = zombie_group.pid

    def listings(*seq):
        it = iter(seq)
        monkeypatch.setattr(process_group, "_member_states", lambda _pgid: next(it))

    listings({p: "Z"}, {p: "Z", p + 1: "S"})             # a child the first pass missed
    assert group_alive(p) is True
    listings({p: "Z"}, {p: "Z", p + 1: "Z"}, {p: "Z", p + 1: "Z"})
    assert group_alive(p) is False                       # settled: all zombies
    listings({p: "Z"}, {p: "Z", p + 1: "Z"}, {p: "Z", p + 2: "Z"})
    assert group_alive(p) is True                        # never settles: the probe stands
    listings({p: "Z"}, {p: "Z"})
    assert group_alive(p) is False


def test_a_group_gone_between_the_listings_is_not_alive(zombie_group, monkeypatch):
    probes = []

    def killpg(pgid, sig):
        probes.append(sig)
        if len(probes) > 1:
            raise ProcessLookupError(pgid)
        return None                               # the first probe finds the group

    monkeypatch.setattr(os, "killpg", killpg)
    seq = iter([{zombie_group.pid: "Z"}, {}])            # reaped: the second listing is empty
    monkeypatch.setattr(process_group, "_member_states", lambda _pgid: next(seq))
    assert group_alive(zombie_group.pid) is False
    assert probes == [0, 0]                              # probed again before the second pass
