"""The person-key claim: only the installed app binary, outside the daemon's tree, gets it.

Questions these tests answer:

- does ``check_claim`` refuse a peer it cannot find, the daemon itself, a descendant of the
  daemon (every agent CLI, job and script) and a process that is not the app, and accept
  the app (peer lookup mocked)?
- which executables count as the app (launch parent named swarmai, the SwarmAI .app bundle,
  a source run's own debug shell) and which do not (a shell, a renamed copy, a frozen
  daemon's debug shell)?
- what does ``POST /api/caller/claim`` answer for each case, including no person (a Hive, a
  headless daemon) and too many waiting claims?
- is the person key anywhere on disk or in a log after start, a claim and a counts flush?
"""
from __future__ import annotations

import asyncio
import logging
import os
import plistlib
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import caller_claim, caller_identity
from core.caller_identity import KeyRegistry
from core.inbox.caller import CallerRefused
from routers import caller as caller_router

APP_EXE = "/Applications/SwarmAI.app/Contents/MacOS/SwarmAI"


@pytest.fixture()
def peer(monkeypatch):
    """Mock the socket-owner lookup: ``peer.pid``, ``peer.tree`` (in_backend_tree's
    answer) and ``peer.exe`` decide the peer."""
    class P:
        pid = 4242
        tree = None
        exe = APP_EXE
    p = P()
    monkeypatch.setattr(caller_claim, "find_peer_pids",
                        lambda client, server: set(p.pids) if getattr(p, "pids", None) else
                        ({p.pid} if p.pid else set()))
    monkeypatch.setattr(caller_claim._peer, "in_backend_tree",
                        lambda pid: p.tree.get(pid) if isinstance(p.tree, dict) else p.tree)
    monkeypatch.setattr(caller_claim, "_peer_exe", lambda pid: p.exe)
    monkeypatch.setattr(caller_claim, "is_app_executable", lambda exe: exe == APP_EXE)
    return p


CLIENT, SERVER = ("127.0.0.1", 50000), ("127.0.0.1", 18321)


def test_claim_refuses_non_app_and_daemon_tree(peer):
    assert caller_claim.check_claim(CLIENT, SERVER) == 4242  # the app, outside the tree
    peer.exe = "/usr/bin/curl"
    with pytest.raises(CallerRefused) as e:
        caller_claim.check_claim(CLIENT, SERVER)
    assert e.value.reason == "not_app"
    peer.exe = APP_EXE
    for reason in ("backend_descendant", "backend_process", "no_peer"):
        peer.tree = reason  # even the app binary is refused when the daemon started it
        with pytest.raises(CallerRefused) as e:
            caller_claim.check_claim(CLIENT, SERVER)
        assert e.value.reason == reason
    peer.tree, peer.pid = None, None
    with pytest.raises(CallerRefused) as e:
        caller_claim.check_claim(CLIENT, SERVER)
    assert e.value.reason == "no_peer"
    with pytest.raises(CallerRefused):
        caller_claim.check_claim(None, SERVER)


def test_every_holder_of_the_connection_must_pass(peer):
    """A socket shared after a fork has several holders: one of them in the daemon's tree,
    or one that is not the app, refuses the claim whatever the others are."""
    peer.pids = [10, 20]
    peer.tree = {10: "backend_descendant", 20: None}
    with pytest.raises(CallerRefused) as e:
        caller_claim.check_claim(CLIENT, SERVER)
    assert e.value.reason == "backend_descendant"
    peer.tree = {10: None, 20: "backend_descendant"}
    with pytest.raises(CallerRefused):
        caller_claim.check_claim(CLIENT, SERVER)
    peer.tree = {10: None, 20: None}
    assert caller_claim.check_claim(CLIENT, SERVER) == 10


def test_find_peer_pids_sees_every_holder_of_a_shared_socket():
    """Real sockets: the client end held by this process and by a child that inherited it
    is reported for both (the system-wide listing names only one owner per socket)."""
    import socket
    import subprocess
    import sys
    import time
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    cli = socket.create_connection(srv.getsockname())
    conn, _ = srv.accept()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                             pass_fds=[cli.fileno()])
    try:
        time.sleep(0.3)
        t0 = time.perf_counter()
        pids = caller_claim.find_peer_pids(cli.getsockname(), cli.getpeername())
        print(f"find_peer_pids: {(time.perf_counter() - t0) * 1000:.1f} ms")
        assert {os.getpid(), child.pid} <= pids
        # the system-wide lookup the Inbox uses names one of them only
        assert caller_claim._peer.find_peer_pid(cli.getsockname(), cli.getpeername()) in pids
    finally:
        child.kill()
        child.wait()
        for s in (conn, cli, srv):
            s.close()


def test_claim_tree_rule_uses_the_real_process_tree():
    """This test process is not the daemon, but the daemon tree check, given this process as
    the daemon, refuses this process and its children (the real psutil walk)."""
    import subprocess
    import sys
    me = os.getpid()
    assert caller_claim._peer.in_backend_tree(me, backend_pid=me) == "backend_process"
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        assert caller_claim._peer.in_backend_tree(child.pid, backend_pid=me) == "backend_descendant"
    finally:
        child.kill()
        child.wait()


# -- which executables are the app ----------------------------------------------------------

def _bundle(tmp_path: Path, bundle_id: str, exe_name: str = "SwarmAI", name: str = "SwarmAI.app") -> Path:
    macos = tmp_path / name / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    exe = macos / exe_name
    exe.write_text("#!/bin/sh\n")
    with open(macos.parent / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bundle_id, "CFBundleExecutable": exe_name}, f)
    return exe


def test_app_bundle_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(caller_claim, "_launch_parent_exe", None)
    good = _bundle(tmp_path / "a", caller_claim.APP_BUNDLE_ID)
    assert caller_claim.is_app_executable(str(good), frozen=True)
    other = _bundle(tmp_path / "b", "com.example.other")
    assert not caller_claim.is_app_executable(str(other), frozen=True)
    renamed = _bundle(tmp_path / "c", caller_claim.APP_BUNDLE_ID, exe_name="SwarmAI")
    (renamed.parent / "helper").write_text("x")  # another binary in the right bundle
    assert not caller_claim.is_app_executable(str(renamed.parent / "helper"), frozen=True)
    link = tmp_path / "link"
    link.symlink_to(good)  # a symlink resolves to the real bundle executable
    assert caller_claim.is_app_executable(str(link), frozen=True)
    assert not caller_claim.is_app_executable(None)
    assert not caller_claim.is_app_executable("/bin/bash", frozen=True)


def test_launch_parent_rule(tmp_path, monkeypatch):
    app = tmp_path / "SwarmAI.exe"
    app.write_text("x")
    shell = tmp_path / "bash"
    shell.write_text("x")

    class Proc:
        def __init__(self, exe):  # noqa: ANN001
            self._exe = exe

        def exe(self):
            return self._exe

    monkeypatch.setattr(caller_claim.psutil, "Process", lambda pid: Proc(str(shell)))
    assert caller_claim.record_launch_parent(1) is None  # a shell started the daemon: no app
    assert not caller_claim.is_app_executable(str(shell), frozen=True)
    monkeypatch.setattr(caller_claim.psutil, "Process", lambda pid: Proc(str(app)))
    assert caller_claim.record_launch_parent(1) == os.path.normcase(os.path.realpath(app))
    assert caller_claim.is_app_executable(str(app), frozen=True)
    copy = tmp_path / "copy" / "SwarmAI.exe"
    copy.parent.mkdir()
    copy.write_text("x")
    assert not caller_claim.is_app_executable(str(copy), frozen=True)  # same name, other file
    monkeypatch.setattr(caller_claim, "_launch_parent_exe", None)


def test_source_run_debug_shell_rule(monkeypatch):
    monkeypatch.setattr(caller_claim, "_launch_parent_exe", None)
    debug = caller_claim._REPO_ROOT / "desktop" / "src-tauri" / "target" / "debug" / "swarmai"
    assert caller_claim.is_app_executable(str(debug), frozen=False)
    assert not caller_claim.is_app_executable(str(debug), frozen=True)  # never in a build
    release = debug.parent.parent / "release" / "swarmai"
    assert not caller_claim.is_app_executable(str(release), frozen=False)


def test_no_setting_or_environment_widens_the_claim(monkeypatch, tmp_path):
    """The rules read no configuration: a variable naming another executable changes nothing."""
    monkeypatch.setattr(caller_claim, "_launch_parent_exe", None)
    fake = tmp_path / "swarmai"
    fake.write_text("x")
    for var in ("SWARMAI_APP_PATH", "SWARMAI_DEBUG", "DEBUG", "SWARMAI_MODE", "SWARMAI_DEV_ORIGINS"):
        monkeypatch.setenv(var, str(fake))
    assert not caller_claim.is_app_executable(str(fake), frozen=True)


# -- the endpoint ---------------------------------------------------------------------------

@pytest.fixture()
def registry(monkeypatch):
    reg = KeyRegistry()
    monkeypatch.setattr(caller_identity, "registry", reg)
    return reg


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(caller_router.router, prefix="/api/caller")
    return TestClient(app)


def test_endpoint_answers_per_case(registry, peer):
    client = _client()
    # no person (a Hive, or before startup): nothing to hand out
    r = client.post("/api/caller/claim", json={})
    assert r.status_code == 403 and r.json()["reason"] == "no_person"
    key = registry.start_person()
    assert client.post("/api/caller/claim", content=b"{}").status_code == 415  # not JSON
    r = client.post("/api/caller/claim", json={})
    assert r.status_code == 200 and r.json() == {"key": key}
    assert r.headers["cache-control"] == "no-store"
    peer.exe = "/usr/bin/python3"
    r = client.post("/api/caller/claim", json={})
    assert r.status_code == 403 and r.json()["reason"] == "not_app" and key not in r.text
    peer.exe, peer.tree = APP_EXE, "backend_descendant"
    r = client.post("/api/caller/claim", json={})
    assert r.status_code == 403 and r.json()["reason"] == "backend_descendant"


def test_endpoint_bounds_waiting_claims(registry, peer, monkeypatch):
    registry.start_person()
    monkeypatch.setattr(caller_router, "_waiting", caller_router.MAX_WAITING)
    r = _client().post("/api/caller/claim", json={})
    assert r.status_code == 503 and "key" not in r.json()


def test_no_app_means_no_person(registry, peer, monkeypatch):
    """Headless daemon (no app process): no peer is the app, so nobody holds the person key
    and every request is identified by its own key or as none. A Hive daemon makes no
    person key at all (main.py lifespan), so the claim has nothing to hand out."""
    registry.start_person()
    peer.exe = "/usr/lib/systemd/systemd"
    r = _client().post("/api/caller/claim", json={})
    assert r.status_code == 403 and r.json()["reason"] == "not_app"
    hive_reg = KeyRegistry()
    monkeypatch.setattr(caller_identity, "registry", hive_reg)
    peer.exe = APP_EXE
    r = _client().post("/api/caller/claim", json={})
    assert r.status_code == 403 and r.json()["reason"] == "no_person"
    assert hive_reg.person_key() is None


def test_person_key_never_on_disk(registry, peer, tmp_path, monkeypatch, caplog):
    """After start, a claim and a counts flush, the key is in no file of the data directory
    (SWARM_DATA_DIR, pinned to a scratch dir by conftest) nor of the temp dir, and in no log
    record."""
    from config import get_app_data_dir
    from core.caller_log import CallerLog
    caplog.set_level(logging.DEBUG)
    key = registry.start_person()
    r = _client().post("/api/caller/claim", json={})
    assert r.json() == {"key": key}
    log = CallerLog()
    log.count("POST", "/api/caller/claim", "person")
    asyncio.run(log.flush())
    needle = key.encode()
    roots = {Path(get_app_data_dir()), Path(os.environ.get("TMPDIR", "/tmp")), tmp_path}
    hits = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", ".venv")]
            for name in filenames:
                p = Path(dirpath) / name
                try:
                    if p.is_file() and p.stat().st_size < 50_000_000 and needle in p.read_bytes():
                        hits.append(str(p))
                except OSError:
                    continue
    assert hits == []
    assert all(key not in rec.getMessage() for rec in caplog.records)
