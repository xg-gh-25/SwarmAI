"""A machine that runs out of memory loses the command that filled it, not itself
(core/command_memory; its mark in core/exec_shims, its notice in core/hook_builder, its place
in core/lifecycle_manager's pressure relief).

No test reaches a process it did not start: the /proc the module reads holds a ``meminfo`` the
test writes and links to the test's own children (tests/conftest ``_never_end_a_real_command``).

Questions each test answers:
- is every agent Bash command, and what it starts, marked, by both env files the CLI may be
  given, whatever ``oom_score_adj`` the machine starts its processes with, and without a word
  where that cannot be written?
- is that value raised where it can be, once?
- is a process without the mark (the CLI, a person's program) left alone, whatever its
  ``oom_score_adj`` and size, and is no process's environment read while there is memory?
- does the start say in the log that the guard runs, and what it acts on, or why it does not?
- does the guard end the largest marked process when memory runs out, and leave alone a larger
  one that is not marked, any command while there is memory (or swap) left, however large, and
  small commands?
- does one shortage end one command (the next is looked for only once the first is gone, also
  when two ask at once), and the next only if memory is still short?
- does a backend that an agent's command started end nothing?
- is the session whose command it was (also one that adopted a prewarmed CLI) told once, through the real hook chain, on a failed
  command too, and no other session?
- under the lifecycle loop's memory pressure, does the command that makes the session heavy go
  instead of the session, and the session as before when no command does?
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from core import command_memory as cm
from core import exec_shims

REAL_START = cm.start                              # conftest replaces it for every test
GB = 1024 * 1024                                   # in KB
#: as on an Elastic Workers microVM, where every process starts at the most there is: raising it
#: needs no privilege, lowering it again is refused
AT_1000 = "echo 1000 > /proc/self/oom_score_adj; "
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
#: a child that holds argv[1] MB and says so
HOLD = "import sys,time; b=bytearray(int(sys.argv[1])*2**20); b[::4096]=b'x'*len(b[::4096]); print('up',flush=True); time.sleep(60)"


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """``memory`` writes what the machine has left; ``command`` starts a child as the CLI starts
    an agent's (marked), ``other`` one that is not."""
    proc = tmp_path / "proc"
    proc.mkdir()
    children = []

    class M:
        def memory(self, available_kb, total_kb=32 * GB, swap=(0, 0)):
            tmp = tmp_path / "meminfo"
            tmp.write_text(f"MemTotal: {total_kb} kB\nMemAvailable: {available_kb} kB\n"
                           f"SwapTotal: {swap[0]} kB\nSwapFree: {swap[1]} kB\n")
            os.replace(tmp, proc / "meminfo")

        def other(self, mb, prefix="", **env):
            p = subprocess.Popen(["bash", "-c", f'{prefix}exec "$0" -c "$1" {mb}', sys.executable, HOLD],
                                 stdout=subprocess.PIPE, text=True, env={**os.environ, **env})
            children.append(p)
            assert p.stdout.readline() == "up\n"
            (proc / str(p.pid)).symlink_to(f"/proc/{p.pid}")
            return p

        def command(self, mb, session="s1", at=""):
            return self.other(mb, at + cm.ENV_LINE, SWARM_APP_SESSION_ID=session)
    m = M()
    m.memory(20 * GB)
    monkeypatch.setattr(cm, "_PROC", proc)
    monkeypatch.setattr(cm, "MIN_VICTIM_KB", 20 * 1024)
    monkeypatch.setattr(cm, "_untold", type(cm._untold)(maxlen=50))
    yield m
    cm.stop()
    for p in children:
        p.kill()
        p.wait()
        p.stdout.close()


def _gone(p, within=5.0):
    try:
        return p.wait(within)
    except subprocess.TimeoutExpired:
        return None


@linux
@pytest.mark.parametrize("at", ["", AT_1000])
def test_every_agent_command_is_marked_with_what_it_starts(tmp_path, at):
    work = tmp_path / "work-env.sh"
    work.write_text("export FROM_WORK=1\n")
    for env in (exec_shims.agent_env({}), exec_shims.agent_env({"CLAUDE_ENV_FILE": str(work)})):
        out = subprocess.run(["bash", "-c", f"{at}. '{env['CLAUDE_ENV_FILE']}' && sh -c 'cat /proc/self/environ'"],
                             capture_output=True, text=True, timeout=20)
        assert (out.returncode, out.stderr) == (0, "")
        assert f"{cm.MARK_ENV}=1" in out.stdout.split("\0")


@pytest.mark.parametrize("start,raised", [(-200, 300), (0, 500), (200, 700), (500, 1000), (700, 1000), (1000, 1000)])
def test_the_kernels_preference_is_raised_once_as_far_as_it_goes(tmp_path, start, raised):
    score = tmp_path / "oom_score_adj"
    score.write_text(f"{start}\n")
    line = cm.ENV_LINE.replace("/proc/self/oom_score_adj", str(score))
    nested = "sh -c '" + line + "'"                                   # a command of a CLI this command started
    out = subprocess.run(["sh", "-c", f"set -eu\n{line}{nested}\necho ok"], capture_output=True, text=True, timeout=20)
    assert (out.returncode, out.stdout, out.stderr) == (0, "ok\n", "")
    assert int(score.read_text()) == raised


def test_the_mark_says_nothing_where_there_is_no_such_file():
    line = cm.ENV_LINE.replace("/proc/self/oom_score_adj", "/nowhere/oom_score_adj")
    out = subprocess.run(["sh", "-c", f"set -e\n{line}echo ok"], capture_output=True, text=True, timeout=20)
    assert (out.returncode, out.stdout, out.stderr) == (0, "ok\n", "")


@linux
def test_a_refused_write_says_nothing_and_the_mark_is_there():
    """/dev/full refuses every write; the file claims to be writable, as /proc's does at 1000."""
    line = cm.ENV_LINE.replace("< /proc/self/oom_score_adj", "<<< 1000").replace("/proc/self/oom_score_adj", "/dev/full")
    out = subprocess.run(["bash", "-c", f"set -eu\n{line}sh -c 'echo ${cm.MARK_ENV}'"], capture_output=True, text=True, timeout=20)
    assert (out.returncode, out.stdout, out.stderr) == (0, "1\n", "")


@linux
@pytest.mark.parametrize("at", ["", AT_1000])
def test_out_of_memory_the_largest_command_goes_and_nothing_else(machine, caplog, at):
    small, large, unmarked = machine.command(30, at=at), machine.command(80, session="s2", at=at), machine.other(150, at)
    assert REAL_START() and REAL_START()                              # one guard, however often started
    time.sleep(1.2)
    assert [p.poll() for p in (small, large, unmarked)] == [None] * 3  # there is memory: size is no reason
    machine.memory(1 * GB)                                            # 3% of 32 GB
    assert _gone(large) == -9
    machine.memory(20 * GB)                                           # it gave its memory back
    time.sleep(1.2)
    assert small.poll() is None and unmarked.poll() is None
    [line] = [r.getMessage() for r in caplog.records if "command_memory.ended" in r.getMessage()]
    assert f"pid={large.pid} " in line and "available=1024MB total=32768MB session=s2" in line


@linux
@pytest.mark.parametrize("at", ["", "echo 500 > /proc/self/oom_score_adj 2>/dev/null; ", AT_1000])
def test_what_no_command_started_is_never_ended(machine, at):
    from core import caller_identity
    cli = machine.other(80, at, SWARM_APP_SESSION_ID="s1", SWARM_CALLER_KEY=caller_identity.agent_key("s1"))
    person = machine.other(60, at)
    machine.memory(0)
    assert cm.end_largest() is None
    assert REAL_START()
    time.sleep(1.5)
    assert (cli.poll(), person.poll()) == (None, None)


@linux
def test_a_number_that_became_another_process_is_left_alone(machine, monkeypatch):
    other = machine.other(80)
    monkeypatch.setattr(cm, "_largest_command", lambda at_least_kb: other.pid)
    assert cm.end_largest() is None and _gone(other, 0.5) is None


@linux
def test_no_environment_is_read_while_there_is_memory(machine, monkeypatch):
    p, read, real = machine.command(80), [], cm._environ
    monkeypatch.setattr(cm, "_environ", lambda pid: read.append(pid) or real(pid))
    assert REAL_START()
    time.sleep(1.5)
    assert read == ["self"]                                           # the start's own question
    machine.memory(1 * GB)
    assert _gone(p) == -9 and p.pid in read


@linux
def test_still_short_the_next_one_goes_too(machine):
    first, second = machine.command(80), machine.command(40)
    machine.memory(1 * GB)
    assert REAL_START()
    assert (_gone(first), _gone(second)) == (-9, -9)


@linux
@pytest.mark.parametrize("left", [{"available_kb": 1 * GB, "swap": (8 * GB, 4 * GB)}, {"available_kb": 2 * GB}])
def test_a_machine_that_has_some_left_ends_nothing(machine, left):
    p = machine.command(80)
    machine.memory(**left)
    assert not cm._short(cm._meminfo())
    assert REAL_START()
    assert _gone(p, 1.5) is None


@linux
def test_no_large_command_ends_nothing(machine):
    p = machine.command(30)
    assert cm.end_largest(200 * 1024) is None and p.poll() is None
    assert cm.end_largest().pid == p.pid


@linux
def test_an_ended_process_is_gone_before_anyone_looks_again(machine):
    big, small = machine.command(400), machine.command(40)
    got = []

    def ask():
        ended = cm.end_largest()
        exited = os.waitid(os.P_PID, big.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        got.append((ended.pid, exited is not None))
    asks = [threading.Thread(target=ask) for _ in range(2)]
    for t in asks:
        t.start()
    for t in asks:
        t.join(10)
    assert got == [(big.pid, True)] * 2                               # one shortage, one command
    assert small.poll() is None
    assert cm.end_largest().pid == small.pid                          # asked again: the next


@linux
def test_a_backend_an_agents_command_started_ends_nothing(machine, caplog):
    p = machine.command(40)
    (cm._PROC / "self").symlink_to(f"/proc/{p.pid}")                  # this backend is marked
    machine.memory(1 * GB)
    caplog.set_level("INFO", "core.command_memory")
    assert REAL_START() is False
    assert "an agent's command started this backend" in _said_at_start(caplog)
    assert cm.end_largest() is None and p.poll() is None


def _said_at_start(caplog):
    [line] = [r.getMessage() for r in caplog.records if "command_memory" in r.getMessage()]
    return line


@linux
def test_the_start_says_what_it_guards(machine, caplog):
    caplog.set_level("INFO", "core.command_memory")
    assert REAL_START() and REAL_START()
    said = _said_at_start(caplog)                                     # one line for one guard
    assert "command_memory.started" in said and "total=32768MB" in said and "below 1536MB" in said


def _refuse(*_):
    raise PermissionError(1, "Operation not permitted")


@pytest.mark.parametrize("why,broken", [
    ("not Linux", lambda mp: mp.setattr(sys, "platform", "darwin")),
    pytest.param("no pidfd_open", lambda mp: mp.delattr(os, "pidfd_open"), marks=linux),
    pytest.param("pidfd_open is refused (PermissionError", lambda mp: mp.setattr(os, "pidfd_open", _refuse), marks=linux),
    pytest.param("memory cannot be read (FileNotFoundError", lambda mp: (cm._PROC / "meminfo").unlink(), marks=linux),
    pytest.param("memory cannot be read (KeyError: 'MemAvailable'",
                 lambda mp: (cm._PROC / "meminfo").write_text("MemTotal: 9 kB\n"), marks=linux),
])
def test_a_guard_that_does_not_start_says_why(machine, monkeypatch, caplog, why, broken):
    caplog.set_level("INFO", "core.command_memory")
    with monkeypatch.context() as mp:
        broken(mp)
        assert REAL_START() is False
    said = _said_at_start(caplog)
    assert "command_memory.not_started" in said and why in said and cm._guard is None


@linux
def test_a_guard_that_cannot_look_says_so_once(machine, caplog):
    cm._failures.clear()
    assert REAL_START()
    (cm._PROC / "meminfo").unlink()
    time.sleep(2.5)
    assert len([r for r in caplog.records if "a look at the machine's memory failed" in r.getMessage()]) == 1


def test_the_line_and_the_pace():
    assert cm.low_kb(8 * GB) == int(0.4 * GB) and cm.low_kb(128 * GB) == cm.LOW_MAX_KB
    m = {"MemTotal": 32 * GB, "MemAvailable": 30 * GB}
    assert cm._wait_s(m) == cm.WAIT_MAX_S
    assert cm._wait_s({**m, "MemAvailable": cm.low_kb(32 * GB) + 1}) == cm.WAIT_MIN_S


# ── the session is told ──────────────────────────────────────────────────────

async def _bash_results(session):
    """What a Bash call's result carries, by event, through the hooks a session is built with."""
    from core.hook_builder import build_hooks
    hooks, _, _ = await build_hooks(
        agent_config={"global_user_mode": True}, enable_skills=False, resume_session_id=None,
        session_context={"sdk_session_id": session}, permission_manager=MagicMock())

    async def result(event):
        texts = []
        for m in hooks[event]:
            if m.matcher and "Bash" in m.matcher.split("|"):
                for fn in m.hooks:
                    r = await fn({"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": "npm run build"},
                                  "tool_response": {}, "tool_use_id": "t"}, "t", None)
                    texts.append(((r or {}).get("hookSpecificOutput") or {}).get("additionalContext") or "")
        return "\n".join(t for t in texts if "[Memory]" in t)
    return result


@linux
@pytest.mark.parametrize("event", ["PostToolUseFailure", "PostToolUse"])
async def test_the_session_is_told_once_and_no_other(machine, event):
    p = machine.command(40, session="mine")
    machine.memory(1 * GB)
    mine, other = await _bash_results("mine"), await _bash_results("other")
    assert await mine(event) == ""
    assert cm.end_largest().session == "mine" and _gone(p) == -9
    assert await other(event) == ""
    said = await mine(event)
    assert f"pid {p.pid}" in said and "running out of memory (1.0 of 32 GB left)" in said and "137" in said
    assert "Other programs hold most" in said                         # 40 MB did not fill 31 GB
    assert await mine(event) == ""


@linux
async def test_a_session_that_adopted_a_prewarmed_cli_is_told(machine):
    from core import caller_identity
    key = caller_identity.agent_key("prewarm-1")                      # spawned before its session was known
    machine.other(40, cm.ENV_LINE, SWARM_APP_SESSION_ID="", SWARM_CALLER_KEY=key)
    caller_identity.rebind_agent("prewarm-1", "adopted")
    machine.memory(20 * GB, total_kb=20 * GB + 100 * 1024)
    assert cm.end_largest().session == "adopted"
    said = await (await _bash_results("adopted"))("PostToolUseFailure")
    assert "The same command again ends the same way" in said         # it held most of what was used


# ── the lifecycle loop's relief ──────────────────────────────────────────────

@linux
@pytest.mark.parametrize("tree_mb,session_goes", [(100, False), (400, True)])
async def test_under_pressure_the_command_goes_before_its_session(machine, monkeypatch, tree_mb, session_goes):
    from core import resource_monitor as rm
    from core.lifecycle_manager import LifecycleManager
    from core.session_unit import SessionState
    p = machine.command(80)
    unit = MagicMock(state=SessionState.STREAMING, pid=1, session_id="s1", kill=AsyncMock())
    router = MagicMock(list_units=lambda: [unit])
    seen = MagicMock()
    seen.process_tree_rss.return_value = tree_mb * 2 ** 20
    seen.system_memory.return_value = MagicMock(percent_used=93.0, measured=True)
    monkeypatch.setattr(rm, "resource_monitor", seen)
    await LifecycleManager(router=router)._check_memory_pressure()
    assert unit.kill.await_count == (1 if session_goes else 0)
    assert (_gone(p, 1.0) == -9) is not session_goes
