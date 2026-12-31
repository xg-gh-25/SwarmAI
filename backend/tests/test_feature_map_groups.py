"""Walks in groups at once, of one start state and of several: each group has an app of its own
(ports, state, HOME), a shared service runs once, the browser reaches its own group's app through
the ports a build holds, every listed test has a result, a state that does not start costs only
its own walks, and a stopped replay leaves nothing running (design 2026-11-18 §6, groups)."""
from __future__ import annotations

import http.server
import json
import os
import shutil
import signal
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
from core.feature_map.replay import START_S, Selection, _group_count, _parts, _share_out, _Test, replay
from core.feature_map.sandbox import MAX_GROUPS, Sandbox, SandboxError, _free_port
from tests.feature_map_fixtures import (  # noqa: F401
    app_data, cli_as_the_person, make_repo, no_metadata_service, pinned_runtime, runtime_env)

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
open(starts + ".pids", "a").write(f"{os.getpid()}\\n")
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
import functools, http.server, os, sys
open(sys.argv[3], "a").write("ui\\n")
open(sys.argv[3] + ".pids", "a").write(f"{os.getpid()}\\n")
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
# two start states: each one's setup says it is up, and its walk waits until the other one is
# up too, so a walk passes only while both states run
STATES = """\
start_states:
  a: {setup: [[python3, -c, "open('{sandbox}/up-a', 'w').write('1')"]]}
  b: {setup: [[python3, -c, "open('{sandbox}/up-b', 'w').write('1')"]]}
"""
MEET = """\
import { test, expect } from '@playwright/test';
import { existsSync } from 'node:fs';
test('in %s', { tag: '@start:%s' }, async ({ page }) => {
  await page.goto('/');
  const got = await page.evaluate(async () =>
    (await fetch((await (await fetch('/api.txt')).text()) + '/hit')).json());
  console.log('GOT ' + JSON.stringify(got));
  expect(got.home).toBe(process.env.HOME);
  expect(got.state.endsWith('/state/%s')).toBe(true);
  expect(got.hits).toBe(2);        // the readiness probe and this: no other walk's
  await expect.poll(() => existsSync(process.env.TMPDIR + '/../up-%s'), { timeout: 20_000 }).toBe(true);
});
"""
MEET_FEATURES = """\
schema: 1
features:
  - {id: in-a, title: A, target: web, spec: specs/a.spec.ts}
  - {id: in-b, title: B, target: web, spec: specs/b.spec.ts}
"""


def _tests():
    return [_Test(f"{n}.spec.ts", (t,), "regular") for n in "abc" for t in ("one", "two")]


def _repo(tmp_path, break_in=""):
    root = make_repo(tmp_path / "r", target=TARGET % break_in, features=FEATURES,
                     specs={"hits.spec.ts": SPEC},
                     extra={"api.py": API, "ui.py": UI})
    return root, files.load_folder(root / ".swarmai/features")


def _two_states(tmp_path, break_in="", wait_in_b="a"):
    root = make_repo(tmp_path / "s", target=TARGET % break_in + STATES, features=MEET_FEATURES,
                     specs={"a.spec.ts": MEET % ("a", "a", "a", "b"), "b.spec.ts": MEET % ("b", "b", "b", wait_in_b)},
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


@pytest.mark.parametrize("shared,cpus,free_gb,groups", [
    (True, 64, 64, MAX_GROUPS), (True, 6, 64, 2), (True, 64, 5, 2), (True, 1, 0, 1), (False, 64, 64, 1)])
def test_as_many_groups_as_the_machine_carries(monkeypatch, shared, cpus, free_gb, groups):
    import psutil
    monkeypatch.setattr(rp.os, "cpu_count", lambda: cpus)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=free_gb * 1024 ** 3))
    target = SimpleNamespace(services=[SimpleNamespace(shared=False), SimpleNamespace(shared=shared)])
    assert _group_count(target) == groups


def _states(**secs):
    """Start states of one-test specs taking these seconds, and how long a test takes."""
    took = {f"{state}{i}.spec.ts": s for state, ss in secs.items() for i, s in enumerate(ss)}
    return ({state: [_Test(f"{state}{i}.spec.ts", ("t",), "regular") for i in range(len(ss))]
             for state, ss in secs.items()}, lambda t: took[t.file])


def test_a_long_state_is_taken_apart_and_a_short_one_is_not():
    states, seconds = _states(default=[], later=[32, 25], chat=[18, 11, 7, 4], home=[4, 3, 3, 3])
    parts = _parts(states, ["cmd"], 6, seconds)
    assert [(p.name, p.state, [seconds(t) for t in p.tests], p.commands) for p in parts] == [
        ("default", "default", [], ["cmd"]),
        ("chat.0", "chat", [18], []), ("chat.1", "chat", [11], []), ("chat.2", "chat", [7, 4], []),
        ("home", "home", [4, 3, 3, 3], []), ("later.0", "later", [32], []), ("later.1", "later", [25], [])]
    # what is taken apart is named to Playwright, spec by spec; a whole state is not
    assert parts[3].lines == ["[regular] › chat2.spec.ts", "[regular] › chat3.spec.ts"] and parts[4].lines is None
    # one app after another: one start for each state, however long
    assert [p.name for p in _parts(states, [], 1, seconds)] == ["default", "chat", "home", "later"]
    # walks shorter than an app's start are not worth a second one
    states, seconds = _states(home=[START_S / 4] * 4)
    assert len(_parts(states, [], 6, seconds)) == 1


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

class _App:
    """A group whose app starts, or not (*broken*: in these start states)."""

    def __init__(self, n, broken=()):
        self.n, self.broken, self.closing, self.groups, self.log = n, broken, False, [], []

    def fresh_start(self, _fmap, _target, state):
        self.log.append(state)
        if state in self.broken:
            raise SandboxError("port taken", "it answers")

    def setup(self, *_a):
        pass

    def stop(self):
        self.log.append("stopped")


def _by():
    return {f"{n}.spec.ts": SimpleNamespace(id=n, title=n, run=None) for n in "abc"}


def _replay_parts(parts, groups, sb, by):
    return rp._in_groups(None, None, parts, groups, sb, lambda p: len(p.tests), lambda p, g: rp._from_fresh(
        None, None, p, by, g, None, None, "", True))


def test_a_parts_failure_is_its_own_tests_for_its_own_reason(monkeypatch):
    """State a judges its tests, one of them unreported; b's app does not start; c's Playwright dies."""
    by, tests = _by(), _tests()
    parts = [rp._Part(n, n, [t for t in tests if t.file[0] == n]) for n in "abc"]
    parts[1].commands = [SimpleNamespace(id="cmd", title="Cmd", run=["true"])]

    def run(_t, part, *_a):
        if part.state == "c":
            raise SandboxError("launch failed", "Playwright wrote no report")
        return [{"feature": "a", "walk": "one", "project": "regular", "result": "pass"}]
    monkeypatch.setattr(rp, "_run_part", run)
    monkeypatch.setattr(rp, "_command", lambda *_a: pytest.fail("its app never started"))
    for groups in (1, 3):
        sb = _App(0, broken="b")
        sb.groups = [_App(n, broken="b") for n in range(1, groups)]
        rows = _replay_parts(parts, groups, sb, by)
        got = {(r["feature"], r["walk"]): (r["result"], r.get("reason"), r.get("error")) for r in rows}
        assert len(rows) == 7 and [r["feature"] for r in rows] == ["a", "a", "cmd", "b", "b", "c", "c"]
        assert got[("a", "one")][0] == "pass"
        assert got[("a", "two")] == ("not_run", "launch failed", "the walk was listed but not run")
        assert {got[k] for k in (("b", "one"), ("b", "two"), ("cmd", "Cmd"))} == {("not_run", "port taken", "it answers")}
        assert {got[("c", w)] for w in ("one", "two")} == {("not_run", "launch failed", "Playwright wrote no report")}
        # each start is followed by its end, so a group holds one app at a time
        logs = [g.log for g in (sb, *sb.groups)]
        assert sorted(x for log in logs for x in log[::2]) == ["a", "b", "c"]
        assert all(set(log[1::2]) <= {"stopped"} for log in logs)


def test_a_stopped_replay_begins_no_further_part(monkeypatch):
    by = _by()
    parts = [rp._Part(n, n, [t for t in _tests() if t.file[0] == n]) for n in "abc"]
    sb = _App(0)

    def run(_t, _part, _by, g, *_a):
        g.closing = True                   # what halt does
        raise SandboxError("launch failed", "the replay was stopped")
    monkeypatch.setattr(rp, "_run_part", run)
    _replay_parts(parts, 1, sb, by)
    assert sb.log == ["a", "stopped"]


# ── a whole replay in groups (real Playwright) ──────────────────────────────────────────

def test_a_replay_in_groups_judges_every_walk_once(tmp_path, app_data, runtime_env, monkeypatch):  # noqa: F811
    root, fmap = _repo(tmp_path)
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 3)      # two units to share: one a viewport
    monkeypatch.setattr(rp, "START_S", 1.0)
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
    monkeypatch.setattr(rp, "START_S", 1.0)
    results, sb = replay(fmap, root, Selection(list(fmap.features)))
    shutil.rmtree(sb, ignore_errors=True)
    assert len(results) == 6 and {r["result"] for r in results} == {"pass", "not_run"}, results
    assert {r["reason"] for r in results if r["result"] == "not_run"} == {"launch failed"}


def test_two_states_run_at_once_each_with_its_own_app(tmp_path, app_data, runtime_env, monkeypatch):  # noqa: F811
    """Each walk waits for the other state to be up: in turn, the first would wait in vain. Both
    see their own state folder, HOME and hits, on a page built with the first group's port."""
    root, fmap = _two_states(tmp_path)
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 2)
    results, sb = replay(fmap, root, Selection(list(fmap.features), every_window=False))
    try:
        assert sorted((r["feature"], r["walk"], r["result"]) for r in results) == [
            ("in-a", "in a", "pass"), ("in-b", "in b", "pass")], results
        starts = (sb / "starts.log").read_text().split()
        assert starts.count("api") == 2 and starts.count("ui") == 1       # the shared one once for all
        _gone(sb)
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def test_a_state_that_does_not_start_leaves_only_its_own_walks_not_run(  # noqa: F811
        tmp_path, app_data, runtime_env, monkeypatch):
    root, fmap = _two_states(tmp_path, break_in="state/a", wait_in_b="b")
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 2)
    results, sb = replay(fmap, root, Selection(list(fmap.features), every_window=False))
    shutil.rmtree(sb, ignore_errors=True)
    assert {r["feature"]: (r["walk"], r["result"], r["reason"]) for r in results} == {
        "in-a": ("in a", "not_run", "launch failed"), "in-b": ("in b", "pass", "")}, results


def test_a_shared_service_that_does_not_start_leaves_every_walk_not_run(  # noqa: F811
        tmp_path, app_data, runtime_env, monkeypatch):
    root, _f = _two_states(tmp_path)
    (root / "ui.py").write_text("raise SystemExit(3)\n")
    results, sb = replay(_f, root, Selection(list(_f.features), every_window=False))
    shutil.rmtree(sb, ignore_errors=True)
    assert [(r["feature"], r["result"], r["reason"]) for r in results] == [
        ("in-a", "not_run", "launch failed"), ("in-b", "not_run", "launch failed")], results


FRONT = UI.replace("http.server.ThreadingHTTPServer", """\
import urllib.request
class Front(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        try:
            urllib.request.urlopen(open("site/api.txt").read() + "/up", timeout=2).close()
        except OSError:
            return self.send_error(502)
        super().do_GET()
h = functools.partial(Front, directory=sys.argv[2])
http.server.ThreadingHTTPServer""")


def test_a_shared_service_that_needs_a_groups_own_service_is_replayed_in_turn(  # noqa: F811
        tmp_path, app_data, runtime_env, monkeypatch):
    """A front server that is ready only while the API is serves one group's walks, not every one's:
    the states run in turn, each with a front of its own, and one that fails costs only its own."""
    root, _f = _two_states(tmp_path, break_in="state/a", wait_in_b="b")
    (root / "ui.py").write_text(FRONT)
    b = root / ".swarmai/features/specs/b.spec.ts"
    b.write_text(b.read_text().replace("toBe(2)", "toBeGreaterThan(1)"))       # the front asks the API too
    target = root / ".swarmai/features/targets/web.yaml"
    target.write_text(target.read_text() + "ready_timeout_s: 4\n")
    fmap = files.load_folder(root / ".swarmai/features")
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 2)
    results, sb = replay(fmap, root, Selection(list(fmap.features), every_window=False))
    starts = (sb / "starts.log").read_text().split()
    shutil.rmtree(sb, ignore_errors=True)
    assert {r["feature"]: (r["result"], r["reason"]) for r in results} == {
        "in-a": ("not_run", "launch failed"), "in-b": ("pass", "")}, results
    assert starts == ["ui", "api", "ui"]           # by itself in vain, then in b's own start


def test_a_shared_service_a_walk_brought_down_is_there_for_the_next_state(tmp_path, monkeypatch):
    no_metadata_service(monkeypatch)
    root, fmap = _repo(tmp_path)
    target = fmap.targets["web"]
    with Sandbox(root) as sb:
        sb.prepare(fmap, target)
        assert sb.serve(fmap, target)
        g = sb.group(fmap, target)
        for s in (sb, g):
            s.fresh_start(fmap, target, "default")
        ui = sb.serving["ui"]
        assert (sb.dir / "starts.log").read_text().split().count("ui") == 1
        ui.kill()
        ui.wait()
        g.fresh_start(fmap, target, "default")
        assert sb.serving["ui"] is not ui
        urllib.request.urlopen(f"http://127.0.0.1:{sb.ports['ui']}/", timeout=5).close()
        sb.end_groups()
        with pytest.raises(OSError):
            urllib.request.urlopen(f"http://127.0.0.1:{sb.ports['ui']}/", timeout=5)


def test_a_setup_step_that_cannot_be_started_costs_only_its_own_state(  # noqa: F811
        tmp_path, app_data, runtime_env, monkeypatch):
    root, _f = _two_states(tmp_path, wait_in_b="b")
    (root / "seed.sh").write_text("#!/bin/sh\n")           # no execute bit
    target = root / ".swarmai/features/targets/web.yaml"
    target.write_text(target.read_text().replace("a: {setup: [[python3, -c", "a: {setup: [[./seed.sh], [python3, -c"))
    fmap = files.load_folder(root / ".swarmai/features")
    monkeypatch.setattr(rp, "_group_count", lambda *_a: 2)
    results, sb = replay(fmap, root, Selection(list(fmap.features), every_window=False))
    shutil.rmtree(sb, ignore_errors=True)
    assert {r["feature"]: (r["result"], r["reason"]) for r in results} == {
        "in-a": ("not_run", "launch failed"), "in-b": ("pass", "")}, results


def test_a_replay_that_raises_waits_for_its_groups(monkeypatch):
    """The caller removes the sandbox next: a group still emptying a state's folder would make it again."""
    parts, ended, begun = [rp._Part(n, n, []) for n in "ab"], [], threading.Event()
    sb = _App(0)
    sb.groups = [_App(1)]
    sb.halt = lambda: [setattr(g, "closing", True) for g in (sb, *sb.groups)]

    def run(part, _g):
        if part.name == "a":
            begun.wait(5)
            raise RuntimeError("a fault of the engine")
        begun.set()
        time.sleep(0.5)
        ended.append(part.name)
        return []
    with pytest.raises(RuntimeError):
        rp._in_groups(None, None, parts, 2, sb, lambda _p: 1, run)
    assert ended == ["b"] and sb.closing


def _gone(sb):
    """Every service that ran in *sb* has ended."""
    pids = [int(p) for p in (sb / "starts.log.pids").read_text().split()]
    until = time.monotonic() + 10
    while pids and time.monotonic() < until:
        pids = [p for p in pids if _alive(p)]
        time.sleep(0.1)
    assert not pids


def _alive(pid):
    import psutil
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_an_interrupted_replay_of_two_states_leaves_no_process(tmp_path, app_data, runtime_env):  # noqa: F811
    """SIGTERM while both states' walks wait: every service of both, the shared one too, ends."""
    root, _f = _two_states(tmp_path, wait_in_b="never")
    a = root / ".swarmai/features/specs/a.spec.ts"
    a.write_text(a.read_text().replace("up-b", "up-never"))
    code = cli_as_the_person("replay", "in-a", "in-b", "--repo-root", str(root), "--keep")
    code[2] = "from core.feature_map import replay as r; r._group_count = lambda *_a: 2\n" + code[2]
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proc = subprocess.Popen(code, cwd=backend, env={**os.environ, "TMPDIR": str(tmp_path)},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        until = time.monotonic() + 60
        while time.monotonic() < until and proc.poll() is None:
            up = list(tmp_path.glob("swarm-feature-map-*/up-*"))
            if len(up) == 2 and len(list(up[0].parent.glob("playwright.config.*"))) == 3:
                break                      # both states' Playwright, after the listing's
            time.sleep(0.1)
        assert proc.poll() is None and len(up) == 2, proc.communicate()
        time.sleep(1)
        proc.send_signal(signal.SIGTERM)
        out, _err = proc.communicate(timeout=30)
        assert json.loads(out)["error"] == "interrupted", out
        _gone(up[0].parent)
    finally:
        proc.kill()
