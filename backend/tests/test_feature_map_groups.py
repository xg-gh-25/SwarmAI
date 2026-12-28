"""A start state's walks in groups at once: each group has an app of its own (ports, state,
HOME), a shared service runs once, the browser reaches its own group's app through the ports
a build holds, and every listed test has a result (design 2026-11-18 §6, groups)."""
from __future__ import annotations

import http.server
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from types import SimpleNamespace

import pytest

from core.feature_map import files, replay as rp
from core.feature_map.key_proxy import KeyProxy
from core.feature_map.replay import Selection, _group_count, _share_out, _Test, replay
from core.feature_map.sandbox import MAX_GROUPS, Sandbox, SandboxError, _free_port
from tests.feature_map_fixtures import (  # noqa: F401
    app_data, make_repo, no_metadata_service, pinned_runtime, runtime_env)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the test services are POSIX")

# A stateful API: GET /hit counts, and says how many hits this process had, where it keeps
# its state, its HOME and the Host it was asked as. It refuses any Host but its own port's.
# It does not start in the group folder named by BREAK_IN.
API = """\
import http.server, json, os, sys
port, state_dir, starts = int(sys.argv[1]), sys.argv[2], sys.argv[3]
if os.environ["BREAK_IN"] and os.environ["BREAK_IN"] in state_dir:
    raise SystemExit(3)
open(starts, "a").write("api\\n")
hits = []


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok = self.headers["Host"] == f"127.0.0.1:{port}"
        hits.append(self.path)
        body = json.dumps({"port": port, "state": state_dir, "home": os.environ["HOME"],
                           "hits": len(hits)}).encode()
        self.send_response(200 if ok else 403)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
"""
UI = """\
import functools, http.server, sys
open(sys.argv[3], "a").write("ui\\n")
h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=sys.argv[2])
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), h).serve_forever()
"""
TARGET = """\
id: web
kind: web
prepare:
  - [python3, -c, "open('site/api.txt', 'w').write('http://127.0.0.1:{port.api}')"]
services:
  - {id: api, argv: [python3, api.py, "{port.api}", "{state_dir}", "{sandbox}/starts.log"], ready: "http://127.0.0.1:{port.api}/ready"}
  - {id: ui, argv: [python3, ui.py, "{port.ui}", site, "{sandbox}/starts.log"], ready: "http://127.0.0.1:{port.ui}/", shared: true}
base_url: "http://127.0.0.1:{port.ui}/"
env: {BREAK_IN: "%s"}
"""
# the page's own build names the first group's API port, as a UI build does
SPEC = """\
import { test, expect } from '@playwright/test';
for (const name of ['one', 'two', 'three › with a mark']) {
  test(name, async ({ page }) => {
    await page.goto('/');
    const got = await page.evaluate(async () =>
      (await fetch((await (await fetch('/api.txt')).text()) + '/hit')).json());
    // the app this group's own runner belongs to answered, not the first group's
    expect(got.home).toBe(process.env.HOME);
  });
}
"""
FEATURES = """\
schema: 1
features:
  - {id: hits-a1, title: Hits, target: web, spec: specs/hits.spec.ts}
"""


def _tests():
    return [_Test(f"{n}.spec.ts", (t,), "regular") for n in "abc" for t in ("one", "two")]


def _repo(tmp_path, break_in=""):
    root = make_repo(tmp_path / "r", target=TARGET % break_in, features=FEATURES,
                     specs={"hits.spec.ts": SPEC},
                     extra={"api.py": API, "ui.py": UI})
    return root, files.load_folder(root / ".swarmai/features")


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)


# ── how the walks are shared out ────────────────────────────────────────────────────────

def test_the_longest_specs_go_first_each_whole_to_the_emptiest_group():
    tests = [_Test(f"{n}.spec.ts", (t,), "regular") for n in "abcde" for t in ("one", "two")]
    secs = {"a": 1, "b": 4, "c": 5, "d": 9, "e": 10}
    groups = _share_out(tests, 2, lambda t: secs[t.file[0]] / 2)
    assert [sum(secs[t.file[0]] / 2 for t in g) for g in groups] == [15, 14]
    # a spec's tests may build on each other: together, in their order, each once
    assert sorted(map(repr, (t for g in groups for t in g))) == sorted(map(repr, tests))
    for g in groups:
        assert [t.walk for t in g] == ["one", "two"] * (len(g) // 2)
        assert all(g[k].file == g[k + 1].file for k in range(0, len(g), 2))


def test_the_viewports_are_apart_and_no_group_is_empty():
    tests = [_Test("a.spec.ts", ("t",), p) for p in ("regular", "compact")]
    groups = _share_out(tests, 4, lambda _t: 1)
    assert [[t.unit for t in g] for g in groups] == [["[compact] › a.spec.ts"], ["[regular] › a.spec.ts"]]


@pytest.mark.parametrize("shared,tests,cpus,free_gb,groups", [
    (True, 90, 64, 64, MAX_GROUPS), (True, 9, 64, 64, 2), (True, 1, 64, 64, 1),
    (True, 90, 6, 64, 2), (True, 90, 64, 5, 2), (True, 90, 1, 0, 1), (False, 90, 64, 64, 1)])
def test_as_many_groups_as_the_machine_carries(monkeypatch, shared, tests, cpus, free_gb, groups):
    import psutil
    monkeypatch.setattr(rp.os, "cpu_count", lambda: cpus)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=free_gb * 1024 ** 3))
    target = SimpleNamespace(services=[SimpleNamespace(shared=False), SimpleNamespace(shared=shared)])
    assert _group_count(target, tests) == groups


# ── a group is an app of its own ────────────────────────────────────────────────────────

def test_a_group_has_its_own_app_and_the_shared_service_of_the_first(tmp_path, monkeypatch):
    no_metadata_service(monkeypatch)
    root, fmap = _repo(tmp_path)
    target = fmap.targets["web"]
    with Sandbox(root) as sb:
        sb.fresh_start(fmap, target, "default")
        g, h = sb.group(fmap, target), sb.group(fmap, target)
        for s in (g, h):
            s.fresh_start(fmap, target, "default")
        api = [s.ports["api"] for s in (sb, g, h)]
        assert len(set(api)) == 3 and {s.ports["ui"] for s in (sb, g, h)} == {sb.ports["ui"]}
        got = [_get(f"http://127.0.0.1:{p}/hit") for p in api]
        assert [r["state"] for r in got] == [str(sb.dir / "state/default"), str(sb.dir / "group-1/state/default"),
                                             str(sb.dir / "group-2/state/default")]
        assert [r["home"] for r in got] == [str(sb.dir / d) for d in ("home", "group-1/home", "group-2/home")]
        assert sorted((sb.dir / "starts.log").read_text().split()) == ["api", "api", "api", "ui"]
        # what runs in a group reads the group as its sandbox (in_replay_backend's rule), and
        # its own ports; the browser's side is told the first group's
        env = g.env(target)
        assert env["FEATURE_MAP_SANDBOX"] == str(sb.dir / "group-1") and env["HOME"].startswith(env["FEATURE_MAP_SANDBOX"])
        assert g.expand("{port.api}") == str(g.ports["api"])
        assert g.expand("{port.api}", g.first.ports) == str(sb.ports["api"])
        # one group's end leaves the others and the shared service up
        g.stop()
        assert _get(f"http://127.0.0.1:{h.ports['api']}/hit")["hits"] == 3     # ready, hit, this
        urllib.request.urlopen(f"http://127.0.0.1:{sb.ports['ui']}/", timeout=5).close()
        # the sandbox's end stops every group, and nothing starts after it
        sb.halt()
        for port in (sb.ports["api"], h.ports["api"]):
            with pytest.raises(OSError):
                urllib.request.urlopen(f"http://127.0.0.1:{port}/hit", timeout=5)
        with pytest.raises(SandboxError, match="stopped"):
            h.popen(["true"], cwd=sb.dir, env={"PATH": "/usr/bin:/bin"})


def test_the_next_targets_groups_have_its_own_ports(tmp_path, monkeypatch):
    """Two targets, each split, the second with services of its own (one of them named like a
    private one of the first): its groups are made for it, and start."""
    no_metadata_service(monkeypatch)
    root, _f = _repo(tmp_path)
    folder = root / ".swarmai/features"
    second = (TARGET % "").replace("id: web", "id: second").replace("id: ui", "id: api").replace(
        "{id: api, argv: [python3, api.py", "{id: other, argv: [python3, api.py").replace(
        "{port.api}", "{port.other}").replace("{port.ui}", "{port.api}")
    (folder / "targets/second.yaml").write_text(second)
    fmap = files.load_folder(folder)
    with Sandbox(root) as sb:
        for name in ("web", "second"):
            target = fmap.targets[name]
            sb.fresh_start(fmap, target, "default")
            g = sb.group(fmap, target)
            g.fresh_start(fmap, target, "default")
            private, shared = ("api", "ui") if name == "web" else ("other", "api")
            assert g.ports[private] != sb.ports[private] and g.ports[shared] == sb.ports[shared]
            assert "group-1/" in _get(f"http://127.0.0.1:{g.ports[private]}/hit")["state"]
            g.browser_proxy()
            assert g._proxy._port_map == {sb.ports[private]: g.ports[private]}
            sb.end_groups()
            assert sb.groups == [] and g._proxy is None and not g.running


def test_a_fixture_is_the_groups_own_copy(tmp_path, monkeypatch):
    no_metadata_service(monkeypatch)
    root, _f = _repo(tmp_path)
    folder = root / ".swarmai/features"
    (folder / "fixtures").mkdir()
    (folder / "fixtures/db.txt").write_text("fresh")
    (folder / "targets/web.yaml").write_text(TARGET % "" + "start_states: {home: {fixture: fixtures/db.txt}}\n")
    fmap = files.load_folder(folder)
    target = fmap.targets["web"]
    with Sandbox(root) as sb:
        sb.fresh_start(fmap, target, "home")
        sb.setup(fmap, target, "home")
        (sb.dir / "fixture/db.txt").write_text("used by a walk")
        sb.group(fmap, target).setup(fmap, target, "home")
        assert (sb.dir / "fixture/db.txt").read_text() == "used by a walk"
        assert (sb.dir / "group-1/fixture/db.txt").read_text() == "fresh"


def test_the_replays_end_waits_once_for_slow_processes_not_once_each(tmp_path, monkeypatch):
    no_metadata_service(monkeypatch)
    root, _fmap = _repo(tmp_path)
    with Sandbox(root) as sb:
        stubborn = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(60)"
        procs = [sb.popen([sys.executable, "-c", stubborn], cwd=sb.dir, env={"PATH": "/usr/bin:/bin"},
                          stdout=subprocess.PIPE) for _ in range(4)]
        for p in procs:
            p.stdout.readline()
        started = time.monotonic()
        sb.halt()
        assert time.monotonic() - started < 8          # each has a grace of 3 s: 12 s in a row
        assert all(p.poll() is not None for p in procs)


def test_a_command_started_while_the_replay_stops_is_ended(tmp_path, monkeypatch):
    """halt() runs between the start's first look and its end: the process is not left."""
    no_metadata_service(monkeypatch)
    root, _fmap = _repo(tmp_path)
    with Sandbox(root) as sb:
        spawn, started = sb._spawn, []

        def late(*a, **k):
            started.append(spawn(*a, **k))
            sb.halt()
            return started[0]
        monkeypatch.setattr(sb, "_spawn", late)
        with pytest.raises(SandboxError, match="stopped"):
            sb.popen(["sleep", "60"], cwd=sb.dir, env={"PATH": "/usr/bin:/bin"})
        assert started[0].wait(timeout=5) != 0


def test_the_proxy_sends_the_built_port_to_the_groups_own_and_judges_that_one():
    """The browser asks for the first group's port: the request goes to this group's service,
    as that service's own host, with the key only because that is where it goes."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers["Host"], self.headers["X-Key"]))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    for s in (srv, other):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    mine, plain, built = srv.server_port, other.server_port, _free_port({srv.server_port})
    proxy = KeyProxy(lambda url: f":{mine}/" in url, ("X-Key", "k"), port_map={built: mine})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy.start()}))
        opener.open(f"http://127.0.0.1:{built}/a?b=1", timeout=5).close()
        opener.open(f"http://127.0.0.1:{plain}/c", timeout=5).close()
        assert seen == [("/a?b=1", f"127.0.0.1:{mine}", "k"), ("/c", f"127.0.0.1:{plain}", None)]
        # a Host that names another host is the service's to refuse, in every group alike;
        # Playwright's request fixture tunnels: the same rule inside a CONNECT
        seen.clear()
        for host in (f"evil.example:{built}", f"127.0.0.1:{built}"):
            for connect in (False, True):
                with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as c:
                    if connect:
                        c.sendall(f"CONNECT 127.0.0.1:{built} HTTP/1.1\r\n\r\n".encode())
                        assert b"200" in c.recv(200)
                    at = "/x" if connect else f"http://127.0.0.1:{built}/x"
                    c.sendall(f"GET {at} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
                    assert b"204" in c.recv(200)
        assert [h for _p, h, _k in seen] == [f"evil.example:{built}"] * 2 + [f"127.0.0.1:{mine}"] * 2
    finally:
        proxy.close()
        for s in (srv, other):
            s.shutdown()
            s.server_close()


# ── what a group's failure says ─────────────────────────────────────────────────────────

def test_a_groups_failure_is_its_own_tests_for_its_own_reason(monkeypatch):
    """Group 0 judges its tests; group 1's app does not start; group 2's Playwright dies."""
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 3)
    ended = []

    class G:
        def __init__(self, n):
            self.n = n

        def fresh_start(self, *_a):
            if self.n == 1:
                raise SandboxError("port taken", "it answers")

        def setup(self, *_a):
            pass

        def stop(self):
            ended.append(self.n)
    sb = SimpleNamespace(n=0, groups=[G(1), G(2)])

    def run(_t, _s, _files, _by, g, *_a):
        if g.n == 2:
            raise SandboxError("launch failed", "Playwright wrote no report")
        return [{"feature": "a", "walk": w, "project": "regular", "result": "pass"} for w in ("one",)]
    monkeypatch.setattr(rp, "_run_state", run)
    by = {f"{n}.spec.ts": SimpleNamespace(id=n, title=n, run=None) for n in "abc"}
    rows = rp._in_groups(None, None, "default", _tests(), by, sb, None, None, "", {})
    got = {(r["feature"], r["walk"]): (r["result"], r.get("reason"), r.get("error")) for r in rows}
    assert len(rows) == 6 and sorted(ended) == [1, 2]
    assert got[("a", "one")][0] == "pass"
    assert got[("a", "two")] == ("not_run", "launch failed", "the walk was listed but not run")
    assert {got[("b", w)] for w in ("one", "two")} == {("not_run", "port taken", "it answers")}
    assert {got[("c", w)] for w in ("one", "two")} == {("not_run", "launch failed", "Playwright wrote no report")}


def test_one_group_reports_a_dead_playwright_and_a_missing_test_too(monkeypatch):
    """A target that is not split: the other states' results are never lost to it."""
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 1)
    by = {f"{n}.spec.ts": SimpleNamespace(id=n, title=n, run=None) for n in "abc"}
    sb = SimpleNamespace(n=0, groups=[])

    def run(*_a):
        raise SandboxError("not ready", "Playwright did not finish")
    monkeypatch.setattr(rp, "_run_state", run)
    rows = rp._in_groups(None, None, "default", _tests(), by, sb, None, None, "", {})
    assert len(rows) == 6 and {(r["result"], r["reason"]) for r in rows} == {("not_run", "not ready")}
    monkeypatch.setattr(rp, "_run_state", lambda *_a: [
        {"feature": "a", "walk": "one", "project": "regular", "result": "pass"}])
    rows = rp._in_groups(None, None, "default", _tests(), by, sb, None, None, "", {})
    assert len(rows) == 6 and [r["result"] for r in rows].count("not_run") == 5
    assert rp._in_groups(None, None, "default", [], by, sb, None, None, "", {}) == []


# ── a whole replay in groups (real Playwright) ──────────────────────────────────────────

def test_a_replay_in_groups_judges_every_walk_once(tmp_path, app_data, runtime_env, monkeypatch):  # noqa: F811
    root, fmap = _repo(tmp_path)
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 3)      # two units to share: one a viewport
    results, sb = replay(fmap, root, Selection(list(fmap.features)))
    try:
        got = sorted((r["walk"], r["project"], r["result"]) for r in results)
        assert got == sorted((w, p, "pass") for w in ("one", "two", "three › with a mark")
                             for p in ("regular", "compact")), results
        starts = (sb / "starts.log").read_text().split()
        assert starts.count("api") == 2 and starts.count("ui") == 1
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def test_a_group_that_does_not_start_leaves_its_walks_not_run(tmp_path, app_data, runtime_env, monkeypatch):  # noqa: F811
    root, fmap = _repo(tmp_path, break_in="group-1")
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 2)
    results, sb = replay(fmap, root, Selection(list(fmap.features)))
    shutil.rmtree(sb, ignore_errors=True)
    assert len(results) == 6 and {r["result"] for r in results} == {"pass", "not_run"}, results
    assert {r["reason"] for r in results if r["result"] == "not_run"} == {"launch failed"}
