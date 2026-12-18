"""The test session's memory guard (tests/_memory_guard): on macOS the kernel's own figures
decide, so a healthy run on a small Mac is not aborted on psutil's low ``available``."""
from types import SimpleNamespace

import pytest

from tests import _memory_guard as mg

GB = 1024**3


def _machine(*, sysctl: dict, total: float, available: float) -> dict:
    """The readers of a made-up machine, passed to the guard (never patched into the module:
    the session's own watchdog reads it between tests)."""
    return {"sysctl": lambda name: sysctl.get(name),
            "memory": lambda: SimpleNamespace(total=int(total * GB), available=int(available * GB))}


def test_mac_with_normal_pressure_is_not_short_when_psutil_reads_low():
    # the CI runner's case: 7 GB, psutil says 2.9 GB, the kernel says pressure is normal
    m = _machine(sysctl={"kern.memorystatus_vm_pressure_level": 1,
                                  "kern.memorystatus_level": 55}, total=7, available=2.9)
    assert mg.short(3 * GB, **m)[0] is False


def test_mac_with_critical_pressure_is_short():
    m = _machine(sysctl={"kern.memorystatus_vm_pressure_level": 4,
                                  "kern.memorystatus_level": 80}, total=36, available=20)
    is_short, why = mg.short(3 * GB, **m)
    assert is_short and "critical" in why


def test_busy_mac_at_warn_with_room_left_is_not_short():
    # this Mac with six sessions open: warn, 37% of 36 GB free
    m = _machine(sysctl={"kern.memorystatus_vm_pressure_level": 2,
                                  "kern.memorystatus_level": 37}, total=36, available=8)
    assert mg.short(3 * GB, **m)[0] is False


def test_small_mac_at_warn_under_the_floor_is_short():
    # a 7 GB runner at warn with 37% free has 2.6 GB left
    m = _machine(sysctl={"kern.memorystatus_vm_pressure_level": 2,
                                  "kern.memorystatus_level": 37}, total=7, available=1)
    is_short, why = mg.short(3 * GB, **m)
    assert is_short and "warn" in why


def test_mac_available_is_the_kernels_free_percentage_of_total():
    m = _machine(sysctl={"kern.memorystatus_level": 60}, total=36, available=11.1)
    assert mg.available_bytes(**m) == int(36 * GB * 60 / 100)


def test_without_the_sysctls_psutil_and_the_floor_decide():
    m = _machine(sysctl={}, total=16, available=2)
    assert mg.short(3 * GB, **m)[0] is True
    m = _machine(sysctl={}, total=16, available=5)
    assert mg.short(3 * GB, **m)[0] is False
    assert mg.available_bytes(**m) == 5 * GB


def test_unknown_memory_is_not_short():
    m = {"sysctl": lambda name: None, "memory": lambda: None}
    assert mg.available_bytes(**m) == 0
    assert mg.short(3 * GB, **m)[0] is False


def test_a_patched_module_never_reaches_the_sessions_guard(monkeypatch):
    """The watchdog calls short() with no readers: what a test patches into the module must
    not change its answer (a patched warn once ended the whole BVT run)."""
    if mg._sysctl_int("kern.memorystatus_vm_pressure_level") == 4:
        pytest.skip("this machine is at critical pressure: a patched critical cannot be told apart")
    monkeypatch.setattr(mg, "_sysctl_int", lambda name: 4)
    monkeypatch.setattr(mg, "_psutil_memory", lambda: SimpleNamespace(total=GB, available=1))
    assert "critical" not in mg.short(3 * GB)[1]
    assert mg.available_bytes() != int(GB * 4 / 100)


def test_this_machine_reads_a_figure():
    assert mg.available_bytes() > 0


def test_the_sessions_check_runs_after_a_tests_own_patches_are_undone():
    # the watchdog reads the guard after pytest finalized the test's fixtures: a test that
    # simulates a Mac under pressure (above) never aborts the session it runs in
    from tests.conftest import MemoryWatchdogPlugin
    impl = getattr(MemoryWatchdogPlugin.pytest_runtest_teardown, "pytest_impl", {})
    assert impl.get("trylast") is True
