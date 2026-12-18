"""render.Browser.start: a browser driver whose start is cancelled, or that prints something
other than its hello object, ends with what it started (its Chromium) before the error goes up.

The driver here is a stand-in (Python in place of the pinned Node) that starts a child and
writes its pid, so the test needs no browser runtime."""
import asyncio
import os
import sys
import time
from types import SimpleNamespace

import pytest

import render

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")

_DRIVER = """import os, subprocess, sys, time
child = subprocess.Popen(["sleep", "60"])
with open(os.environ["MV_TEST_PIDFILE"], "w") as f:
    f.write(str(child.pid))
if os.environ.get("MV_TEST_HELLO"):
    print(os.environ["MV_TEST_HELLO"], flush=True)
time.sleep(60)
"""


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


@pytest.fixture
def driver(tmp_path, monkeypatch):
    script = tmp_path / "driver.py"
    script.write_text(_DRIVER)
    pidfile = tmp_path / "child.pid"
    monkeypatch.setattr(render, "browser_runtime", lambda: SimpleNamespace(node=sys.executable))
    monkeypatch.setattr(render, "DRIVER", str(script))
    monkeypatch.setattr(render, "driver_env",
                        lambda rt: {**os.environ, "MV_TEST_PIDFILE": str(pidfile)})
    return pidfile


def _child(pidfile, within: float = 10.0) -> int:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if pidfile.exists() and pidfile.read_text().strip():
            return int(pidfile.read_text())
        time.sleep(0.05)
    raise AssertionError("the stand-in driver did not start its child")


def test_a_start_cancelled_while_the_driver_starts_ends_its_children(driver):
    async def main():
        task = asyncio.ensure_future(render.Browser.start())
        while not driver.exists():
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert _gone(_child(driver)), "the driver's child outlived a cancelled start"


def test_a_hello_that_is_not_an_object_is_a_usage_error_and_ends_the_driver(driver, monkeypatch):
    monkeypatch.setenv("MV_TEST_HELLO", "[1]")
    with pytest.raises(render.UsageError):
        asyncio.run(render.Browser.start())
    assert _gone(_child(driver)), "the driver's child outlived a failed start"
