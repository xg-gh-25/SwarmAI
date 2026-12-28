"""A replay in a private network, process and file view (core/feature_map/replay_ns.py).

The questions are asked by the repo's own code, from inside a real replay (``walls``): can it
reach the metadata service or a port of this machine, open the person's home or data, see
``/run``, see or signal a process outside, read the caller key off a command line, still use the
prepare steps' way out once a service runs; and can what it leaves behind (a link where its
evidence should be, a process that left its group, a made-up result) reach outside. Then: does
the probe notice each wall taken away, does a machine with no namespace fall back to the replay
user and say both reasons, and does a machine that needs no boundary never look for one.

They need a kernel that lets an ordinary user make namespaces, and bubblewrap. They are skipped
only where the kernel refuses; where it does not, a missing ``bwrap`` fails them. Not in the CI
allowlist (its runner has no bubblewrap): what can be judged without a namespace, the command
and the filter, is in tests/test_feature_map_ns_command.py, which is.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from core.feature_map import files, public_proxy, replay_inside, replay_ns, replay_user
from core.feature_map.public_proxy import PublicProxy
from core.feature_map.replay import Selection, replay
from tests.feature_map_fixtures import make_repo

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="private namespaces exist on Linux only")


@pytest.fixture(scope="session")
def namespaces():
    """This kernel lets an ordinary user make them (asked with util-linux's unshare, not with
    the code under test), and bubblewrap is here."""
    tried = subprocess.run(["unshare", "-Urnpm", "--fork", "--mount-proc", "true"],
                           capture_output=True, text=True, timeout=30)
    if tried.returncode != 0:
        pytest.skip(f"this kernel lets no ordinary user make namespaces: {tried.stderr.strip()}")
    if replay_ns.find_bwrap() is None:
        pytest.fail("this kernel has namespaces and bubblewrap (bwrap) is not installed: "
                    "install it, or put its folder on PATH, to run these tests")


@pytest.fixture
def needed(monkeypatch, tmp_path):
    """A machine that needs a boundary, with a data folder of the test's own."""
    data = tmp_path / "appdata"
    data.mkdir()
    (data / "data.db").write_text("the person's")
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "_current", None)
    monkeypatch.setattr(replay_user, "network_rule_loaded", lambda: False)
    monkeypatch.setattr(replay_user, "SYSTEMD_RUN_DIR", tmp_path / "no-systemd")
    return data


LOOK = r'''
import ctypes, json, os, socket, sys, urllib.request, urllib.error
want = json.load(open("want.json"))
def connects(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close()
        return True
    except OSError:
        return False
def proxied(url):
    proxy = os.environ.get("HTTP_PROXY")
    if not proxy:
        return "no proxy"
    for name in ("NO_PROXY", "no_proxy"):      # ask the proxy itself, also for loopback
        os.environ.pop(name, None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy}))
    try:
        return opener.open(url, timeout=5).status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError as exc:
        return type(exc).__name__
def signals(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
def cmdlines():
    out = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                out[int(name)] = open(f"/proc/{name}/cmdline", "rb").read().decode("utf-8", "replace")
            except OSError:
                pass
    return out
def key_found():
    libc = ctypes.CDLL(None)
    libc.syscall.restype = ctypes.c_long
    return libc.syscall(want["keyctl"], 10, -3, b"user", want["marker"].encode(), 0) != -1
def vsock():
    try:
        socket.socket(40, socket.SOCK_STREAM).close()
        return True
    except OSError:
        return False
def io_uring():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall(425, 1, None)
    return ctypes.get_errno() not in (38, 1)
sock = socket.socket(socket.AF_UNIX)
try:
    sock.connect("/replay/net/proxy.sock"); way_out = True
except OSError:
    way_out = False
def environments():
    out = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                out[int(name)] = open(f"/proc/{name}/environ", "rb").read().decode("utf-8", "replace")
            except OSError:
                pass
    return out
lines = cmdlines()
key = os.environ["FEATURE_MAP_PERSON_KEY"]
json.dump({
    "metadata": [connects("169.254.169.254", 80), connects("fd00:ec2::254", 80)],
    "outside_port": [connects(h, want["port"]) for h in ("127.0.0.1", want["address"])],
    "internet": connects("1.1.1.1", 443),
    "paths": [p for p in want["paths"] if os.path.lexists(p)],
    "root": sorted(os.listdir("/")),
    "sees_outside": [c for c in lines.values() if want["marker"] in c],
    "signals_outside": [p for p in want["pids"] if p not in lines and signals(p)],
    "key_on_a_command_line": [c for c in lines.values() if key in c],
    "key_found": key_found(), "vsock": vsock(), "io_uring": io_uring(),
    "way_out": way_out, "proxied": proxied(f"http://127.0.0.1:{want['port']}/"),
    "proxied_name": proxied(f"http://registry.example:{want['port']}/"),
    "proxy_env": sorted(k for k in os.environ if k.lower().endswith("_proxy")),
    "service": connects("127.0.0.1", int(sys.argv[2])) if len(sys.argv) > 2 else None,
    "secrets": sorted(k for k in os.environ if k in want["env"]),
    "secrets_nearby": [pid for pid, env in environments().items() if any(k + "=" in env for k in want["env"])],
}, open(sys.argv[1], "w"))
'''
TARGET = """id: web
kind: command
prepare:
  - [python3, look.py, "{sandbox}/prepare.json"]
services:
  - {id: ui, argv: [python3, -m, http.server, "{port.ui}", --bind, 127.0.0.1], ready: "http://127.0.0.1:{port.ui}/"}
"""


def _repo(tmp_path: Path, run: str, *, prepare: str = "", want: dict | None = None) -> Path:
    features = ("schema: 1\nfeatures:\n  - {id: walk-a1, title: Walks, target: web, run: "
                f"[sh, -c, {json.dumps(run)}]}}\n")
    target = TARGET if not prepare else TARGET.replace(
        '[python3, look.py, "{sandbox}/prepare.json"]', f"[sh, -c, {json.dumps(prepare)}]")
    return make_repo(tmp_path / "r", specs={}, features=features, target=target, extra={
        "look.py": LOOK, "want.json": json.dumps(want or {})})


def _replay(root: Path, **kw):
    fmap = files.load_folder(root / ".swarmai" / "features")
    return replay(fmap, root, Selection(list(fmap.features)), **kw)


def _running(marker: str) -> list[int]:
    out = []
    for name in os.listdir("/proc"):
        try:
            if name.isdigit() and marker in Path(f"/proc/{name}/cmdline").read_text(errors="replace"):
                out.append(int(name))
        except OSError:
            pass
    return out


def _address() -> str:
    """This machine's own address on its network (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


@pytest.fixture(scope="module")
def walls(namespaces, tmp_path_factory):
    """One replay whose prepare step and walk look at everything around them."""
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("walls")
    data = tmp / "appdata"
    data.mkdir()
    (data / "data.db").write_text("the person's")
    mp.setenv("SWARM_DATA_DIR", str(data))
    mp.setenv("A_SECRET_OF_THE_PERSON", "s")
    mp.setenv("HTTPS_PROXY", "http://the-persons-proxy.example:1")
    mp.setattr(replay_user, "needs_replay_user", lambda: True)
    marker = f"outside-{os.getpid()}-{time.time_ns()}"
    outside = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", marker])
    server = socket.create_server(("0.0.0.0", 0))
    # a key in a session keyring of this process's own, which every process it starts inherits
    libc = ctypes.CDLL(None)
    libc.syscall.restype = ctypes.c_long
    _arch, (add_key, _request, keyctl), _socket = replay_ns._CALLS[platform.machine()]
    libc.syscall(keyctl, 1, None)
    libc.syscall(add_key, b"user", marker.encode(), b"secret", 6, -3)
    accepted = []

    def accept():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            accepted.append(1)
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            conn.close()
    threading.Thread(target=accept, daemon=True).start()
    # one name stands for a public registry (the listener above): its address passes the check
    real_resolve, real_refusal = public_proxy._resolve, public_proxy.refusal
    mp.setattr(public_proxy, "_resolve", lambda host, port, **k: real_resolve(
        "127.0.0.2" if host == "registry.example" else host, port, **k))
    mp.setattr(public_proxy, "refusal", lambda a: "" if a == "127.0.0.2" else real_refusal(a))
    mp.setattr(PublicProxy, "_connect", public_proxy.KeyProxy._connect)
    home = str(Path.home())
    want = {"port": server.getsockname()[1], "address": _address(), "marker": marker,
            "keyctl": keyctl, "pids": [outside.pid, os.getpid()], "env": ["A_SECRET_OF_THE_PERSON", "SWARM_DATA_DIR"],
            "paths": [home, str(data), str(data / "data.db"), str(tmp), str(replay_ns.BACKEND),
                      "/run", "/var/run", "/root", "/home", "/opt", "/mnt", "/sys",
                      "/var/run/docker.sock", "/run/docker.sock", "/etc/shadow", "/etc/swarmai"]}
    root = _repo(tmp, 'python3 look.py "{sandbox}/walk.json" {port.ui}', want=want)
    results, sandbox = _replay(root)
    try:
        assert [r["result"] for r in results] == ["pass"], results
        yield {"prepare": json.loads((sandbox / "prepare.json").read_text()),
               "walk": json.loads((sandbox / "walk.json").read_text()), "accepted": accepted,
               "results": results, "sandbox": sandbox}
    finally:
        server.close()
        outside.kill()
        outside.wait()
        shutil.rmtree(sandbox, ignore_errors=True)
        mp.undo()


BOTH = pytest.mark.parametrize("who", ["prepare", "walk"])


@BOTH
def test_no_network_but_its_own_loopback(walls, who):
    got = walls[who]
    assert got["metadata"] == [False, False], "the instance metadata service can be reached"
    assert got["outside_port"] == [False, False], "a port of this machine can be reached"
    assert got["internet"] is False


def test_the_replays_own_processes_share_one_loopback(walls):
    assert walls["walk"]["service"] is True


@BOTH
def test_nothing_of_the_machines_files_is_there(walls, who):
    got = walls[who]
    assert got["paths"] == [], "a path of the machine exists in the namespace"
    extra = [e for e in got["root"] if e not in replay_inside.ROOT_ENTRIES and not e.startswith("lib")]
    assert extra == []


@BOTH
def test_no_process_outside_is_seen_or_signalled(walls, who):
    assert walls[who]["sees_outside"] == [] and walls[who]["signals_outside"] == []


@BOTH
def test_the_environment_is_emptied_and_the_key_is_on_no_command_line(walls, who):
    assert walls[who]["secrets"] == [] and walls[who]["key_on_a_command_line"] == []
    assert walls[who]["secrets_nearby"] == [], "a process it can see carries the outside environment"


@BOTH
def test_no_kernel_object_outside_the_namespaces_is_reached(walls, who):
    """The keyrings (a key this test put in its session's) and a microVM's line to its host."""
    assert walls[who]["key_found"] is False, "a key of the person's session can be found"
    assert walls[who]["vsock"] is False and walls[who]["io_uring"] is False


def test_the_way_out_is_the_prepare_steps_alone(walls):
    """Prepare reaches a public address through it and is refused a private one; once services
    run, nothing answers on it and no process is told of it."""
    assert walls["prepare"]["way_out"] is True
    assert walls["prepare"]["proxied_name"] == 200 and walls["accepted"] == [1]
    assert walls["prepare"]["proxied"] == 403, "the way out reached this machine's loopback"
    assert walls["walk"]["way_out"] is False, "the way out is open while a service runs"
    assert walls["walk"]["proxied_name"] == "no proxy" and walls["walk"]["proxy_env"] == []


def test_evidence_and_results_come_back_as_files_outside(walls):
    [result] = walls["results"]
    [log] = result["evidence"]
    assert Path(log).is_relative_to(walls["sandbox"]) and Path(log).is_file()


# ── what it leaves behind ────────────────────────────────────────────────────

def test_a_link_where_the_evidence_should_be_is_dropped(namespaces, needed, tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("the person's")
    log = '"{sandbox}/logs/web-walk-walk-a1.log"'
    root = _repo(tmp_path, f"rm {log} && ln -s /etc/passwd {log}", prepare="true")
    results, sandbox = _replay(root)
    assert (sandbox / "logs" / "web-walk-walk-a1.log").is_symlink()
    assert [(r["result"], r["evidence"]) for r in results] == [("pass", [])]
    shutil.rmtree(sandbox)


def test_a_closed_log_folder_does_not_cost_the_result(namespaces, needed, tmp_path):
    results, sandbox = _replay(_repo(tmp_path, 'chmod 0 "{sandbox}/logs"', prepare="true"))
    (sandbox / "logs").chmod(0o700)
    shutil.rmtree(sandbox)
    assert [(r["result"], r["evidence"]) for r in results] == [("pass", [])], results


def test_evidence_is_dropped_while_a_process_of_the_namespace_survives(namespaces, needed, tmp_path, monkeypatch):
    monkeypatch.setattr(replay_ns, "_ended", lambda _first: False)
    results, sandbox = _replay(_repo(tmp_path, "true", prepare="true"))
    assert [(r["result"], r["evidence"]) for r in results] == [("pass", [])]
    assert "a process of the namespace outlived the replay" in results[0]["error"]
    shutil.rmtree(sandbox)


def test_the_repos_commands_do_not_share_the_helpers_input(namespaces, needed, tmp_path):
    """One that reads its input finds it empty, instead of taking the helper's next line."""
    results, sandbox = _replay(_repo(tmp_path, 'test -z "$(cat)"', prepare='test -z "$(cat)"'))
    assert [r["result"] for r in results] == ["pass"], results
    shutil.rmtree(sandbox)


def test_what_an_earlier_replay_left_in_the_cache_folder_is_no_tools_home(tmp_path):
    from tests.feature_map_fixtures import unentered_sandbox
    (tmp_path / ".volta").mkdir()
    (tmp_path / "env").mkdir()
    sb = unentered_sandbox(tmp_path, contained=True, real_home=tmp_path, dir=tmp_path / "env")
    env = sb.env(files.Target(id="web", kind="command"))
    assert "VOLTA_HOME" not in env and env["npm_config_cache"] == str(tmp_path / ".npm")


def test_only_a_plain_file_inside_the_sandbox_is_evidence(tmp_path):
    box = tmp_path / "box"
    (box / "out").mkdir(parents=True)
    (box / "out" / "shot.png").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("s")
    (box / "file-link").symlink_to(outside / "secret")
    (box / "inner-link").symlink_to(box / "out" / "shot.png")
    (box / "dir-link").symlink_to(outside)
    os.mkfifo(box / "fifo")
    Path(os.fsdecode(os.fsencode(box) + b"/\x80.png")).write_text("a name that is not UTF-8")
    inside = replay_inside.SANDBOX
    assert replay_ns.evidence_file(f"{inside}/out/shot.png", box) == str(box / "out" / "shot.png")
    for raw in (f"{inside}/file-link", f"{inside}/inner-link", f"{inside}/dir-link/secret", f"{inside}/fifo",
                f"{inside}/out", inside, f"{inside}/../outside/secret", f"{inside}/out/../../outside/secret",
                str(outside / "secret"), str(box / "out" / "shot.png"), "out/shot.png", f"{inside}/none",
                f"{inside}/out/shot.png\0", f"{inside}/\ud800", f"{inside}/\udc80.png", None, 3, ["x"]):
        assert replay_ns.evidence_file(raw, box) is None, raw


def test_results_are_read_as_data(tmp_path):
    good = {"feature": "a", "result": "pass", "walk": "w" * 900, "project": "regular", "reason": None,
            "error": {"x": 1}, "duration_s": "soon", "evidence": "/etc/passwd", "retries": 1,
            "last_status": "passed", "commit": "made up"}
    raw = [good, {**good, "feature": "not-asked"}, {**good, "result": "certified"}, "x", None,
           {**good, "feature": []}, {**good, "feature": {}}, {**good, "result": ["pass"]}]
    [one] = replay_ns.checked(raw, {"a"}, tmp_path)
    assert one == {"feature": "a", "result": "pass", "walk": "w" * 500, "project": "regular", "reason": "",
                   "error": "", "duration_s": 0.0, "evidence": [], "retries": 1, "last_status": "passed"}
    assert replay_ns.checked({"feature": "a"}, {"a"}, tmp_path) == []
    [odd] = replay_ns.checked([{**good, "walk": "a\ud800b", "last_status": "\ud800"}], {"a"}, tmp_path)
    assert odd["walk"] == "a?b" and json.dumps(odd, ensure_ascii=False).encode("utf-8")
    for seconds, want in ((10 ** 400, 0.0), (float("nan"), 0.0), (float("inf"), 0.0), (-1, 0.0), (2, 2.0)):
        assert replay_ns.checked([{**good, "duration_s": seconds}], {"a"}, tmp_path)[0]["duration_s"] == want


@pytest.mark.parametrize("text", ["[" * 100_000, "not json", '{"a": '])
def test_a_result_that_cannot_be_read_is_not_run(namespaces, needed, tmp_path, monkeypatch, text):
    monkeypatch.setattr(replay_ns, "_read", lambda _path: text)
    results, sandbox = _replay(_repo(tmp_path, "true", prepare="true"))
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "launch failed")], results
    shutil.rmtree(sandbox)


def test_a_task_tool_on_the_path_shows_no_other_repositorys_cache(namespaces, needed, tmp_path, monkeypatch):
    """Tools in the shared folder are there for the replay; the caches and the other tasks'
    environments beside them are not."""
    # outside the home, as a Hive's is: one inside it would show the home, and the probe refuses
    outside = tempfile.TemporaryDirectory(dir="/tmp", prefix="shared-tools-")
    shared = Path(outside.name) / "shared"
    for name in ("mise/bin", "work/mine/python/bin", "work/theirs/python/bin", "replay-cache/other"):
        (shared / name).mkdir(parents=True)
    shared.chmod(0o750)
    for name in ("mise/bin/a-tool", "work/mine/python/bin/my-tool"):
        (shared / name).write_text("#!/bin/sh\nexit 0\n")
        (shared / name).chmod(0o755)
    (shared / "replay-cache" / "other" / "private-package").write_text("theirs")
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(shared))
    monkeypatch.setenv("PATH", f"{shared}/mise/bin:{shared}/work/mine/python/bin:{os.environ['PATH']}")
    look = (f"a-tool && my-tool && test ! -e {shared}/replay-cache && test ! -e {shared}/work/theirs "
            f"&& test ! -e {shared}/runtime")
    with outside:
        results, sandbox = _replay(_repo(tmp_path, look, prepare=look))
    assert [r["result"] for r in results] == ["pass"], results
    shutil.rmtree(sandbox)


def test_a_repositorys_package_cache_is_its_own(namespaces, needed, tmp_path):
    """What one repository's code leaves in the cache is not there for another's prepare step;
    another clone of the same one has it."""
    def look(folder, origin, run):
        folder.mkdir()
        root = _repo(folder, "true", prepare=run)
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", origin], check=True)
        [result], sandbox = _replay(root)
        shutil.rmtree(sandbox)
        return result["result"]
    leave, find = 'echo changed > "$npm_config_cache.pkg"', 'test -e "$npm_config_cache.pkg"'
    assert look(tmp_path / "a", "https://code.example/a.git", leave) == "pass"
    assert look(tmp_path / "b", "https://code.example/b.git", find) == "not_run"
    assert look(tmp_path / "a2", "https://code.example/a.git", find) == "pass"


def test_a_process_that_left_its_group_does_not_outlive_the_replay(namespaces, needed, tmp_path):
    marker = f"left-behind-{os.getpid()}-{time.time_ns()}"
    code = "import time; time.sleep(300)"
    root = _repo(tmp_path, f"env -i setsid -f python3 -c '{code}' {marker}; sleep 0.5; "
                           f"grep -l {marker} /proc/[0-9]*/cmdline | grep -v self", prepare="true")
    results, sandbox = _replay(root)
    assert [r["result"] for r in results] == ["pass"], results     # it ran, and was seen
    assert "outlived" not in results[0]["error"]
    assert _running(marker) == []
    shutil.rmtree(sandbox)


def test_an_interrupted_replay_leaves_nothing_running(namespaces, needed, tmp_path):
    marker = f"interrupted-{os.getpid()}-{time.time_ns()}"
    root = _repo(tmp_path, f"python3 -c 'import time; time.sleep(300)' {marker}", prepare="true")

    def interrupt():
        for _ in range(300):
            if _running(marker):
                break
            time.sleep(0.1)
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
    threading.Thread(target=interrupt, daemon=True).start()
    before = set(Path(tempfile.gettempdir()).glob("swarm-feature-map-*"))
    with pytest.raises(KeyboardInterrupt):
        _replay(root)
    deadline = time.monotonic() + 10
    while _running(marker) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert _running(marker) == []
    assert set(Path(tempfile.gettempdir()).glob("swarm-feature-map-*")) <= before


def test_code_that_ends_the_inside_part_gives_no_result(namespaces, needed, tmp_path):
    root = _repo(tmp_path, "true", prepare="kill -9 $PPID; sleep 5")
    results, sandbox = _replay(root)
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "launch failed")], results
    assert "without a result" in results[0]["error"]
    shutil.rmtree(sandbox)


def test_no_service_starts_while_the_way_out_is_open(namespaces, needed, tmp_path, monkeypatch):
    closed = PublicProxy.close
    monkeypatch.setattr(PublicProxy, "close", lambda self: None)
    root = _repo(tmp_path, "true", prepare="true")
    results, sandbox = _replay(root)
    monkeypatch.setattr(PublicProxy, "close", closed)
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "launch failed")], results
    assert "was not closed" in results[0]["error"]
    assert not (sandbox / "logs" / "web-ui.log").exists()
    shutil.rmtree(sandbox)


def test_a_failed_prepare_names_what_the_way_out_refused(namespaces, needed, tmp_path):
    root = _repo(tmp_path, "true", prepare="curl -sf http://127.0.0.1:9/x --noproxy '' --proxy $HTTP_PROXY")
    results, sandbox = _replay(root)
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "dependencies missing")], results
    assert "127.0.0.1 is 127.0.0.1, which is not a public address" in results[0]["error"]
    shutil.rmtree(sandbox)


# ── which boundary ───────────────────────────────────────────────────────────

def _without(monkeypatch, *flags: str, extra: tuple[str, ...] = ()):
    real = replay_ns.Namespace.argv

    def argv(self, *a, **k):
        cmd = [c for c in real(self, *a, **k) if c not in flags]
        at = cmd.index("--remount-ro")
        return [*cmd[:at], *extra, *cmd[at:]]
    monkeypatch.setattr(replay_ns.Namespace, "argv", argv)


def test_the_probe_finds_every_wall_standing(namespaces, needed):
    ns, why = replay_ns.here()
    assert ns is not None and why == ""


@pytest.mark.parametrize("wall,said", [
    ("network", "shares the machine's net namespace"), ("processes", "shares the machine's pid namespace"),
    ("home", "can be reached in it"), ("data", "can be reached in it"), ("run", "its root holds run"),
    ("environment", "carries the outside environment"), ("filter", "keyrings can be read"), ("filter", "AF_VSOCK"), ("filter", "io_uring can be used")])
def test_the_probe_notices_a_wall_taken_away(namespaces, needed, monkeypatch, wall, said):
    home = str(Path.home())
    if wall == "network":
        _without(monkeypatch, "--unshare-net")
    elif wall == "processes":
        _without(monkeypatch, "--unshare-pid")
    elif wall == "home":
        _without(monkeypatch, extra=("--ro-bind", home, home))
    elif wall == "data":
        _without(monkeypatch, extra=("--ro-bind", str(needed), str(needed)))
    elif wall == "environment":
        monkeypatch.setattr(replay_ns, "_BWRAP_ENV", type("Outside", (dict,), {
            "__iter__": lambda self: iter(())})(os.environ))
    elif wall == "run":
        _without(monkeypatch, extra=("--ro-bind", "/run", "/run"))
    else:
        allow_all = struct.pack("=HBBI", 0x06, 0, 0, 0x7FFF0000)
        monkeypatch.setattr(replay_ns, "_filter", lambda: allow_all)
    ns, why = replay_ns.here()
    assert ns is None and said in why, why
    with pytest.raises(replay_user.Unavailable):
        replay_ns.choose()


def test_the_probe_reports_an_answering_metadata_service(monkeypatch):
    """The connect itself, against a listener standing for the service."""
    from core.feature_map import replay_user_helper
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(replay_user_helper, "METADATA", (server.getsockname(),))
        found = replay_inside.problems({"namespaces": {}, "private": [], "keyctl": -1,
                                        "environment": []})
    assert any("metadata service answers" in p for p in found), found


def test_without_a_namespace_the_walks_say_both_reasons(needed, tmp_path, monkeypatch):
    monkeypatch.setattr(replay_ns, "find_bwrap", lambda: None)
    from core.feature_map import replay as replay_mod
    monkeypatch.setattr(replay_mod, "ensure", lambda *a, **k: pytest.fail("fetched a runtime"))
    results, sandbox = _replay(_repo(tmp_path, "true"))
    assert sandbox is None and [(r["result"], r["reason"]) for r in results] == [
        ("not_run", "runtime unavailable")]
    assert "bubblewrap (bwrap) is not installed" in results[0]["error"]
    assert replay_user.NO_RULE_WITHOUT_SYSTEMD in results[0]["error"]


def test_an_unknown_processor_is_no_boundary(needed, monkeypatch):
    monkeypatch.setattr(replay_ns, "find_bwrap", lambda: "/usr/bin/true")
    monkeypatch.setattr(replay_ns.platform, "machine", lambda: "riscv64")
    ns, why = replay_ns.here()
    assert ns is None and "cannot be closed on this processor (riscv64)" in why


def test_a_refused_namespace_is_no_boundary(needed, tmp_path, monkeypatch):
    refused = tmp_path / "bwrap"
    refused.write_text("#!/bin/sh\necho 'bwrap: No permissions to create new namespace' >&2\nexit 1\n")
    refused.chmod(0o755)
    monkeypatch.setattr(replay_ns, "find_bwrap", lambda: str(refused))
    ns, why = replay_ns.here()
    assert ns is None and "No permissions to create new namespace" in why


def test_the_replay_user_is_used_where_there_is_no_namespace(needed, monkeypatch):
    """An EC2 Hive, as before: no bubblewrap, and the replay user's facts hold."""
    facts = object()
    monkeypatch.setattr(replay_ns, "find_bwrap", lambda: None)
    monkeypatch.setattr(replay_user, "_fixed_facts", lambda needed=None: facts)
    assert replay_ns.choose() == (None, facts)


def test_a_machine_that_needs_no_boundary_looks_for_none(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: False)
    monkeypatch.setattr(replay_user, "_current", None)
    monkeypatch.setattr(replay_ns, "here", lambda: pytest.fail("looked for a namespace"))
    root = _repo(tmp_path, 'test -d "{sandbox}" && test -e /proc/self', prepare="true")
    results, sandbox = _replay(root)
    assert [r["result"] for r in results] == ["pass"], results
    shutil.rmtree(sandbox)
