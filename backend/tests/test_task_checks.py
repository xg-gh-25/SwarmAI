"""A dispatched task's setup and checks run by id on the Hive (scripts/task_checks,
design docs/design/2026-11-02-swarm-out-e2e-round2-fixing-spec.md G2).

Real git and a real work order (core/hive_workspace ``prepare``, the fixtures of
test_hive_workspace), real bash. Questions: (1) does the order keep the checks the Host
sent, and refuse ones that point outside its repositories; (2) do a setup line's
``$GITHUB_PATH`` and ``$GITHUB_ENV`` reach the checks after it; (3) does ``run`` record
each check's exit code by id, and refuse an id the order does not have; (4) is a failed
setup line recorded with its exit; (5) does the task text for such a Hive tell the agent
to run the checks through task_checks.
"""
from __future__ import annotations

import json
import stat
import sys

import pytest

from core import hive_workspace as hw
from scripts import task_checks
from tests.test_hive_workspace import W1, _repo, _ship, world  # noqa: F401 — the fixture
from tests.test_task_spec import ws  # noqa: F401 — the fixture


def _checks(**over):
    c = {"setup": [], "validations": [
        {"id": "ok", "command": "true", "repo": "lib", "cwd": ""},
        {"id": "bad", "command": "exit 3", "repo": "lib", "cwd": ""},
    ]}
    c.update(over)
    return c


@pytest.fixture
def order(world, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    sha = _ship(world)

    def make(checks):
        return hw.prepare(world["ws"], W1, [_repo(sha)], checks)
    return make


def _record(ws):
    return hw.checks_record(ws, W1)


def test_order_keeps_structured_checks(world, order):
    got = order(_checks(setup=[{"command": "echo hi", "repo": "lib", "cwd": ""}]))
    kept = hw.load(world["ws"], W1)
    assert got["checks"] == kept["checks"]
    assert kept["checks"]["validations"][0] == {"id": "ok", "command": "true", "repo": "lib", "cwd": ""}
    assert kept["checks"]["setup"] == [{"command": "echo hi", "repo": "lib", "cwd": ""}]


def test_order_refuses_checks_outside_its_repos(world, order):
    for bad in (
        _checks(validations=[{"id": "x", "command": "true", "repo": "other", "cwd": ""}]),   # not this order's
        _checks(validations=[{"id": "x", "command": "true", "repo": "lib", "cwd": "../.."}]),
        _checks(validations=[{"id": "x", "command": "true", "repo": "lib", "cwd": "/etc"}]),
        _checks(validations=[{"id": "x", "command": "true", "repo": "lib", "cwd": ""},
                             {"id": "x", "command": "true", "repo": "lib", "cwd": ""}]),     # a repeated id
        {"setup": [], "validations": [], "extra": []},
    ):
        with pytest.raises(hw.WorkError):
            order(bad)
        assert hw.load(world["ws"], W1) is None
        assert not hw.work_dir(world["ws"], W1).exists()


def test_github_path_and_env_reach_checks(world, order, capsys):
    tool = world["ws"].parent / "tools"
    tool.mkdir()
    probe = tool / "probe-tool"
    probe.write_text('#!/bin/sh\n[ "$FROM_SETUP" = "yes" ] && [ "$MULTI" = "a\nb" ]\n')
    probe.chmod(probe.stat().st_mode | stat.S_IEXEC)
    order(_checks(
        setup=[{"command": f'echo "{tool}" >> "$GITHUB_PATH"; echo "FROM_SETUP=yes" >> "$GITHUB_ENV"; '
                           'printf "MULTI<<EOF\\na\\nb\\nEOF\\n" >> "$GITHUB_ENV"', "repo": "lib", "cwd": ""}],
        validations=[{"id": "uses-setup", "command": "probe-tool", "repo": "lib", "cwd": ""}]))
    assert task_checks.main(["setup", W1]) == 0
    assert task_checks.main(["run", W1, "uses-setup"]) == 0
    assert [x.get("exit") for x in _record(world["ws"]) if "exit" in x] == [0]


def test_run_records_exit_codes(world, order):
    order(_checks())
    assert task_checks.main(["run", W1]) == 1               # one check failed
    lines = _record(world["ws"])
    ended = {x["id"]: x["exit"] for x in lines if "exit" in x}
    assert ended == {"ok": 0, "bad": 3}
    started = [x["id"] for x in lines if "exit" not in x]
    assert started == ["ok", "bad"]                          # each wrote a start line first
    log = world["ws"] / [x for x in lines if x.get("id") == "bad" and "log" in x][0]["log"]
    assert log.is_file()


def test_unknown_check_id_is_refused(world, order):
    order(_checks())
    assert task_checks.main(["run", W1, "ok", "not-a-check"]) == 2
    assert _record(world["ws"]) == []                        # nothing ran, nothing recorded


def test_failed_setup_is_recorded(world, order):
    order(_checks(setup=[{"command": "exit 7", "repo": "lib", "cwd": ""},
                         {"command": "touch never", "repo": "lib", "cwd": ""}]))
    assert task_checks.main(["setup", W1]) == 7
    cdir = hw.checks_dir(world["ws"], W1)
    rows = [json.loads(x) for x in (cdir / task_checks.SETUP_FILE).read_text().splitlines()]
    assert [(r["line"], r["exit"]) for r in rows] == [(1, 7)]        # stopped at the failing line
    clone = world["ws"] / hw.repo_rel(W1, "lib")
    assert not (clone / "never").exists()
    # the checks still run when asked, each recorded
    assert task_checks.main(["run", W1, "ok"]) == 0
    assert [x["exit"] for x in _record(world["ws"]) if "exit" in x] == [0]


def test_task_text_names_task_checks(ws):  # noqa: F811 — test_task_spec's workspace fixture
    from core import task_spec
    from tests.test_task_spec import _brain, _build
    _brain(ws)
    spec = _build(ws, "Lib", "x", "the signer test passes")
    assert spec["setup"] and spec["validations"]          # the definition declares both
    by_id = task_spec.segment(spec, None, work_id=W1)
    assert f"scripts.task_checks setup {W1}" in by_id
    assert f"scripts.task_checks run {W1} <id>" in by_id
    assert "Before you finish, run:" not in by_id
    assert all(v["id"] in by_id for v in spec["validations"])
    # one verification of record per code tree: a pass on the same code is not run again
    assert "reports that pass and runs nothing" in by_id
    assert "--run" not in by_id                                     # a native task has no run
    # when: the changed code's tests while working, the checks once at the end, and a
    # failing check alone again after its fix
    assert task_spec.WHEN_TO_RUN_CHECKS in by_id
    assert "Run them once, when the work is done" in by_id
    # what finds something to change comes before them, so they run once
    assert "the replay of the page walks come first" in by_id
    assert "fix it and run that check again (the others keep the result they had)" in by_id
    piped = task_spec.segment(_build(ws, "Lib", "x", "the signer test passes", execution="pipeline:full"),
                              "run_x", work_id=W1)
    assert "TEST stage runs them on the run's worktree with `--run <the run's id>`" in piped
    assert "once more without `--run`, on the work order's clone" in piped
    assert "reports that pass and runs nothing" in piped
    assert task_spec.WHEN_TO_RUN_CHECKS in piped and "BUILD does not call them" in piped
    assert "Run them once, when the work is done" not in piped       # TEST says when
    plain = task_spec.segment(spec, None)
    assert "task_checks" not in plain and "Before you finish, run:" in plain
    assert task_spec.WHEN_TO_RUN_CHECKS in plain
    # a Hive whose task_checks runs a call detached: the agent is told that form, so a
    # check longer than one Bash call still ends and is recorded (an older one: unchanged)
    assert "--detach" not in by_id and "task_checks wait" not in by_id
    detached = task_spec.segment(spec, None, work_id=W1, detach=True)
    assert f"scripts.task_checks setup {W1} --detach --wait <seconds>" in detached
    assert f"scripts.task_checks run {W1} <id> <id> ... --detach --wait <seconds>" in detached
    assert f"scripts.task_checks wait {W1} ... --wait <seconds>" in detached
    assert "run them all in one call" in detached and "one id per call" not in detached
    assert f"scripts.task_checks stop {W1} <call>" in detached
    assert "outside your Bash call and its time limit" in detached
    assert "twice the check's time" not in detached and "twice the check's time" in by_id
    assert "reports that pass and runs nothing" in detached


def test_a_task_that_changes_no_repository_gets_no_checks(ws):  # noqa: F811
    """Checks verify the task's change: a task returning an answer or a document works on
    read-only worktrees, so its checks would only re-run the unchanged base. Setup stays
    (the task may run the repository's tests itself)."""
    from core import task_spec
    from tests.test_task_spec import _brain, _build
    _brain(ws)
    for returns in ("answer", "document"):
        spec = _build(ws, "Lib", "x", "y", returns=returns)
        assert spec["validations"] == [] and spec["setup"], returns
        text = task_spec.segment(spec, None, work_id=W1)
        assert "task_checks run" not in text and "Before you finish, run" not in text
        assert f"scripts.task_checks setup {W1}" in text
    assert _build(ws, "Lib", "x", "y", returns="commits")["validations"]


def test_dispatch_sends_checks_by_id_only_to_a_capable_hive(ws, monkeypatch):  # noqa: F811
    """The Host sends the checks as data (and tells the agent to run them through
    task_checks) only to a Hive whose admission state says task_checks."""
    import asyncio

    import core.swarm_out as so
    from core.project_agent import revision
    from tests.test_task_spec import _brain, _fake_hive
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                 returns="commits", seen_revision=rev, dispatched_by="person"))
    old = calls["dispatch"][-1]
    assert old["checks"] is None and old["agent"]["checks_by_id"] is False
    assert "task_checks" not in old["segment"]
    calls["caps"]["task_checks"] = True
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                 returns="commits", seen_revision=rev, dispatched_by="person"))
    new = calls["dispatch"][-1]
    assert new["agent"]["checks_by_id"] is True
    assert {v["id"] for v in new["checks"]["validations"]} == {v["id"] for v in new["agent"]["validations"]}
    assert all(set(v) == {"id", "command", "repo", "cwd"} for v in new["checks"]["validations"])
    assert f"scripts.task_checks run {new['dispatch_id']} <id>" in new["segment"]
    assert "--detach" not in new["segment"]          # the Hive did not say it runs one detached
    calls["caps"]["task_checks_detach"] = True
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                 returns="commits", seen_revision=rev, dispatched_by="person"))
    det = calls["dispatch"][-1]
    assert f"scripts.task_checks run {det['dispatch_id']} <id> <id> ... --detach --wait <seconds>" in det["segment"]


def test_prepare_work_sends_checks_only_when_given():
    import asyncio
    import json as _json

    import httpx

    import core.swarm_out as so
    from tests import _hive_work_fake as fake
    bodies = []

    def handler(request):
        bodies.append(_json.loads(request.content))
        return fake.answer(request)
    inst = {"name": "h"}

    async def go(checks):
        async with httpx.AsyncClient(base_url="http://h", transport=httpx.MockTransport(handler)) as c:
            return await so._prepare_work(c, inst, W1, [], checks)
    asyncio.run(go(None))
    asyncio.run(go({"setup": [], "validations": [{"id": "a", "command": "true", "repo": "lib", "cwd": ""}]}))
    assert "checks" not in bodies[0]
    assert bodies[1]["checks"]["validations"][0]["id"] == "a"


def test_the_routes_take_checks_and_return_the_record(world, order, monkeypatch):  # noqa: F811
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.caller_identity import HIVE
    from routers import hive_brains
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(hive_brains.router, prefix="/api/hive")
    with_caller(app, HIVE)                                  # the Host's daemon, served on a Hive
    client = TestClient(app)
    monkeypatch.setattr(hive_brains, "_workspace", lambda: world["ws"])
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    work = "/api/hive/" + "work"
    checks = {"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "x", "cwd": ""}]}
    # checks naming a repository the order does not have: the order is refused
    r = client.post(work, json={"work_id": W1, "repos": [], "checks": checks})
    assert (r.status_code, r.json()["detail"]) == (422, hw.ERR_BAD_ORDER)
    assert client.get(f"{work}/{W1}/checks").status_code == 404
    order({"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""}]})
    assert client.get(f"{work}/{W1}/checks").json()["checks"] == []
    assert task_checks.main(["run", W1, "ok"]) == 0
    got = client.get(f"{work}/{W1}/checks").json()["checks"]
    assert [x.get("exit") for x in got] == [None, 0]


def test_a_signal_to_task_checks_ends_the_whole_check(world, order, tmp_path):  # noqa: F811
    """C4: a cap that signals task_checks (SIGTERM, as `perl -e 'alarm'` sends SIGALRM)
    ends the check and what the check started; the check reads as started, not ended."""
    import signal
    import subprocess
    import sys
    import time
    from pathlib import Path
    pidfile = tmp_path / "grandchild.pid"
    order({"setup": [], "validations": [
        {"id": "slow", "command": f"sleep 300 & echo $! > {pidfile}; wait", "repo": "lib", "cwd": ""}]})
    backend = Path(task_checks.__file__).resolve().parents[1]
    env = {**__import__("os").environ, "SWARM_WORKSPACE": str(world["ws"])}
    # its own session here, so the group it ends is not this test's
    p = subprocess.Popen([sys.executable, "-m", "scripts.task_checks", "run", W1, "slow"], cwd=str(backend),
                         env=env, start_new_session=True)
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text().strip():
            break
        time.sleep(0.1)
    grandchild = int(pidfile.read_text().strip())
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=20)
    gone = False
    for _ in range(50):
        try:
            __import__("os").kill(grandchild, 0)
        except ProcessLookupError:
            gone = True
            break
        time.sleep(0.1)
    assert gone, "the check's own child still runs after task_checks was stopped"
    lines = hw.checks_record(world["ws"], W1)
    assert [x for x in lines if x.get("id") == "slow" and "exit" not in x]       # started
    assert not [x for x in lines if x.get("id") == "slow" and "exit" in x]       # never ended


def test_a_signal_to_task_checks_leaves_its_callers_group_alone(world, order, tmp_path):  # noqa: F811
    """R2: task_checks shares a process group with its caller (as under an agent's Bash
    tool); a signal to it ends the check, and a sentinel process of that group lives on."""
    import os
    import signal
    import subprocess
    import sys
    import time
    from pathlib import Path
    pidfile = tmp_path / "check.pid"
    order({"setup": [], "validations": [
        {"id": "slow", "command": f"echo $$ > {pidfile}; sleep 300", "repo": "lib", "cwd": ""}]})
    backend = Path(task_checks.__file__).resolve().parents[1]
    env = {**os.environ, "SWARM_WORKSPACE": str(world["ws"])}
    # a caller in a fresh session: it starts a sentinel in its own group, then becomes
    # task_checks, so the sentinel and task_checks share one process group
    spid = tmp_path / "sentinel.pid"
    p = subprocess.Popen(["bash", "-c", f'sleep 300 & echo $! > {spid}; exec "$0" -m scripts.task_checks run {W1} slow',
                          sys.executable], cwd=str(backend), env=env, start_new_session=True)
    sentinel = None
    try:
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text().strip() and spid.exists() and spid.read_text().strip():
                break
            time.sleep(0.1)
        sentinel = int(spid.read_text().strip())
        assert os.getpgid(sentinel) == os.getpgid(p.pid)          # one group, as under a Bash tool
        check = int(pidfile.read_text().strip())
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=20)
        time.sleep(0.5)
        os.kill(sentinel, 0)                                      # raises if it was killed
        gone = False
        for _ in range(50):
            try:
                os.kill(check, 0)
            except ProcessLookupError:
                gone = True
                break
            time.sleep(0.1)
        assert gone, "the check still runs after task_checks was stopped"
    finally:
        if sentinel:
            try:
                os.kill(sentinel, signal.SIGKILL)
            except ProcessLookupError:
                pass



def _caller_with_check(world, order, tmp_path, command):
    """A caller in a fresh session that starts a sentinel, then becomes task_checks
    running one check: (process, sentinel pid, the check's pid file)."""
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path
    pidfile = tmp_path / "check.pid"
    order({"setup": [], "validations": [{"id": "slow", "command": command.format(pidfile=pidfile),
                                         "repo": "lib", "cwd": ""}]})
    backend = Path(task_checks.__file__).resolve().parents[1]
    env = {**os.environ, "SWARM_WORKSPACE": str(world["ws"])}
    spid = tmp_path / "sentinel.pid"
    p = subprocess.Popen(["bash", "-c", f'sleep 300 & echo $! > {spid}; exec "$0" -m scripts.task_checks run {W1} slow',
                          sys.executable], cwd=str(backend), env=env, start_new_session=True)
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text().strip() and spid.exists() and spid.read_text().strip():
            break
        time.sleep(0.1)
    return p, int(spid.read_text().strip()), pidfile


def _gone(pid):
    import os
    import time
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


@pytest.mark.parametrize("sig_name", ["SIGINT", "SIGTERM", "SIGQUIT"])
def test_a_signal_to_the_callers_group_ends_the_check(world, order, tmp_path, sig_name):  # noqa: F811
    """An interrupt or SIGTERM sent to the caller's whole group (as a tool that stops a
    call by its group) ends the check, which runs in a group of its own."""
    import os
    import signal
    p, sentinel, pidfile = _caller_with_check(world, order, tmp_path, "echo $$ > {pidfile}; sleep 300")
    try:
        check = int(pidfile.read_text().strip())
        os.killpg(os.getpgid(p.pid), getattr(signal, sig_name))
        p.wait(timeout=20)
        assert _gone(check), f"the check still runs after {sig_name} to the caller's group"
    finally:
        for pid in (sentinel, p.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_a_finished_check_leaves_nothing_in_the_background(world, order, tmp_path):  # noqa: F811
    import os
    import signal
    p, sentinel, pidfile = _caller_with_check(world, order, tmp_path, "sleep 300 & echo $! > {pidfile}")
    try:
        p.wait(timeout=30)
        assert p.returncode == 0
        leftover = int(pidfile.read_text().strip())
        assert _gone(leftover), "a process the check left in the background outlived it"
    finally:
        try:
            os.kill(sentinel, signal.SIGKILL)
        except ProcessLookupError:
            pass


# A process that moves itself into a group of its own, as GNU `timeout` (without
# --foreground) does: it writes its pid, leaves the check's group, then sleeps.
_OWN_GROUP = ("perl -e 'open(F, \">\", shift) or die; print F $$; close F; setpgrp(0, 0); "
              "exec \"sleep\", \"300\"' {pidfile}")


def test_a_signal_ends_a_process_that_left_the_checks_group(world, order, tmp_path):  # noqa: F811
    """A check whose command runs a process in a group of its own (`timeout` does this):
    stopping task_checks ends that process too, and the caller's group lives on."""
    import os
    import signal
    # "; echo": bash forks it as a child (a lone command would be exec'd and stay the
    # session's leader, which cannot change group), as a script runs `timeout`
    p, sentinel, pidfile = _caller_with_check(world, order, tmp_path, _OWN_GROUP + "; echo ended")
    try:
        moved = int(pidfile.read_text().strip())
        for _ in range(50):                       # wait until it has left the check's group
            if os.getpgid(moved) == moved:
                break
            __import__("time").sleep(0.1)
        assert os.getpgid(moved) == moved
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=20)
        assert _gone(moved), "a process in its own group outlived the stopped check"
        os.kill(sentinel, 0)                      # the caller's group is untouched
    finally:
        for pid in (sentinel, p.pid, int(pidfile.read_text().strip() or 0)):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="only Linux lets task_checks adopt a check's orphans (a child subreaper)")
def test_a_finished_check_ends_what_it_left_in_another_group(world, order, tmp_path):  # noqa: F811
    """A check that ends while a process it started in a group of its own still runs:
    that process ends with the check."""
    import os
    import signal
    p, sentinel, pidfile = _caller_with_check(world, order, tmp_path, _OWN_GROUP + " & sleep 1")
    try:
        p.wait(timeout=30)
        assert p.returncode == 0
        leftover = int(pidfile.read_text().strip())
        assert _gone(leftover), "a process the check left in another group outlived it"
    finally:
        for pid in (sentinel, int(pidfile.read_text().strip() or 0)):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_a_process_without_children_has_no_descendants():
    """The walk does not count its own process listing (ps is a child too): with no
    check running, nothing is found, so the end stops at once instead of looping."""
    import subprocess
    from pathlib import Path
    backend = Path(task_checks.__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-c", "from scripts import task_checks; "
                          "print([p for p, st in task_checks._tree() if not st.startswith('Z')])"],
                         cwd=str(backend), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_a_check_run_in_process_leaves_the_callers_children_alone(world, order):  # noqa: F811
    """A caller that runs task_checks in its own process keeps the children it had
    before the check: the end takes only what the check started."""
    import signal
    import subprocess
    order({"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""}]})
    mine = subprocess.Popen(["sleep", "60"])
    try:
        assert task_checks.main(["run", W1, "ok"]) == 0
        assert mine.poll() is None, "a child the caller had before the check was ended"
    finally:
        mine.kill()
        mine.wait()
        for sig in (signal.SIGTERM, signal.SIGALRM, signal.SIGHUP, signal.SIGQUIT):
            signal.signal(sig, signal.SIG_DFL)      # main() set them for its own process


def test_a_check_run_in_process_keeps_the_callers_exit_statuses(world, order):  # noqa: F811
    """The end collects only the check's ended processes: a child the caller had, which
    ended before the check, still reports its own exit code to the caller."""
    import signal
    import subprocess
    import time
    order({"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""}]})
    mine = subprocess.Popen(["sh", "-c", "exit 3"])
    time.sleep(0.5)                                  # ended, not yet collected
    try:
        assert task_checks.main(["run", W1, "ok"]) == 0
        assert mine.wait(timeout=10) == 3
    finally:
        for sig in (signal.SIGTERM, signal.SIGALRM, signal.SIGHUP, signal.SIGQUIT):
            signal.signal(sig, signal.SIG_DFL)


def test_a_signal_during_the_end_acts_only_after_it(monkeypatch):
    """A second stop that arrives while a check is being ended waits until the end is
    done: it cannot leave the check half-killed."""
    import signal
    fired = []
    seen_inside = []

    def tree():
        signal.raise_signal(signal.SIGTERM)      # to this thread, which holds it
        seen_inside.append(bool(fired))          # a held signal has not acted yet
        return []

    old = signal.signal(signal.SIGTERM, lambda *_: fired.append(True))
    try:
        monkeypatch.setattr(task_checks, "_tree", tree)
        task_checks._end_group(None)
        assert seen_inside == [False]
        assert fired == [True]                   # and it acted once the end was done
    finally:
        signal.signal(signal.SIGTERM, old)


def test_without_a_process_table_the_checks_group_is_still_ended(monkeypatch):
    """When the processes cannot be listed (no ps), the check's own group is still
    killed, as before the walk existed."""
    import os
    import signal
    killed = []

    def no_table():
        raise FileNotFoundError("ps")

    monkeypatch.setattr(task_checks, "_tree", no_table)
    monkeypatch.setattr(os, "killpg", lambda pg, sig: killed.append((pg, sig)))
    task_checks._end_group(type("C", (), {"pid": 4242})())
    assert killed == [(4242, signal.SIGKILL)]


def test_main_in_process_does_not_adopt_the_callers_orphans(world, order, monkeypatch):  # noqa: F811
    """Only the command makes itself a child subreaper: a caller that runs main() in
    its own process keeps its role."""
    import signal
    order({"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""}]})
    monkeypatch.setattr(task_checks, "_adopt_orphans", lambda: (_ for _ in ()).throw(AssertionError("adopted")))
    try:
        assert task_checks.main(["run", W1, "ok"]) == 0
    finally:
        for sig in (signal.SIGTERM, signal.SIGALRM, signal.SIGHUP, signal.SIGQUIT):
            signal.signal(sig, signal.SIG_DFL)


def test_a_handler_raising_while_signals_are_held_releases_them(monkeypatch):
    """A pending handler that raises inside the hold (CPython runs pending ones as the
    mask is set) leaves the signals as they were, not held for good."""
    import signal
    real = signal.pthread_sigmask

    def raising(how, sigs):
        got = real(how, sigs)
        if how == signal.SIG_BLOCK and signal.SIGTERM in set(sigs):
            raise KeyboardInterrupt
        return got

    before = real(signal.SIG_BLOCK, ())
    monkeypatch.setattr(signal, "pthread_sigmask", raising)
    with pytest.raises(KeyboardInterrupt):
        with task_checks._held():
            pass
    monkeypatch.setattr(signal, "pthread_sigmask", real)
    assert real(signal.SIG_BLOCK, ()) == before


# ── a failed check run once more on the task's base (base_exit / base_error) ──────
# Questions: (6) is a check that fails on the change and on the base recorded with a
# non-zero base_exit, and one that fails only on the change with base_exit 0; (7) does a
# passing check make no base run at all; (8) when the base cannot be made, is that
# recorded and the check left reading as failed; (9) does the base get the order's own
# setup lines (not the change's setup output), and a failing base setup line make the
# base unavailable; (10) does a stopping signal during the base run still stop the call.

def _ended(ws, cid):
    return [x for x in _record(ws) if x.get("id") == cid and "exit" in x]


def _clone(world):
    return world["ws"] / hw.repo_rel(W1, "lib")


def _no_base_dirs(ws):
    return not [d for d in hw.checks_dir(ws, W1).iterdir() if d.name.startswith(task_checks.BASE_DIR)]


def test_a_check_failing_on_the_base_too_records_base_exit(world, order):
    order(_checks())
    assert task_checks.main(["run", W1, "bad"]) == 1
    lines = [x for x in _record(world["ws"]) if x.get("id") == "bad"]
    assert ["exit" in x for x in lines] == [False, True, True]       # started, ended, ended on the base
    assert "base_exit" not in lines[1] and lines[2]["exit"] == 3 and lines[2]["base_exit"] == 3
    assert (world["ws"] / lines[2]["base_log"]).is_file()
    assert _no_base_dirs(world["ws"])                                     # removed after
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "bad", "command": "exit 3"}]}, records=_record(world["ws"]))
    assert got == [{"id": "bad", "status": "pre_existing"}]


def test_a_check_failing_only_on_the_change_records_base_exit_0(world, order):
    order(_checks(validations=[{"id": "clean", "command": "test ! -f broken", "repo": "lib", "cwd": ""}]))
    (_clone(world) / "broken").write_text("the change")                   # not on the base
    assert task_checks.main(["run", W1, "clean"]) == 1
    last = _ended(world["ws"], "clean")[-1]
    assert (last["exit"], last["base_exit"]) == (1, 0)
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "clean", "command": "test ! -f broken"}]},
                  records=_record(world["ws"]))
    assert got == [{"id": "clean", "status": "errored"}]


def test_a_passing_check_makes_no_base_run(world, order, monkeypatch):
    order(_checks())

    def no_base(*a, **k):
        raise AssertionError("a passing check made a base clone")
    monkeypatch.setattr(hw, "base_clone", no_base)
    assert task_checks.main(["run", W1, "ok"]) == 0
    assert [x for x in _record(world["ws"]) if "exit" in x] == _ended(world["ws"], "ok")
    assert len(_ended(world["ws"], "ok")) == 1
    assert not any(k.startswith("base") for x in _record(world["ws"]) for k in x)
    assert _no_base_dirs(world["ws"])


@pytest.mark.parametrize("how", ["no_sha", "clone_fails"])
def test_a_base_that_cannot_be_made_keeps_the_check_errored(world, order, monkeypatch, how):
    got = order(_checks())
    if how == "no_sha":
        kept = hw.load(world["ws"], W1)
        kept["repos"][0].pop("sha")
        hw._write_order(kept)
    else:
        real = hw._clone_into

        def broken(m, r, target, work_id, **kw):
            real(m, r, target, work_id, **kw)
            raise hw.WorkError(hw.ERR_WORKTREE)            # made halfway, then failed
        monkeypatch.setattr(hw, "_clone_into", broken)
    assert got["repos"][0]["sha"]
    assert task_checks.main(["run", W1, "bad", "bad"]) == 1          # two failures, one base attempt
    ended = _ended(world["ws"], "bad")
    assert len(ended) == 4 and all("base_exit" not in x for x in ended)
    want = hw.ERR_NO_BASE if how == "no_sha" else hw.ERR_BASE_CLONE
    assert [want in x["base_error"] for x in ended[1::2]] == [True, True]
    assert _no_base_dirs(world["ws"])
    from core.swarm_out_results import _checks as host_checks
    assert host_checks([], {"validations": [{"id": "bad", "command": "exit 3"}]},
                   records=_record(world["ws"])) == [{"id": "bad", "status": "errored"}]


def test_the_base_run_gets_its_own_setup(world, order):
    # the check needs what setup leaves in the clone; the change adds `broken`
    order(_checks(setup=[{"command": "touch .setup-ran", "repo": "lib", "cwd": ""}],
                  validations=[{"id": "needs-setup", "command": "test -f .setup-ran && test ! -f broken",
                                "repo": "lib", "cwd": ""}]))
    assert task_checks.main(["setup", W1]) == 0
    (_clone(world) / "broken").write_text("the change")
    assert task_checks.main(["run", W1, "needs-setup"]) == 1
    # set up there too, the base passes: the failure is the change's, never "already failing"
    assert _ended(world["ws"], "needs-setup")[-1]["base_exit"] == 0
    # the base's setup is not the task's: SETUP_FILE and env.json hold only the task's own
    cdir = hw.checks_dir(world["ws"], W1)
    assert len((cdir / task_checks.SETUP_FILE).read_text().splitlines()) == 1
    assert len(list(cdir.glob("base-*-setup-1.log"))) == 1


def test_a_setup_line_failing_on_the_base_makes_no_base_result(world, order):
    order(_checks(setup=[{"command": "test -f only-in-the-change", "repo": "lib", "cwd": ""}]))
    (_clone(world) / "only-in-the-change").write_text("x")
    assert task_checks.main(["setup", W1]) == 0
    assert task_checks.main(["run", W1, "bad"]) == 1
    last = _ended(world["ws"], "bad")[-1]
    assert "base_exit" not in last and "setup line 1 exited 1 on the base" in last["base_error"]


def test_a_stop_during_the_base_run_stops_the_call_and_reads_as_failed(world, order, monkeypatch):
    order(_checks())

    def stopped(self):
        raise SystemExit(128 + 15)                          # what _stop_child raises on SIGTERM
    monkeypatch.setattr(task_checks._Base, "_make", stopped)
    with pytest.raises(SystemExit) as e:
        task_checks.main(["run", W1, "bad", "ok"])
    assert e.value.code == 143
    ended = _ended(world["ws"], "bad")
    assert len(ended) == 1 and "base_exit" not in ended[0] and "base_error" not in ended[0]
    assert _ended(world["ws"], "ok") == []                  # the call stopped: nothing after it ran


def test_a_check_failing_on_the_base_another_way_stays_errored(world, order):
    # on the change it fails (1); on the base the file it needs is missing (4, as a runner
    # says "no such test"): not the same failure
    order(_checks(validations=[{"id": "t", "command": "if [ -f broken ]; then exit 1; else exit 4; fi",
                                "repo": "lib", "cwd": ""}]))
    (_clone(world) / "broken").write_text("the change")
    assert task_checks.main(["run", W1, "t"]) == 1
    last = _ended(world["ws"], "t")[-1]
    assert (last["exit"], last["base_exit"]) == (1, 4)
    from core.swarm_out_results import _checks as host_checks
    assert host_checks([], {"validations": [{"id": "t", "command": "x"}]},
                       records=_record(world["ws"])) == [{"id": "t", "status": "errored"}]


def test_two_calls_at_once_keep_their_own_base(world, order):
    order(_checks())
    ws = world["ws"]
    kept = hw.load(ws, W1)
    cdir = hw.checks_dir(ws, W1)
    cdir.mkdir(parents=True, exist_ok=True)
    item = kept["checks"]["validations"][1]                   # bad: exit 3
    one, two = task_checks._Base(ws, kept, cdir), task_checks._Base(ws, kept, cdir)
    assert one.run(item, "bad")["base_exit"] == 3
    assert two.run(item, "bad")["base_exit"] == 3            # made while the first is still there
    assert one.root != two.root and one.root.is_dir() and two.root.is_dir()
    one.remove()
    assert not one.root.exists() and (two.root / "lib").is_dir()   # the other call's base stays
    two.remove()
    assert _no_base_dirs(ws)


def test_a_base_the_file_system_refuses_is_recorded_and_the_call_goes_on(world, order, monkeypatch):
    import tempfile
    order(_checks())

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(tempfile, "mkdtemp", full)
    assert task_checks.main(["run", W1, "bad", "ok"]) == 1
    assert "could not be made" in _ended(world["ws"], "bad")[-1]["base_error"]
    assert [x["exit"] for x in _ended(world["ws"], "ok")] == [0]      # the next check still ran


# ── a correction round's base run is at the run's own start (core/swarm_out
# ``_new_round_work``: the order names it as ``base`` when the round starts elsewhere) ──

def test_a_correction_rounds_failed_check_is_run_on_the_runs_own_start(world, order):
    """Round 2 starts at round 1's tip (C here) and the order names the run's own start (A)
    as its base: a check round 1 broke (it passes on A, fails on C) is the run's own failure,
    never red on base."""
    hw.prepare(world["ws"], W1, [{**_repo(world["c"]), "base": world["a"]}],
               _checks(validations=[{"id": "clean", "command": "test ! -f b", "repo": "lib", "cwd": ""}]))
    assert task_checks.main(["run", W1, "clean"]) == 1
    last = _ended(world["ws"], "clean")[-1]
    assert (last["exit"], last["base_exit"]) == (1, 0)
    from core.swarm_out_results import _checks as host_checks
    got = host_checks([], {"validations": [{"id": "clean", "command": "test ! -f b"}]}, records=_record(world["ws"]))
    assert got == [{"id": "clean", "status": "errored"}]


def test_an_order_whose_base_is_not_a_commit_id_is_refused(world, order):
    with pytest.raises(hw.WorkError):
        hw.prepare(world["ws"], W1, [{**_repo(world["c"]), "base": "main"}], _checks())
