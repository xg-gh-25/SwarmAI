"""The AgentCore supervisor, its image and its release job (design
docs/design/2026-11-20-swarm-out-multi-carrier.md §6.3, §6.5).

- a start whose bridge/<sid>/started already exists writes state.json "replaced" and starts
  no backend (a task never runs twice on a replaced microVM);
- a first start writes the marker with IfNoneMatch, hashes the password in the backend venv
  (stdin, never argv), starts uvicorn with the carrier env, and never puts the password in
  that env; a second start answers "already running";
- /ping is HealthyBusy during a start and while the backend says busy (or does not answer),
  Healthy otherwise; time_of_last_update moves only when the status changes;
- the Dockerfile exposes 8080 and 8081, the backend binds 0.0.0.0:8081, build_image.sh
  builds linux/arm64 with docker or finch, and the release job is skipped without its settings.

The supervisor is imported by path (it ships in hive/, not in the backend package); every
subprocess and HTTP call is faked.
"""
from __future__ import annotations

import importlib.util
import json
import os
import secrets
import subprocess
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
AC = REPO / "hive" / "agentcore"
PLAINTEXT = secrets.token_urlsafe(12)  # the run credential a Host would send


@pytest.fixture
def sup(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("agentcore_supervisor_under_test", AC / "supervisor.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(mod, "BACKEND_LOG", str(tmp_path / "logs" / "backend.log"))
    # the module's own clock, so a test can move it without touching the process's
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=time.time, sleep=lambda s: None))
    yield mod
    mod._FOLLOW_STOP.set()          # a backend log follower a start began ends with its test


class FakeS3:
    """subprocess.run for the venv helpers: an S3 put (honouring IfNoneMatch) and bcrypt."""

    def __init__(self, existing=()):
        self.objects = {k: b"{}" for k in existing}
        self.calls = []

    def __call__(self, argv, input=None, **kw):
        self.calls.append((argv, input))
        script = argv[2]
        if "bcrypt" in script and "put_object" not in script:
            return subprocess.CompletedProcess(argv, 0, b"$2b$14$fakehashfakehashfakehash\n", b"")
        bucket, key, conditional = argv[3], argv[4], argv[5] == "1"
        if conditional and key in self.objects:
            return subprocess.CompletedProcess(argv, 3, b"", b"")
        self.objects[key] = input
        return subprocess.CompletedProcess(argv, 0, b"", b"")


class FakeProc:
    def __init__(self, argv, **kw):
        self.argv, self.kw = argv, kw
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def wait(self, timeout=None):
        return self.code

    def kill(self):
        self.code = -9


class Popens(list):
    def __call__(self, argv, **kw):
        p = FakeProc(argv, **kw)
        self.append(p)
        return p


def _healthy(url, headers=None, timeout=3.0):
    if url.endswith("/health"):
        return 200, {"status": "ok"}
    if url.endswith("/api/hive/busy"):
        return 200, {"busy": False}
    raise AssertionError(url)


START = {"action": "start", "sid": "so-run-1234567890abcdef-round-0001", "bucket": "swarmai-hive-bucket",
         "hive_user": "admin", "hive_password": PLAINTEXT}
#: the session the platform names on every request it forwards (X-Amzn-...-Session-Id)
SID = START["sid"]


def test_second_start_refused(sup, monkeypatch):
    s3 = FakeS3(existing=[f"bridge/{START['sid']}/started"])
    popens = Popens()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    monkeypatch.setattr(sup.subprocess, "Popen", popens)
    monkeypatch.setattr(sup, "http_get_json", _healthy)

    out = sup.start(dict(START), platform_sid=SID)

    assert out == {"started": False, "why": "replaced", "state_written": True}
    assert json.loads(s3.objects[f"bridge/{START['sid']}/state.json"]) == {"state": "replaced"}
    assert popens == []                                   # backend not started
    assert s3.objects[f"bridge/{START['sid']}/started"] == b"{}"  # the marker is not rewritten
    assert sup.ping()["status"] == "Healthy"


def test_first_start_claims_the_session_and_starts_the_backend_once(sup, monkeypatch):
    s3 = FakeS3()
    popens = Popens()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    monkeypatch.setattr(sup.subprocess, "Popen", popens)
    monkeypatch.setattr(sup, "http_get_json", _healthy)

    out = sup.start(dict(START), platform_sid=SID)

    assert out["started"] is True and isinstance(out["backend_ready_s"], float)
    put = next(c for c in s3.calls if c[0][4:5] == [f"bridge/{START['sid']}/started"])
    assert put[0][5] == "1"  # IfNoneMatch
    hashed = next(c for c in s3.calls if "bcrypt" in c[0][2])
    assert hashed[1] == PLAINTEXT.encode() and PLAINTEXT not in " ".join(hashed[0])  # stdin only
    assert len(popens) == 1
    proc = popens[0]
    assert proc.argv == sup.backend_command()
    env = proc.kw["env"]
    for k, v in {"HOME": "/home/swarm", "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "agentcore",
                 "SWARMAI_AC_SID": START["sid"], "SWARMAI_AC_BUCKET": START["bucket"],
                 "HIVE_USER": "admin", "HIVE_PASS_HASH": "$2b$14$fakehashfakehashfakehash",
                 "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                 "SWARM_RESUME_VIA_QUERY": "true"}.items():
        assert env[k] == v, k
    assert PLAINTEXT not in json.dumps(env)

    again = sup.start(dict(START), platform_sid=SID)
    assert again["started"] is False and again["why"] == "already running"
    assert len(popens) == 1 and len([c for c in s3.calls if c[0][5:6] == ["1"]]) == 1


def test_a_failed_marker_write_starts_nothing(sup, monkeypatch):
    def run(argv, input=None, **kw):
        if "put_object" not in argv[2]:
            return subprocess.CompletedProcess(argv, 0, b"$2b$14$x\n", b"")
        return subprocess.CompletedProcess(argv, 1, b"", b"Traceback ...\nAccessDenied\n")
    popens = Popens()
    monkeypatch.setattr(sup.subprocess, "run", run)
    monkeypatch.setattr(sup.subprocess, "Popen", popens)

    out = sup.start(dict(START), platform_sid=SID)

    assert out["started"] is False and out["why"].endswith(": AccessDenied") and popens == []
    assert "Traceback" not in out["why"]
    assert sup.ping()["status"] == "Healthy"


def test_a_start_without_its_fields_is_refused(sup, monkeypatch):
    popens = Popens()
    monkeypatch.setattr(sup.subprocess, "Popen", popens)
    assert sup.start({"action": "start", "sid": "x"})["started"] is False
    assert sup.start(dict(START, sid="../other"))["started"] is False
    assert popens == []


@pytest.mark.parametrize("change,why", [
    ({"hive_user": "ad:min"}, "hive_user"),
    ({"hive_password": "x" * 73}, "72 bytes"),
    ({"bucket": "Not_A_Bucket"}, "valid name"),
])
def test_a_start_that_cannot_work_is_refused_before_anything_is_claimed(sup, monkeypatch, change, why):
    s3 = FakeS3()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    out = sup.start(dict(START, **change), platform_sid=SID)
    assert out["started"] is False and why in out["why"]
    assert s3.calls == []


def test_a_start_for_another_session_is_refused(sup, monkeypatch):
    s3 = FakeS3()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    out = sup.start(dict(START), platform_sid="so-another-session-000000000000000")
    assert out == {"started": False, "why": "sid is not this session's id"} and s3.calls == []


def test_a_hash_failure_leaves_the_session_unclaimed(sup, monkeypatch):
    s3 = FakeS3()
    broken = {"v": True}

    def run(argv, input=None, **kw):
        if broken["v"] and "put_object" not in argv[2]:
            return subprocess.CompletedProcess(argv, 1, b"", b"ValueError\n")
        return s3(argv, input=input, **kw)
    popens = Popens()
    monkeypatch.setattr(sup.subprocess, "run", run)
    monkeypatch.setattr(sup.subprocess, "Popen", popens)
    monkeypatch.setattr(sup, "http_get_json", _healthy)

    out = sup.start(dict(START), platform_sid=SID)
    assert out["started"] is False and "hashed" in out["why"]
    assert s3.objects == {} and popens == []
    broken["v"] = False
    assert sup.start(dict(START), platform_sid=SID)["started"] is True and len(popens) == 1


def test_a_backend_that_cannot_launch_is_reported_and_never_relaunched(sup, monkeypatch):
    monkeypatch.setattr(sup.subprocess, "run", FakeS3())

    def popen(argv, **kw):
        raise FileNotFoundError(argv[0])
    monkeypatch.setattr(sup.subprocess, "Popen", popen)

    out = sup.start(dict(START), platform_sid=SID)
    assert out == {"started": False, "why": "the backend could not be launched: FileNotFoundError"}
    again = sup.start(dict(START), platform_sid=SID)
    assert again["why"] == "already started" and again["report"] == out
    assert sup.ping()["status"] == "Healthy"


def test_the_backend_starts_with_a_private_umask(sup, monkeypatch):
    """The image has no systemd unit to carry UMask=0077 (hive/swarmai-hive.service): the
    supervisor starts the backend with that umask, and its log readable by the Hive user only,
    so the Hive's data and workspace are private whatever the home's mode."""
    seen = {}

    def popen(argv, **kw):
        seen.update(kw)
        return types.SimpleNamespace(pid=4242)
    monkeypatch.setattr(sup.subprocess, "Popen", popen)
    os.makedirs(sup.LOG_DIR, mode=0o755)
    os.chmod(sup.LOG_DIR, 0o755)
    with open(sup.BACKEND_LOG, "w") as fh:          # an earlier start's, from before the umask
        fh.write("old\n")
    os.chmod(sup.BACKEND_LOG, 0o644)
    sup._launch({})
    assert seen.get("umask") == 0o077
    assert os.stat(sup.BACKEND_LOG).st_mode & 0o077 == 0
    assert os.stat(sup.LOG_DIR).st_mode & 0o077 == 0


def test_ping_is_busy_during_a_start(sup, monkeypatch):
    release = threading.Event()
    in_start = threading.Event()
    monkeypatch.setattr(sup.subprocess, "run", FakeS3())
    monkeypatch.setattr(sup.subprocess, "Popen", Popens())

    def slow_health(url, headers=None, timeout=3.0):
        if url.endswith("/health"):
            in_start.set()
            if not release.wait(5):
                raise AssertionError("never released")
            return 200, {}
        return 200, {"busy": False}
    monkeypatch.setattr(sup, "http_get_json", slow_health)

    t = threading.Thread(target=sup.start, args=(dict(START), SID))
    t.start()
    try:
        assert in_start.wait(5)
        assert sup.ping()["status"] == "HealthyBusy"
    finally:
        release.set()
        t.join(5)
    assert sup.ping()["status"] == "Healthy"


def test_ping_follows_the_backends_busy_answer(sup, monkeypatch):
    sup.STATE["proc"] = FakeProc([])
    sup.STATE["auth"] = "Basic abc"
    answers = {"v": {"busy": True}}
    seen = []

    def get(url, headers=None, timeout=3.0):
        assert url == "http://127.0.0.1:8081/api/hive/busy"
        seen.append(headers)
        if isinstance(answers["v"], Exception):
            raise answers["v"]
        return 200, answers["v"]
    monkeypatch.setattr(sup, "http_get_json", get)

    assert sup.ping()["status"] == "HealthyBusy"
    assert seen[-1]["X-Swarm-Hive-Auth"] == "Basic abc"
    answers["v"] = {"busy": False}
    assert sup.ping()["status"] == "Healthy"
    answers["v"] = ConnectionRefusedError()     # started, not answering yet: busy
    assert sup.ping()["status"] == "HealthyBusy"
    answers["v"] = {"unexpected": 1}            # an answer that is not "not busy": busy
    assert sup.ping()["status"] == "HealthyBusy"
    err = lambda code: urllib.error.HTTPError("u", code, "x", {}, None)  # noqa: E731
    answers["v"] = err(503)                     # hive_auth busy checking: transient, busy
    assert sup.ping()["status"] == "HealthyBusy"
    answers["v"] = err(404)                     # the backend cannot say: never 8 h of busy
    assert sup.ping()["status"] == "Healthy"
    sup.STATE["proc"].code = 1                  # the backend exited: nothing more to produce
    assert sup.ping()["status"] == "Healthy"


def test_ping_is_healthy_before_any_start(sup, monkeypatch):
    def get(*a, **k):
        raise AssertionError("no backend to ask before a start")
    monkeypatch.setattr(sup, "http_get_json", get)
    assert sup.ping()["status"] == "Healthy"


def test_time_of_last_update_moves_only_with_the_status(sup, monkeypatch):
    clock = {"t": 1_000_000.0}
    sup.time.time = lambda: clock["t"]
    sup.STATE["changed"] = 999_000
    busy = {"v": False}
    monkeypatch.setattr(sup, "busy", lambda: busy["v"])

    first = sup.ping()
    clock["t"] += 30
    assert sup.ping() == first == {"status": "Healthy", "time_of_last_update": 999_000}
    busy["v"] = True
    clock["t"] += 30
    b1 = sup.ping()
    assert b1 == {"status": "HealthyBusy", "time_of_last_update": 1_000_060}
    clock["t"] += 30
    assert sup.ping() == b1
    busy["v"] = False
    clock["t"] += 30
    assert sup.ping() == {"status": "Healthy", "time_of_last_update": 1_000_120}


def test_the_http_contract(sup, monkeypatch):
    monkeypatch.setattr(sup, "busy", lambda: False)
    server = sup.serve("127.0.0.1", 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/ping", timeout=5) as r:
            body = json.loads(r.read())
        assert body["status"] == "Healthy" and isinstance(body["time_of_last_update"], int)
        req = urllib.request.Request(f"{base}/invocations", data=b'{"action": "probe"}', method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 400
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.putrequest("POST", "/invocations")
        conn.putheader("Content-Length", "-1")
        conn.endheaders()
        assert conn.getresponse().status == 400   # answered at once, not a read until EOF
        conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_the_supervisor_creates_no_aws_client_and_uses_only_the_standard_library():
    import ast
    import sys
    tree = ast.parse((AC / "supervisor.py").read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            mods.add(node.module.split(".")[0])
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)


def test_image_exposes_both_ports_and_the_backend_binds_all_interfaces(sup):
    text = (AC / "Dockerfile").read_text()
    lines = [ln.strip() for ln in text.splitlines()]
    assert "EXPOSE 8080 8081" in lines
    assert any(ln.startswith("FROM public.ecr.aws/amazonlinux/amazonlinux:2023") for ln in lines)
    for pkg in ("python3.12", "nodejs22", "git", "tar", "gzip", "shadow-utils", "procps-ng", "util-linux"):
        assert f" {pkg} " in text or f" {pkg}\n" in text, pkg
    assert "--strip-components=1 -C /opt/swarmai" in text and "ensure-node.sh" in text
    assert "hive/install-backend.sh install /opt/swarmai/backend" in text and "USER swarm" in lines
    assert '/opt/swarmai/hive/agentcore/supervisor.py"]' in text
    cmd = sup.backend_command()
    assert cmd[:4] == ["/opt/swarmai/backend/.venv/bin/python", "-m", "uvicorn", "main:app"]
    assert cmd[cmd.index("--host") + 1] == "0.0.0.0" and cmd[cmd.index("--port") + 1] == "8081"
    assert (sup.LISTEN_HOST, sup.LISTEN_PORT) == ("0.0.0.0", 8080)


def _fake_tool(bin_dir: Path, name: str, log: Path) -> None:
    p = bin_dir / name
    p.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
    p.chmod(0o755)


@pytest.mark.parametrize("tool", ["docker", "finch"])
def test_build_image_builds_arm64_and_pushes_only_the_version(tmp_path, tool):
    dist = tmp_path / "dist"
    dist.mkdir()
    name = "swarmai-hive-v9.9.9-linux-arm64.tar.gz"
    (dist / name).write_bytes(b"package")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    _fake_tool(bin_dir, tool, log)
    for t in ("bash", "mktemp", "cp", "rm", "dirname", "grep", "sha256sum", "shasum", "cat", "tee"):
        for d in ("/usr/bin", "/bin"):
            if os.path.exists(f"{d}/{t}"):
                os.symlink(f"{d}/{t}", bin_dir / t)
                break
    env = {"PATH": str(bin_dir), "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "v9.9.9", "--push", "public.ecr.aws/x/hive"],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    calls = [c for c in log.read_text().splitlines() if not c.startswith(f"{tool} pull ")]
    assert calls[0].startswith(f"{tool} build --platform linux/arm64 -f {AC}/Dockerfile")
    assert "-t public.ecr.aws/x/hive:9.9.9" in calls[0] and ":latest" not in calls[0]
    assert calls[1:] == [f"{tool} push public.ecr.aws/x/hive:9.9.9",        # no moving tag
                         f"{tool} rmi swarmai-hive-agentcore:9.9.9",
                         f"{tool} rmi public.ecr.aws/x/hive:9.9.9"]


@pytest.mark.parametrize("tool", ["docker", "finch"])
@pytest.mark.parametrize("pull_ok", [True, False])
def test_build_image_pulls_the_base_image_anonymously_first(tmp_path, tool, pull_ok):
    """A stale login the tool holds for the public registry makes it refuse the base image
    (403): the base image is pulled first with an empty registry configuration of its own,
    the build and push keep the tool's own one, and a failed anonymous pull does not stop the
    build."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "swarmai-hive-v9.9.9-linux-arm64.tar.gz").write_bytes(b"package")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    p = bin_dir / tool
    p.write_text(f'#!/bin/sh\necho "$1 config=${{DOCKER_CONFIG:-own}}" >> "{log}"\n'
                 f'if [ "$1" = pull ]; then cat "$DOCKER_CONFIG/config.json" >> "{log}"; '
                 f'{"exit 0" if pull_ok else "exit 1"}; fi\n')
    p.chmod(0o755)
    for t in ("bash", "mktemp", "cp", "rm", "dirname", "grep", "sha256sum", "shasum", "cat", "sed", "head", "tee"):
        for d in ("/usr/bin", "/bin"):
            if os.path.exists(f"{d}/{t}"):
                os.symlink(f"{d}/{t}", bin_dir / t)
                break
    env = {"PATH": str(bin_dir), "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9", "--push", "x.example/hive"],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    calls = log.read_text().splitlines()
    assert calls[0].startswith("pull config=/") and calls[1] == "{}"     # its own, empty
    assert calls[2:] == ["build config=own", "push config=own", "rmi config=own", "rmi config=own"]
    assert ("pulled anonymously" in r.stdout) is pull_ok
    assert ("anonymous pull" in r.stderr) is (not pull_ok)
    leftover = calls[0].split("config=", 1)[1]
    assert not os.path.exists(leftover)                                 # removed on exit


@pytest.mark.parametrize("tool", ["docker", "finch"])
@pytest.mark.parametrize("refused", [True, False])
def test_build_image_names_an_expired_login_to_the_base_registry(tmp_path, tool, refused):
    """finch's build ignores DOCKER_CONFIG (the anonymous pull above cannot help it), so a
    stale login it holds for the public base image's registry fails the build with 403. The
    script then says so, names the fix (``<tool> logout <host>``) and exits 3, which the
    Host retries soon; any other build failure stays exit 1."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "swarmai-hive-v9.9.9-linux-arm64.tar.gz").write_bytes(b"package")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    msg = ("#4 ERROR: unexpected status from HEAD request to https://public.ecr.aws/v2/amazonlinux/"
           "amazonlinux/manifests/2023: 403 Forbidden" if refused else "#9 ERROR: process did not complete")
    p = bin_dir / tool
    p.write_text(f'#!/bin/sh\nif [ "$1" = build ]; then echo "{msg}"; exit 1; fi\nexit 0\n')
    p.chmod(0o755)
    for t in ("bash", "mktemp", "cp", "rm", "dirname", "grep", "sha256sum", "shasum", "cat", "sed", "head", "tee"):
        for d in ("/usr/bin", "/bin"):
            if os.path.exists(f"{d}/{t}"):
                os.symlink(f"{d}/{t}", bin_dir / t)
                break
    env = {"PATH": str(bin_dir), "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9", "--push", "x.example/hive"],
                       env=env, capture_output=True, text=True, timeout=30)
    if refused:
        assert r.returncode == 3, (r.stdout, r.stderr)
        assert f"{tool} logout public.ecr.aws" in r.stderr and "expired" in r.stderr
    else:
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "logout" not in r.stderr


def _built_package(dist: Path, build_id: str) -> None:
    """A package carrying a BUILD.json with *build_id*, as hive/release.sh makes it."""
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = ('{\n  "id": "%s",\n  "version": "9.9.9"\n}\n' % build_id).encode()
        info = tarfile.TarInfo("swarmai-hive/BUILD.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    (dist / "swarmai-hive-v9.9.9-linux-arm64.tar.gz").write_bytes(buf.getvalue())


def _run_build_image(tmp_path, tool: str, fail: str = "", push: bool = True):
    """build_image.sh 9.9.9 against a fake *tool* that logs each call and fails the
    subcommand named in *fail*; returns (result, the calls other than the base pull)."""
    dist = tmp_path / "dist"
    dist.mkdir()
    _built_package(dist, "0123456789abcdef")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    p = bin_dir / tool
    p.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n'
                 f'[ "$1" = "{fail or "-"}" ] && exit 1\nexit 0\n')
    p.chmod(0o755)
    for t in ("bash", "mktemp", "cp", "rm", "dirname", "grep", "sha256sum", "shasum", "cat",
              "sed", "head", "tee", "tar", "gzip"):
        for d in ("/usr/bin", "/bin"):
            if os.path.exists(f"{d}/{t}"):
                os.symlink(f"{d}/{t}", bin_dir / t)
                break
    env = {"PATH": str(bin_dir), "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    args = ["bash", str(AC / "build_image.sh"), "9.9.9"] + (["--push", "x.example/hive"] if push else [])
    r = subprocess.run(args, env=env, capture_output=True, text=True, timeout=30)
    calls = [c for c in log.read_text().splitlines() if not c.startswith(f"{tool} pull ")]
    return r, calls


@pytest.mark.parametrize("tool", ["docker", "finch"])
def test_build_image_removes_the_three_tags_it_applied_after_the_push(tmp_path, tool):
    """Design docs/design/2026-12-16-host-disk-growth.md §2.2: a pushed build leaves no image
    on the machine (the Host reads the registry only); nothing is pruned."""
    r, calls = _run_build_image(tmp_path, tool)
    assert r.returncode == 0, r.stderr
    assert "-t x.example/hive:9.9.9-b0123456789abcdef" in calls[0]
    assert calls[1:] == [f"{tool} push x.example/hive:9.9.9",
                         f"{tool} push x.example/hive:9.9.9-b0123456789abcdef",
                         f"{tool} rmi swarmai-hive-agentcore:9.9.9",
                         f"{tool} rmi x.example/hive:9.9.9",
                         f"{tool} rmi x.example/hive:9.9.9-b0123456789abcdef"]
    assert not [c for c in calls if " prune" in c]


@pytest.mark.parametrize("tool", ["docker", "finch"])
def test_build_image_keeps_the_tags_when_the_push_fails(tmp_path, tool):
    r, calls = _run_build_image(tmp_path, tool, fail="push")
    assert r.returncode != 0
    assert not [c for c in calls if c.startswith(f"{tool} rmi ")]


@pytest.mark.parametrize("tool", ["docker", "finch"])
def test_build_image_succeeds_when_removing_a_tag_fails(tmp_path, tool):
    r, calls = _run_build_image(tmp_path, tool, fail="rmi")
    assert r.returncode == 0, r.stderr
    assert len([c for c in calls if c.startswith(f"{tool} rmi ")]) == 3       # each one tried
    assert r.stderr.count("removing the local tag") == 3
    assert not [c for c in calls if " prune" in c]


def test_build_image_without_push_keeps_its_local_image(tmp_path):
    r, calls = _run_build_image(tmp_path, "docker", push=False)
    assert r.returncode == 0, r.stderr
    assert not [c for c in calls if c.startswith("docker rmi ") or c.startswith("docker push ")]


def test_build_image_refuses_a_package_that_does_not_match_its_checksum(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    name = "swarmai-hive-v9.9.9-linux-arm64.tar.gz"
    (dist / name).write_bytes(b"package")
    (dist / f"{name}.sha256").write_text(f"{'0' * 64}  {name}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    _fake_tool(bin_dir, "docker", log)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9"], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and "does not match" in r.stderr
    assert not log.exists()


def test_build_image_refuses_a_checksum_file_without_the_package(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    name = "swarmai-hive-v9.9.9-linux-arm64.tar.gz"
    (dist / name).write_bytes(b"package")
    (dist / f"{name}.sha256").write_text(f"{'0' * 64}  other.tar.gz\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    _fake_tool(bin_dir, "docker", log)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9"], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and "has no line" in r.stderr and not log.exists()


def test_build_image_accepts_its_own_checksum(tmp_path):
    import hashlib
    dist = tmp_path / "dist"
    dist.mkdir()
    name = "swarmai-hive-v9.9.9-linux-arm64.tar.gz"
    (dist / name).write_bytes(b"package")
    (dist / f"{name}.sha256").write_text(f"{hashlib.sha256(b'package').hexdigest()}  {name}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    _fake_tool(bin_dir, "docker", log)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9"], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    builds = [c for c in log.read_text().splitlines() if not c.startswith("docker pull ")]
    assert builds[0].startswith("docker build --platform linux/arm64")


def test_release_job_is_skipped_without_its_settings_and_never_holds_the_release():
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "release-publish.yml").read_text())
    jobs = wf["jobs"]
    job = jobs["agentcore-image"]
    assert job["needs"] == "publish"          # a run that passed as a whole, the Hive package included
    assert job["if"] == "needs.publish.outputs.agentcore == 'true' && needs.publish.outputs.run != ''"
    assert job["runs-on"] == "ubuntu-24.04-arm"
    assert job["permissions"]["id-token"] == "write"
    assert "needs" not in jobs["publish"]
    step = next(s for s in jobs["publish"]["steps"] if s.get("id") == "agentcore")
    assert step["env"] == {"REPO": "${{ vars.AGENTCORE_IMAGE_REPO }}",
                           "ROLE": "${{ secrets.AGENTCORE_PUSH_ROLE_ARN }}"}
    assert jobs["publish"]["outputs"]["agentcore"] == "${{ steps.agentcore.outputs.enabled }}"
    for repo, role, want in (("", "", "false"), ("r", "", "false"), ("", "a", "false"), ("r", "a", "true")):
        out = Path(os.environ.get("TMPDIR", "/tmp")) / f"gho-{os.getpid()}-{repo}{role}"
        out.write_text("")
        try:
            subprocess.run(["bash", "-c", step["run"]], check=True, capture_output=True, timeout=10,
                           env={"PATH": "/usr/bin:/bin", "REPO": repo, "ROLE": role, "GITHUB_OUTPUT": str(out)})
            assert out.read_text().strip() == f"enabled={want}"
        finally:
            out.unlink()
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert 'bash hive/agentcore/build_image.sh "$VERSION" --push "$REPO"' in runs
    creds = next(s for s in job["steps"] if "configure-aws-credentials" in s.get("uses", ""))
    assert creds["with"]["role-to-assume"] == "${{ secrets.AGENTCORE_PUSH_ROLE_ARN }}"
    login = next(s for s in job["steps"] if "amazon-ecr-login" in s.get("uses", ""))
    assert login["with"]["registry-type"] == "public"


def test_a_start_the_platform_did_not_name_is_refused(sup, monkeypatch):
    s3 = FakeS3()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    out = sup.start(dict(START))                                  # no session header
    assert out == {"started": False, "why": "sid is not this session's id"} and s3.calls == []


@pytest.mark.parametrize("sid", ["short-session-id", "so.run.1234567890abcdef.round.0001"])
def test_a_session_id_the_backend_would_not_serve_is_refused(sup, monkeypatch, sid):
    from core import hive_agentcore
    assert not hive_agentcore.SID_RE.fullmatch(sid)
    s3 = FakeS3()
    monkeypatch.setattr(sup.subprocess, "run", s3)
    out = sup.start(dict(START, sid=sid), platform_sid=sid)
    assert out["started"] is False and "valid name" in out["why"] and s3.calls == []


def test_the_session_id_rule_is_the_backends(sup):
    from core import hive_agentcore
    assert sup._SID_RE.pattern == "^" + hive_agentcore.SID_RE.pattern + "$"


# ── the image carries the package's build and its replay host setup ──

def _package_with(tmp_path: Path, files: dict[str, str]) -> Path:
    import tarfile
    top = tmp_path / "pkgsrc" / "swarmai-hive-v9.9.9-linux-arm64"
    for rel, text in files.items():
        f = top / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    dist = tmp_path / "dist"
    dist.mkdir()
    with tarfile.open(dist / "swarmai-hive-v9.9.9-linux-arm64.tar.gz", "w:gz") as t:
        t.add(top, arcname=top.name)
    return dist


def test_build_image_tags_the_packages_build_and_its_context_holds_the_replay_script(tmp_path):
    """build_image.sh reads the build id from the package's BUILD.json, tags and pushes the
    image as <version>-b<id> beside <version>; the build context is the package (holding
    hive/replay-host.sh, which the Dockerfile's root step runs) and the supervisor, nothing else."""
    bid = "0123456789abcdef"
    build = json.dumps({"commit": "a" * 40, "digest": "b" * 64, "id": bid, "version": "9.9.9"}, indent=2)
    dist = _package_with(tmp_path, {"BUILD.json": build, "hive/replay-host.sh": "echo replay\n",
                                    "VERSION": "9.9.9\n"})
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log, ctx_log = tmp_path / "calls.log", tmp_path / "context.log"
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\necho "docker $*" >> "{log}"\n'
        f'if [ "$1" = build ]; then for a; do last="$a"; done; ls "$last" >> "{ctx_log}"; '
        f'tar tzf "$last/swarmai-hive.tar.gz" >> "{ctx_log}"; fi\n')
    (bin_dir / "docker").chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "DIST_DIR": str(dist), "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9", "--push", "public.ecr.aws/x/hive"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    calls = [c for c in log.read_text().splitlines() if not c.startswith("docker pull ")]
    assert f"-t public.ecr.aws/x/hive:9.9.9-b{bid}" in calls[0] and "-t public.ecr.aws/x/hive:9.9.9 " in calls[0]
    pushes = [c for c in calls[1:] if not c.startswith("docker rmi ")]   # rmi: §2.2's own test
    assert pushes == ["docker push public.ecr.aws/x/hive:9.9.9", f"docker push public.ecr.aws/x/hive:9.9.9-b{bid}"]
    listed = ctx_log.read_text().splitlines()
    assert sorted(x for x in listed if "/" not in x) == ["supervisor.py", "swarmai-hive.tar.gz"]
    assert "swarmai-hive-v9.9.9-linux-arm64/hive/replay-host.sh" in listed

    # a package without a build identity (older) gets the version tag only, and says so
    log.unlink()
    dist2 = _package_with(tmp_path / "old", {"VERSION": "9.9.9\n", "hive/replay-host.sh": "echo\n"})
    r = subprocess.run(["bash", str(AC / "build_image.sh"), "9.9.9", "--push", "public.ecr.aws/x/hive"],
                       env={**env, "DIST_DIR": str(dist2)}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    calls = [c for c in log.read_text().splitlines() if not c.startswith("docker pull ")]
    assert calls[0].startswith("docker build ") and "-b" not in calls[0].split(" -f ")[0]
    assert [c for c in calls[1:] if not c.startswith("docker rmi ")] == ["docker push public.ecr.aws/x/hive:9.9.9"]
    assert "no build identity" in r.stderr


def _dockerfile_steps() -> list[str]:
    import re
    text = (AC / "Dockerfile").read_text()
    logical = re.sub(r"\\\n\s*", " ", text).splitlines()
    return [ln.strip() for ln in logical if ln.strip() and not ln.strip().startswith("#")]


def _replay_step(tmp_path: Path) -> tuple[str, str]:
    """The Dockerfile's replay step, and its command with every path it reads or writes on
    the image (the bind-mounted package, the libexec folder, the dnf cache it removes)
    moved under *tmp_path*: run by a test, it never touches the host's own folders."""
    steps = _dockerfile_steps()
    step = next(s for s in steps if "replay-host.sh image" in s)
    cmd = step.split("target=/tmp/hive.tar.gz ", 1)[-1]
    for path, local in (("/tmp/hive.tar.gz", tmp_path / "dist" / "swarmai-hive-v9.9.9-linux-arm64.tar.gz"),
                        ("/usr/local/libexec/swarmai", tmp_path / "libexec"),
                        ("/var/cache/dnf", tmp_path / "var-cache-dnf")):
        cmd = cmd.replace(path, str(local))
    return step, cmd


def test_the_replay_step_a_test_runs_stays_in_its_temp_dir(tmp_path):
    """Every absolute path in the command the next test runs for real is under its temp dir
    (the step ends with ``rm -rf /var/cache/dnf``: never the host's)."""
    import re
    _, cmd = _replay_step(tmp_path)
    paths = re.findall(r"(?<![\w.*])/[\w./*-]+", cmd)   # not a tar member ('*/hive/...')
    assert paths and all(p.startswith(str(tmp_path)) for p in paths), \
        [p for p in paths if not p.startswith(str(tmp_path))]


@pytest.mark.skipif(subprocess.run(["tar", "--version"], capture_output=True, text=True).stdout.find("GNU tar") < 0,
                    reason="the image step uses GNU tar (Amazon Linux)")
def test_the_image_runs_the_packages_replay_host_setup_as_root(tmp_path):
    """The Dockerfile's replay step: after the Hive user exists and before USER swarm (so as
    root), with the browser's system needs (sudo, acl) installed first; it takes
    hive/replay-host.sh from the bind-mounted package (never a tree the Hive user owns) and
    runs its image mode for that user. The step's own command is run here against a package."""
    steps = _dockerfile_steps()
    at = next(i for i, s in enumerate(steps) if "replay-host.sh image" in s)
    step, cmd = _replay_step(tmp_path)
    assert step == steps[at]
    assert at > next(i for i, s in enumerate(steps) if "useradd -m -s /bin/bash swarm" in s)
    assert at < steps.index("USER swarm")
    assert all(f" {pkg} " in steps[1] or steps[1].endswith(f" {pkg}") for pkg in ("sudo", "acl"))
    assert step.startswith("RUN --mount=type=bind,source=swarmai-hive.tar.gz,target=/tmp/hive.tar.gz ")
    pkg = _package_with(tmp_path, {"hive/replay-host.sh": 'echo "replay-host $1 for $SWARM_USER"\n',
                                   "VERSION": "9.9.9\n"}) / "swarmai-hive-v9.9.9-linux-arm64.tar.gz"
    assert str(pkg) in cmd
    libexec = tmp_path / "libexec"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "dnf").write_text("#!/bin/sh\nexit 0\n")      # the step's cleanup, not the test's
    (bin_dir / "dnf").chmod(0o755)
    (tmp_path / "var-cache-dnf" / "x").mkdir(parents=True)  # the image's dnf cache, a temp copy
    r = subprocess.run(["bash", "-c", "set -e\n" + cmd], capture_output=True, text=True, timeout=60,
                       env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr
    assert "replay-host image for swarm" in r.stdout
    assert not (tmp_path / "var-cache-dnf").exists()        # its rm -rf hit the temp copy
    script = libexec / "replay-host.sh"
    assert script.read_text().startswith('echo "replay-host') and (script.stat().st_mode & 0o777) == 0o700


_LAUNCH = "-m core.feature_map.runtime --launch"


@pytest.mark.parametrize("exit_code", [0, 2])
def test_the_image_build_fails_when_the_pinned_chromium_cannot_launch(tmp_path, exit_code):
    """The Dockerfile starts the pinned Chromium once in the built image (the package's own
    backend, ``python -m core.feature_map.runtime --launch``): after the replay step installed
    its libraries and fonts and the venv exists, as the Hive user. Its exit code is the step's,
    so a browser that cannot start (exit 2) fails the build; the runtime goes to a throwaway
    folder (no shared location) that a passing step removes, so the image carries none of it.
    The step's own command is run here, from a temp WORKDIR whose venv python is a stand-in."""
    import re
    import shutil
    steps = _dockerfile_steps()
    at = next(i for i, s in enumerate(steps) if _LAUNCH in s)
    assert at > next(i for i, s in enumerate(steps) if "replay-host.sh image" in s)
    assert at > next(i for i, s in enumerate(steps) if "install-backend.sh install" in s)
    assert at > steps.index("USER swarm") and at < next(i for i, s in enumerate(steps) if s.startswith("CMD "))
    step = steps[at]
    assert step.startswith("RUN ")
    throwaway = tmp_path / "launch-check"
    cmd = step[len("RUN "):].replace("/tmp/launch-check", str(throwaway))
    paths = re.findall(r"(?<![\w.])/[\w./-]+", cmd)
    assert paths and all(p.startswith(str(tmp_path)) for p in paths), paths   # its rm -rf stays here

    work = tmp_path / "backend"
    (work / ".venv" / "bin").mkdir(parents=True)
    seen = tmp_path / "seen.log"
    py = work / ".venv" / "bin" / "python"
    py.write_text("#!/bin/sh\n"
                  f'echo "args=$*" >> "{seen}"\n'
                  f'echo "shared=${{SWARM_REPLAY_SHARED_DIR+set}}:${{SWARM_REPLAY_SHARED_DIR:-}}" >> "{seen}"\n'
                  f'echo "data=$SWARM_DATA_DIR npm=$npm_config_cache home=$HOME" >> "{seen}"\n'
                  'mkdir -p "$SWARM_DATA_DIR/feature_map/runtime" "$npm_config_cache"\n'
                  f"exit {exit_code}\n")
    py.chmod(0o755)
    path = os.environ.get("PATH", "/usr/bin:/bin")
    if shutil.which("timeout") is None:                     # a macOS dev machine
        shim = tmp_path / "bin"
        shim.mkdir()
        (shim / "timeout").write_text('#!/bin/sh\nshift\nexec "$@"\n')
        (shim / "timeout").chmod(0o755)
        path = f"{shim}{os.pathsep}{path}"
    r = subprocess.run(["sh", "-c", cmd], cwd=work, capture_output=True, text=True, timeout=60,
                       env={"PATH": path, "HOME": str(tmp_path)})
    log = seen.read_text().splitlines()
    assert log[0] == f"args={_LAUNCH}"
    assert log[1] == "shared=set:"                          # set and empty: no shared location
    assert log[2] == f"data={throwaway} npm={throwaway}/npm home={throwaway}/home"
    if exit_code == 0:
        assert r.returncode == 0, r.stderr
        assert not throwaway.exists()                       # nothing of it stays in the image
    else:
        assert r.returncode != 0                            # the build fails


def test_the_release_rebuilds_the_elastic_image_from_the_package_it_just_built():
    """The Elastic image of a release is built from that release's own Hive package: the
    agentcore-image job takes the hive-package artifact of the run being published (whose
    package passed its smoke) into dist/ (where build_image.sh reads it), then builds (with the
    launch check above) and pushes it."""
    flows = REPO / ".github" / "workflows"
    jobs = yaml.safe_load((flows / "release.yml").read_text())["jobs"]
    job = yaml.safe_load((flows / "release-publish.yml").read_text())["jobs"]["agentcore-image"]
    steps = job["steps"]
    dl = next(i for i, s in enumerate(steps) if "download-artifact" in s.get("uses", ""))
    assert steps[dl]["with"] == {"run-id": "${{ needs.publish.outputs.run }}", "github-token": "${{ github.token }}",
                                 "name": "hive-package", "path": "dist"}
    upload = next(s for s in jobs["build-hive"]["steps"] if "upload-artifact" in s.get("uses", ""))
    assert upload["with"]["name"] == "hive-package"
    build = next(i for i, s in enumerate(steps) if "hive/agentcore/build_image.sh" in s.get("run", ""))
    assert dl < build and "--push" in steps[build]["run"]


# ── what reaches CloudWatch: no ping lines, one line per status change, the backend's log ──

def test_a_ping_below_500_is_not_logged_and_a_status_change_is_logged_once(sup, monkeypatch, capsys):
    """The runtime pings every 2 s: one line each filled the session's CloudWatch stream and
    hid every real line from diagnose."""
    busy = {"v": False}
    monkeypatch.setattr(sup, "busy", lambda: busy["v"])
    server = sup.serve("127.0.0.1", 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        for flip in (False, False, True, True, False):
            busy["v"] = flip
            with urllib.request.urlopen(f"{base}/ping", timeout=5) as r:
                r.read()
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/other", timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    out = capsys.readouterr().out.splitlines()
    assert not [x for x in out if "/ping" in x]
    assert [x for x in out if "status" in x] == ["supervisor: status Healthy -> HealthyBusy",
                                                 "supervisor: status HealthyBusy -> Healthy"]
    assert any('"GET /other HTTP/1.1" 404' in x for x in out)         # other requests still are


def test_a_ping_answered_5xx_is_still_logged(sup, capsys):
    h = sup.Handler.__new__(sup.Handler)
    h.path, h.requestline, h.client_address = "/ping", "GET /ping HTTP/1.1", ("127.0.0.1", 1)
    h.log_request(200)
    h.log_request(503)
    out = capsys.readouterr().out
    assert '"GET /ping HTTP/1.1" 503' in out and " 200 " not in out


def test_the_backend_log_reaches_stdout_without_the_backend_waiting(sup, monkeypatch, capsys):
    """The backend writes backend.log as before (its stdout is that file, never a pipe the
    supervisor must drain); a follower copies each new line to the supervisor's output,
    which is what reaches CloudWatch."""
    seen, follows = {}, []

    def popen(argv, **kw):
        seen.update(kw)
        return types.SimpleNamespace(pid=4242)
    monkeypatch.setattr(sup.subprocess, "Popen", popen)
    monkeypatch.setattr(sup, "_follow", lambda path, pos: follows.append((path, pos)))
    os.makedirs(sup.LOG_DIR, mode=0o700)
    with open(sup.BACKEND_LOG, "w") as fh:
        fh.write("an earlier session's line\n")
    sup._launch({})
    sup._launch({})                                   # a restart: the one follower goes on
    time.sleep(0.2)                                   # the follower thread ran (_follow faked)
    assert follows == [(sup.BACKEND_LOG, len("an earlier session's line\n"))]
    assert seen["stdout"] is not subprocess.PIPE and callable(getattr(seen["stdout"], "write", None))
    log = sup.BACKEND_LOG

    with open(sup.BACKEND_LOG, "a") as fh:
        fh.write("INFO started\nERROR stream_error in the turn\nhalf a li")
    pos, rest = sup._forward(log, follows[0][1], b"")
    with open(sup.BACKEND_LOG, "a") as fh:
        fh.write("ne\n" + "y" * (sup.FOLLOW_LINE_MAX + 50) + "\n")
    pos, rest = sup._forward(log, pos, rest)
    assert sup._forward(log, pos, rest) == (pos, rest)    # nothing new: nothing printed
    out = capsys.readouterr().out.splitlines()
    assert out[:3] == ["backend: INFO started", "backend: ERROR stream_error in the turn", "backend: half a line"]
    assert out[3] == "backend: " + "y" * sup.FOLLOW_LINE_MAX
    assert not any("earlier session" in x for x in out)

    # a log that shrank is read from its start; an output that refuses a line stops nothing
    with open(sup.BACKEND_LOG, "w") as fh:
        fh.write("after a rotation\n")

    def refuse(*a, **k):
        raise OSError("stdout closed")
    monkeypatch.setattr(sup, "print", refuse, raising=False)
    assert sup._forward(log, pos, rest) == (len("after a rotation\n"), b"")


def test_a_request_refused_before_its_path_is_parsed_is_answered_and_logged(sup, monkeypatch, capsys):
    """http.server refuses a bad request line before it sets ``path``: the refusal is still
    sent and logged (log_request must not need the path)."""
    import socket
    monkeypatch.setattr(sup, "busy", lambda: False)
    server = sup.serve("127.0.0.1", 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as s:
            s.sendall(b"GET /ping HTTP/x.y\r\n\r\n")
            answer = s.recv(200)
    finally:
        server.shutdown()
        server.server_close()
    assert b"Error code: 400" in answer        # answered (a version it cannot parse: no status line)
    captured = capsys.readouterr()
    assert "AttributeError" not in captured.err + captured.out
    assert "400" in captured.out


def test_credential_shaped_values_never_leave_in_a_copied_line(sup, capsys):
    """Every value below is made up at run time (random, never a real credential, and never
    a literal the repository's secret scan would hold): what reaches CloudWatch is kept."""
    import base64
    rnd = lambda n: secrets.token_hex(n)[:n].upper()          # noqa: E731
    basic = base64.b64encode(f"admin:{secrets.token_hex(6)}".encode()).decode()
    key_id, sts_id = "AK" + "IA" + rnd(16), "AS" + "IA" + rnd(16)
    secret_key, other_key = secrets.token_urlsafe(30), secrets.token_urlsafe(30)
    session_token, sts_token = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    password, url_token = secrets.token_hex(5), secrets.token_hex(6)
    pass_hash = "$2b$14$" + secrets.token_urlsafe(20)
    nested, tuple_token, spaced = secrets.token_hex(7), secrets.token_urlsafe(18), secrets.token_hex(8)
    flag_pw, flag_tok, env_pw, dunder = (secrets.token_hex(6) for _ in range(4))
    escaped_tail, sig = secrets.token_hex(6), secrets.token_hex(32)
    deep_tail, many_seps = secrets.token_hex(6), secrets.token_hex(6)
    os.makedirs(sup.LOG_DIR, mode=0o700)
    with open(sup.BACKEND_LOG, "w") as fh:
        fh.write(f"INFO Authorization: Basic {basic}\n"
                 f"INFO key {key_id} in use\n"
                 f"DEBUG X-Amz-Security-Token={sts_token} end\n"
                 f'DEBUG body {{"hive_' + f'password": "{password}", "n": 1}}\n'
                 f"DEBUG creds {{'AccessKeyId': '{sts_id}', '{'Secret' + 'AccessKey'}': '{secret_key}', "
                 f"'SessionToken': '{session_token}'}}\n"
                 f"DEBUG env aws_secret_access_key={other_key}\n"
                 f"DEBUG GET /x?token={url_token}&a=1\n"
                 f"DEBUG env HIVE_PASS_HASH={pass_hash}\n"
                 f'DEBUG nested {{\\"pass' + f'word\\": \\"{nested}\\"}}\n'
                 f'DEBUG headers [("X-Amz-Security-Token", "{tuple_token}")]\n'
                 f'DEBUG body {{"pass' + f'word": "{spaced} tail", "n": 2}}\n'
                 f"DEBUG run tool --pass" f"word={flag_pw} --token={flag_tok} -v\n"
                 f"DEBUG env _HIVE_PASS" f"WORD={env_pw} __secret__={dunder}\n"
                 f'DEBUG body {{"pass' + f'word": "ab\\"{escaped_tail}"}}\n'
                 f"DEBUG AWS4-HMAC-SHA256 SignedHeaders=host, Signature={sig}\n"
                 f'DEBUG twice {{\\"pass' + f'word\\": \\"ab\\\\\\"{deep_tail}\\"}}\n'
                 f"DEBUG env _____PASS" f"WORD={many_seps}\n"
                 'DEBUG body {"pass' + 'word": "abc\\\\", "status": "500 Internal"}\n'
                 "ERROR SignatureDoesNotMatch: The request signature we calculated does not match\n"
                 "ERROR ExpiredTokenException: The security token included in the request is expired\n"
                 "INFO Basic auth enabled\n"
                 "INFO usage input_tokens=1234 output_tokens: 56 max_tokens=4096\n"
                 "ERROR not authorized to perform: secretsmanager:GetSecretValue on resource\n")
    sup._forward(sup.BACKEND_LOG, 0, b"")
    out = capsys.readouterr().out
    for value in (basic, key_id, sts_id, secret_key, other_key, session_token, sts_token, password, url_token,
                  pass_hash, nested, tuple_token, spaced, "tail", flag_pw, flag_tok, env_pw, dunder, escaped_tail,
                  sig, deep_tail, many_seps):
        assert value not in out
    assert "backend: INFO Basic auth enabled" in out and "&a=1" in out and " -v" in out
    # what diagnose needs stays: token counts, the IAM action of a refusal
    assert "backend: INFO usage input_tokens=1234 output_tokens: 56 max_tokens=4096" in out
    assert "perform: secretsmanager:GetSecretValue on resource" in out
    # a value ending in an escaped backslash ends at its quote: the next pair is kept
    assert '"status": "500 Internal"' in out
    assert "SignatureDoesNotMatch: The request signature we calculated" in out
    assert "ExpiredTokenException: The security token included" in out


_TIMING = """
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("sup_timing", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
lines = ["a" * 16000, "token" * 3200, "aZ0_-" * 3200, "password" * 2000, "a=" * 8000, "x " * 8000,
         "secret:" * 2000, "a" * 300, "_" * 16000, '"\\\\' * 5000, ('password="' + "\\\\" * 100) * 100]
worst = 0.0
for line in lines:
    t0 = time.perf_counter()
    mod._redact(line)
    worst = max(worst, time.perf_counter() - t0)
print(json.dumps({"worst": worst}))
"""


def test_redaction_is_linear_in_the_line():
    """A line is up to FOLLOW_LINE_MAX: a pattern that backtracks over a long run of word
    characters stalled the one follower thread for minutes on a single line. Timed in a
    child process with a hard limit, so a pattern that backtracks fails here, never hangs
    the test run (a regex match holds the thread: no in-process timeout can stop it)."""
    try:
        got = subprocess.run([os.sys.executable, "-I", "-c", _TIMING, str(AC / "supervisor.py")],
                             capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("redacting one long line took more than 20 s: the patterns backtrack")
    assert got.returncode == 0, got.stderr[-2000:]
    assert json.loads(got.stdout)["worst"] < 0.25
