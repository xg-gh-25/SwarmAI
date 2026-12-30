"""How many xdist workers a run gets (tests/conftest.py ``_compute_safe_worker_count``,
``_apply_worker_count``) and how the memory watchdog stops a run inside a worker.

Questions: does a clamp change the node list xdist starts its workers from (``option.tx``),
not only the number it prints? Does no budget turn the run serial, and an explicit ``-n 0``
stay serial? Is the CPU budget the CPUs not already busy (at most half discounted), and
does a budget under two workers run serially? Does the watchdog stop a worker through ``session.shouldstop`` (so
the controller says why) and exit with 137 outside one? Is the tests folder read once a run,
however many files are named?
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests import conftest


def _option(n):
    # what xdist's pytest_cmdline_main leaves for `-n <n>`: one node per worker
    return SimpleNamespace(numprocesses=n, dist="load" if n else "no", tx=["popen"] * n)


def test_a_clamp_shrinks_the_node_list_xdist_starts_workers_from():
    opt = _option(8)
    assert "clamped 8 → 4" in conftest._apply_worker_count(opt, 4)
    assert opt.numprocesses == 4 and opt.tx == ["popen"] * 4
    spec = SimpleNamespace(numprocesses=3, dist="load", tx=["popen//python=a", "popen//python=b", "ssh=x"])
    conftest._apply_worker_count(spec, 2)
    assert spec.tx == ["popen//python=a", "popen//python=b"]   # an explicit --tx spec is kept


def test_no_budget_runs_serially_and_an_explicit_serial_run_stays_serial():
    opt = _option(8)
    assert "Serial" in conftest._apply_worker_count(opt, 0)
    assert (opt.numprocesses, opt.dist, opt.tx) == (0, "no", [])
    serial = _option(0)
    assert "respected" in conftest._apply_worker_count(serial, 4)
    assert (serial.numprocesses, serial.tx) == (0, [])


def test_a_request_within_the_budget_is_kept():
    opt = _option(3)
    assert "3 workers" in conftest._apply_worker_count(opt, 4)
    assert opt.tx == ["popen"] * 3


def _budget(monkeypatch, *, cpus, load, available_gb=30):
    monkeypatch.setattr(conftest._memory_guard, "short", lambda floor: (False, ""))
    monkeypatch.setattr(conftest._memory_guard, "available_bytes", lambda: int(available_gb * 1024**3))
    monkeypatch.setattr(conftest.os, "sched_getaffinity", lambda pid: set(range(cpus)), raising=False)
    monkeypatch.setattr(conftest.os, "getloadavg", lambda: (load, load, load), raising=False)
    return conftest._compute_safe_worker_count()


def test_busy_cpus_are_not_counted(monkeypatch):
    assert _budget(monkeypatch, cpus=8, load=0.2) == 4          # the laptop's cap
    assert _budget(monkeypatch, cpus=64, load=0.2) == 16        # a build machine is not held to it
    assert _budget(monkeypatch, cpus=32, load=0.2) == 8
    assert _budget(monkeypatch, cpus=4, load=1.0) == 3
    assert _budget(monkeypatch, cpus=4, load=2.6) == 2          # at most half discounted
    assert _budget(monkeypatch, cpus=8, load=40.0) == 4         # a busy host: half are left
    assert _budget(monkeypatch, cpus=2, load=5.0) == 0          # one left: serial
    assert _budget(monkeypatch, cpus=8, load=0.0, available_gb=5) == 0   # memory first


def test_a_platform_without_affinity_or_load_uses_its_cpu_count(monkeypatch):
    monkeypatch.delattr(conftest.os, "sched_getaffinity", raising=False)
    monkeypatch.delattr(conftest.os, "getloadavg", raising=False)
    monkeypatch.setattr(conftest.os, "cpu_count", lambda: 3)
    assert conftest._idle_cpus() == 3


def test_the_watchdog_stops_a_worker_through_shouldstop():
    session = SimpleNamespace(config=SimpleNamespace(workerinput={}), shouldstop=False)
    conftest.MemoryWatchdogPlugin._abort(session, "\nSYSTEM MEMORY LOW: x. Aborting.")
    assert session.shouldstop == "SYSTEM MEMORY LOW: x. Aborting."


def test_the_watchdog_exits_137_outside_a_worker():
    session = SimpleNamespace(config=SimpleNamespace(), shouldstop=False)
    with pytest.raises(pytest.exit.Exception) as got:
        conftest.MemoryWatchdogPlugin._abort(session, "MEMORY ABORT")
    assert got.value.returncode == 137 and session.shouldstop is False


def test_the_tests_folder_is_read_once_a_run(request):
    folder = request.node.getparent(pytest.Package)
    assert isinstance(folder, conftest._ReadOncePackage) and folder.path.name == "tests"
    first = folder.collect()
    assert folder.collect() is first and any(n.path == request.path for n in first)
