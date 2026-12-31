"""A declared check longer than the agent's Bash call gets a real recorded result
(scripts/task_checks "Detached calls", core/task_check_calls).

A Hive agent's Bash call has a time limit, and a check run inside it ended with it: a
full test suite never got an end line, so the Host could not read a pass or a failure.
``run --detach`` runs the same call in a worker that is no part of the caller's process
tree. Real git and a real work order (core/hive_workspace ``prepare``), real bash, real
processes; the only stand-in for "the Bash time limit" is killing the caller (its group
and every descendant, as a tree kill does) while its check still runs.

Questions: (1) does a check whose caller was killed still get its end line with its real
exit (and, failing, its base run), which the Host reads as ran / errored / pre_existing;
(2) does a call that ends within --wait return its result, and one that does not say so
(exit 3) and hand over to ``wait``; (3) is an unknown id refused before any worker
exists; (4) does ``stop`` end the check and everything it started, recording no exit;
(5) does a worker killed outright read as ended without a result; (6) is a check being
run never run by a second call; (7) does the order's release end its running calls;
(8) does ``setup --detach`` run the order's setup the same way; (9) do the checks of one
``run --detach`` run at the same time, as many as the machine carries, each with its own
record line and result, and is the exit 0 only when all passed; (10) does a stop of one leave
the others, and a stop without a call end them all; (11) is a pass during which another check
changed the code reused for no code.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import hive_workspace as hw
from core import task_check_calls as tcc
from scripts import task_checks
from tests.test_hive_workspace import W1, _repo, _ship, world  # noqa: F401 — the fixture

pytestmark = pytest.mark.skipif(not Path("/proc/self/stat").exists() or sys.platform == "win32",
                                reason="the detached calls and these process checks need Linux")

BACKEND = Path(task_checks.__file__).resolve().parents[1]


@pytest.fixture
def order(world, monkeypatch):  # noqa: F811 — the imported fixture
    """The order maker; the workers (other processes) find the same workspace."""
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    monkeypatch.setenv("SWARM_WORKSPACE", str(world["ws"]))
    sha = _ship(world)

    def make(validations, setup=()):
        return hw.prepare(world["ws"], W1, [_repo(sha)],
                          {"setup": list(setup), "validations": list(validations)})
    yield make
    # a test that failed halfway leaves no worker running
    cdir = hw.checks_dir(world["ws"], W1)
    if cdir.is_dir():
        tcc.end_all(cdir)


def _check(cid, command):
    return {"id": cid, "command": command, "repo": "lib", "cwd": ""}


def _lines(ws, cid):
    return [x for x in hw.checks_record(ws, W1) if x.get("id") == cid]


def _until(pred, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = pred()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("timed out waiting for the condition")


def _alive(pid):
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat[stat.rfind(")") + 2:].split()[0] != "Z"


def _descendants(pid):
    kids: dict[int, list[int]] = {}
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                stat = (d / "stat").read_text()
            except OSError:
                continue
            kids.setdefault(int(stat[stat.rfind(")") + 2:].split()[1]), []).append(int(d.name))
    out, todo = [], list(kids.get(pid, []))
    while todo:
        p = todo.pop()
        out.append(p)
        todo += kids.get(p, [])
    return out


def _gate(tmp_path, name="go"):
    """A check that runs until the test lets it end: what 'longer than the caller' is."""
    go = tmp_path / name
    return go, f"while [ ! -f {go} ]; do sleep 0.05; done; echo finished"


def _caller(args):
    """``task_checks`` as an agent's Bash call starts it: a process (and group) of its own."""
    return subprocess.Popen([sys.executable, "-m", "scripts.task_checks", *args], cwd=str(BACKEND),
                            env=os.environ.copy(), start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _kill_tree(p):
    """What the end of a Bash call's time limit can do: SIGKILL the call's group and
    every process below it."""
    tree = _descendants(p.pid)
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    for pid in [p.pid, *tree]:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    p.wait(timeout=10)


def test_a_check_outliving_its_caller_is_recorded_with_its_exit(world, order, tmp_path):  # noqa: F811
    """C1/E1: the caller is killed (tree and group) while its check runs; the check runs
    on to its end and its end line carries the real exit and the code it ran on, which
    the Host reads as ran. Before the fix there is no --detach: the caller exits 2 and
    nothing is recorded."""
    go, cmd = _gate(tmp_path)
    order([_check("long", cmd)])
    p = _caller(["run", W1, "long", "--detach", "--wait", "120"])
    _until(lambda: _lines(world["ws"], "long") or p.poll() is not None)
    assert p.poll() is None, p.stdout.read()
    _kill_tree(p)
    go.write_text("")
    end = _until(lambda: [x for x in _lines(world["ws"], "long") if "exit" in x])[-1]
    assert end["exit"] == 0 and end["trees"] and end["command_sha"] and end["env_sha"]
    assert "finished" in (world["ws"] / end["log"]).read_text()
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "long", "command": cmd}]},
                      records=hw.checks_record(world["ws"], W1))
    assert got == [{"id": "long", "status": "ran"}]
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    _until(lambda: not tcc.running(cdir, call))
    assert tcc.read(tcc.path(cdir, call, ".exit"))["exit"] == 0


def test_a_detached_failing_check_gets_its_base_result(world, order, tmp_path):  # noqa: F811
    """A check that fails after its caller is gone is run on the base by the worker, as in
    the foreground, so the Host reads the real verdict (here: it fails there too)."""
    go, cmd = _gate(tmp_path)
    order([_check("bad", cmd + "; exit 3")])
    p = _caller(["run", W1, "bad", "--detach", "--wait", "120"])
    _until(lambda: _lines(world["ws"], "bad"))
    _kill_tree(p)
    go.write_text("")
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    _until(lambda: not tcc.running(cdir, call), timeout=60)
    lines = _lines(world["ws"], "bad")
    assert ["exit" in x for x in lines] == [False, True, True]        # started, ended, on the base
    assert lines[-1]["exit"] == 3 and lines[-1].get("base_exit") == 3, lines[-1]
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "bad", "command": "x"}]},
                      records=hw.checks_record(world["ws"], W1))
    assert got == [{"id": "bad", "status": "pre_existing"}]
    assert tcc.read(tcc.path(cdir, call, ".exit"))["exit"] == 1


def test_a_detached_call_that_ends_within_the_wait_returns_its_result(world, order, capsys):  # noqa: F811
    order([_check("ok", "echo fine"), _check("bad", "exit 3")])
    assert task_checks.main(["run", W1, "ok", "--detach", "--wait", "120"]) == 0
    out = capsys.readouterr().out
    assert "ok: exit 0" in out and "exit 0" in out.splitlines()[-1]
    assert [x["exit"] for x in _lines(world["ws"], "ok") if "exit" in x] == [0]
    assert task_checks.main(["run", W1, "bad", "--detach", "--wait", "120"]) == 1   # its own exit


def test_a_call_still_running_after_the_wait_says_so_and_wait_returns_its_result(  # noqa: F811
        world, order, tmp_path, capsys):
    go, cmd = _gate(tmp_path)
    order([_check("long", cmd)])
    assert task_checks.main(["run", W1, "long", "--detach", "--wait", "0.3"]) == task_checks.EXIT_RUNNING
    out = capsys.readouterr().out
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    assert f"scripts.task_checks wait {W1} {call} --wait" in out and "still running" in out
    assert not [x for x in _lines(world["ws"], "long") if "exit" in x]        # nothing ended
    _until(lambda: _lines(world["ws"], "long"))
    assert task_checks.main(["wait", W1, "--wait", "0.2"]) == task_checks.EXIT_RUNNING
    assert "its log" in capsys.readouterr().out                         # how long since it wrote
    go.write_text("")
    assert task_checks.main(["wait", W1, call, "--wait", "120"]) == 0
    assert "long: exit 0" in capsys.readouterr().out
    assert [x["exit"] for x in _lines(world["ws"], "long") if "exit" in x] == [0]


def test_a_detached_call_with_an_unknown_id_starts_nothing(world, order, capsys):  # noqa: F811
    order([_check("ok", "true")])
    assert task_checks.main(["run", W1, "nope", "--detach"]) == 2
    assert task_checks.main(["run", W1, "ok", "--run", "run_nothere", "--detach"]) == 2
    assert tcc.calls(hw.checks_dir(world["ws"], W1)) == []
    assert task_checks.main(["wait", W1]) == 2                            # no call to wait for


def test_stop_ends_a_detached_check_and_records_no_exit(world, order, tmp_path, capsys):  # noqa: F811
    pidfile = tmp_path / "grandchild.pid"
    order([_check("slow", f"sleep 300 & echo $! > {pidfile}; wait")])
    assert task_checks.main(["run", W1, "slow", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    grandchild = int(_until(lambda: pidfile.exists() and pidfile.read_text().strip()))
    assert task_checks.main(["stop", W1]) == 0
    _until(lambda: not _alive(grandchild))
    lines = _lines(world["ws"], "slow")
    assert lines and not [x for x in lines if "exit" in x]              # started, never ended
    code = task_checks.main(["wait", W1, "--wait", "10"])
    assert code == 128 + signal.SIGTERM                                 # the call says it was stopped
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "slow", "command": "x"}]},
                      records=hw.checks_record(world["ws"], W1))
    assert got == [{"id": "slow", "status": "unknown"}]                 # never read as passed


def test_a_worker_killed_without_an_exit_reads_as_ended_without_a_result(  # noqa: F811
        world, order, tmp_path, capsys):
    go, cmd = _gate(tmp_path)
    order([_check("long", cmd)])
    assert task_checks.main(["run", W1, "long", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    pid = _until(lambda: (tcc.read(tcc.path(cdir, call, ".pid")) or {}).get("pid"))
    _until(lambda: _lines(world["ws"], "long"))
    os.kill(pid, signal.SIGKILL)
    capsys.readouterr()
    try:
        assert task_checks.main(["wait", W1, "--wait", "30"]) == 1
        assert "ended without recording its exit" in capsys.readouterr().out
        assert not [x for x in _lines(world["ws"], "long") if "exit" in x]
    finally:
        go.write_text("")                    # the orphaned check ends too


def test_a_check_being_run_is_not_run_by_a_second_call(world, order, tmp_path, capsys):  # noqa: F811
    go, cmd = _gate(tmp_path)
    order([_check("long", cmd), _check("ok", "true")])
    assert task_checks.main(["run", W1, "long", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    _until(lambda: _lines(world["ws"], "long"))
    assert task_checks.main(["run", W1, "long"]) == task_checks.EXIT_BUSY
    assert task_checks.main(["run", W1, "ok", "long"]) == task_checks.EXIT_BUSY   # nothing of it runs
    assert _lines(world["ws"], "ok") == []
    assert len(_lines(world["ws"], "long")) == 1                        # the detached start only
    go.write_text("")
    assert task_checks.main(["wait", W1, "--wait", "120"]) == 0
    assert task_checks.main(["run", W1, "ok"]) == 0                     # free again


def test_releasing_the_order_ends_its_detached_checks(world, order, tmp_path):  # noqa: F811
    pidfile = tmp_path / "grandchild.pid"
    order([_check("slow", f"sleep 300 & echo $! > {pidfile}; wait")])
    assert task_checks.main(["run", W1, "slow", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    grandchild = int(_until(lambda: pidfile.exists() and pidfile.read_text().strip()))
    assert hw.release(world["ws"], W1, busy=lambda _sid: False) is True
    _until(lambda: not _alive(grandchild))
    assert not hw.work_dir(world["ws"], W1).exists()


def test_setup_runs_detached_and_wait_returns_its_exit(world, order, tmp_path, capsys):  # noqa: F811
    go, cmd = _gate(tmp_path)
    order([_check("ok", "true")], setup=[{"command": cmd, "repo": "lib", "cwd": ""}])
    assert task_checks.main(["setup", W1, "--detach", "--wait", "0.2"]) == task_checks.EXIT_RUNNING
    go.write_text("")
    assert task_checks.main(["wait", W1, "--wait", "120"]) == 0
    cdir = hw.checks_dir(world["ws"], W1)
    assert task_checks._load_state(cdir).get("succeeded") is True
    assert task_checks.main(["setup", W1]) == 0                         # kept: runs nothing


# ── review round 1: setup and checks apart, exits, the call files, the release ──────────

def test_a_check_is_not_run_while_a_detached_setup_runs(world, order, tmp_path, capsys):  # noqa: F811
    """A check run while setup still collects would read half of its environment."""
    go, cmd = _gate(tmp_path)
    order([_check("ok", "true")], setup=[{"command": cmd, "repo": "lib", "cwd": ""}])
    assert task_checks.main(["setup", W1, "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    _until(lambda: tcc.held(cdir / task_checks.LOCK_FILE))              # the worker's setup runs
    assert task_checks.main(["run", W1, "ok"]) == task_checks.EXIT_BUSY
    assert "setup of work order" in capsys.readouterr().out
    assert _lines(world["ws"], "ok") == []
    go.write_text("")
    assert task_checks.main(["wait", W1, "--wait", "120"]) == 0
    assert task_checks.main(["run", W1, "ok"]) == 0


def test_a_setup_line_exiting_3_does_not_read_as_still_running(world, order, capsys):  # noqa: F811
    order([_check("ok", "true")], setup=[{"command": "exit 3", "repo": "lib", "cwd": ""}])
    assert task_checks.main(["setup", W1, "--detach", "--wait", "120"]) == 1
    assert task_checks.main(["wait", W1, "--wait", "5"]) == 1
    assert "this one ended" in capsys.readouterr().out


def test_a_call_that_could_not_start_leaves_no_call(world, order, monkeypatch, capsys):  # noqa: F811
    order([_check("ok", "true")])
    monkeypatch.setattr(task_checks, "_python", lambda: ["/nonexistent/python"])
    assert task_checks.main(["run", W1, "ok", "--detach"]) == 1
    cdir = hw.checks_dir(world["ws"], W1)
    assert tcc.calls(cdir) == [] and not list(tcc.calls_dir(cdir).iterdir())
    assert task_checks.main(["wait", W1]) == 2


def test_stop_ignores_a_forged_pid_and_ends_the_real_worker(world, order, tmp_path):  # noqa: F811
    """The pid file is the agent's to write: stop finds the worker by the lock it holds
    open, and never signals the process a forged file names."""
    pidfile = tmp_path / "grandchild.pid"
    order([_check("slow", f"sleep 300 & echo $! > {pidfile}; wait")])
    assert task_checks.main(["run", W1, "slow", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    grandchild = int(_until(lambda: pidfile.exists() and pidfile.read_text().strip()))
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    _until(lambda: tcc.read(tcc.path(cdir, call, ".pid")))
    bystander = subprocess.Popen(["sleep", "60"])
    try:
        tcc.write_whole(tcc.path(cdir, call, ".pid"), {"pid": bystander.pid})
        assert not tcc._is_worker(bystander.pid, call) and not tcc._is_worker(os.getpid(), call)
        assert tcc.stop(cdir, call) == "stopped"
        _until(lambda: not _alive(grandchild))
        assert bystander.poll() is None                                 # left alone
    finally:
        bystander.kill()
        bystander.wait()


def test_a_worker_that_does_not_end_on_sigterm_is_killed_with_its_check(world, order, tmp_path):  # noqa: F811
    pidfile = tmp_path / "grandchild.pid"
    order([_check("slow", f"sleep 300 & echo $! > {pidfile}; wait")])
    assert task_checks.main(["run", W1, "slow", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    grandchild = int(_until(lambda: pidfile.exists() and pidfile.read_text().strip()))
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    worker = _until(lambda: (tcc.read(tcc.path(cdir, call, ".pid")) or {}).get("pid"))
    os.kill(worker, signal.SIGSTOP)                                     # it handles nothing now
    assert tcc.stop(cdir, call, wait_s=1) == "killed"
    _until(lambda: not _alive(grandchild))
    assert not tcc.running(cdir, call)


def test_a_release_that_cannot_end_a_call_removes_nothing(world, order, monkeypatch):  # noqa: F811
    order([_check("ok", "true")])
    monkeypatch.setattr(tcc, "end_all", lambda _cdir, _wid=None: {"c1": "alive"})
    with pytest.raises(hw.WorkError, match=hw.ERR_CHECKS):
        hw.release(world["ws"], W1, busy=lambda _sid: False)
    assert hw.work_dir(world["ws"], W1).is_dir() and hw.load(world["ws"], W1) is not None
    monkeypatch.setattr(tcc, "end_all", lambda _cdir, _wid=None: {"c1": "stopped"})
    assert hw.release(world["ws"], W1, busy=lambda _sid: False) is True


# ── review round 2: what the release finds and how it ends it ───────────────────────────

def test_a_lock_held_by_no_worker_reads_as_unknown_and_keeps_the_order(world, order, tmp_path,  # noqa: F811
                                                                         monkeypatch):
    """A call's lock held by a process that is no task_checks worker of the call: stop
    signals nobody and says so, and the release keeps the order to try again."""
    order([_check("ok", "true")])
    cdir = hw.checks_dir(world["ws"], W1)
    tcc.calls_dir(cdir).mkdir(parents=True, exist_ok=True)
    call = tcc.new_call_id()
    lock = tcc.path(cdir, call, ".lock")
    lock.write_text("")
    tcc.write_whole(tcc.path(cdir, call, ".json"), {"call": call})
    holder = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time\n"
                               "f = open(sys.argv[1]); fcntl.flock(f, fcntl.LOCK_EX)\n"
                               "print('held', flush=True); time.sleep(120)", str(lock)],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert tcc.stop(cdir, call, wait_s=0.5) == "unknown_pid"
        monkeypatch.setattr(tcc, "STOP_WAIT_S", 0.5)                    # read when stop runs
        started = time.monotonic()
        with pytest.raises(hw.WorkError, match=hw.ERR_CHECKS):
            hw.release(world["ws"], W1, busy=lambda _sid: False)
        assert time.monotonic() - started < 10
        assert holder.poll() is None and hw.load(world["ws"], W1) is not None
    finally:
        holder.kill()
        holder.wait()


def test_a_release_ends_a_call_whose_files_were_removed(world, order, tmp_path):  # noqa: F811
    """The calls directory is the agent's to write: a check that removes its call's files
    is still found (by the process table) and ended."""
    pidfile = tmp_path / "grandchild.pid"
    order([_check("slow", f"sleep 300 & echo $! > {pidfile}; wait")])
    assert task_checks.main(["run", W1, "slow", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    grandchild = int(_until(lambda: pidfile.exists() and pidfile.read_text().strip()))
    cdir = hw.checks_dir(world["ws"], W1)
    (call,) = tcc.calls(cdir)
    _until(lambda: tcc.read(tcc.path(cdir, call, ".pid")))
    for suffix in (".lock", ".json", ".pid"):
        tcc.path(cdir, call, suffix).unlink()
    assert tcc.calls(cdir) == []
    assert task_checks.main(["stop", W1]) == 0                          # the agent's stop finds it too
    _until(lambda: not _alive(grandchild))
    assert hw.release(world["ws"], W1, busy=lambda _sid: False) is True


def test_the_call_reads_as_running_before_it_is_listed(world, order, monkeypatch):  # noqa: F811
    """The lock is taken before the call's .json lists it: a release or a wait never sees
    a listed call whose lock nobody holds yet."""
    order([_check("ok", "true")])
    seen = []
    real = tcc.write_whole

    def spy(f, data):
        if f.name.endswith(".json") and f.parent.name == tcc.CALLS_DIR:
            seen.append(tcc.held(f.with_suffix(".lock")))
        return real(f, data)
    monkeypatch.setattr(tcc, "write_whole", spy)
    assert task_checks.main(["run", W1, "ok", "--detach", "--wait", "120"]) == 0
    assert seen == [True]


def test_one_order_never_ends_another_orders_check(world, order, tmp_path, capsys, monkeypatch):  # noqa: F811
    """A call id is only a name: neither W1's stop nor W1's release reaches W2's worker,
    even when W1's directory and a process's command line name W2's call."""
    from tests.test_hive_workspace import W2
    go, cmd = _gate(tmp_path)
    order([_check("ok", "true")])
    hw.prepare(world["ws"], W2, [_repo(_ship(world))], {"setup": [], "validations": [_check("long", cmd)]})
    assert task_checks.main(["run", W2, "long", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    c2 = hw.checks_dir(world["ws"], W2)
    (call,) = tcc.calls(c2)
    worker = _until(lambda: (tcc.read(tcc.path(c2, call, ".pid")) or {}).get("pid"))
    c1 = hw.checks_dir(world["ws"], W1)
    tcc.calls_dir(c1).mkdir(parents=True, exist_ok=True)
    tcc.write_whole(tcc.path(c1, call, ".json"), {"call": call})        # W1 names W2's call
    decoy = None
    try:
        # a pid file naming W2's worker (the route where open files cannot be read) ...
        tcc.write_whole(tcc.path(c1, call, ".pid"), {"pid": worker})
        tcc.path(c1, call, ".lock").write_text("")
        with monkeypatch.context() as m:
            m.setattr(tcc, "_fds_readable", lambda: False)
            assert tcc.stop(c1, call, wait_s=0.5) == "not_running"
        monkeypatch.setattr(tcc, "STOP_WAIT_S", 0.5)
        # ... and a link to W2's own lock file: the same inode, still not W1's worker
        tcc.path(c1, call, ".lock").unlink()
        os.link(tcc.path(c2, call, ".lock"), tcc.path(c1, call, ".lock"))
        assert tcc.stop(c1, call) == "unknown_pid"
        assert task_checks.main(["stop", W1, call]) == 1
        tcc.path(c1, call, ".lock").unlink()
        # a process of W1's own that names W2's call: it is W1's, so it is ended
        decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "scripts.task_checks",
                                  "run", W1, "--as-call", call])
        _until(lambda: decoy.pid in tcc._table() and "--as-call" in tcc._table()[decoy.pid][1])
        assert task_checks.main(["stop", W1, call]) == 0
        assert hw.release(world["ws"], W1, busy=lambda _sid: False) is True
        assert decoy.poll() is not None                                  # W1's own: ended
        stat = Path(f"/proc/{worker}/stat").read_text()
        assert stat[stat.rfind(")") + 2:].split()[0] not in ("T", "t", "Z")  # W2's: untouched
        assert tcc.running(c2, call)
        go.write_text("")
        assert task_checks.main(["wait", W2, call, "--wait", "120"]) == 0
    finally:
        go.write_text("")
        if decoy is not None:
            if decoy.poll() is None:
                decoy.kill()
            decoy.wait()
        tcc.end_all(c2, W2)


def test_stop_ends_a_worker_that_starts_after_its_first_look(world, order):  # noqa: F811
    """stop looks for the call's workers on every pass: a process of the call that
    starts after the first look (here: the holder's child, which keeps the lock) is
    ended too, and the call reads as stopped only once its lock is free."""
    order([_check("ok", "true")])
    cdir = hw.checks_dir(world["ws"], W1)
    tcc.calls_dir(cdir).mkdir(parents=True, exist_ok=True)
    call = tcc.new_call_id()
    lock = tcc.path(cdir, call, ".lock")
    lock.write_text("")
    code = ("import fcntl, os, signal, sys, time\n"
            "f = open(sys.argv[1]); fcntl.flock(f, fcntl.LOCK_EX)\n"
            "def on_term(*_):\n"
            "    if os.fork() == 0:\n"
            "        signal.signal(signal.SIGTERM, signal.SIG_DFL)\n"
            "        time.sleep(60)\n"
            "        os._exit(0)\n"
            "    os._exit(0)\n"
            "signal.signal(signal.SIGTERM, on_term)\n"
            "print('held', flush=True)\n"
            "time.sleep(60)\n")
    holder = subprocess.Popen([sys.executable, "-c", code, str(lock), "scripts.task_checks", "run", W1,
                               "--as-call", call], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert tcc.stop(cdir, call, wait_s=10, work_id=W1) == "stopped"
        assert not tcc.held(lock)
        assert [p for p, (_pp, cmd) in tcc._table().items() if call in cmd.split()] == []
    finally:
        holder.wait(timeout=10)
        for p, (_pp, cmd) in tcc._table().items():
            if call in cmd.split():
                os.kill(p, signal.SIGKILL)


def test_a_worker_that_will_not_die_reads_as_not_ended(monkeypatch):
    """A worker still listed after the last SIGKILL (a process in uninterruptible sleep)
    makes the tree kill fail, so the call is not ended and the release keeps the order."""
    victim = subprocess.Popen(["sleep", "60"])
    try:
        monkeypatch.setattr(tcc, "_states", lambda: {victim.pid: (1, "D")})
        monkeypatch.setattr(tcc, "END_ROUNDS", 5)
        assert tcc._kill_tree([victim.pid]) is False
    finally:
        victim.kill()
        victim.wait()


# ── the checks of one call at the same time ──────────────────────────────────

def test_the_checks_of_one_call_run_at_the_same_time_and_one_fails(world, order, tmp_path, monkeypatch, capsys):  # noqa: F811
    """Each check waits for the other two to have started: one after the other they never end."""
    monkeypatch.setattr(task_checks, "_at_once", lambda: 3)
    meet = "touch {0}; for n in $(seq 200); do test -f {1} -a -f {2} && break; sleep 0.1; done; test -f {1} -a -f {2}"
    a, b, c = (tmp_path / x for x in "abc")
    order([_check("a", meet.format(a, b, c)), _check("b", meet.format(b, a, c) + "; echo why; exit 7"),
           _check("c", meet.format(c, a, b))])
    assert task_checks.main(["run", W1, "a", "b", "c", "--detach", "--wait", "60"]) != 0
    out = capsys.readouterr().out
    assert "a: exit 0" in out and "b: exit 7" in out and "why" in out and "c: exit 0" in out
    ws = world["ws"]
    for cid, code in (("a", 0), ("b", 7), ("c", 0)):
        assert [x.get("exit") for x in _lines(ws, cid)][:2] == [None, code], _lines(ws, cid)
    # all of the latest command's calls are waited for again, and the failure is not lost
    assert len(tcc.calls(hw.checks_dir(ws, W1))) == 3
    assert task_checks.main(["wait", W1, "--wait", "5"]) != 0
    # the passes stand, only the failed one runs again; all passed: 0
    assert task_checks.main(["run", W1, "a", "c", "--detach", "--wait", "60"]) == 0
    assert _lines(ws, "a")[-1]["reused_from"] and _lines(ws, "c")[-1]["reused_from"]


def test_a_small_machine_runs_them_one_after_the_other(world, order, tmp_path, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(8)))
    assert task_checks._at_once() == 1
    alone = f"mkdir {tmp_path}/busy && sleep 0.4 && rmdir {tmp_path}/busy"
    order([_check(c, alone) for c in ("a", "b", "c")])
    assert task_checks.main(["run", W1, "--detach", "--wait", "60"]) == 0
    assert "waits for a check that runs now to end" in capsys.readouterr().out
    assert [_lines(world["ws"], c)[-1]["exit"] for c in ("a", "b", "c")] == [0, 0, 0]


def test_stopping_one_check_leaves_the_others_and_a_plain_stop_ends_all(world, order, tmp_path, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(task_checks, "_at_once", lambda: 2)
    go, wait_go = _gate(tmp_path)
    order([_check("hangs", "sleep 300"), _check("good", wait_go), _check("later", "sleep 300")])
    ws, cdir = world["ws"], hw.checks_dir(world["ws"], W1)
    assert task_checks.main(["run", W1, "hangs", "good", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    out = capsys.readouterr().out
    first, second = tcc.calls(cdir)
    assert f"wait {W1} {first} {second} --wait <seconds>" in out, out
    hangs = next(c for c in (first, second) if tcc.read(tcc.path(cdir, c, ".json"))["ids"] == ["hangs"])
    _until(lambda: _lines(ws, "hangs") and _lines(ws, "good"))
    assert task_checks.main(["stop", W1, hangs]) == 0
    go.write_text("")
    assert task_checks.main(["wait", W1, first, second, "--wait", "60"]) != 0       # the stopped one did not pass
    assert _lines(ws, "good")[-1]["exit"] == 0
    assert all("exit" not in x for x in _lines(ws, "hangs"))
    assert task_checks.main(["run", W1, "hangs", "later", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    assert task_checks.main(["stop", W1]) == 0
    assert not [c for c in tcc.calls(cdir) if tcc.running(cdir, c)]
    assert all("exit" not in x for x in _lines(ws, "later"))


def test_a_pass_while_another_check_changed_the_code_counts_for_no_code(world, order, tmp_path, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(task_checks, "_at_once", lambda: 2)
    ran, started, wrote = tmp_path / "ran", tmp_path / "started", tmp_path / "wrote"
    order([_check("reads", f"echo x >> {ran}; touch {started}; until test -f {wrote}; do sleep 0.05; done"),
           _check("writes", f"until test -f {started}; do sleep 0.05; done; echo more >> $(git ls-files | head -1); touch {wrote}; sleep 1")])
    assert task_checks.main(["run", W1, "reads", "writes", "--detach", "--wait", "60"]) == 0
    assert "counts for no code" in capsys.readouterr().out
    ended = _lines(world["ws"], "reads")[-1]
    assert ended["exit"] == 0 and "trees" not in ended and "counts_from" not in ended
    # asked for again on the code as it was when it started, or as it is now: it runs
    assert task_checks.main(["run", W1, "reads", "--detach", "--wait", "60"]) == 0
    assert ran.read_text().split() == ["x", "x"]
    assert "trees" in _lines(world["ws"], "reads")[-1]


def test_a_check_that_writes_alone_counts_for_the_code_it_started_on(world, order, tmp_path, monkeypatch):  # noqa: F811
    """Also after another one was stopped: that one has no end line, and does not run."""
    order([_check("hangs", f"test -f {tmp_path}/go || sleep 300"),
           _check("writes", "sleep 0.5; echo more >> $(git ls-files | head -1)")])
    assert task_checks.main(["run", W1, "hangs", "--detach", "--wait", "0"]) == task_checks.EXIT_RUNNING
    _until(lambda: _lines(world["ws"], "hangs"))
    assert task_checks.main(["stop", W1]) == 0
    assert task_checks.main(["run", W1, "writes", "--detach", "--wait", "60"]) == 0
    assert "trees" in _lines(world["ws"], "writes")[-1]
    # nor while the stopped one waits its turn in the same call
    (tmp_path / "go").write_text("")
    assert task_checks.main(["run", W1, "writes", "hangs"]) == 0
    assert "trees" in _lines(world["ws"], "writes")[-1]
