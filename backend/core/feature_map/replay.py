"""verify / replay: sandbox → Playwright (or commands) → per-walk results (design §6).

For each selected feature's target the sandbox prepares the target (and the targets it
needs) once; then each start state begins from fresh services (``Sandbox.fresh_start``:
every service stopped, an empty ``{state_dir}``, the services started again), its setup
runs, and the pinned Playwright runs that state's specs with a generated config — never
the repo's own config — that sets:

- two viewport projects, ``regular`` 1440×900 and ``compact`` 1024×640. Every selected walk
  runs in the first; in the other one all of them when ``Selection.every_window`` (a new or
  edited walk, everything before a release), else only those that carry the tag ``@small``:
  the walks whose question is the window's size (design
  2026-11-23-feature-map-replay-conditions §9);
- ``retries: 1``: Playwright's own ``flaky`` outcome (failed, then passed on the retry) is
  reported as ``flaky``, never as a pass;
- ``screenshot: 'on'``, ``trace: 'retain-on-failure'``, the JSON reporter, the locale;
- the sandbox's browser proxy (``Sandbox.browser_proxy``, ``core.feature_map.key_proxy``)
  for every request, loopback included (no bypass): a page reaches no host but loopback,
  by name or by IP, and the sandbox's caller key is added there, only to a request bound
  for one of the sandbox's own services (``sandbox.sandbox_url``, the curl setup lines'
  rule), judged again on every redirect hop. Neither the browser nor the request fixture
  holds the key, and the Playwright process has none in its environment (``_pw`` drops it).

On a machine that needs a boundary around the repo's code, everything from the prepare steps to
Playwright runs inside a private namespace (``core.feature_map.replay_ns``; this module's
``_target`` is then called there, by ``replay_inside``) or as the replay user.

The sandbox copy of the feature folder gets ``node_modules/@playwright/test`` linked to
the pinned package, so a spec's ``import '@playwright/test'`` resolves the product's copy
even when the repo has its own (Node takes the nearest ``node_modules``; the link
realpaths to the same module instance the CLI runs).

**Parts run in groups at once** (``_group_count``). A part (``_parts``) is a start state's walks,
or some of its specs, each whole in one viewport (Playwright's ``--test-list``), when the
state's walks would take longer than their share of the time (the seconds each walk took last
time). A group is services, state and a HOME of its own (``Sandbox.group``); it takes the
longest part left, begins its start state from fresh services, runs its walks one at a time and
takes the next: a walk still has the app to itself, and no spec needs to know. A state that does
not start leaves only its own walks not run. Only a target that names its stateless services
(``shared: true``) is replayed so, since a build holds the first group's ports, and only when
those are ready by themselves (``Sandbox.serve``); another one runs its states in turn. A listed test its group does not report is ``not_run``, never left out.

A spec's start state is its tag ``@start:<name>`` (none = ``default``); in turn, ``default``
runs first, then the others by name. A command walk (``run:``) runs its argv in the sandbox in
the ``default`` state, after its specs; exit 0 = pass. Results:

    {"feature", "walk", "project", "result": pass|fail|flaky|not_run, "reason",
     "duration_s", "evidence": [paths], "error"}

Exports: replay, Selection.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from core.feature_map.files import Feature, FeatureMap
from core.feature_map import replay_user
from core.feature_map.ledger import VIEWPORTS, walk_key
from core.feature_map.runtime import Runtime, RuntimeUnavailable, ensure, headless_shell
from core.feature_map.sandbox import KEY_ENV, MAX_GROUPS, Sandbox, SandboxError, _kill_group, loopback_url

PLAYWRIGHT_TIMEOUT_S = 1800     # a hang guard for one Playwright run, never a budget
START_S = 15.0                  # what an app of its own costs: walks that take less stay together
UNKNOWN_S = 6.0                 # seconds a walk no replay timed is taken for
GROUP_CPUS = 3                  # cores for a group's app and browser
GROUP_MEMORY = 2 * 1024 ** 3    # and free memory
_STATE_TAG = re.compile(r"@start:([a-z0-9_-]+)")
#: a walk whose question is the window's size: what a later project runs for a change (a
#: JavaScript pattern, matched on Playwright's title of a test, its tags at the end)
SMALL_TAG = "@small"
_SMALL = rf"/(?:^|\s){SMALL_TAG}(?![\w-])/"


@dataclass
class Selection:
    """The features to replay. A quarantined walk is replayed like any other (so it can
    earn its release); the ledger's keys, not this selection, keep it from blocking.
    *every_window*: each walk in every viewport; else in the first, and in the others only
    the walks tagged ``@small`` (module doc)."""
    features: list[Feature] = field(default_factory=list)
    every_window: bool = True


def _not_run(features: list[Feature], reason: str, detail: str = "") -> list[dict]:
    out = []
    for f in features:
        out.append({"feature": f.id, "walk": f.title if f.run else "*",
                    "project": "command" if f.run else "*", "result": "not_run",
                    "reason": reason, "error": detail[:600], "duration_s": 0.0, "evidence": []})
    return out


def _link_pinned(folder_copy: Path, rt: Runtime) -> None:
    nm = folder_copy / "node_modules" / "@playwright"
    nm.mkdir(parents=True, exist_ok=True)
    link = nm / "test"
    if link.exists() or link.is_symlink():
        if link.is_dir() and not link.is_symlink():
            shutil.rmtree(link)
        else:
            link.unlink()
    try:
        os.symlink(rt.playwright_pkg, link, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(rt.playwright_pkg)],  # lifetime: Windows mklink /J, a short one-shot
                       capture_output=True, check=True, timeout=30)


def _group_count(target) -> int:
    """How many groups may run at once: as far as the machine has cores and free memory for an
    app and a browser each; one when the target names no shared service."""
    if not any(s.shared for s in target.services):
        return 1
    try:
        import psutil
        room = psutil.virtual_memory().available // GROUP_MEMORY
    except (ImportError, OSError):         # not known: no second app
        room = 1
    return max(1, min(MAX_GROUPS, (os.cpu_count() or 1) // GROUP_CPUS, room))


@dataclass(frozen=True)
class _Test:
    """One test of Playwright's listing: a walk in one viewport."""
    file: str
    titles: tuple[str, ...]
    project: str

    @property
    def walk(self) -> str:
        return " › ".join(self.titles)

    @property
    def unit(self) -> str:
        """What a group is given whole, as a line of a ``--test-list`` file: its spec in that
        viewport. A spec's tests may build on each other (file order, ``mode: 'serial'``)."""
        return f"[{self.project}] › {self.file}"


def _share_out(tests: list[_Test], n: int, seconds: Callable[[_Test], float]) -> list[list[_Test]]:
    """The tests of *n* groups, whole units: the longest first, each to the group with the
    least so far."""
    units: dict[str, list[_Test]] = {}
    for t in tests:
        units.setdefault(t.unit, []).append(t)
    cost = {u: sum(map(seconds, ts)) for u, ts in units.items()}
    groups: list[tuple[float, int, list[_Test]]] = [(0.0, i, []) for i in range(n)]
    for u in sorted(units, key=lambda x: (-cost[x], x)):
        took, i, mine = min(groups, key=lambda g: g[:2])
        mine += units[u]
        groups[i] = (took + cost[u], i, mine)
    return [mine for _t, _i, mine in groups if mine]


@dataclass
class _Part:
    """What a group runs from one fresh start: tests of one start state, all of them or (*lines*,
    what a ``--test-list`` file names) some of its specs, and its command walks."""
    name: str                   # its own among the parts of the target: files are named after it
    state: str
    tests: list[_Test]
    lines: list[str] | None = None
    commands: list[Feature] = field(default_factory=list)


def _parts(states: Mapping[str, list[_Test]], commands: list[Feature], groups: int,
           seconds: Callable[[_Test], float]) -> list[_Part]:
    """Each start state's tests, ``default`` first (with the *commands*), in one part, or in as
    many as keep each near its share of all the seconds over *groups*; walks shorter than an
    app takes to start (``START_S``) are not taken apart."""
    share = max(sum(seconds(t) for ts in states.values() for t in ts) / groups, START_S)
    out = []
    for state in sorted(states, key=lambda s: (s != "default", s)):
        n = min(groups, max(1, math.ceil(sum(map(seconds, states[state])) / share)))
        shares = _share_out(states[state], n, seconds) or [[]]
        for i, tests in enumerate(shares):
            split = len(shares) > 1
            out.append(_Part(f"{state}.{i}" if split else state, state, tests,       # '.': in no state name
                             sorted({t.unit for t in tests}) if split else None,
                             commands if state == "default" and i == 0 else []))
    return out


def _config(sb: Sandbox, folder_copy: Path, rt: Runtime, base_url: str, locale: str,
            out_dir: Path, report: Path, every_window: bool = True) -> Path:
    from urllib.request import pathname2url
    index = (rt.playwright_pkg / "index.mjs").resolve()
    url = "file:" + pathname2url(str(index)) if sys.platform != "win32" else index.as_uri()
    cfg = {
        "testDir": str(folder_copy), "outputDir": str(out_dir), "retries": 1, "workers": 1,
        "timeout": 60_000, "reporter": [["json", {"outputFile": str(report)}]],
        "use": {"baseURL": base_url, "screenshot": "on", "trace": "retain-on-failure",
                "locale": locale,
                "proxy": {"server": sb.browser_proxy()}},
        "projects": [{"name": n, "use": {"viewport": {"width": w, "height": h}}}
                     for n, w, h in VIEWPORTS],
    }
    # No caller key here (no extraHTTPHeaders): the proxy adds it per request, only to the
    # sandbox's own services. A new file, never one at a name a process of the sandbox
    # could have set up (Sandbox.write_new).
    return sb.write_new("playwright.config", ".mjs",
                        f"import {{ defineConfig }} from {json.dumps(url)};\n"
                        f"const config = {json.dumps(cfg)};\n"
                        + ("" if every_window else
                           f"for (const p of config.projects.slice(1)) p.grep = {_SMALL};\n") +
                        "export default defineConfig(config);\n")


def _pw(rt: Runtime, sb: Sandbox, target, args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {**sb.browser_env(target), **rt.env()}
    for name in KEY_ENV:            # not in the Playwright env: the browser proxy adds it
        env.pop(name, None)
    env["PATH"] = str(rt.node.parent) + os.pathsep + env.get("PATH", "")
    proc = sb.popen([str(rt.node), str(rt.playwright_cli), "test", *args], cwd=cwd, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out, _ = proc.communicate(timeout=PLAYWRIGHT_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        _kill_group(proc)
        raise SandboxError("not ready", f"Playwright did not finish in {PLAYWRIGHT_TIMEOUT_S}s") from exc
    except BaseException:
        _kill_group(proc)              # interrupted: Playwright and its browsers go too
        raise
    finally:
        sb._tasks.discard(proc)
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, "")


def _walk_specs(report: dict) -> list[tuple[str, tuple[str, ...], list[str], dict]]:
    """``(file, titles, tags, test)`` for every test of a Playwright JSON report; titles: its
    describe blocks' and its own. The file is the top-level suite's (relative to testDir); a
    spec's own ``file`` is relative to the config's folder and is not used."""
    out = []

    def visit(suite: dict, titles: list[str], file: str) -> None:
        here = titles + ([suite["title"]] if suite.get("title") and suite.get("title") != file else [])
        for spec in suite.get("specs") or []:
            title = (*here, spec["title"])
            tags = list(spec.get("tags") or []) + _STATE_TAG.findall(spec.get("title", ""))
            for t in spec.get("tests") or []:
                out.append((file, title, tags, t))
        for child in suite.get("suites") or []:
            visit(child, here, file)
    for s in report.get("suites") or []:
        visit(s, [], s.get("file") or s.get("title") or "")
    return out


def _state_of(tags: list[str]) -> str:
    for tag in tags:
        m = _STATE_TAG.search(tag if tag.startswith("@") else "@" + tag)
        if m:
            return m.group(1)
    return "default"


_RESULT = {"expected": "pass", "unexpected": "fail", "flaky": "flaky", "skipped": "not_run"}


def contained(paths: list[str], folder: Path) -> list[str]:
    """The paths that are files inside *folder* (a spec may name any file as an
    attachment; only what the replay itself wrote is evidence). The one place an evidence path
    is looked at: the replayed code chose it, so one that cannot be examined (its folder closed,
    a link to itself, no name at all) is left out, never raised."""
    root = Path(folder).resolve()
    out = []
    for raw in paths:
        try:
            p = Path(raw).resolve()
            if p.is_file() and p.is_relative_to(root):
                out.append(str(p))
        except (OSError, ValueError, RuntimeError):     # RuntimeError: a loop of links
            continue
    return out


def _list_states(target, sb: Sandbox, rt: Runtime, folder_copy: Path, base_url: str,
                 files: list[str], every_window: bool = True) -> dict[str, list[_Test]] | None:
    """{start state: the tests tagged for it}, from Playwright's own listing
    (no service needs to run for it); None when Playwright could not list the specs."""
    listing = sb.dir / f"list-{target.id}.json"
    cfg = _config(sb, folder_copy, rt, base_url, target.locale, sb.dir / "out-list", listing, every_window)
    _pw(rt, sb, target, ["--config", str(cfg), "--list", *files], folder_copy)
    try:
        listed = _walk_specs(json.loads(sb.read_new(listing)))
    except (OSError, json.JSONDecodeError):
        return None
    states: dict[str, list[_Test]] = {}
    for file, titles, tags, t in listed:
        states.setdefault(_state_of(tags), []).append(_Test(file, titles, t.get("projectName") or ""))
    return states


def _run_part(target, part: _Part, by_spec: dict[str, Feature], sb: Sandbox, rt: Runtime,
              folder_copy: Path, base_url: str, every_window: bool = True) -> list[dict]:
    """Run the tests of *part* on the running services of *sb*: their results."""
    state = part.state
    report_path = sb.dir / f"report-{target.id}-{part.name}.json"
    out_dir = sb.dir / f"out-{target.id}-{part.name}"
    cfg = _config(sb, folder_copy, rt, base_url, target.locale, out_dir, report_path, every_window)
    args = ["--config", str(cfg)]
    # this state's tests only (by their @start tag)
    if state != "default":
        args += ["--grep", rf"@start:{re.escape(state)}\b"]
    else:
        args += ["--grep-invert", r"@start:(?!default\b)"]
    if part.lines is not None:
        args += ["--test-list", str(sb.write_new("tests", ".txt", "\n".join(part.lines) + "\n"))]
    started = time.monotonic()
    _pw(rt, sb, target, [*args, *sorted({t.file for t in part.tests})], folder_copy)
    try:
        report = json.loads(sb.read_new(report_path))
    except (OSError, json.JSONDecodeError):
        raise SandboxError("launch failed", "Playwright wrote no report") from None
    elapsed = time.monotonic() - started
    results = []
    for file, titles, _tags, test in _walk_specs(report):
        feature = by_spec.get(file)
        if feature is None:
            continue
        runs = test.get("results") or []
        error = next(((r.get("error") or {}).get("message", "") for r in runs if r.get("error")), "")
        evidence = contained([a["path"] for r in runs for a in r.get("attachments") or []
                              if a.get("path") and a.get("name") in ("screenshot", "trace")],
                             sb.dir)
        status = test.get("status") or ""
        results.append({
            "feature": feature.id, "walk": " › ".join(titles), "project": test.get("projectName") or "",
            "result": _RESULT.get(status, "fail"),
            "reason": "skipped by the spec" if status == "skipped" else "",
            "error": re.sub(r"\x1b\[[0-9;]*m", "", error)[:1200],
            "duration_s": round(sum((r.get("duration") or 0) for r in runs) / 1000, 2) or round(elapsed, 2),
            "evidence": evidence})
    return results


def _from_fresh(fmap: FeatureMap, target, part: _Part, by_spec: dict[str, Feature], sb: Sandbox,
                rt: Runtime | None, folder_copy: Path, base_url: str, every_window: bool) -> list[dict]:
    """*part* in the group *sb*: its start state from fresh services, its tests, its commands. A
    result for each: one that has none (the app did not start, Playwright died) is not run, for
    that reason."""
    results, commands, why = [], part.commands, ("launch failed", "the walk was listed but not run")
    try:
        try:
            sb.fresh_start(fmap, target, part.state)
            sb.setup(fmap, target, part.state)
        except SandboxError as exc:
            # a start can depend on the state ({state_dir} in argv, env, ready): only this
            # part's walks are not run
            why, commands = (exc.reason, exc.detail), []
            results += _not_run(part.commands, *why)
        else:
            if part.tests:
                try:
                    results += _run_part(target, part, by_spec, sb, rt, folder_copy, base_url, every_window)
                except SandboxError as exc:
                    why = (exc.reason, exc.detail)
        ran = {(r["feature"], r["walk"], r["project"]) for r in results}
        for t in part.tests:
            f = by_spec[t.file]
            if (f.id, t.walk, t.project) not in ran:
                results.append({**_not_run([f], *why)[0], "walk": t.walk, "project": t.project})
        return results + [_command(target, f, sb) for f in commands]
    finally:
        sb.stop()


def _in_groups(fmap: FeatureMap, target, parts: list[_Part], groups: int, sb: Sandbox,
               cost: Callable[[_Part], float], run: Callable[[_Part, Sandbox], list[dict]]) -> list[dict]:
    """*run* for every one of *parts*, in *groups* at once (module doc); *sb* is the first. The
    results in the order of *parts*."""
    try:
        while len(sb.groups) + 1 < min(groups, len(parts)):
            sb.group(fmap, target)
    except SandboxError:
        pass                               # no port left: as many as there are
    results: dict[int, list[dict]] = {}
    left = deque(range(len(parts)))
    if sb.groups:
        left = deque(sorted(left, key=lambda i: -cost(parts[i])))

    def group(g: Sandbox) -> None:
        while left and not g.closing:
            try:
                i = left.popleft()
            except IndexError:             # another group took the last one
                return
            results[i] = run(parts[i], g)

    if not sb.groups:
        group(sb)
    else:
        pool = ThreadPoolExecutor(max_workers=len(sb.groups) + 1, thread_name_prefix="feature-map-group")
        try:
            done, _ = wait([pool.submit(group, g) for g in (sb, *sb.groups)], return_when=FIRST_EXCEPTION)
            for f in done:
                f.result()
        except BaseException:
            sb.halt()                      # the groups' threads end when what they wait for does
            raise
        finally:
            pool.shutdown()                # none is left to write in a sandbox the caller removes
    return [r for i in sorted(results) for r in results[i]]


def _target(fmap: FeatureMap, target, features: list[Feature], sb: Sandbox,
            rt: Runtime | None, folder_copy: Path, took: Mapping[str, float],
            every_window: bool = True) -> list[dict]:
    """Every selected walk of *target*: prepare once, then each part (``_parts``) from fresh
    services, in groups at once where the target allows it. An environment failure is a not_run
    result, never raised."""
    commands = [f for f in features if f.run]
    by_spec = {f.spec: f for f in features if f.spec}
    sb.runtime = str(rt.folder) if rt is not None else ""
    try:
        sb.prepare(fmap, target)
    except SandboxError as exc:
        return _not_run(features, exc.reason, exc.detail)
    results: list[dict] = []
    states: dict[str, list[_Test]] = {}
    base_url = ""
    if by_spec:
        why = ("bad file", "Playwright could not list the specs")
        try:
            base_url = loopback_url(sb.expand(target.base_url or "http://127.0.0.1/"), "base_url")
            listed = _list_states(target, sb, rt, folder_copy, base_url, sorted(by_spec),
                                  every_window)
        except SandboxError as exc:
            listed, why = None, (exc.reason, exc.detail)
        if listed is None:
            results += _not_run(list(by_spec.values()), *why)
        else:
            found = {s: [t for t in ts if t.file in by_spec] for s, ts in listed.items()}
            states = {s: ts for s, ts in found.items() if ts}
            some = {t.file for ts in states.values() for t in ts}
            results += _not_run([f for spec, f in by_spec.items() if spec not in some],
                                "bad file", "the spec holds no test")
    if commands:
        states.setdefault("default", [])
    for state in [s for s in states if s not in target.start_states]:
        specs = {t.file for t in states.pop(state)}
        results += _not_run([by_spec[f] for f in sorted(specs)] + (commands if state == "default" else []),
                            "bad file", f"target {target.id} has no start state {state}")

    def seconds(t: _Test) -> float:
        return took.get(walk_key(by_spec[t.file].id, t.walk, t.project), UNKNOWN_S)

    groups = _group_count(target)
    if groups > 1 and states and not sb.serve(fmap, target):
        groups = 1
    parts = _parts(states, commands, groups, seconds)
    try:
        return results + _in_groups(
            fmap, target, parts, groups, sb, lambda p: sum(map(seconds, p.tests)),
            lambda p, g: _from_fresh(fmap, target, p, by_spec, g, rt, folder_copy, base_url, every_window))
    finally:
        sb.end_groups()                    # they have this target's ports


def _command(target, feature: Feature, sb: Sandbox) -> dict:
    argv = [sb.expand(a) for a in feature.run or ()]
    log = sb.log_path(f"{target.id}-walk-{feature.id}.log")   # where Sandbox._run writes it
    started = time.monotonic()
    try:
        sb._run(argv, target, "fail", f"walk-{feature.id}")
        result, error = "pass", ""
    except SandboxError as exc:
        if exc.reason.startswith("needs "):
            return {**_not_run([feature], exc.reason, exc.detail)[0]}
        result, error = "fail", exc.detail
    return {"feature": feature.id, "walk": feature.title, "project": "command", "result": result,
            "reason": "", "error": error[:1200], "duration_s": round(time.monotonic() - started, 2),
            "evidence": contained([str(log)], sb.dir)}


def _seconds(took: Mapping[str, float]) -> dict[str, float]:
    """*took* as the plan carries it into a namespace: a walk's key and its seconds, a finite
    number not below 0, nothing else."""
    out = {}
    for key, value in took.items():
        if isinstance(key, str) and isinstance(value, (int, float)) and not isinstance(value, bool) \
                and math.isfinite(value) and value >= 0:
            out[key] = float(value)
    return out


def _inside(ns, root: Path, sb: Sandbox, sel: Selection, folder_copy: Path,
            rt: Runtime | None, took: Mapping[str, float]) -> tuple[list[dict], bool]:
    """Every selected walk in the private namespace *ns* (``replay_ns.run``), over the sandbox
    this process made: a result for each feature, and whether the namespace has ended.
    *took* goes in with the plan, so the groups are evened there as outside (``_share_out``)."""
    from core.feature_map import replay_ns
    features = sel.features
    plan = {"every_window": sel.every_window,
            "features": folder_copy.relative_to(sb.dir).as_posix(), "ids": [f.id for f in features],
            "web": rt is not None, "key": sb.person_key, "took": _seconds(took)}
    try:
        results, ended = replay_ns.run(ns, root, sb.dir, plan,
                                       rt.folder if rt is not None else None)
    except (replay_ns.InsideFailed, replay_user.Unavailable, OSError) as exc:
        return _not_run(features, "launch failed", str(exc)), True      # no evidence to trust
    have = {r["feature"] for r in results}
    results += _not_run([f for f in features if f.id not in have], "launch failed",
                        "the replay's namespace gave no result for it")
    return results, ended


def replay(fmap: FeatureMap, root: Path, sel: Selection, *, keep: bool = False,
           took: Mapping[str, float] | None = None) -> tuple[list[dict], Path | None]:
    """Replay the selected features of *fmap* against a sandbox copy of *root*. *took*: the
    seconds each walk took last time by ``ledger.walk_key``, to even the groups.
    Returns ``(results, sandbox_dir)``. Every service is stopped before it returns; the
    sandbox directory is left for the caller, because evidence paths point into it: the
    caller copies the evidence, then removes the directory (unless ``--keep``). When it
    raises, it removes the directory itself unless *keep* (the caller's ``--keep``)."""
    if not sel.features:
        return [], None
    root = Path(root)
    needs_web = any(f.spec for f in sel.features)
    rt = None
    from core.feature_map import replay_ns     # not at the top: its inside part imports this module
    # the boundary first: a machine that has none for the repo's code fetches no runtime for
    # it, and every walk says why
    try:
        ns, facts = replay_ns.choose()
    except replay_user.Unavailable as exc:
        return _not_run(sel.features, "runtime unavailable", exc.reason), None
    if needs_web:
        try:
            rt = ensure()
        except RuntimeUnavailable as exc:
            web = [f for f in sel.features if f.spec]
            rest = [f for f in sel.features if not f.spec]
            results = _not_run(web, "runtime unavailable", exc.reason)
            if rest:
                more, sbdir = replay(fmap, root, Selection(rest, sel.every_window), keep=keep, took=took)
                return results + more, sbdir
            return results, None
    # who the sandbox's processes run as: the person (in a private namespace, ns, where the
    # machine needs a boundary and has them), or the replay user, checked first; it must reach
    # the pinned runtime too
    reach = ([rt.node, rt.playwright_cli, *filter(None, [headless_shell(rt)])]
             if rt is not None else [])
    parent = replay_user.sandbox_parent()
    if parent is not None:
        reach.append(parent)              # the sandbox is made there (Sandbox.__enter__)
    try:
        user = replay_user.resolve(reach, facts=facts) if ns is None else None
    except replay_user.Unavailable as exc:
        return _not_run(sel.features, "runtime unavailable", exc.reason), None
    in_repo = fmap.folder.resolve().is_relative_to(root.resolve())
    results: list[dict] = []
    ended = True                # every process of a private namespace is gone (none was made)
    sb = Sandbox(root, keep=True, user=user)
    try:
        sb.__enter__()
    except replay_user.Unavailable as exc:
        if sb.dir:
            shutil.rmtree(sb.dir, ignore_errors=True)
        return _not_run(sel.features, "runtime unavailable", exc.reason), None
    except (subprocess.SubprocessError, OSError) as exc:
        if sb.dir:
            shutil.rmtree(sb.dir, ignore_errors=True)
        return _not_run(sel.features, "launch failed", f"the checkout could not be copied: {exc}"), None
    try:
        if in_repo:
            folder_copy = sb.checkout / fmap.folder.resolve().relative_to(root.resolve())
        else:
            folder_copy = sb.dir / "features"
            shutil.copytree(fmap.folder, folder_copy, ignore=shutil.ignore_patterns("node_modules"))
        if ns is not None:
            results, ended = _inside(ns, root, sb, sel, folder_copy, rt, took or {})
        else:
            sb.features = folder_copy               # fixtures are copied from here
            if needs_web:
                _link_pinned(folder_copy, rt)
            by_target: dict[str, list[Feature]] = {}
            for f in sel.features:
                by_target.setdefault(f.target, []).append(f)
            for tid in sorted(by_target):
                results += _target(fmap, fmap.targets[tid], by_target[tid], sb, rt, folder_copy,
                                   took or {}, sel.every_window)
    except BaseException as exc:
        # nothing is returned, so no caller can remove it: stop its services, then remove
        # it, or (keep) name it on the exception so the caller can report where it is
        sb.halt()
        sb.stop_user()
        if keep:
            exc.sandbox_dir = str(sb.dir)
        else:
            sb._remove(sb.dir)
        raise
    finally:
        sb.halt()
        clean = sb.stop_user() and ended   # nothing the replay user started outlives the replay
        sb.close_proxy()
        sb.close_logs()
    if not clean:
        # a process of the replay user, or of the namespace, may still be changing the
        # sandbox: its files are not copied out as evidence (a link swapped in would copy one
        # of the person's files)
        for r in results:
            if r.get("evidence"):
                r["evidence"] = []
                r["error"] = ((r.get("error") or "") + " [evidence dropped: a process of the "
                              + ("replay user" if ns is None else "namespace")
                              + " outlived the replay]").strip()
    return results, sb.dir
