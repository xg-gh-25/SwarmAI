"""A build workspace provider's ``reclaim`` (design
docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.1, §4 tests 1-3).

One question per test:
1. Does a profile with ``workspace.reclaim`` load, its line in ``lines()``, its program in
   ``_programs()`` and in what the toolkit sync carries (core/toolkit_sync ``collect``)?
2. Does the worktree sweep call ``reclaim`` with ``min_free_gb`` = RECLAIM_TARGET_GB (10)
   after ``reconcile``, also when the run sweep failed; does a reclaim that exits non-zero,
   prints no JSON, a negative number, or hangs past its bound only log, the sweep going on;
   does a second reclaim while one runs run nothing?
3. Does the Host ask a ``disk_full`` SSH machine's Hive for ``hive.serve.reclaim`` once, and
   not again within RECLAIM_EVERY_S; do its words say what that reclaim freed; is the
   operation the Host's only, and the route 404 off a Hive?
Methodology: the fake provider (tests/fixtures/fake_build_workspace_provider.py) behind a
toolkit profile, plus a reclaim program written by the test that logs its stdin and acts
by a mode file; the Hive's route reached through an httpx mock transport.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

import httpx
import pytest
import yaml

from core import build_workspace as bw
from tests.test_build_workspace import install_provider

pytestmark = pytest.mark.timeout(60)        # a reclaim with no bound fails the test

RECLAIM_PROG = '''#!{python}
import json, os, sys, time
mode = open({mode!r}).read().strip() if os.path.exists({mode!r}) else "ok"
got = sys.stdin.read()
with open({log!r}, "a") as f:
    f.write(json.dumps({{"stdin": json.loads(got)}}) + "\\n")
if mode == "ok":
    print(json.dumps({{"free_gb_before": 3, "free_gb_after": 11.5}}))
elif mode == "fail":                      # what it printed does not count: it failed
    print(json.dumps({{"free_gb_before": 3, "free_gb_after": 11.5}}))
    print("the cache tool broke", file=sys.stderr)
    sys.exit(3)
elif mode == "nonjson":
    print("cleaned 4 GB")
elif mode == "negative":
    print(json.dumps({{"free_gb_before": -1, "free_gb_after": 2}}))
elif mode == "hang":
    time.sleep(300)
'''


def _data() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


@pytest.fixture
def toolkit(tmp_path, monkeypatch):
    """The app data's toolkit with the fake provider and a ``reclaim`` program."""
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    ws_root = tmp_path / "provider"
    install_provider(_data(), ws_root)
    monkeypatch.setenv("FAKE_WS_ROOT", str(ws_root))
    tk = _data() / "internal"
    log, mode = tmp_path / "reclaim.log", tmp_path / "reclaim.mode"
    prog = tk / "bin" / "reclaim"
    prog.write_text(RECLAIM_PROG.format(python=sys.executable, mode=str(mode), log=str(log)),
                    encoding="utf-8")
    prog.chmod(0o755)
    f = tk / "code-host-profiles" / "fake.yaml"
    doc = yaml.safe_load(f.read_text())
    doc["profiles"][0]["workspace"]["reclaim"] = "bin/reclaim"
    f.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return {"tk": tk, "prog": prog, "mode": mode,
            "calls": lambda: [json.loads(x) for x in log.read_text().splitlines()]
            if log.is_file() else []}


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_a_profile_with_reclaim_loads_and_its_program_is_checked_and_carried(toolkit, tmp_path):
    from core import code_host_profiles as chp
    from core import toolkit_sync
    pdir = toolkit["tk"] / "code-host-profiles"
    (pdir / "plain.yaml").write_text(yaml.safe_dump({"profiles": [{
        "name": "plain", "hosts": ["git.plain.example"], "kind": "internal",
        "delivery_contract": {"remote_kind": "plain-main", "review_path": "local",
                              "auto_send": "manual-push"},
        "workspace": {"prepare": "bin/ws prepare", "list": "bin/ws list",
                      "remove": "bin/ws remove"}}]}), encoding="utf-8")
    loaded = {p.name: p for p in chp.load_profiles(pdir)}
    without = loaded["plain"].workspace
    assert without.reclaim is None and [w for w, _ in without.lines()] == ["prepare", "list", "remove"]
    ws = loaded["fake-host"].workspace
    program = str(toolkit["prog"])
    assert ws.reclaim == program
    assert ("reclaim", program) in ws.lines()
    sigs = chp._programs([loaded["fake-host"]], toolkit["tk"])
    assert any(sig[0] == program for sig in sigs), sigs
    assert "bin/reclaim" in toolkit_sync.collect()


# ── 2 ────────────────────────────────────────────────────────────────────────
def _swept(worktree_sweep) -> "tuple[dict, dict]":
    """One sweep round and the report of the reclaim it started (waited for here: the
    sweep itself does not wait)."""
    out = worktree_sweep.run_worktree_sweep()
    assert out["reclaim_started"] is True, out
    return out, worktree_sweep._RECLAIM_FUTURE.result(60)


@pytest.mark.parametrize("run_sweep", ["ok", "raises"])
def test_the_sweep_reclaims_to_twice_the_floor_after_reconcile(toolkit, tmp_path, monkeypatch, run_sweep):
    from core import run_worktree
    from jobs.handlers import worktree_sweep
    order: list[str] = []
    monkeypatch.setattr(bw, "reconcile", lambda ws: order.append("reconcile") or
                        {"removed": [], "kept": [], "failed": [], "errors": []})
    real = bw.reclaim
    monkeypatch.setattr(bw, "reclaim", lambda n=bw.RECLAIM_TARGET_GB: order.append("reclaim") or real(n))
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    (tmp_path / "wts").mkdir()
    if run_sweep == "raises":                          # a full disk is one way it fails
        def broken(*a, **k):
            raise OSError("No space left on device")
        monkeypatch.setattr(run_worktree, "sweep", broken)
    _out, rep = _swept(worktree_sweep)
    assert bw.RECLAIM_TARGET_GB == 2 * bw.MIN_FREE_GB == 10
    assert [c["stdin"] for c in toolkit["calls"]()] == [{"min_free_gb": 10}]
    assert rep["freed_gb"] == 8.5
    assert order == (["reconcile", "reclaim"] if run_sweep == "ok" else ["reclaim"])


@pytest.mark.parametrize("mode", ["fail", "nonjson", "negative", "hang"])
def test_a_failed_reclaim_is_only_logged_and_the_sweep_goes_on(toolkit, tmp_path, monkeypatch, caplog, mode):
    from jobs.handlers import worktree_sweep
    toolkit["mode"].write_text(mode)
    monkeypatch.setattr(bw, "RECLAIM_TIMEOUT_S", 2.0)
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    (tmp_path / "wts").mkdir()
    with caplog.at_level(logging.WARNING, logger="core.build_workspace"):
        out, rep = _swept(worktree_sweep)
    assert len(toolkit["calls"]()) == 1
    assert out["status"] == "success" and rep["freed_gb"] == 0 and rep["providers"] == [], rep
    assert len(rep["errors"]) == 1 and rep["errors"][0].startswith("fake-host: "), rep
    assert "build workspace reclaim failed: fake-host" in caplog.text, caplog.text


def test_the_sweep_does_not_wait_for_a_long_reclaim(toolkit, tmp_path, monkeypatch):
    """The scheduler runs its short jobs one after another: a reclaim may take RECLAIM_TIMEOUT_S,
    so it runs on its own worker and the sweep returns at once."""
    import time
    from jobs.handlers import worktree_sweep
    toolkit["mode"].write_text("hang")
    monkeypatch.setattr(bw, "RECLAIM_TIMEOUT_S", 8.0)
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    (tmp_path / "wts").mkdir()
    t0 = time.monotonic()
    out = worktree_sweep.run_worktree_sweep()
    assert time.monotonic() - t0 < 6 and out["reclaim_started"] is True
    assert worktree_sweep._RECLAIM_FUTURE.result(60)["errors"], "it ran, and hit its bound"


def test_one_reclaim_is_bounded_in_total_across_providers(toolkit, monkeypatch):
    """RECLAIM_TIMEOUT_S bounds the whole reclaim (a Host waits for one answer): a second
    provider gets what the first left, and none once it is used up."""
    import time
    from core import code_host_profiles as chp
    pdir = toolkit["tk"] / "code-host-profiles"
    for i in (2, 3):
        doc = yaml.safe_load((pdir / "fake.yaml").read_text())
        doc["profiles"][0].update(name=f"fake-{i}", hosts=[f"git{i}.fake.example"])
        (pdir / f"fake{i}.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert len([p for p in chp.load_profiles(pdir) if p.workspace and p.workspace.reclaim]) == 3
    clock = {"now": 100.0}
    monkeypatch.setattr(time, "monotonic", lambda: clock["now"])
    given = []

    def slow(argv, stdin, timeout):
        given.append(timeout)
        clock["now"] += 600                          # each provider takes 600 s
        return 0, json.dumps({"free_gb_before": 1, "free_gb_after": 2}), ""
    monkeypatch.setattr(bw, "_exec", slow)
    rep = bw.reclaim(10)
    assert given == [bw.RECLAIM_TIMEOUT_S, bw.RECLAIM_TIMEOUT_S - 600], given
    assert len(rep["providers"]) == 2 and "time was used up" in rep["errors"][0], rep


def test_a_second_reclaim_while_one_runs_runs_nothing(toolkit):
    import threading
    from core.run_lock import try_run_lock
    held, done = threading.Event(), threading.Event()

    def other():                       # another reclaim (the sweep, or the Host's ask) runs
        with try_run_lock(bw.state_dir() / "locks" / "reclaim") as got:
            assert got
            held.set()
            done.wait(30)
    t = threading.Thread(target=other)
    t.start()
    try:
        assert held.wait(30)
        assert bw.reclaim(10) == {"providers": [], "errors": [], "freed_gb": 0.0, "busy": True}
    finally:
        done.set()
        t.join(30)
    assert toolkit["calls"]() == []
    assert bw.reclaim(10)["freed_gb"] == 8.5


# ── 3 ────────────────────────────────────────────────────────────────────────
@pytest.fixture
def host(monkeypatch):
    """The SSH carrier's looks and reclaims, empty; a machine whose disk is nearly full; its
    Hive's reclaim route behind a mock transport."""
    from core.carriers import registry, ssh
    from hive import ssh_provisioner as sp
    for name in ("_HEALTH", "_LOOKING", "_FORGOTTEN", "_RECLAIM_ASKED", "_RECLAIMED", "_RECLAIMING"):
        monkeypatch.setattr(ssh, name, {})
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])
    disk = {"home_free_gb": 2}

    async def health(host_name):
        return {"home_free_gb": disk["home_free_gb"], "docker_free_gb": 40, "state": "running",
                "restarting": False, "restarts": 0, "uptime_s": 86400, "deaths": 0}
    monkeypatch.setattr(sp, "machine_health", health)

    async def rec(self, wait_s=None):
        return {"id": self.id, "name": self.name}
    monkeypatch.setattr(ssh.SshLocation, "hive", rec)
    asked: list[str] = []
    answer = {"providers": [{"provider": "fake-host", "free_gb_before": 2, "free_gb_after": 12}],
              "errors": [], "freed_gb": 10.0}

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.method} {request.url.path}")
        return httpx.Response(200, json=answer)
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))

    async def look():
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=True)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
        await asyncio.gather(*[t for t in ssh._RECLAIMING.values() if not t.done()])
    return {"ssh": ssh, "clock": clock, "asked": asked, "look": look, "disk": disk}


def test_a_disk_full_machine_is_asked_to_reclaim_once_in_thirty_minutes(host):
    ssh, clock = host["ssh"], host["clock"]
    asyncio.run(host["look"]())
    assert ssh.health_reason("s1") == ssh.DISK_FULL
    assert host["asked"] == ["POST /api/hive/reclaim"]
    assert "freed 10.0 GB" in ssh.health_words("s1")
    assert "释放了 10.0 GB" in ssh.health_words("s1", "zh")
    clock["now"] += ssh.HEALTH_RETRY_S + 1             # still full at the next look
    asyncio.run(host["look"]())
    assert host["asked"] == ["POST /api/hive/reclaim"], "asked again within RECLAIM_EVERY_S"
    assert ssh.RECLAIM_EVERY_S == 1800
    clock["now"] = 1000.0 + ssh.RECLAIM_EVERY_S + 1
    asyncio.run(host["look"]())
    assert len(host["asked"]) == 2


def test_what_the_hives_scratch_clear_freed_is_counted_with_the_providers(host, monkeypatch):
    """The reclaim route clears the Hive's scratch outside any order first (core/hive_workspace
    clear_scratch): what it freed is said, with no provider too."""
    ssh = host["ssh"]
    answers = iter([{"providers": [], "errors": [], "freed_gb": 0.0,
                     "scratch": {"cleared": True, "why": None, "removed": 3, "freed_gb": 7.0}},
                    {"providers": [{"provider": "fake-host", "free_gb_before": 2, "free_gb_after": 12}],
                     "errors": [], "freed_gb": 10.0,
                     "scratch": {"cleared": True, "why": None, "removed": 1, "freed_gb": 3.0}},
                    {"providers": [], "errors": ["fake-host: exit 1"], "freed_gb": 0.0,
                     "scratch": {"cleared": True, "why": None, "removed": 2, "freed_gb": 2.0}}])
    from core.carriers import registry

    def handler(request):
        return httpx.Response(200, json=next(answers))
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    asyncio.run(host["look"]())
    assert "freed 7.0 GB" in ssh.health_words("s1") and "the Hive's scratch" in ssh.health_words("s1")
    host["clock"]["now"] += ssh.RECLAIM_EVERY_S + 1
    asyncio.run(host["look"]())
    assert "freed 13.0 GB" in ssh.health_words("s1")
    host["clock"]["now"] += ssh.RECLAIM_EVERY_S + 1             # a provider failed: what the clear freed
    asyncio.run(host["look"]())
    assert "freed 2.0 GB" in ssh.health_words("s1")


def test_a_machine_with_room_is_never_asked(host):
    host["disk"]["home_free_gb"] = 40
    asyncio.run(host["look"]())
    assert host["ssh"].health_reason("s1") is None and host["asked"] == []


def test_the_reclaim_route_is_the_hosts_and_answers_only_on_a_hive(monkeypatch):
    from fastapi import HTTPException
    from core import swarm_out_ops
    from routers import hive_brains
    op = swarm_out_ops.match("POST", "/api/hive/reclaim")
    assert op is not None and set(op.callers) == {swarm_out_ops.HOST}
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_brains.reclaim())
    assert e.value.status_code == 404


def test_the_reclaim_route_runs_the_providers_on_a_hive(toolkit, monkeypatch):
    from routers import hive_brains
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    got = asyncio.run(hive_brains.reclaim())
    assert got["freed_gb"] == 8.5 and [c["stdin"] for c in toolkit["calls"]()] == [{"min_free_gb": 10}]


def test_an_ask_that_never_reached_the_hive_is_asked_again(host, monkeypatch):
    ssh, clock = host["ssh"], host["clock"]
    tries: list[int] = []

    async def flaky(self, wait_s=None):
        tries.append(1)
        if len(tries) == 1:
            raise ConnectionError("the tunnel dropped")
        return {"id": self.id, "name": self.name}
    monkeypatch.setattr(ssh.SshLocation, "hive", flaky)
    asyncio.run(host["look"]())
    assert host["asked"] == [] and ssh.last_reclaim("s1") is None
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(host["look"]())
    assert host["asked"] == ["POST /api/hive/reclaim"], "not asked again within 30 minutes"


def test_what_a_reclaim_freed_is_said_only_while_it_is_recent_and_forgotten_with_the_machine(host):
    ssh, clock = host["ssh"], host["clock"]
    asyncio.run(host["look"]())
    assert "freed 10.0 GB" in ssh.health_words("s1")
    clock["now"] += ssh.RECLAIM_SHOWN_S + 1
    asyncio.run(host["look"]())                       # asked again (30 min passed) ...
    assert len(host["asked"]) == 2
    clock["now"] += ssh.RECLAIM_SHOWN_S + 1          # ... and that answer is old too
    ssh._HEALTH["s1"] = (clock["now"], dict(ssh._HEALTH["s1"][1]))
    assert ssh.health_reason("s1") == ssh.DISK_FULL and "freed" not in ssh.health_words("s1")
    ssh.forget_health("s1")                           # a reinstall: asked at once
    assert ssh.last_reclaim("s1") is None and "s1" not in ssh._RECLAIM_ASKED
    asyncio.run(host["look"]())
    assert len(host["asked"]) == 3


def test_a_second_ask_while_one_is_in_flight_is_not_made(host):
    ssh, clock = host["ssh"], host["clock"]

    async def go():
        assert ssh.reclaim_soon("s1", "dev-dsk") is True
        clock["now"] += ssh.RECLAIM_EVERY_S + 1          # the first has not answered yet
        assert ssh.reclaim_soon("s1", "dev-dsk") is False
        await asyncio.gather(*list(ssh._RECLAIMING.values()))
        await asyncio.sleep(0)
        assert "s1" not in ssh._RECLAIMING              # an answered ask is not kept
    asyncio.run(go())
    assert host["asked"] == ["POST /api/hive/reclaim"]
