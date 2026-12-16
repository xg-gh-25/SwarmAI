"""The replay user: on a machine whose instance metadata service answers, every process of a
replay runs as a user the host's firewall keeps off it (core/feature_map/replay_user.py).

Questions: does a machine without a metadata service replay as the person, with no sudo; is a
machine with one refused (not_run, nothing of the repo started) when the replay user cannot be
used; with the replay user, does every start of the sandbox go through sudo as that user, its
environment in a file (never on a command line), and only after the probe; are the processes
of a start stopped by their tag, also one that left its process group; is a folder the replay
user wrote removed in full; are the caches that user's own; and does the probe report the
metadata service and paths out of reach?

A fake sudo (it runs the command as the same user, logging its argv) stands in for the real
one: the uid switch, the firewall and real sudo are checked on a Hive in a user namespace (the
run's manual check) and after the next update.
"""
from __future__ import annotations

import json
import os
import pwd
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.feature_map import files, replay_user, sandbox
from core.feature_map.replay import Selection, replay
from tests.feature_map_fixtures import make_repo

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="the replay user exists on Linux")


@pytest.fixture(autouse=True)
def _rule_loaded(monkeypatch):
    """The network rule's unit counts as active (a real one needs systemd and root); the test
    of the check itself puts the real one back."""
    monkeypatch.setattr(replay_user, "network_rule_loaded", lambda: True)


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(replay_user, "_current", None)
    monkeypatch.setattr(replay_user, "_lock_fd", None)


def _fake_sudo(tmp_path: Path) -> tuple[Path, Path]:
    """A sudo that checks the `-n -u <user> --` form, logs its argv and runs the command as
    this same user."""
    log = tmp_path / "sudo.log"
    fake = tmp_path / "bin" / "sudo"
    fake.parent.mkdir(parents=True, exist_ok=True)
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "a = sys.argv[1:]\n"
        "assert a[0] == '-n' and a[1] == '-u' and a[3] == '--', a\n"
        f"open({str(log)!r}, 'a').write(json.dumps(a) + '\\n')\n"
        "os.execv(a[4], a[4:])\n")
    fake.chmod(0o755)
    return fake, log


def _user(tmp_path: Path, sudo: Path) -> replay_user.ReplayUser:
    home = tmp_path / "replay-home"
    home.mkdir(exist_ok=True)
    me = pwd.getpwuid(os.getuid())
    return replay_user.ReplayUser(me.pw_name, os.getuid(), home, str(sudo), sys.executable)


class _HelperOs:
    """The helper module's `os`, with some calls replaced; every other name is the real os.
    Set on the helper module only, so the real os module (pytest's own) is never patched."""

    def __init__(self, **calls):
        self.__dict__.update(calls)

    def __getattr__(self, name):
        return getattr(os, name)


def _mode(call: list[str]) -> str:
    """The helper mode a logged sudo call ran (exec, kill, rm, probe)."""
    return call[call.index(str(replay_user.HELPER)) + 1]


def _sudo_calls(log: Path) -> list[list[str]]:
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


WALKS = ("schema: 1\nfeatures:\n"
         "  - {id: cmd-a1, title: Writes, target: web, run: [sh, -c, 'echo \"$HOME|$FEATURE_MAP_SPAWN|$FM_VALUE\" > \"$OUT\"']}\n")
TARGET = """id: web
kind: command
prepare:
  - [sh, -c, 'echo prepared > "{sandbox}/prepared"']
env:
  FM_VALUE: "only-in-the-env-file"
  OUT: "{sandbox}/walk.out"
"""


def test_no_metadata_service_runs_as_the_person(tmp_path, fresh, monkeypatch):
    monkeypatch.setattr(replay_user, "imds_answers", lambda *a, **k: False)
    monkeypatch.setattr(replay_user, "_user_exists", lambda: False)

    def no_sudo(*_a, **_k):
        raise AssertionError("sudo was called on a machine without a metadata service")
    monkeypatch.setattr(replay_user.ReplayUser, "command", no_sudo)
    root = make_repo(tmp_path / "r", specs={}, target=TARGET, features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert [r["result"] for r in results] == ["pass"], results
    assert replay_user.current() is None
    replay_user.remove_tree(sbdir)


@pytest.mark.parametrize("why", ["no user", "probe refuses"])
def test_missing_boundary_is_not_run_and_starts_nothing(tmp_path, fresh, monkeypatch, why):
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    if why == "no user":
        monkeypatch.setattr(replay_user, "REPLAY_USER", "swarm-replay-absent-user")
    else:
        fake, _log = _fake_sudo(tmp_path)
        me = pwd.getpwuid(os.getuid())
        monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
        monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
        monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
        monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [
            "the instance metadata service answers this user at 169.254.169.254:80"])
    started = tmp_path / "started"
    root = make_repo(tmp_path / "r", specs={}, target=TARGET.replace(
        "prepare:\n", f"prepare:\n  - [touch, {started}]\n"), features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert sbdir is None
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "runtime unavailable")]
    assert ("has no swarm-replay-absent-user" if why == "no user" else "metadata service answers") \
        in results[0]["error"]
    assert not started.exists(), "a repo command ran without the boundary"


def test_a_missing_network_rule_is_named_in_the_reason(tmp_path, fresh, monkeypatch):
    """A host with the replay user but without the network rule that keeps it off the metadata
    service (an image that cannot load nftables at run time: hive/agentcore/Dockerfile, or a
    Hive whose rule did not load) reports every walk not_run, saying which rule is missing and
    where it comes from; nothing of the repo starts."""
    fake, _log = _fake_sudo(tmp_path)
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [
        "the instance metadata service answers this user at 169.254.169.254:80"])
    started = tmp_path / "started"
    root = make_repo(tmp_path / "r", specs={}, target=TARGET.replace(
        "prepare:\n", f"prepare:\n  - [touch, {started}]\n"), features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert sbdir is None and not started.exists()
    assert {(r["result"], r["reason"]) for r in results} == {("not_run", "runtime unavailable")}
    why = results[0]["error"]
    assert "network rule" in why and "nftables" in why and "hive/replay-host.sh" in why, why
    assert "metadata service answers" in why


@pytest.mark.parametrize("inside", [True, False])
def test_a_helper_inside_the_home_is_named_when_the_replay_user_cannot_run_it(tmp_path, fresh, monkeypatch, inside):
    """A replay started from a checkout inside the Hive user's home (a task's clone): the replay
    user cannot run its helper there, so stopping that user's processes fails; the reason
    names the home and the installed SwarmAI to replay with, instead of only the failed stop.
    A helper outside the home keeps the plain reason."""
    fake, _log = _fake_sudo(tmp_path)
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: None)
    home = Path(replay_user.HELPER).parents[2] if inside else tmp_path / "elsewhere"
    monkeypatch.setattr(replay_user, "_homes", lambda: {os.path.realpath(home)})
    started = tmp_path / "started"
    root = make_repo(tmp_path / "r", specs={}, target=TARGET.replace(
        "prepare:\n", f"prepare:\n  - [touch, {started}]\n"), features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert sbdir is None and not started.exists()
    assert {(r["result"], r["reason"]) for r in results} == {("not_run", "runtime unavailable")}
    why = results[0]["error"]
    assert "could not stop that user's processes" in why, why
    if inside:
        assert str(replay_user.HELPER) in why and "inside the Hive user's home" in why, why
        assert '"$SWARM_BACKEND_BIN" py -m scripts.feature_map' in why
    else:
        assert "home" not in why, why


def test_a_python_linked_from_inside_the_home_is_named_by_the_path_sudo_runs(tmp_path, monkeypatch):
    """A venv's python inside the home is a link to a Python outside it: sudo runs the path as
    given, which the replay user cannot pass through the home to follow, so it is named."""
    home = tmp_path / "home"
    bin_dir = home / "clone" / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    outside = tmp_path / "usr" / "python3.12"
    outside.parent.mkdir()
    outside.write_text("")
    (bin_dir / "python").symlink_to(outside)
    monkeypatch.setattr(replay_user, "_homes", lambda: {os.path.realpath(home)})
    monkeypatch.setattr(replay_user, "HELPER", tmp_path / "opt" / "replay_user_helper.py")
    user = replay_user.ReplayUser("swarm-replay", 4242, tmp_path, "/usr/bin/sudo", str(bin_dir / "python"))
    why = replay_user._helper_in_home(user)
    assert str(bin_dir / "python") in why and "inside the Hive user's home" in why, why
    user = replay_user.ReplayUser("swarm-replay", 4242, tmp_path, "/usr/bin/sudo", str(outside))
    assert replay_user._helper_in_home(user) == ""


_REAL_RULE_LOADED = replay_user.network_rule_loaded


def test_no_active_network_rule_unit_refuses_before_any_probe(tmp_path, fresh, monkeypatch):
    """A fixed fact, not the metadata probe alone: without the unit that loads the rule active
    (a container image has no systemd; credentials may come from somewhere the probe does not
    try), the replay user is refused before anything is probed or started."""
    fake, _log = _fake_sudo(tmp_path)
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    probed = []
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): probed.append(1) or [])
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: probed.append(2) or 0)
    monkeypatch.setattr(replay_user, "network_rule_loaded", _REAL_RULE_LOADED)
    monkeypatch.setattr(replay_user, "SYSTEMD_RUN_DIR", tmp_path)     # a machine systemd started
    bin_ = tmp_path / "sysbin"
    bin_.mkdir()
    (bin_ / "systemctl").write_text('#!/bin/sh\necho "$*" >> "%s"\nexit 3\n' % (tmp_path / "sc.log"))
    (bin_ / "systemctl").chmod(0o755)
    monkeypatch.setitem(replay_user._SUDO_ENV, "PATH", f"{bin_}")
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.resolve()
    assert exc.value.reason == replay_user.NO_NETWORK_RULE and probed == []
    assert (tmp_path / "sc.log").read_text().split() == ["is-active", "--quiet", replay_user.NETWORK_RULE_UNIT]
    # an active unit (exit 0) lets the probe decide; no systemctl at all is not loaded
    (bin_ / "systemctl").write_text("#!/bin/sh\nexit 0\n")
    assert replay_user.network_rule_loaded() is True
    (bin_ / "systemctl").unlink()
    assert replay_user.network_rule_loaded() is False
    # the unit is the one hive/replay-host.sh installs
    script = (Path(__file__).resolve().parents[2] / "hive" / "replay-host.sh").read_text()
    assert f'NFT_UNIT="/etc/systemd/system/{replay_user.NETWORK_RULE_UNIT}"' in script


def test_every_start_runs_as_the_replay_user(tmp_path, fresh, monkeypatch):
    fake, log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    probed = []
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))

    def probe(self, paths=()):
        probed.append(len(_sudo_calls(log)))
        assert self.sudo == str(fake)
        return []                              # this machine's own metadata service: closed
    monkeypatch.setattr(replay_user.ReplayUser, "probe", probe)
    root = make_repo(tmp_path / "r", specs={}, target=TARGET, features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    try:
        _check_every_start(results, sbdir, probed, log, user)
    finally:
        replay_user.remove_tree(sbdir)


def _check_every_start(results, sbdir, probed, log, user):
    assert [r["result"] for r in results] == ["pass"], results
    assert probed == [0], "probed before anything started"
    calls = _sudo_calls(log)
    execs = [c for c in calls if _mode(c) == "exec"]
    assert len(execs) == 2, calls                       # the prepare step and the walk
    for c in calls:
        assert c[:4] == ["-n", "-u", user.name, "--"] and c[4:6] == ["/usr/bin/env", "-i"]
        assert "only-in-the-env-file" not in " ".join(c), "an environment value on a command line"
    # the walk saw the sandbox's environment, from the file, with its spawn tag
    home, tag, value = (Path(sbdir) / "walk.out").read_text().strip().split("|")
    assert home == str(Path(sbdir) / "home") and value == "only-in-the-env-file"
    assert tag.startswith(Path(sbdir).name + "/")
    assert not list(Path(sbdir).glob(".spawn.*")), "env files are deleted once read"
    assert (Path(sbdir) / "prepared").read_text().strip() == "prepared"
    replay_user.remove_tree(sbdir)
    assert not Path(sbdir).exists()


def test_caches_are_the_replay_users_own(tmp_path, monkeypatch):
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    monkeypatch.setenv("npm_config_cache", "/the/persons/npm-cache")
    monkeypatch.setenv("XDG_CACHE_HOME", "/the/persons/cache")
    sb_dir = tmp_path / "sb"
    sb_dir.mkdir()
    sb = sandbox.Sandbox(tmp_path, user=user)
    sb.dir = sb_dir
    env = sb.env(SimpleNamespace(env={}))
    assert env["npm_config_cache"] == str(user.home / ".npm")
    assert env["UV_CACHE_DIR"] == str(user.home / ".cache" / "uv")
    assert all(not v.startswith("/the/persons") for v in env.values())
    # the person's own replay keeps the person's caches
    person = sandbox.Sandbox(tmp_path)
    person.dir = sb_dir
    assert person.env(SimpleNamespace(env={}))["npm_config_cache"] == "/the/persons/npm-cache"


def _sandbox_with(tmp_path: Path, user, name: str = "swarm-feature-map-a") -> sandbox.Sandbox:
    sb = sandbox.Sandbox(tmp_path, user=user)
    sb.dir = tmp_path / name                 # a tag's prefix: the sandbox folder's own name
    sb.dir.mkdir(parents=True)
    return sb


def test_kill_by_tag_stops_a_process_that_left_its_group(tmp_path):
    fake, _log = _fake_sudo(tmp_path)
    sb = _sandbox_with(tmp_path, _user(tmp_path, fake))
    pids = tmp_path / "pids"
    child = ("import os, subprocess, sys, time\n"
             "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)\n"
             f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}')\n"
             "time.sleep(60)\n")
    proc = sb.popen([sys.executable, "-c", child], cwd=tmp_path, env={"PATH": os.environ["PATH"]})
    deadline = time.monotonic() + 15
    while not pids.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    parent, escaped = map(int, pids.read_text().split())
    assert os.getpgid(escaped) != os.getpgid(parent), "the child left the group"
    sandbox._kill_group(proc)

    def alive(pid):
        try:
            with open(f"/proc/{pid}/stat") as fh:
                return fh.read().rsplit(")", 1)[-1].split()[0] != "Z"
        except OSError:
            return False
    deadline = time.monotonic() + 10
    while (alive(parent) or alive(escaped)) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(parent) and not alive(escaped)


def test_close_stops_every_start_of_the_sandbox(tmp_path):
    fake, _log = _fake_sudo(tmp_path)
    sb = _sandbox_with(tmp_path, _user(tmp_path, fake))
    sb.keep = True
    a = sb.popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=tmp_path,
                 env={"PATH": os.environ["PATH"]})
    other = _sandbox_with(tmp_path, _user(tmp_path, fake), "swarm-feature-map-b")
    b = other.popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=tmp_path,
                    env={"PATH": os.environ["PATH"]})
    time.sleep(1)
    sb.close()                      # a was not in sb.procs: only its tag finds it
    a.wait(timeout=10)
    assert b.poll() is None, "another sandbox's process was stopped"
    sandbox._kill_group(b)


def test_remove_tree_removes_what_the_replay_user_wrote(tmp_path, monkeypatch):
    fake, log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    folder = tmp_path / "sbx"
    (folder / "locked" / "deep").mkdir(parents=True)
    (folder / "locked" / "deep" / "f").write_text("x")
    (folder / "locked" / "deep").chmod(0o500)
    (folder / "locked").chmod(0o500)
    monkeypatch.setattr(replay_user, "_current", user)
    replay_user.remove_tree(folder)
    assert not folder.exists()
    assert any(_mode(c) == "rm" and c[-1] == str(folder) for c in _sudo_calls(log))


def test_popen_needs_the_program_on_path(tmp_path):
    fake, _log = _fake_sudo(tmp_path)
    sb = _sandbox_with(tmp_path, _user(tmp_path, fake))
    with pytest.raises(FileNotFoundError):
        sb.popen(["no-such-program-fm"], cwd=tmp_path, env={"PATH": "/usr/bin:/bin"})


def _listener() -> tuple[socket.socket, int]:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    return s, s.getsockname()[1]


def test_imds_answers_is_a_tcp_connect(monkeypatch):
    s, port = _listener()
    try:
        monkeypatch.setattr(replay_user, "METADATA", (("127.0.0.1", port),))
        assert replay_user.imds_answers()
    finally:
        s.close()
    monkeypatch.setattr(replay_user, "METADATA", (("127.0.0.1", port),))
    assert not replay_user.imds_answers()


def test_the_helper_probe_reports_the_metadata_service_and_unreachable_paths(tmp_path, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_helper", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    s, port = _listener()
    secret = tmp_path / "secret"
    secret.write_text("x")
    secret.chmod(0o000)
    try:
        monkeypatch.setattr(helper, "METADATA", (("127.0.0.1", port), ("127.0.0.1", 1)))
        with pytest.raises(SystemExit) as end:
            helper._probe([str(tmp_path / "missing"), str(secret), sys.executable])
    finally:
        s.close()
        secret.chmod(0o600)
    out = json.loads(capsys.readouterr().out)
    assert end.value.code == 3 and out["uid"] == os.getuid()
    problems = out["problems"]
    assert any(f"127.0.0.1:{port}" in p for p in problems)
    assert not any(p.endswith("127.0.0.1:1") for p in problems)      # a closed port is no answer
    assert any("missing" in p for p in problems)
    if os.geteuid() != 0:
        assert any("cannot read" in p and "secret" in p for p in problems)
    assert not any(sys.executable in p for p in problems)
    monkeypatch.setattr(helper, "METADATA", (("127.0.0.1", 1),))
    with pytest.raises(SystemExit) as end:
        helper._probe([sys.executable])
    assert end.value.code == 0


def test_probe_reads_the_helpers_answer_and_its_uid(tmp_path):
    """ReplayUser.probe: the helper's JSON decides, and a probe that ran as another uid (sudo
    misconfigured) is refused."""
    def user_with(answer: str, code: int) -> replay_user.ReplayUser:
        fake = tmp_path / f"sudo-{code}"
        fake.write_text(f"#!/bin/sh\necho '{answer}'\nexit {code}\n")
        fake.chmod(0o755)
        return replay_user.ReplayUser("swarm-replay", 4242, tmp_path, str(fake), sys.executable)
    assert user_with('{"uid": 4242, "problems": []}', 0).probe() == []
    assert user_with('{"uid": 4242, "problems": ["the instance metadata service answers"]}', 3).probe() \
        == ["the instance metadata service answers"]
    assert "not swarm-replay" in user_with('{"uid": 1001, "problems": []}', 0).probe()[0]
    assert "failed" in user_with("sudo: a password is required", 1).probe()[0]


def test_the_sandbox_folder_is_granted_to_the_replay_user(tmp_path):
    if not subprocess.run(["sh", "-c", "command -v setfacl getfacl"], capture_output=True).returncode == 0:
        pytest.skip("no setfacl")
    user = replay_user.ReplayUser("nobody", pwd.getpwnam("nobody").pw_uid, tmp_path, "/usr/bin/sudo",
                                  sys.executable)
    folder = tmp_path / "sbx"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "f").write_text("x")
    user.grant(folder)
    acl = subprocess.run(["getfacl", "-p", str(folder)], capture_output=True, text=True).stdout
    assert "user:nobody:rwx" in acl and "default:user:nobody:rwx" in acl
    assert "default:user:" + pwd.getpwuid(os.getuid()).pw_name + ":rwx" in acl
    acl_f = subprocess.run(["getfacl", "-p", str(folder / "sub" / "f")], capture_output=True, text=True).stdout
    assert "user:nobody:rw-" in acl_f
    (folder / "later").mkdir()         # made later: inherits the default entries
    later = subprocess.run(["getfacl", "-p", str(folder / "later")], capture_output=True, text=True).stdout
    assert "user:nobody:rwx" in later


def test_needs_replay_user_from_fixed_facts_before_any_probe(monkeypatch):
    """A Hive, or a Linux machine where the replay user exists, needs it whatever the
    metadata probe says (a slow connect must not turn the boundary off); only elsewhere does
    the probe decide."""
    probes = []
    monkeypatch.setattr(replay_user, "imds_answers", lambda *a, **k: probes.append(1) or False)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setattr(replay_user, "_user_exists", lambda: False)
    assert replay_user.needs_replay_user() and probes == []
    monkeypatch.delenv("SWARMAI_MODE")
    monkeypatch.setattr(replay_user, "_user_exists", lambda: True)
    assert replay_user.needs_replay_user() and probes == []
    monkeypatch.setattr(replay_user, "_user_exists", lambda: False)
    assert not replay_user.needs_replay_user() and probes == [1]
    monkeypatch.setattr(replay_user, "imds_answers", lambda *a, **k: True)
    assert replay_user.needs_replay_user()


def test_a_hive_whose_probe_times_out_is_still_refused_without_the_user(tmp_path, fresh, monkeypatch):
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setattr(replay_user, "imds_answers", lambda *a, **k: False)   # a timed-out connect
    monkeypatch.setattr(replay_user, "REPLAY_USER", "swarm-replay-absent-user")
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.resolve()
    assert "has no swarm-replay-absent-user" in exc.value.reason


def test_not_needed_is_never_remembered(tmp_path, fresh, monkeypatch):
    answers = iter([False, True])
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: next(answers))
    monkeypatch.setattr(replay_user, "REPLAY_USER", "swarm-replay-absent-user")
    assert replay_user.resolve() is None
    with pytest.raises(replay_user.Unavailable):
        replay_user.resolve()                 # asked again, not taken from the first answer


def _setup_user(tmp_path, monkeypatch):
    fake, log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [])
    return user


def test_one_replay_at_a_time_uses_the_replay_user(tmp_path, fresh, monkeypatch):
    _setup_user(tmp_path, monkeypatch)
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    lock = replay_user._lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen([sys.executable, "-c",
                               "import fcntl, os, sys, time\n"
                               f"fd = os.open({str(lock)!r}, os.O_RDWR | os.O_CREAT)\n"
                               "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(30)\n"],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(replay_user.Unavailable) as exc:
            replay_user.resolve(lock_wait_s=1)
        assert "another replay" in exc.value.reason
    finally:
        holder.terminate()
        holder.wait(timeout=10)
    assert replay_user.resolve(lock_wait_s=5) is not None     # free again: taken


def test_a_process_that_outlived_an_earlier_replay_refuses_the_replay(tmp_path, fresh, monkeypatch):
    _setup_user(tmp_path, monkeypatch)
    stopped = []
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: stopped.append(1) or 2)
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.resolve(lock_wait_s=5)
    assert stopped == [1] and "outlived an earlier replay" in exc.value.reason
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: None)
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.resolve(lock_wait_s=5)
    assert "could not stop" in exc.value.reason


def test_kill_all_never_stops_the_callers_own_processes(tmp_path):
    fake, log = _fake_sudo(tmp_path)
    assert _user(tmp_path, fake).kill_all() is None
    assert _sudo_calls(log) == [], "no helper was started"
    r = subprocess.run([sys.executable, "-I", str(replay_user.HELPER), "kill", "--all", str(os.getuid())],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 2 and "refused" in r.stderr


def test_the_helper_stops_a_process_that_cleared_its_tag(tmp_path):
    """What kill --all does as the replay user, in-process: every process of the user is
    found (a cleared environment does not hide it), TERM is followed by KILL."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_helper_kill", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    stray = subprocess.Popen(["env", "-i", sys.executable, "-c",
                              "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"],
                             start_new_session=True)
    time.sleep(0.5)
    assert stray.pid in helper._mine()
    assert stray.pid not in helper._tagged("anything", True)
    helper._stop(lambda: [p for p in helper._mine() if p == stray.pid])
    assert stray.wait(timeout=10) == -9, "TERM ignored, KILL followed"


def test_touch_updating_only_refreshes_a_row_still_updating(tmp_path):
    import asyncio
    import sqlite3
    from hive.provisioner import HiveProvisioner
    db = tmp_path / "s.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE hive_instances (id TEXT, status TEXT, updated_at TEXT)")
        c.execute("INSERT INTO hive_instances VALUES ('u', 'updating', '2000-01-01 00:00:00'), "
                  "('r', 'running', '2000-01-01 00:00:00')")
    p = HiveProvisioner(db)
    asyncio.run(p._touch_updating("u"))
    asyncio.run(p._touch_updating("r"))          # a cancelled update ended it: left alone
    with sqlite3.connect(db) as c:
        rows = dict((i, (s, t)) for i, s, t in c.execute("SELECT id, status, updated_at FROM hive_instances"))
    assert rows["u"][0] == "updating" and rows["u"][1] > "2000-01-01 00:00:00"
    assert rows["r"] == ("running", "2000-01-01 00:00:00")


def test_close_stops_every_process_of_the_replay_user(tmp_path):
    """Closing the sandbox stops every process of the replay user (this process holds the
    machine's lock), not only the tagged ones; the tag is the fallback when that cannot run."""
    fake, _log = _fake_sudo(tmp_path)
    calls = []

    class Recording(replay_user.ReplayUser):
        def kill_all(self):
            calls.append("all")
            return 0

        def kill(self, tag, *, prefix=False):
            calls.append(("tag", tag, prefix))
    base = _user(tmp_path, fake)
    sb = _sandbox_with(tmp_path, Recording(base.name, base.uid, base.home, base.sudo, base.python))
    sb.keep = True
    sb.close()
    assert calls == ["all"]


def test_replay_stops_every_process_of_the_replay_user_before_it_returns(tmp_path, fresh, monkeypatch):
    """replay() hands its folder to the caller without close(): it stops every process of the
    replay user itself, so a daemon a walk left behind is gone when the results come back."""
    user = _setup_user(tmp_path, monkeypatch)
    stops = []
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: stops.append("all") or 0)
    root = make_repo(tmp_path / "r", specs={}, target=TARGET, features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    try:
        assert [r["result"] for r in results] == ["pass"], results
        assert stops == ["all", "all"], "once before the replay (resolve), once before it returns"
        assert user.name == replay_user.current().name
    finally:
        replay_user.remove_tree(sbdir)


def test_kill_all_ends_with_kill_minus_one_and_never_runs_as_root(monkeypatch, capsys):
    """kill --all, in-process with the system calls recorded: after the TERM pass it sends
    SIGKILL to -1 (every process of the user in one pass: a fork loop cannot outrun a listing)
    until none is left; as root it is refused. (Run for real as a separate uid on a Hive.)"""
    import importlib.util
    import signal
    spec = importlib.util.spec_from_file_location("fm_helper_all", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    sent, alive = [], {111, 222}

    def fake_kill(pid, sig):
        sent.append((pid, sig))
        if pid == -1 and sig == signal.SIGKILL:
            alive.clear()                  # the kernel's one pass
    monkeypatch.setattr(helper, "os", _HelperOs(getuid=lambda: 4242, geteuid=lambda: 4242,
                                                kill=fake_kill))
    monkeypatch.setattr(helper, "_mine", lambda: sorted(alive))
    monkeypatch.setattr(helper, "_alive", lambda pid: pid in alive)
    clock = iter(range(0, 10_000))          # each reading one second later: no wait spins
    monkeypatch.setattr(helper, "time", SimpleNamespace(monotonic=lambda: float(next(clock)),
                                                        sleep=lambda s: None))
    helper._kill_all(1001)
    assert (111, signal.SIGTERM) in sent and (-1, signal.SIGKILL) in sent
    assert json.loads(capsys.readouterr().out) == {"left": 0}
    monkeypatch.setattr(helper, "os", _HelperOs(getuid=lambda: 0, geteuid=lambda: 0, kill=fake_kill))
    sent.clear()
    with pytest.raises(SystemExit) as end:
        helper._kill_all(1001)
    assert end.value.code == 2 and sent == []


def test_a_non_dumpable_process_is_still_found_and_kill_minus_one_is_always_sent(monkeypatch, capsys):
    """A process that made itself non-dumpable has its /proc files owned by root (on some
    kernels the /proc/<pid> folder too) and its environment unreadable, so its tag cannot be
    seen: it is still a process of the user (real uid from /proc/<pid>/status), and kill
    --all sends kill(-1) even when the listing shows nothing."""
    import importlib.util
    import signal
    spec = importlib.util.spec_from_file_location("fm_helper_dump", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    hidden = subprocess.Popen([sys.executable, "-c",
                               "import ctypes, time\n"
                               "ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)   # PR_SET_DUMPABLE, 0\n"
                               "print('ready', flush=True)\ntime.sleep(60)\n"], stdout=subprocess.PIPE, text=True)
    try:
        assert hidden.stdout.readline().strip() == "ready"
        if os.geteuid() != 0:
            with pytest.raises(PermissionError):
                open(f"/proc/{hidden.pid}/environ", "rb").read()
            assert hidden.pid not in helper._tagged("", True), "its tag cannot be read"
        assert hidden.pid in helper._mine()
    finally:
        hidden.kill()
        hidden.wait(timeout=10)
    sent = []
    monkeypatch.setattr(helper, "os", _HelperOs(getuid=lambda: 4242, geteuid=lambda: 4242,
                                                kill=lambda pid, sig: sent.append((pid, sig))))
    monkeypatch.setattr(helper, "_mine", lambda: [])
    clock = iter(range(0, 10_000))
    monkeypatch.setattr(helper, "time", SimpleNamespace(monotonic=lambda: float(next(clock)),
                                                        sleep=lambda s: None))
    helper._kill_all(1001)
    assert sent == [(-1, signal.SIGKILL)]
    assert json.loads(capsys.readouterr().out) == {"left": 0}


def test_processes_are_listed_by_the_real_uid_in_status_not_the_folder_owner(monkeypatch):
    """Kernel-independent: a pid whose /proc folder is owned by root but whose status says it
    runs as the user is the user's; one whose folder is the user's but whose status says
    another uid is not."""
    import importlib.util
    import io
    spec = importlib.util.spec_from_file_location("fm_helper_uid", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    status = {"/proc/777/status": b"Name:\tdaemon\nUid:\t4242\t4242\t4242\t4242\n",
              "/proc/888/status": b"Name:\tother\nUid:\t1001\t1001\t1001\t1001\n"}
    owner = {"/proc/777": 0, "/proc/888": 4242}
    monkeypatch.setattr(helper, "os", _HelperOs(
        listdir=lambda path: ["777", "888", "self"], getpid=lambda: 1, getuid=lambda: 4242,
        stat=lambda path: SimpleNamespace(st_uid=owner[path])))
    monkeypatch.setattr(helper, "open", lambda path, mode="r": io.BytesIO(status[path]), raising=False)
    assert helper._mine() == [777]


def test_a_second_resolve_still_refuses_a_survivor(tmp_path, fresh, monkeypatch):
    """A base and a head replay in one process: the second resolve also stops that user's
    processes first and refuses when one is left."""
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [])
    left = iter([0, 1])
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: next(left))
    assert replay_user.resolve() is not None
    with pytest.raises(replay_user.Unavailable, match="outlived an earlier replay"):
        replay_user.resolve()


def test_no_evidence_is_copied_out_while_a_replay_users_process_survives(tmp_path, fresh, monkeypatch):
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [])
    calls = iter([0])                          # resolve: none left; the replay's end: one left
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: next(calls, 1))
    root = make_repo(tmp_path / "r", specs={}, target=TARGET, features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    try:
        assert [r["result"] for r in results] == ["pass"], results
        assert results[0]["evidence"] == [] and "evidence dropped" in results[0]["error"]
    finally:
        replay_user.remove_tree(sbdir)


# ── the Hive user's data stays out of the replay user's reach ──────────────────────────


def _helper_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_helper_private", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_the_helper_probe_reports_readable_private_paths(tmp_path, monkeypatch, capsys):
    """`probe ... --private <path> ...`: each private path this user can open (a file) or
    list (a folder) is a problem; one it cannot reach, or that is not there, is not."""
    helper = _helper_module()
    monkeypatch.setattr(helper, "METADATA", (("127.0.0.1", 1),))
    data = tmp_path / "appdata"
    data.mkdir()
    db = data / "data.db"
    db.write_text("rows")
    shut = tmp_path / "shut.db"
    shut.write_text("rows")
    shut.chmod(0o000)
    try:
        with pytest.raises(SystemExit) as end:
            helper.main(["probe", sys.executable, "--private", str(db), str(data), str(shut),
                         str(tmp_path / "missing.db")])
    finally:
        shut.chmod(0o600)
    out = json.loads(capsys.readouterr().out)
    assert end.value.code == 3
    readable = [p for p in out["problems"] if "only the person may read" in p]
    assert sorted(readable) == sorted(f"this user can read {p}, which only the person may read"
                                      for p in (db, data)), out
    # a folder it can pass through (not list) is reached too: a file below could be read
    passable = tmp_path / "home"
    passable.mkdir()
    passable.chmod(0o311)
    try:
        with pytest.raises(SystemExit) as end:
            helper.main(["probe", "--private", str(passable)])
    finally:
        passable.chmod(0o700)
    assert end.value.code == 3 and str(passable) in capsys.readouterr().out
    assert not any("shut.db" in p or "missing.db" in p for p in out["problems"])
    assert not any(sys.executable in p for p in out["problems"])     # a path to run is still checked as before
    # nothing private readable: the probe passes
    db.chmod(0o000)
    data.chmod(0o000)
    try:
        with pytest.raises(SystemExit) as end:
            helper.main(["probe", sys.executable, "--private", str(db), str(data)])
    finally:
        data.chmod(0o700)
        db.chmod(0o600)
    assert end.value.code == 0, capsys.readouterr().out


def test_the_private_paths_are_the_app_data_and_its_database(tmp_path, monkeypatch):
    """Both the app data folder in effect and the default one: a SWARM_DATA_DIR override must
    not hide the person's real store from the probe."""
    import config
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setattr(config, "default_app_data_dir", lambda: tmp_path / "home" / ".swarm-ai")
    monkeypatch.setattr(replay_user.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(tmp_path / "home")))
    # ... and the Hive user's home itself: the boundary, whichever file below is exposed
    assert replay_user.private_paths() == [tmp_path / "appdata" / "data.db", tmp_path / "appdata",
                                           tmp_path / "home" / ".swarm-ai" / "data.db",
                                           tmp_path / "home" / ".swarm-ai", tmp_path / "home"]


def _helper_without_metadata(tmp_path: Path) -> Path:
    """The real helper, with the metadata addresses pointed at a closed port (this machine's
    own metadata service may answer: it is not what these tests are about)."""
    text = replay_user.HELPER.read_text()
    assert 'METADATA = (("169.254.169.254", 80), ("fd00:ec2::254", 80))' in text
    copy = tmp_path / "helper" / "replay_user_helper.py"
    copy.parent.mkdir()
    copy.write_text(text.replace('METADATA = (("169.254.169.254", 80), ("fd00:ec2::254", 80))',
                                 'METADATA = (("127.0.0.1", 1),)'))
    return copy


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_replay_user_that_can_read_the_data_is_not_run(tmp_path, fresh, monkeypatch):
    """The probe runs as the replay user (here: a fake sudo, the same user) and opens the app
    data folder's data.db and lists the folder: when it can, every walk is not_run with that
    path named and nothing of the repo starts; when it cannot, the replay user is used."""
    import config
    fake, _log = _fake_sudo(tmp_path)
    me = pwd.getpwuid(os.getuid())
    appdata = tmp_path / "appdata"
    (appdata / "feature_map").mkdir(parents=True)
    db = appdata / "data.db"
    db.write_text("the person's messages")
    monkeypatch.setattr(config, "default_app_data_dir", lambda: appdata)
    home = tmp_path / "hive-home"
    home.mkdir()
    monkeypatch.setattr(replay_user.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home)))
    monkeypatch.setattr(replay_user, "HELPER", _helper_without_metadata(tmp_path))
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    started = tmp_path / "started"
    root = make_repo(tmp_path / "r", specs={}, target=TARGET.replace(
        "prepare:\n", f"prepare:\n  - [touch, {started}]\n"), features=WALKS)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert sbdir is None and not started.exists(), "a repo command ran while the data was readable"
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "runtime unavailable")]
    assert str(db) in results[0]["error"] and "hive/replay-host.sh" in results[0]["error"], results
    assert replay_user.current() is None
    # the replay user can neither open data.db nor reach the folder or the home: it is used
    db.chmod(0o000)
    appdata.chmod(0o000)
    home.chmod(0o000)
    try:
        assert replay_user.resolve(lock_wait_s=5) is not None
    finally:
        home.chmod(0o700)
        appdata.chmod(0o700)
        db.chmod(0o600)


def test_publish_makes_the_shared_tree_readable_without_following_links(tmp_path):
    """What the Hive user wrote under the shared location with a 0077 umask becomes readable
    (and runnable where the owner may run it) by the replay user; the location itself keeps
    its mode, and a link is never followed (its target outside keeps its mode)."""
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o750)
    tool = shared / "work" / "w" / "bin"
    tool.mkdir(parents=True)
    for d in (shared / "work", shared / "work" / "w", tool):
        d.chmod(0o700)
    exe = tool / "uv"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o700)
    data = tool / "data.txt"
    data.write_text("x")
    data.chmod(0o600)
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret"
    secret.write_text("the person's")
    secret.chmod(0o600)
    (tool / "link").symlink_to(secret)
    (shared / "linked-dir").symlink_to(outside)
    replay_user.publish(shared)
    mode = lambda p: p.stat().st_mode & 0o777    # noqa: E731
    assert mode(shared) == 0o750
    assert mode(shared / "work") == mode(tool) == 0o755
    assert mode(exe) == 0o755 and mode(data) == 0o644
    assert mode(secret) == 0o600                  # reached only through links: untouched
    outside.chmod(0o700)
    replay_user.publish(shared)
    assert mode(outside) == 0o700


def test_shared_dir_is_the_override_or_the_fixed_place_and_only_when_writable(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", "")
    assert replay_user.shared_dir() is None                  # empty: none (the test suite's pin)
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(tmp_path / "absent"))
    assert replay_user.shared_dir() is None
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared").chmod(0o755)
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(tmp_path / "shared"))
    assert replay_user.shared_dir() is None             # open to everyone: not a confined location
    (tmp_path / "shared").chmod(0o750)
    assert replay_user.shared_dir() == tmp_path / "shared"
    (tmp_path / "link").symlink_to(tmp_path / "shared")
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(tmp_path / "link"))
    assert replay_user.shared_dir() is None
    monkeypatch.delenv("SWARM_REPLAY_SHARED_DIR")
    assert replay_user.SHARED_DIR == Path("/var/lib/swarmai/replay")


def test_a_replay_runs_with_the_runtime_and_tools_in_the_shared_location(tmp_path, fresh, monkeypatch):
    """The replay user's PATH holds no folder inside the Hive user's home, so a tool found
    there for the Hive user is not what runs: the one in the shared location is, published
    for the replay user by resolve before anything starts."""
    user = _setup_user(tmp_path, monkeypatch)
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    home = tmp_path / "hive-home"
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "fmtool").write_text('#!/bin/sh\necho home > "$OUT"\n')
    (home / "bin" / "fmtool").chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    shared = tmp_path / "shared"
    tools = shared / "work" / "so_x" / "python" / "bin"
    tools.mkdir(parents=True)
    shared.chmod(0o750)
    (tools / "fmtool").write_text('#!/bin/sh\necho shared > "$OUT"\n')
    (tools / "fmtool").chmod(0o700)                   # as a 0077 umask leaves it
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(shared))
    monkeypatch.setenv("PATH", os.pathsep.join([str(home / "bin"), str(tools), "/usr/bin", "/bin"]))
    walks = ("schema: 1\nfeatures:\n"
             "  - {id: cmd-a1, title: Tool, target: web, run: [fmtool]}\n")
    root = make_repo(tmp_path / "r", specs={}, target=TARGET, features=walks)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    try:
        assert [r["result"] for r in results] == ["pass"], results
        assert (Path(sbdir) / "walk.out").read_text().strip() == "shared"
        assert (tools / "fmtool").stat().st_mode & 0o055 == 0o055
        assert user.home != home
    finally:
        replay_user.remove_tree(sbdir)


def test_the_replay_users_path_leaves_out_the_hive_home(tmp_path, monkeypatch):
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    home = tmp_path / "hive-home"
    (home / "bin").mkdir(parents=True)
    (tmp_path / "into-home").symlink_to(home / "bin")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", os.pathsep.join([str(home / "bin"), str(tmp_path / "into-home"),
                                                "/opt/tools/bin", "/usr/bin"]))
    sb_dir = tmp_path / "sb"
    sb_dir.mkdir()
    sb = sandbox.Sandbox(tmp_path, user=user)
    sb.dir = sb_dir
    # the home's folders left out; the system tool folders a Hive's root setup installs into
    # (hive/replay-host.sh: uv in /usr/local/bin) follow, those the caller's PATH lacked
    assert sb.env(SimpleNamespace(env={}))["PATH"] == os.pathsep.join(
        ["/opt/tools/bin", "/usr/bin", "/usr/local/bin", "/bin"])
    monkeypatch.setenv("HOME", "/")                  # a home of "/" never empties PATH
    monkeypatch.setattr(replay_user.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir="/"))
    assert replay_user.outside_home("/opt/tools/bin:/usr/bin") == "/opt/tools/bin:/usr/bin"
    monkeypatch.setenv("HOME", str(home))
    person = sandbox.Sandbox(tmp_path)               # the person's own replay: PATH as it is
    person.dir = sb_dir
    assert str(home / "bin") in person.env(SimpleNamespace(env={}))["PATH"]


def test_the_system_tool_folders_are_never_doubled_and_never_put_first(monkeypatch):
    """replay_path keeps the caller's order and adds only what is missing, last."""
    monkeypatch.setenv("HOME", "/nonexistent-hive-home")
    assert replay_user.replay_path("/usr/local/bin:/opt/x/bin") == "/usr/local/bin:/opt/x/bin:/usr/bin:/bin"
    assert replay_user.replay_path("") == "/usr/local/bin:/usr/bin:/bin"
    assert replay_user.replay_path("/bin:/usr/bin:/usr/local/bin") == "/bin:/usr/bin:/usr/local/bin"


def test_a_tool_only_inside_the_hive_home_is_named_in_the_reason(tmp_path, monkeypatch):
    """uv only in ~/.local/bin (a Hive before its update): the replay user cannot run it, and
    the reason says where it is and why it was not used, not only that it is missing."""
    fake, _log = _fake_sudo(tmp_path)
    home = tmp_path / "hive-home"
    tools = home / ".local" / "bin"
    tools.mkdir(parents=True)
    (tools / "fm-home-only-tool").write_text("#!/bin/sh\n")
    (tools / "fm-home-only-tool").chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", os.pathsep.join([str(tools), "/usr/bin", "/bin"]))
    sb = _sandbox_with(tmp_path, _user(tmp_path, fake))
    env = sb.env(SimpleNamespace(env={}))
    assert str(tools) not in env["PATH"]
    with pytest.raises(FileNotFoundError) as exc:
        sb.popen(["fm-home-only-tool"], cwd=tmp_path, env=env)
    msg = str(exc.value)
    assert str(tools) in msg and "cannot enter" in msg and "replay-host.sh" in msg, msg
    with pytest.raises(FileNotFoundError) as exc:            # nowhere at all: as before
        sb.popen(["no-such-program-fm"], cwd=tmp_path, env=env)
    assert "is not on PATH" in str(exc.value) and "cannot enter" not in str(exc.value)


WEB_FEATURE = ("schema: 1\nfeatures:\n"
               "  - {id: title-a1, title: Title shows, target: web, spec: specs/title.spec.ts}\n")
WEB_SPEC = ("import { test, expect } from '@playwright/test';\n"
            "test('title', async ({ page }) => { await page.goto('/'); });\n")


def test_a_ruled_out_boundary_fetches_no_runtime(tmp_path, fresh, monkeypatch):
    """A machine that needs the replay user and has no active network rule (a container Hive:
    no systemd, no root at run time) never fetches the pinned runtime for a walk it could never
    run: every walk is not_run with the rule's reason, not a download's or a library's, and the
    rule is named before the missing user."""
    from core.feature_map import replay as replay_mod
    from tests.feature_map_fixtures import make_repo as make_web_repo
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "network_rule_loaded", lambda: False)
    monkeypatch.setattr(replay_user, "REPLAY_USER", "swarm-replay-absent-user")
    monkeypatch.setattr(replay_user, "SYSTEMD_RUN_DIR", tmp_path / "no-systemd")
    fetched = []
    monkeypatch.setattr(replay_mod, "ensure", lambda *a, **k: fetched.append(1))
    root = make_web_repo(tmp_path / "r", specs={"title.spec.ts": WEB_SPEC}, features=WEB_FEATURE)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert fetched == [], "the pinned runtime was fetched on a machine that can never replay"
    assert sbdir is None
    assert [(r["feature"], r["result"], r["reason"]) for r in results] == [
        ("title-a1", "not_run", "runtime unavailable")]
    assert results[0]["error"] == replay_user.NO_RULE_WITHOUT_SYSTEMD
    assert "absent-user" not in results[0]["error"]
    assert replay_user.current() is None


def test_the_rule_reason_says_when_it_can_never_load_here(tmp_path, fresh, monkeypatch):
    """Without systemd as the machine's init the rule can never be loaded there, and the reason
    says so and where the features replay; with systemd it stays the reason that names the
    unit hive/replay-host.sh loads at boot."""
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "network_rule_loaded", lambda: False)
    monkeypatch.setattr(replay_user, "SYSTEMD_RUN_DIR", tmp_path / "no-systemd")
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.precheck()
    reason = exc.value.reason
    assert reason == replay_user.NO_RULE_WITHOUT_SYSTEMD
    assert "not started by systemd" in reason and "EC2 Hive" in reason
    assert replay_user.NETWORK_RULE_UNIT in reason and "next update" not in reason
    monkeypatch.setattr(replay_user, "SYSTEMD_RUN_DIR", tmp_path)
    with pytest.raises(replay_user.Unavailable) as exc:
        replay_user.resolve()
    assert exc.value.reason == replay_user.NO_NETWORK_RULE
    # a machine that does not need the replay user passes the precheck, remembering nothing
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: False)
    assert replay_user.precheck() is None and replay_user.current() is None
    # resolve takes the facts precheck found in the same replay instead of working them out again
    def asked_again():
        raise AssertionError("resolve worked out the fixed facts precheck had just found")
    monkeypatch.setattr(replay_user, "needs_replay_user", asked_again)
    assert replay_user.resolve(facts=None) is None and replay_user.current() is None


def test_a_replay_works_out_the_fixed_facts_once(tmp_path, fresh, monkeypatch):
    """replay() hands precheck's facts to resolve: one replay asks the machine once (on a
    desktop, needs_replay_user may end in two 0.5 s metadata connects), and nothing is kept
    for the next replay."""
    from core.feature_map import replay as replay_mod
    from core.feature_map.runtime import RuntimeUnavailable
    from tests.feature_map_fixtures import make_repo as make_web_repo
    asked = []
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: asked.append(1) or False)
    resolved = []
    real_resolve = replay_user.resolve

    def resolve(*a, **k):
        resolved.append(k.get("facts", "unset"))
        return real_resolve(*a, **k)
    monkeypatch.setattr(replay_user, "resolve", resolve)

    def stop_after_resolve(*_a, **_k):     # the sandbox: not needed past the boundary
        raise RuntimeUnavailable("stop here")
    monkeypatch.setattr(replay_mod, "ensure", lambda *a, **k: SimpleNamespace(
        node=tmp_path / "node", playwright_cli=tmp_path / "cli.js", browsers=tmp_path))
    monkeypatch.setattr(replay_mod, "headless_shell", lambda rt: None)
    monkeypatch.setattr(replay_mod, "Sandbox", stop_after_resolve)
    root = make_web_repo(tmp_path / "r", specs={"title.spec.ts": WEB_SPEC}, features=WEB_FEATURE)
    fmap = files.load_folder(root / ".swarmai/features")
    with pytest.raises(RuntimeUnavailable):
        replay(fmap, root, Selection(list(fmap.features)))
    assert asked == [1] and resolved == [None], (asked, resolved)
    with pytest.raises(RuntimeUnavailable):
        replay(fmap, root, Selection(list(fmap.features)))
    assert asked == [1, 1], "a 'not needed' answer was kept for the next replay"
