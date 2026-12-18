"""The Hive containers' PID 1 (hive/init.py) reaps what ends under it, passes signals on and
exits with its command's code; both images run their command under it.

Each test answers one question:
- does a process orphaned under the init (its parent exited) get reaped once it ends, while
  the command still runs, instead of staying a zombie?
- does a SIGTERM to the init reach the command, and is the command's exit code the init's?
- is a command's code, or 128 + the signal that killed it, the init's exit code?
- is a command that cannot start (none given, not found, not executable) reported with 2 / 127
  / 126 and nothing started?
- does the command start with no signal blocked and nothing ignored that the init blocks or
  Python ignores (SIGPIPE)?
- as PID 1, is a signal passed on only when it comes from outside the container (sender pid 0),
  and one sent from inside dropped, the command running on?
- do the SSH-machine image and the Elastic Workers image both run their old command under the
  init, from the package, and refuse a package without it?

The init runs here as an ordinary process: it makes itself a child subreaper (Linux), so an
orphan of its command comes to it as it would to PID 1.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
INIT = REPO / "hive" / "init.py"
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the init runs in Linux containers; /proc")


def _init(*command: str, **kw) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-I", str(INIT), "--", *command], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, **kw)


def _end(p: subprocess.Popen) -> None:
    """End the init and its command: SIGTERM goes on to the command (a SIGKILL would end the
    init alone and leave the command running)."""
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
    try:
        p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate(timeout=10)


def _stat(pid: int) -> tuple[str, int] | None:
    """(state, ppid) of *pid* from /proc, or None when it is gone."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    fields = text[text.rindex(")") + 2:].split()
    return fields[0], int(fields[1])


# The command: its child forks a grandchild and exits at once, so the grandchild is orphaned
# and reparented to the init (the subreaper); the grandchild ends 0.5 s later. The command
# prints the grandchild's pid and runs on, so the init is still there to reap it.
_ORPHANING = textwrap.dedent("""
    import os, sys, time
    r, w = os.pipe()
    child = os.fork()
    if child == 0:
        grandchild = os.fork()
        if grandchild == 0:
            time.sleep(0.5)
            os._exit(0)
        os.write(w, str(grandchild).encode())
        os._exit(0)
    os.close(w)
    grandchild = int(os.read(r, 64))
    os.waitpid(child, 0)
    print(grandchild, flush=True)
    time.sleep(30)
""")


@linux
def test_an_orphan_that_ends_is_reaped():
    p = _init(sys.executable, "-c", _ORPHANING)
    try:
        orphan = int(p.stdout.readline())
        seen = _stat(orphan)
        # still sleeping, and its parent is now the init (it would be PID 1 in a container)
        assert seen is not None and seen[1] == p.pid, seen
        deadline = time.monotonic() + 10
        while (got := _stat(orphan)) is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert got is None, f"the orphan is still there: {got} (a zombie: nobody reaped it)"
    finally:
        _end(p)


_TRAPS_TERM = ("import signal, sys, time\n"
               "signal.signal(signal.SIGTERM, lambda *a: sys.exit(42))\n"
               "print('ready', flush=True)\n"
               "time.sleep(30)\n")


@linux
def test_sigterm_reaches_the_command_and_its_code_is_inits():
    p = _init(sys.executable, "-c", _TRAPS_TERM)
    try:
        assert p.stdout.readline().strip() == "ready"
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=10) == 42
    finally:
        _end(p)


@pytest.mark.parametrize("script,code", [("exit 0", 0), ("exit 7", 7), ("kill -KILL $$", 128 + 9),
                                         ("kill -TERM $$", 128 + 15)])
@linux
def test_exit_codes_propagate(script, code):
    p = _init("sh", "-c", script)
    p.communicate(timeout=20)
    assert p.returncode == code


def test_a_command_that_cannot_start(tmp_path):
    plain = tmp_path / "not-executable"
    plain.write_text("#!/bin/sh\necho ran > " + str(tmp_path / "ran") + "\n")
    plain.chmod(0o644)
    cases = [((), 2, "usage"), ((str(tmp_path / "missing"),), 127, "not found"),
             ((str(plain),), 126, "cannot be run")]
    for command, code, why in cases:
        p = subprocess.run([sys.executable, "-I", str(INIT), "--", *command], capture_output=True,
                           text=True, timeout=20)
        assert (p.returncode, why in p.stderr) == (code, True), (command, p.returncode, p.stderr)
    assert not (tmp_path / "ran").exists()


@linux
def test_the_command_starts_with_a_clean_signal_state():
    p = _init("cat", "/proc/self/status")
    out, _ = p.communicate(timeout=20)
    assert p.returncode == 0
    fields = dict(ln.split(":\t", 1) for ln in out.splitlines() if ":\t" in ln)
    assert int(fields["SigBlk"], 16) == 0, fields["SigBlk"]
    ignored = int(fields["SigIgn"], 16)
    for sig in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGCHLD, signal.SIGTERM, signal.SIGINT):
        assert not ignored & (1 << (sig - 1)), sig


def _module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("hive_init_under_test", INIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_as_pid_1_only_a_signal_from_outside_is_passed_on():
    init = _module()
    assert init.passed_on(0, init.SI_USER, init=True) is True     # docker stop, the platform
    assert init.passed_on(0, init.SI_KERNEL, init=True) is True   # a terminal's (docker run -it)
    assert init.passed_on(4242, init.SI_USER, init=True) is False  # a kill() in the container
    assert init.passed_on(0, init.SI_TKILL, init=True) is True    # a tgkill() from outside
    assert init.passed_on(4242, init.SI_TKILL, init=True) is False  # a tgkill() from inside
    assert init.passed_on(0, -1, init=True) is False              # SI_QUEUE: its sender wrote pid 0
    assert init.passed_on(0, -4, init=True) is False              # SI_ASYNCIO, any other code
    assert init.passed_on(4242, -1, init=False) is True           # not PID 1: everything, as tini


# The init as it runs as PID 1 (its PID-1 test answered yes), its command a sleeper that prints
# its pid; the test's own signal comes from a pid the init can see, as one from inside would.
_AS_PID_1 = textwrap.dedent("""
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location("init", sys.argv[1])
    init = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(init)
    init._is_init = lambda: True
    sys.exit(init.run(sys.argv[2:]))
""")


@linux
def test_as_pid_1_a_signal_from_inside_is_dropped():
    p = subprocess.Popen([sys.executable, "-I", "-c", _AS_PID_1, str(INIT), "--", sys.executable, "-c",
                          "import os, time; print(os.getpid(), flush=True); time.sleep(30)"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        command = int(p.stdout.readline())
        p.send_signal(signal.SIGHUP)                        # would end the sleeper if passed on
        time.sleep(0.5)
        assert p.poll() is None, p.communicate(timeout=10)
        os.kill(command, signal.SIGTERM)                    # the command itself still ends it
        _, err = p.communicate(timeout=10)
        assert p.returncode == 128 + signal.SIGTERM
        assert f"SIGHUP from pid {os.getpid()} (code 0) in this container not passed on" in err
    finally:
        if p.poll() is None:
            p.kill()
            p.communicate(timeout=10)
        try:
            os.kill(command, signal.SIGKILL)
        except (ProcessLookupError, UnboundLocalError, PermissionError):
            pass


def _cmd(dockerfile: str) -> list[str]:
    lines = [ln for ln in dockerfile.splitlines() if ln.startswith("CMD ")]
    assert len(lines) == 1, lines
    return json.loads(lines[0][4:])


_INIT_ARGV = ["python3.12", "-I", "/opt/swarmai/hive/init.py", "--"]
_BACKEND = ('exec /opt/swarmai/backend/.venv/bin/python -m uvicorn main:app --host 127.0.0.1 '
            '--port "${SWARMAI_PORT:-18321}" --log-level info')


def test_both_images_run_their_command_under_the_init():
    from hive.ssh_image import DOCKERFILE
    agentcore = (REPO / "hive" / "agentcore" / "Dockerfile").read_text()
    assert _cmd(DOCKERFILE) == [*_INIT_ARGV, "sh", "-c", _BACKEND]
    assert _cmd(agentcore) == [*_INIT_ARGV, "python3.12", "/opt/swarmai/hive/agentcore/supervisor.py"]
    for text in (DOCKERFILE, agentcore):
        # the step that unpacks the package fails the build when it carries no init
        unpack = re.search(r"tar xzf /tmp/hive\.tar\.gz --strip-components=1 -C /opt/swarmai(.*?)\n(?!\s)",
                           text, re.S)
        assert unpack and "&& test -s /opt/swarmai/hive/init.py" in unpack.group(1)
        # no ENTRYPOINT that would put something else in front of it
        assert not re.search(r"^ENTRYPOINT", text, re.M)
    # the SSH image's package (and so its PID 1) stays root's: chowned only in the AgentCore one
    assert "chown -R" not in DOCKERFILE.split("COPY swarmai-hive.tar.gz", 1)[1].split("USER ", 1)[0]


@linux
def test_the_ssh_images_cmd_still_starts_the_backend(tmp_path):
    """The init with the SSH image's command, its paths swapped for this machine's: the sh -c
    still expands SWARMAI_PORT and execs (the backend's parent is the init, not a shell)."""
    argv = _cmd(__import__("hive.ssh_image", fromlist=["DOCKERFILE"]).DOCKERFILE)
    script = argv[-1].replace("/opt/swarmai/backend/.venv/bin/python -m uvicorn main:app",
                              f"{sys.executable} -c 'import os,sys; print(os.getppid(), sys.argv[1:])'")
    p = _init(argv[4], argv[5], script, env={**os.environ, "SWARMAI_PORT": "4321"})
    out, err = p.communicate(timeout=20)
    assert p.returncode == 0, err
    ppid, args = out.split(" ", 1)
    assert "'4321'" in args and int(ppid) == p.pid


def test_the_package_check_requires_the_init(tmp_path):
    from tests.test_hive_package_publish import BASE, _tar, _verify
    assert "hive/init.py" in BASE
    r = _verify(str(_tar(tmp_path, [f for f in BASE if f != "hive/init.py"])))
    assert r.returncode == 1 and "init.py" in r.stdout and "MISSING" in r.stdout
    # and the release ships it: hive/ files are the tracked ones, minus a fixed exclusion list
    release = (REPO / "hive" / "release.sh").read_text()
    excluded = re.search(r"grep -v -E '\^hive/\(([^)]*)\)", release).group(1)
    assert "init" not in excluded
