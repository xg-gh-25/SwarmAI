"""``swarm_out diagnose`` on an SSH machine (core/hive_diagnostics ``MACHINE_SCRIPT``,
core/carriers/ssh ``run_script``). No network: the script is run by the local bash against a
Hive's log files in a temporary home, with a recording ``docker``.

Questions each test answers:
- is each way SwarmAI itself ends a session told as its own finding with its cause (memory,
  a timeout, a Stop), also when the line names the session only by its id's first 8
  characters, and never for another session's line?
- is an end that was announced and then called off, because the turn ended or a new one began,
  not told as an end?
- are the lines those of this session, in the run's window, errors and state changes only,
  read across the rotated files, with credentials replaced?
- does the container's ``oom_kill`` count become a finding, except when the container
  started after the run?
- is a backend that started again with no shutdown before it told from a normal restart, also
  after more memory-pressure lines than are kept?
- can a task that writes to the log forge a section, or keep a cut credential readable, or make
  the read follow a link?
- does a machine that cannot be read (ssh refused, no log, a log that starts after the run, no
  such machine) say why, and is nothing sent for a session id the read cannot use?
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from core import hive_diagnostics as hd
from core import swarm_out, swarm_out_results
from core.carriers.base import SSH, RunHandle
from hive import ssh_provisioner as sp
from tests import _ssh_machine_store as store

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("awk") is None,
                                reason="needs bash and awk")
SID = "91d712dc-1111-4222-8333-444444444444"
OTHER = "5e332e15-1111-4222-8333-444444444444"
DID = "so_aaaaaaaaaaaa"
STARTED = "2026-12-27T12:36:40.812Z"


def _l(at: str, text: str, level: str = "INFO", name: str = "core.session_unit") -> str:
    return f"2026-12-28 {at},123 [7] - {name} - {level} - {text}\n"


def _killed(at: str) -> str:
    return (_l(at, f"session_unit.transition session_id={SID} from=streaming to=dead pid=9")
            + _l(at, f"cli_stream_reader.stream_error session_id={SID}: ProcessError: Command failed with "
                     "exit code -9 (exit code: -9)", name="core.cli_stream_reader"))


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """An SSH machine ``s1`` whose ssh is the local bash with its own HOME; ``write`` its log,
    ``docker`` what its docker says."""
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config())
    home, bin_ = tmp_path / "home", tmp_path / "bin"
    logs = home / ".swarmai-hive" / "data" / "logs"
    logs.mkdir(parents=True)
    bin_.mkdir()
    sent: list[tuple] = []

    class M:
        fail = None

        def write(self, text: str, name: str = "backend.log") -> None:
            (logs / name).write_text(text)

        def docker(self, oom_kills: "int | str" = 0, started: str = STARTED, oom_killed: str = "false") -> None:
            (bin_ / "docker").write_text(
                "#!/usr/bin/env bash\n"
                f"case \"$1\" in inspect) echo 'running exit=0 oom_killed={oom_killed} restarts=0 started={started}';; "
                f"exec) printf 'low 0\\noom 0\\noom_kill {oom_kills}\\noom_group_kill 0\\n';; esac\n")
            (bin_ / "docker").chmod(0o755)

        def read(self) -> dict:
            hd._cache.clear()
            return asyncio.run(hd.read(DID))
    m = M()
    m.sent, m.home = sent, home
    m.row = {"dispatch_id": DID, "hive": "dev-dsk", "hive_id": "s1", "session_id": SID,
             "sent_at": "2026-12-28T13:00:00Z",
             "rounds": [RunHandle(carrier=SSH, location_id="s1", round=1, run_ref=SID).to_row()]}
    m.docker()
    monkeypatch.setattr(swarm_out, "_log_row_of", lambda d: m.row)
    end = "2026-12-28T14:00:00Z"
    monkeypatch.setattr(swarm_out_results, "load", lambda d: {
        "result": {"ended": "completed", "provisional": False, "ended_at": end}, "records": {"last_at": end}})

    async def run(host, remote, data=None, timeout=0, step="", tries=1, forward_agent=""):
        sent.append((host, remote))
        if m.fail:
            raise sp.SshInstallError(f"{step}: {m.fail}")
        env = {**os.environ, "HOME": str(home), "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}"}
        # bytes, decoded as ssh_provisioner._run does: text mode would turn a \r into a newline
        r = subprocess.run(["bash", "-c", remote], env=env, capture_output=True, timeout=30)
        assert r.returncode == 0, r.stderr
        return r.stdout.decode(errors="replace")
    monkeypatch.setattr(sp, "_run", run)
    return m


def _of(out: dict, kind: str) -> list[dict]:
    return [f for f in out["findings"] if f["kind"] == kind]


@pytest.mark.parametrize("line,cause,turn_open", [
    (_l("13:28:20", "lifecycle.streaming_pressure_kill session=91d712dc system_used=93.0% > evict_pct=90% rss=9000MB "
        "— no IDLE left, killing heaviest STREAMING session (last resort)", "WARNING", "core.lifecycle_manager"),
     "memory_pressure", True),
    (_l("13:28:20", f"lifecycle.memory_pressure_tier1: 92.0% — evicting IDLE session {SID} (rss=900MB) [1/2]",
        "WARNING", "core.lifecycle_manager"), "memory_pressure", False),
    (_l("13:28:20", "lifecycle.streaming_rss_kill session=91d712dc rss=27335MB > threshold=6675MB — killing bloated "
        "STREAMING session", "WARNING", "core.lifecycle_manager"), "session_memory_limit", True),
    (_l("13:28:20", "lifecycle.proactive_rss_restart session=91d712dc rss=4000MB > threshold=3337MB — compact",
        "WARNING", "core.lifecycle_manager"), "idle_memory_restart", False),
    (_l("13:28:20", f"session_unit.force_unstick session_id={SID} pid=9 stall=700s attempt=1 — forcing COLD",
        "WARNING"), "timeout", True),
    (_l("13:28:20", f"session_unit.streaming_timeout session_id={SID} — no SDK message for 600s", "ERROR",
        "core.streaming_orchestrator"), "timeout", True),
    (_l("13:28:20", f"session_unit.tool_hang_escalate session_id={SID} episodes=3 > limit=2", "ERROR"), "timeout", True),
    (_l("13:28:20", f"session_unit.steer_never_read session_id={SID} — no frame for 60s", "ERROR",
        "core.streaming_orchestrator"), "timeout", True),
    (_l("13:28:20", f"session_unit.stop_background session_id={SID} — recycled to COLD"), "stopped", False),
    (_l("13:28:20", f"lifecycle_manager.ttl_kill session_id={SID} idle=86500s peak_rss=900MB",
        name="core.lifecycle_manager"), "idle_too_long", False),
    (_l("13:28:19", f"Received stop request for session {SID}", name="routers.chat")
     + _l("13:28:20", f"session_unit.interrupt_recycle session_id={SID} — poisoned subprocess recycled"),
     "stopped", True),
    (_l("13:28:19", f"Received stop request for session {SID}", name="routers.chat")
     + _l("13:28:20", f"session_unit.interrupt timed out after 5.0s, killing session_id={SID} pid=9", "WARNING"),
     "stopped", True),
    # cut by SwarmAI itself: no Stop was asked, or only long before
    (_l("13:20:00", f"Received stop request for session {SID}", name="routers.chat")
     + _l("13:28:20", f"session_unit.interrupt_recycle session_id={SID} — poisoned subprocess recycled"),
     "interrupted", True),
])
def test_each_way_swarmai_ends_a_session_is_its_own_finding(machine, line, cause, turn_open):
    machine.write(_l("03:00:00", "up", name="main") + line + _killed("13:28:21"))
    out = machine.read()
    assert out["reachable"] is True and out["carrier"] == "ssh" and out["hive_written"] is True
    (end,) = _of(out, "ended_by_swarmai")
    assert (end["cause"], end["turn_open"], end["at"]) == (cause, turn_open, "2026-12-28T13:28:20")
    kinds = [f["kind"] for f in out["findings"]]
    assert kinds.index("ended_by_swarmai") < kinds.index("session_error")       # the cause before its effect


def test_what_is_not_an_end_is_not_told_as_one(machine):
    machine.write(
        _l("03:00:00", "up", name="main")
        # another session's end, by its short and its full id; a deferral and a Stop with nothing running
        + _l("13:10:00", "lifecycle.streaming_pressure_kill session=5e332e15 system_used=93.0%", "WARNING")
        + _l("13:10:01", f"session_unit.force_unstick session_id={OTHER} pid=9", "WARNING")
        + _l("13:10:02", f"session_unit.streaming_timeout_deferred session_id={SID} — no SDK event")
        + _l("13:10:03", f"Received stop request for session {SID}", name="routers.chat"))
    out = machine.read()
    assert out["findings"] == [{"kind": "none_seen"}]
    assert not any("5e332e15" in x for x in out["sections"]["session"]["lines"])
    # what the machine did to another session under memory pressure is the service's to show
    assert len(out["sections"]["service"]["lines"]) == 1


@pytest.mark.parametrize("line", [
    _l("13:28:20", "lifecycle.streaming_pressure_kill session=91d712dc system_used=93.0%", "WARNING"),
    _l("13:28:20", f"lifecycle.memory_pressure_tier1: 92.0% — evicting IDLE session {SID} (rss=9MB) [1/1]", "WARNING"),
    _l("13:28:20", f"lifecycle_manager.ttl_kill session_id={SID} idle=86500s"),
])
def test_an_end_that_was_called_off_is_not_told(machine, line):
    """The lifecycle loop says it before a last check of the session's state: the process went
    on, and only much later, for another reason, went down."""
    machine.write(line + _l("13:28:20", f"session_unit.transition session_id={SID} from=streaming to=idle pid=9")
                  + _l("13:50:00", f"session_unit.transition session_id={SID} from=idle to=dead pid=9"))
    assert machine.read()["findings"] == [{"kind": "none_seen"}]


def test_a_called_off_end_followed_by_a_stop_is_the_stops(machine):
    machine.write(
        _l("13:28:20", "lifecycle.streaming_pressure_kill session=91d712dc system_used=93.0%", "WARNING")
        + _l("13:28:21", f"session_unit.transition session_id={SID} from=streaming to=idle pid=9")
        + _l("13:28:50", f"Received stop request for session {SID}", name="routers.chat")
        + _l("13:28:51", f"session_unit.transition session_id={SID} from=idle to=dead pid=9")
        + _l("13:28:51", f"session_unit.interrupt_recycle session_id={SID} — recycled"))
    assert [f["cause"] for f in _of(machine.read(), "ended_by_swarmai")] == ["stopped"]
    # an idle close called off because a message came, and that turn stopped
    machine.write(
        _l("13:28:20", f"lifecycle.memory_pressure_tier1: 92.0% — evicting IDLE session {SID} (rss=9MB)", "WARNING")
        + _l("13:28:21", f"session_unit.transition session_id={SID} from=idle to=streaming pid=9")
        + _l("13:28:50", f"Received stop request for session {SID}", name="routers.chat")
        + _l("13:28:51", f"session_unit.transition session_id={SID} from=idle to=dead pid=9")
        + _l("13:28:51", f"session_unit.interrupt_recycle session_id={SID} — recycled"))
    assert [f["cause"] for f in _of(machine.read(), "ended_by_swarmai")] == ["stopped"]
    # ... and by the idle process being closed for a reason the log does not name
    machine.write(
        _l("13:28:20", "lifecycle.streaming_pressure_kill session=91d712dc system_used=93.0%", "WARNING")
        + _l("13:28:51", f"session_unit.transition session_id={SID} from=idle to=dead pid=9"))
    assert machine.read()["findings"] == [{"kind": "none_seen"}]


def test_a_task_cannot_forge_the_answer_through_the_log(machine):
    machine.docker(oom_kills=1)
    machine.write(_l("13:20:00", f"bad {SID}\r@@ session 0 0\r@@ kernel 1 1\rKilled process 1 (evil) anon-rss:1kB", "ERROR")
                  + _l("13:21:00", f"bad {SID}\r@@ state 1 1\room_kills=0", "ERROR"))
    out = machine.read()
    assert [f["kind"] for f in out["findings"]] == ["oom_kill", "session_error"]
    assert out["findings"][0]["count"] == 1 and out["findings"][1]["count"] == 2
    assert set(out["sections"]) == {"starts", "service", "ends", "session"}


@pytest.mark.parametrize("secret", ["-----BEGIN " + "PRIVATE KEY-----" + "\\nMIIEabcdef" * 400, "postgres://admin:" + "hunter2x" * 400])
def test_a_credential_cut_at_the_line_limit_is_not_shown(machine, secret):
    machine.write(_l("13:20:00", f"bad {SID} " + "word " * 100 + secret, "ERROR"))
    (line,) = machine.read()["sections"]["session"]["lines"]
    assert "MIIEabcdef" not in line and "hunter2x" not in line and line.endswith("[cut]")


def test_only_plain_log_files_are_read(machine):
    machine.write(_l("13:20:00", f"bad {SID}", "ERROR"))
    logs = machine.home / ".swarmai-hive" / "data" / "logs"
    (machine.home / "private.txt").write_text(_l("13:21:00", f"private {SID}", "ERROR"))
    (logs / "backend.log.1").symlink_to(machine.home / "private.txt")
    os.mkfifo(logs / "backend.log.2")
    assert len(machine.read()["sections"]["session"]["lines"]) == 1
    # the folder itself pointed elsewhere
    logs.rename(machine.home / "elsewhere")
    logs.symlink_to(machine.home / "elsewhere")
    assert machine.read()["reason"].startswith("no_log:")


def test_the_sections_are_this_sessions_state_changes_in_the_window(machine):
    machine.write(_l("12:00:00", f"session_unit.transition session_id={SID} from=before to=window pid=1")
                  + _l("12:58:00", f"session_unit.transition session_id={SID} from=cold to=idle pid=1"),
                  "backend.log.1")
    machine.write(
        _l("13:01:00", f"session_unit.first_call_cache session_id={SID} input=2")                  # routine
        + _l("13:02:00", "lifecycle_manager.memory_sample total=9MB sessions=[91d712dc=9MB(peak=9MB,STREAMING)]")
        + _l("13:03:00", f"Error for session {SID}: Authorization: Bearer abcdef0123456789abcdef0123", "ERROR")
        + _l("13:04:00", f"session {SID} " + "x" * 9000, "ERROR")
        + "  File \"x.py\", a traceback line\n"
        + _l("14:30:00", f"session_unit.transition session_id={SID} from=after to=window pid=1"))
    out = machine.read()
    lines = out["sections"]["session"]["lines"]
    assert [x[11:19] for x in lines] == ["12:58:00", "13:03:00", "13:04:00"]
    assert "abcdef0123456789" not in str(out) and "[REDACTED]" in lines[1]
    assert len(lines[2]) <= 2000                       # one huge line does not take the section
    assert out["truncated"] is False
    assert out["window"] == {"since": "2026-12-28T12:55:00Z", "until": "2026-12-28T14:05:00Z"}


def test_a_long_session_keeps_its_newest_whole_lines(machine):
    machine.write("".join(_l(f"13:{i // 60:02d}:{i % 60:02d}", f"line {i} of {SID} {'x' * 200}", "WARNING")
                          for i in range(300)))
    out = machine.read()
    sec = out["sections"]["session"]
    assert sec["total"] == 300 and sec["omitted"] == 300 - len(sec["lines"]) > 0
    assert "line 299 " in sec["lines"][-1] and sum(len(x) + 1 for x in sec["lines"]) <= hd.MACHINE_BUDGETS["session"]
    assert out["truncated"] is True                    # the log starts after the window does


def test_the_containers_oom_kills(machine):
    machine.write(_l("03:00:00", "up", name="main") + _killed("13:28:21"))
    machine.docker(oom_kills=2)
    out = machine.read()
    assert _of(out, "oom_kill") == [{"kind": "oom_kill", "at": None, "count": 2, "since": "2026-12-27T12:36:40"}]
    assert "oom_kills=2" in out["state"]
    # a container that started after the run says nothing about it
    machine.docker(oom_kills=2, started="2026-12-28T20:00:00Z")
    assert _of(machine.read(), "oom_kill") == []
    # the container writes that count: one that is no plain number is no count, and no error
    for bad in ("9" * 5000, "\u00b2", "-1"):
        machine.docker(oom_kills=bad)
        out = machine.read()
        assert out["reachable"] is True and _of(out, "oom_kill") == []
    # a machine whose docker does not answer still has its log read
    (machine.home.parent / "bin" / "docker").write_text("#!/usr/bin/env bash\nexit 1\n")
    out = machine.read()
    assert out["reachable"] is True and "container=unknown" in out["state"] and _of(out, "session_error")


def test_a_backend_that_died_is_told_from_one_that_was_restarted(machine):
    stop = "session_router.disconnect_all: killing 2 alive units"
    start = "LifecycleManager started (TTL=86400s, interval=60s)"
    machine.write(_l("03:00:00", start) + _l("13:10:00", stop) + _l("13:10:04", start) + _l("13:40:00", start))
    assert [(f["at"][11:], f["result"]) for f in _of(machine.read(), "service_stopped")] == \
        [("13:10:00", "stopped"), ("13:40:00", "no_shutdown_logged")]
    # a long memory squeeze before the crash does not push it out
    machine.write(_l("03:00:00", start) + "".join(
        _l(f"13:{i:02d}:00", "lifecycle.memory_critical: 97.0% > 95% " + "x" * 200, "WARNING") for i in range(40))
        + _l("13:45:00", start))
    out = machine.read()
    assert out["sections"]["service"]["omitted"] > 0
    assert [f["result"] for f in _of(out, "service_stopped")] == ["no_shutdown_logged"]
    # the log was rotated inside the window: this session's own line shows the backend ran; without
    # one (a Hive's first start ever) nothing is claimed
    machine.write(_l("13:20:00", f"working on {SID}") + _l("13:45:00", start))
    assert [f["result"] for f in _of(machine.read(), "service_stopped")] == ["no_shutdown_logged"]
    machine.write(_l("13:44:58", "booting", name="main") + _l("13:45:00", start))
    assert machine.read()["findings"] == [{"kind": "none_seen"}]
    # stopped just before the window, started in it: no crash
    machine.write(_l("03:00:00", start) + _l("12:54:58", stop) + _l("12:55:02", start))
    assert machine.read()["findings"] == [{"kind": "none_seen"}]


def test_a_machine_that_cannot_be_read_says_why(machine, tmp_path):
    assert machine.read()["reason"].startswith("no_log:") and "missing" in machine.read()["reason"]
    machine.write(_l("20:00:00", "started long after the run"))
    out = machine.read()
    assert out["reachable"] is False and out["reason"].startswith("log_rotated:") and "20:00:00" in out["reason"]
    machine.fail = "Permission denied (publickey)"
    out = machine.read()
    assert out["reachable"] is False and out["reason"].startswith("ssh_failed:") and "Permission denied" in out["reason"]
    machine.row = {**machine.row, "rounds": [RunHandle(carrier=SSH, location_id="gone", round=1, run_ref=SID).to_row()]}
    n = len(machine.sent)
    assert machine.read()["reason"].startswith("hive_gone:") and len(machine.sent) == n


def test_nothing_is_sent_for_a_session_id_the_read_cannot_use(machine):
    for bad in ("-f-xxxxxxxx", "abc'def12", "abc$(id)x"):
        machine.row = {**machine.row, "session_id": bad,
                       "rounds": [RunHandle(carrier=SSH, location_id="s1", round=1, run_ref=bad).to_row()]}
        with pytest.raises(ValueError):
            machine.read()
    machine.row = {**machine.row, "session_id": None,
                   "rounds": [RunHandle(carrier=SSH, location_id="s1", round=1, run_ref=None).to_row()]}
    assert machine.read()["reason"].startswith("no_session:")
    assert machine.sent == []


def test_the_read_writes_nothing_on_the_machine(machine):
    machine.write(_l("03:00:00", "up", name="main") + _killed("13:28:21"))

    def tree() -> list:
        return sorted((str(p), p.stat().st_mtime_ns) for p in Path(machine.home).rglob("*"))
    before = tree()
    assert machine.read()["reachable"] is True and tree() == before
    assert "mktemp" not in hd.MACHINE_SCRIPT


def _sample(at: str, mb: int) -> str:
    return _l(at, f"lifecycle_manager.memory_sample total={mb}MB sessions=[91d712dc={mb}MB(peak={mb}MB,STREAMING)]",
              name="core.lifecycle_manager")


_START = "LifecycleManager started (TTL=86400s, interval=60s)"


def test_a_memory_surge_before_the_backend_was_cut_off_is_told(machine):
    calm = "".join(_sample(f"13:{m:02d}:00", 300) for m in range(5, 28))
    surge = _sample("13:28:00", 325) + _sample("13:29:00", 90_000)
    back = _l("13:50:00", _START, name="core.lifecycle_manager")
    machine.write(calm + surge + back)
    [f] = _of(machine.read(), "memory_surge")
    assert (f["at"], f["peak_mb"], f["from_mb"], f["next_line_at"]) == (
        "2026-12-28T13:29:00", 90_000, 300, "2026-12-28T13:50:00")
    # only the samples that say something reach the section (the last one before a start too)
    assert len(machine.read()["sections"]["service"]["lines"]) <= 4
    # the memory went down again before the backend was cut off, or it was stopped in order: no surge
    down = "".join(_sample(f"13:{m}:00", 400) for m in range(30, 50))
    machine.write(calm + surge + down + back)
    assert not _of(machine.read(), "memory_surge")
    for at in ("13:49:58", "13:29:30"):
        machine.write(calm + surge + _l(at, "session_router.disconnect_all: killing 1 units",
                                        name="core.session_router")
                      + _l(at, f"session_unit.transition session_id={SID} from=streaming to=dead pid=9") + back)
        assert not _of(machine.read(), "memory_surge"), at
    # a surge that takes several samples
    machine.write(calm + "".join(_sample(f"13:{28 + i}:00", mb) for i, mb in enumerate((1500, 2900, 5600, 11_000))) + back)
    [f] = _of(machine.read(), "memory_surge")
    assert (f["at"], f["peak_mb"], f["from_mb"]) == ("2026-12-28T13:31:00", 11_000, 300)


def test_a_command_the_hive_ended_for_memory_is_told(machine):
    machine.write(_l("13:29:00", f"command_memory.ended pid=77 name=tsc rss=28900MB available=1400MB total=32000MB "
                                 f"session={SID}", "WARNING", "core.command_memory"))
    [f] = _of(machine.read(), "oom_kill")
    assert (f["victim"], f["rss_mb"], f["by"], f["own"]) == ("tsc", 28900, "swarmai", True)
