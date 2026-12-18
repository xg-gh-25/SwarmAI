"""The test session's memory guard (tests/_memory_guard): on macOS the kernel's own figures
decide, so a healthy run on a small Mac is not aborted on psutil's low ``available``."""
from types import SimpleNamespace

import pytest

from tests import _memory_guard as mg

GB = 1024**3


def _machine(monkeypatch, *, sysctl: dict, total: float, available: float):
    monkeypatch.setattr(mg, "_sysctl_int", lambda name: sysctl.get(name))
    monkeypatch.setattr(mg, "_psutil_memory",
                        lambda: SimpleNamespace(total=int(total * GB), available=int(available * GB)))


def test_mac_with_normal_pressure_is_not_short_when_psutil_reads_low(monkeypatch):
    # the CI runner's case: 7 GB, psutil says 2.9 GB, the kernel says pressure is normal
    _machine(monkeypatch, sysctl={"kern.memorystatus_vm_pressure_level": 1,
                                  "kern.memorystatus_level": 55}, total=7, available=2.9)
    assert mg.short(3 * GB)[0] is False


@pytest.mark.parametrize("level", [2, 4])
def test_mac_with_warn_or_critical_pressure_is_short(monkeypatch, level):
    _machine(monkeypatch, sysctl={"kern.memorystatus_vm_pressure_level": level,
                                  "kern.memorystatus_level": 80}, total=36, available=20)
    is_short, why = mg.short(3 * GB)
    assert is_short and "pressure" in why


def test_mac_available_is_the_kernels_free_percentage_of_total(monkeypatch):
    _machine(monkeypatch, sysctl={"kern.memorystatus_level": 60}, total=36, available=11.1)
    assert mg.available_bytes() == int(36 * GB * 60 / 100)


def test_without_the_sysctls_psutil_and_the_floor_decide(monkeypatch):
    _machine(monkeypatch, sysctl={}, total=16, available=2)
    assert mg.short(3 * GB)[0] is True
    _machine(monkeypatch, sysctl={}, total=16, available=5)
    assert mg.short(3 * GB)[0] is False
    assert mg.available_bytes() == 5 * GB


def test_unknown_memory_is_not_short(monkeypatch):
    monkeypatch.setattr(mg, "_sysctl_int", lambda name: None)
    monkeypatch.setattr(mg, "_psutil_memory", lambda: None)
    assert mg.available_bytes() == 0
    assert mg.short(3 * GB)[0] is False


def test_this_machine_reads_a_figure():
    assert mg.available_bytes() > 0
