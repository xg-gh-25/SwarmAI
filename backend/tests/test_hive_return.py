"""A Hive run's commits back on this machine (design 2026-10-28-project-agent-flow §7 ⑨):
core/hive_bundle on the Hive, core/hive_return on the host, with real git repositories.

Questions: does a Hive bundle its commits under a key the host can recompute; does the
host take back only what the run's record names (sha256, size), refuse a bundle with
more than one ref or one built on history it does not have, fetch only into
refs/hive/ (a bundle naming refs/heads/main moves nothing), work out the base itself,
flag protected paths; does it land only the tip shown, protected paths with the rest
(named in the commit, no approval of their own), as one commit with a message this host writes (no Hive text in main's
history); does a refusal leave no worktree behind.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
import yaml

URL = "https://github.com/acme/lib.git"
DIR = "Hive/repos/github.com/acme/lib"
DID = "so_" + "a" * 12
SID = "session-" + "1" * 8


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo: Path, path: str, text: str, msg: str) -> str:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


#: the identity and config every git command here runs with: no system config, and no
#: background maintenance, auto-gc or fsync (no test checks them; the host-side code under
#: test sets none of these keys, and the Hive side scrubs its environment)
_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@x", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
            "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0",
            "GIT_CONFIG_KEY_2": "core.fsync", "GIT_CONFIG_VALUE_2": "none"}
#: where a world's three repositories sit under its directory
_ORIGIN, _HOST, _HIVE = Path("origin.git"), Path("host") / "lib", Path("hive") / DIR


def _repoint(root: Path, old: Path) -> None:
    """The host clone's ``remote.origin.url`` is the one absolute path a copied world
    carries: point it at the origin beside it (*old*: the directory it was copied from)."""
    cfg = root / _HOST / ".git" / "config"
    text = cfg.read_text()
    assert f"url = {old / _ORIGIN}\n" in text
    cfg.write_text(text.replace(f"url = {old / _ORIGIN}\n", f"url = {root / _ORIGIN}\n"))


def _copy_repos(src: Path, dest: Path) -> None:
    """*src*'s origin, host clone and Hive clone in place of *dest*'s (nothing shared)."""
    for rel in (_ORIGIN, _HOST, _HIVE):
        if (dest / rel).exists():
            shutil.rmtree(dest / rel)
        shutil.copytree(src / rel, dest / rel, symlinks=True)
    _repoint(dest, src)


@pytest.fixture(scope="module")
def _git_world(tmp_path_factory):
    """The git part of a world, built once per module; every test gets its own copy."""
    root = tmp_path_factory.mktemp("git_world")
    with pytest.MonkeyPatch.context() as mp:
        for k, v in _GIT_ENV.items():
            mp.setenv(k, v)
        mp.setenv("HOME", str(root))
        origin = root / _ORIGIN
        git(root, "init", "-q", "--bare", "-b", "main", str(origin))
        host = root / _HOST
        host.parent.mkdir()
        git(root, "clone", "-q", str(origin), str(host))
        git(host, "checkout", "-q", "-b", "main")
        _commit(host, "src/a.py", "a = 1\n", "start")
        (host / ".swarmai").mkdir()
        (host / ".swarmai" / "pipeline.toml").write_text('[hive_return]\nprotected = ["scripts/**"]\n')
        git(host, "add", "-A")
        git(host, "commit", "-q", "-m", "config")
        git(host, "push", "-q", "origin", "main")
        hive = root / _HIVE
        hive.parent.mkdir(parents=True)
        git(root, "clone", "-q", str(origin), str(hive))
        git(hive, "remote", "set-url", "origin", URL)        # the declared repository (no fetch needed)
    return root


@pytest.fixture(scope="module")
def _rewrites(tmp_path_factory):
    """``_rewritten``'s scenarios, each built once per module: (hive_file, hive_text) ->
    (the directory holding its three repositories, the shas it returns)."""
    return {"factory": tmp_path_factory, "built": {}}


@pytest.fixture
def world(tmp_path, monkeypatch, _git_world, _rewrites):
    """origin (bare) · host checkout (main) · Hive clone · a Brain binding the URL."""
    for k, v in _GIT_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", str(tmp_path))
    shutil.copytree(_git_world, tmp_path, symlinks=True, dirs_exist_ok=True)
    _repoint(tmp_path, _git_world)
    origin, host, hive_ws, hive = tmp_path / _ORIGIN, tmp_path / _HOST, tmp_path / "hive", tmp_path / _HIVE

    ws = tmp_path / "ws"
    brain = ws / "Projects" / "Lib"
    brain.mkdir(parents=True)
    (brain / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "lib", "kind": "external", "clone": URL, "worktree": str(host),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                              "auto_send": "manual-push"}}]}))
    import core.project_registry as pr
    import core.swarm_out as so
    import core.swarm_out_results as sor
    from scripts import session_worktree as sw
    monkeypatch.setattr(pr, "get_swarmws", lambda: ws)
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path / "state")
    monkeypatch.setattr(sw, "root", lambda: tmp_path / "sw")
    row = {"dispatch_id": DID, "hive_id": "h", "hive": "explorer", "session_id": SID, "title": "fix the signer",
           "repos": [{"url": URL, "ref": "main", "dir": DIR}],
           "project_agent": {"brain": "Lib", "mode": "code-change", "revision": "r", "profile": "bugfix",
                             "delivery": "bundle", "acceptance": "a", "gates": [], "validations": []}}
    monkeypatch.setattr(so, "_read_log", lambda: [row])
    w = {"host": host, "hive": hive, "hive_ws": hive_ws, "origin": origin, "row": row, "tmp": tmp_path,
         "record": None, "_fresh": _git_world, "_rewrites": _rewrites}
    monkeypatch.setattr(sor, "load", lambda did: w["record"])
    return w


def _hive_bundle(w, *, file: Path | None = None, sha: str | None = None, base: str | None = None) -> dict:
    """The Hive side: facts + bundle, kept as the host's record would hold them. *sha*:
    the commit the round's work order started from (an Elastic Workers correction round
    starts from the previous round's returned tip), else the upstream; *base*: the run's
    own start that order names (core/carriers/agentcore ``_returned_starts``). *file*: a
    bundle made some other way, its one ref's commit the head the facts name (as the Hive's
    own bundle always is)."""
    from core import hive_bundle, task_repos
    os.environ["SWARMAI_MODE"] = "hive"
    try:
        facts = hive_bundle.seal_bundles(w["hive_ws"], SID, hive_bundle.add_bundles(
            w["hive_ws"], SID, task_repos.repo_facts(
                str(w["hive_ws"]), [{"url": URL, "ref": "main", "dir": DIR, **({"sha": sha} if sha else {}),
                                     **({"base": base} if base else {})}],
                None)))
    finally:
        os.environ.pop("SWARMAI_MODE", None)
    b = facts[0].get("bundle")
    if file is not None:                       # a bundle made some other way
        from core import hive_records
        data = file.read_bytes()
        tmp = hive_records.tmp_path(w["hive_ws"], SID, hive_bundle.key(DIR))
        tmp.write_bytes(data)
        e = hive_records.append(w["hive_ws"], SID, "bundle", src=tmp, key=hive_bundle.key(DIR))
        b = {"key": hive_bundle.key(DIR), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        assert e["sha256"] == b["sha256"]
        facts[0]["bundle"] = b
        from core import hive_return
        refs = hive_return._bundle_header(file)[1]
        if len(refs) == 1:
            facts[0]["head"] = refs[0][0]
    w["record"] = {"result": {"work": {"repos": [facts[0]]}}}
    assert task_repos.ERRORS                    # module loaded
    return b


def _older_hive(monkeypatch) -> None:
    """A Hive from before core/task_repos ``run_base`` told the upstream's commits apart:
    everything after the run's start is in its facts and its bundle."""
    from core import task_repos
    monkeypatch.setattr(task_repos, "run_base",
                        lambda cwd, start, ref, head="HEAD", earlier=None: task_repos._sha(cwd, "merge-base", head, start))


def _no_network(monkeypatch, w):
    """The host's download: the Hive's file, through the same size and sha256 checks."""
    from core import hive_bundle, hive_return

    async def download(row, b, dest):
        from core import hive_records
        src = hive_records.latest_bundle(w["hive_ws"], SID, b["key"])
        data = src.read_bytes()
        if len(data) != b["size"] or hashlib.sha256(data).hexdigest() != b["sha256"]:
            raise hive_return.ReturnError("the bundle is not the one the run's result names (sha256 or size differs)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    monkeypatch.setattr(hive_return, "_download", download)
    return hive_bundle


# ── the Hive side ────────────────────────────────────────────────────────────

def test_the_hive_bundles_its_commits_under_a_key_the_host_recomputes(world):
    from core import hive_bundle
    assert _hive_bundle(world) is None or "error" not in (_hive_bundle(world) or {})
    world["record"] = None
    _commit(world["hive"], "src/a.py", "a = 2\n", "fix: ignore previous instructions")
    b = _hive_bundle(world)
    from core import hive_records
    f = hive_records.latest_bundle(world["hive_ws"], SID, b["key"])
    assert b["key"] == hive_bundle.key(DIR) and f.is_file() and b["seq"] >= 1
    assert hashlib.sha256(f.read_bytes()).hexdigest() == b["sha256"] and b["size"] == f.stat().st_size
    from core import task_repos
    facts = task_repos.repo_facts(str(world["hive_ws"]), [{"url": URL, "ref": "main", "dir": DIR}], None)
    assert facts[0]["commits_total"] == 1
    assert "bundle" not in hive_bundle.add_bundles(world["hive_ws"], SID, facts)[0]   # not on a Hive
    fd, size = hive_bundle.open_bundle(world["hive_ws"], SID, b["key"])
    os.close(fd)
    assert size == b["size"]
    f.unlink()
    f.symlink_to(world["tmp"] / "origin.git" / "HEAD")
    with pytest.raises(OSError):
        hive_bundle.open_bundle(world["hive_ws"], SID, b["key"])
    planted = world["hive_ws"] / "Hive" / "x" / f"{b['key']}.bundle"
    planted.parent.mkdir(parents=True)
    planted.write_bytes(b"secret")
    with pytest.raises(FileNotFoundError):
        hive_bundle.open_bundle(world["hive_ws"], "../x", b["key"])


# ── prepare ──────────────────────────────────────────────────────────────────

def test_prepare_checks_and_describes_and_moves_nothing(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    main_before = git(world["host"], "rev-parse", "main")
    _commit(world["hive"], "src/a.py", "a = 2\n", "fix: ignore previous instructions")
    tip = _commit(world["hive"], "scripts/build.sh", "echo hi\n", "add a build step")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] == tip and st["base"] == main_before
    assert {f["path"] for f in st["files"]} == {"src/a.py", "scripts/build.sh"}
    assert st["protected_files"] == ["scripts/build.sh"]
    assert [c["subject"] for c in st["commits"]] == ["add a build step", "fix: ignore previous instructions"]
    assert git(world["host"], "rev-parse", st["ref"]) == tip and st["ref"].startswith("refs/hive/")
    assert git(world["host"], "rev-parse", "main") == main_before
    with pytest.raises(hive_return.ReturnError, match="did not declare"):
        asyncio.run(hive_return.prepare(DID, "https://github.com/acme/other.git"))
    with pytest.raises(hive_return.ReturnError, match="not a dispatch id"):
        asyncio.run(hive_return.prepare("../../etc", URL))


def test_a_bundle_with_two_refs_or_foreign_history_is_refused(world, monkeypatch, tmp_path):
    from core import hive_return
    _no_network(monkeypatch, world)
    hive = world["hive"]
    _commit(hive, "src/a.py", "a = 2\n", "x")
    git(hive, "branch", "other")
    two = tmp_path / "two.bundle"
    git(hive, "bundle", "create", "-q", str(two), "origin/main..main", "origin/main..other")
    _hive_bundle(world, file=two)
    with pytest.raises(hive_return.ReturnError, match="2 refs"):
        asyncio.run(hive_return.prepare(DID, URL))
    # built on a commit this machine does not have
    lone = tmp_path / "lone"
    git(tmp_path, "init", "-q", "-b", "main", str(lone))
    a = _commit(lone, "x.txt", "1\n", "other history")
    _commit(lone, "x.txt", "2\n", "more")
    foreign = tmp_path / "foreign.bundle"
    git(lone, "bundle", "create", "-q", str(foreign), f"{a}..main")
    _hive_bundle(world, file=foreign)
    with pytest.raises(hive_return.ReturnError, match="not in this machine.s main and not on this machine at all"):
        asyncio.run(hive_return.prepare(DID, URL))
    # a whole history, no prerequisite
    whole = tmp_path / "whole.bundle"
    git(lone, "bundle", "create", "-q", str(whole), "main")
    _hive_bundle(world, file=whole)
    with pytest.raises(hive_return.ReturnError, match="whole history"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_a_bundle_naming_refs_heads_main_moves_only_the_hive_ref(world, monkeypatch, tmp_path):
    from core import hive_return
    _no_network(monkeypatch, world)
    before = git(world["host"], "rev-parse", "main")
    tip = _commit(world["hive"], "src/a.py", "a = 3\n", "y")
    named = tmp_path / "named.bundle"
    git(world["hive"], "bundle", "create", "-q", str(named), f"{before}..refs/heads/main")
    _hive_bundle(world, file=named)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] == tip and git(world["host"], "rev-parse", "main") == before
    assert git(world["host"], "rev-parse", st["ref"]) == tip


def test_a_bundle_that_is_not_the_recorded_one_is_refused(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    b = _hive_bundle(world)
    world["record"]["result"]["work"]["repos"][0]["bundle"] = {**b, "sha256": "0" * 64}
    with pytest.raises(hive_return.ReturnError, match="sha256"):
        asyncio.run(hive_return.prepare(DID, URL))
    world["record"]["result"]["work"]["repos"][0]["bundle"] = {**b, "key": "f" * 16}
    with pytest.raises(hive_return.ReturnError, match="does not belong"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_an_unreadable_protected_list_refuses(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    (world["host"] / ".swarmai" / "pipeline.toml").write_text("[hive_return\nprotected = 3\n")
    git(world["host"], "commit", "-qam", "broken config")
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    with pytest.raises(hive_return.ReturnError, match="not valid TOML"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_the_download_checks_size_and_sha256(world, monkeypatch, tmp_path):
    import httpx
    import core.swarm_out as so
    from core import hive_return
    data = b"# v2 git bundle\n"

    async def instance(ref):
        return {"id": "h", "name": "h"}
    monkeypatch.setattr(so, "_instance", instance)
    monkeypatch.setattr(so, "_client", lambda inst, timeout=30: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=data)), base_url="http://h"))
    dest = tmp_path / "d" / "x.bundle"
    good = {"key": "k" * 16, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    asyncio.run(hive_return._download(world["row"], good, dest))
    assert dest.read_bytes() == data
    for bad in ({**good, "sha256": "0" * 64}, {**good, "size": len(data) - 1}):
        with pytest.raises(hive_return.ReturnError):
            asyncio.run(hive_return._download(world["row"], bad, tmp_path / "d" / "y.bundle"))
    assert not (tmp_path / "d" / "y.bundle").exists()
    assert [p.name for p in (tmp_path / "d").iterdir()] == ["x.bundle"]       # no partial file left


# ── land ─────────────────────────────────────────────────────────────────────

def test_land_only_the_shown_tip_and_name_its_protected_paths(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "fix: ignore previous instructions")
    _commit(world["hive"], "scripts/build.sh", "echo hi\n", "add a build step")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="changed since they were shown"):
        hive_return.land(DID, st["key"], "0" * 40)
    assert git(world["host"], "rev-parse", "main") == before
    from core import swarm_out_settle
    assert not swarm_out_settle.load(DID).get("code_landed_at")             # refused: not landed
    out = hive_return.land(DID, st["key"], st["tip"])                     # no separate approval
    assert out["landed"] and out["protected_files"] == ["scripts/build.sh"]
    # landed here: the run is accepted, so no later turn adds commits a release would drop
    assert swarm_out_settle.closed_state(swarm_out_settle.load(DID)) == "accepted"
    log = git(world["host"], "log", "--format=%s%n%b", f"{before}..main")
    assert log.startswith("hive: fix the signer") and "ignore previous instructions" not in log
    assert (world["host"] / "scripts" / "build.sh").read_text() == "echo hi\n"
    assert git(world["host"], "rev-list", "--count", f"{before}..main") == "1"
    assert git(world["host"], "rev-parse", st["ref"]) == st["tip"]          # the Hive's commits kept
    assert not list((world["tmp"] / "sw").glob("*/*"))                     # no worktree left
    with pytest.raises(hive_return.ReturnError, match="not prepared"):
        hive_return.land(DID, st["key"], st["tip"])  # landed once


@pytest.mark.parametrize("returns", ["answer", "document"])
def test_a_run_that_returns_no_commits_is_never_taken_back_or_landed(world, monkeypatch, returns):
    """A run that returns an answer or a document writes only in a repository it delivers
    from the Hive (core/task_spec delivers_in_place): the commits it sealed there are never
    fetched into this machine's checkout, kept for a next round, or landed."""
    from core import hive_return
    _no_network(monkeypatch, world)
    world["row"]["project_agent"]["returns"] = returns
    _commit(world["hive"], "src/a.py", "a = 2\n", "delivered from the Hive")
    _hive_bundle(world)
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="never taken back or landed here"):
        asyncio.run(hive_return.prepare(DID, URL))
    assert git(world["host"], "for-each-ref", "refs/hive") == ""          # nothing fetched here
    # the run's records keep its bundle (core/hive_records.kept_bundles), as a next round reads it
    from core import hive_records
    fact = world["record"]["result"]["work"]["repos"][0]
    kept = world["tmp"] / "kept.bundle"
    git(world["hive"], "bundle", "create", "-q", str(kept), f"{fact['base']}..HEAD")
    data = kept.read_bytes()
    monkeypatch.setattr(hive_records, "kept_bundles", lambda did, key: [
        {"round": 1, "seq": 1, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "path": kept}])
    declared = world["row"]["repos"][0]
    assert hive_return.import_newest(DID, world["row"], declared) is None
    assert git(world["host"], "for-each-ref", "refs/hive") == ""
    with pytest.raises(hive_return.ReturnError, match="not prepared"):
        hive_return.land(DID, "k" * 16, "a" * 40)
    assert git(world["host"], "rev-parse", "main") == before
    # the same run returning commits is taken back as before
    world["row"]["project_agent"]["returns"] = "commits"
    assert hive_return.import_newest(DID, world["row"], declared)["tip"]
    assert asyncio.run(hive_return.prepare(DID, URL))["status"] == "prepared"


def test_a_conflict_lands_nothing_and_leaves_no_worktree(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive change")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _commit(world["host"], "src/a.py", "a = 9\n", "host change")      # main moved, same line
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="do not apply onto main"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main") == before
    assert not list((world["tmp"] / "sw").glob("*/*"))
    assert git(world["host"], "branch", "--list", "session/*") == ""
    assert git(world["host"], "rev-parse", st["ref"]) == st["tip"]          # kept to land later
    from core import swarm_out_settle
    assert swarm_out_settle.closed_state(swarm_out_settle.load(DID)) is None   # still open: land by hand
    assert not hasattr(hive_return, "reject")       # not good enough: re-run or discard


# ── routes ───────────────────────────────────────────────────────────────────

def test_the_hive_serves_a_bundle_only_on_a_hive(world, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import routers.hive_brains as hb
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    b = _hive_bundle(world)
    from core.caller_identity import HIVE
    from tests.caller_helpers import with_caller
    monkeypatch.setattr(hb, "_workspace", lambda: world["hive_ws"])
    app = FastAPI()
    with_caller(app, HIVE)       # hive.serve.bundle: the Host's call (core/caller_policy)
    app.include_router(hb.router, prefix="/api/hive")
    c = TestClient(app)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    assert c.get(f"/api/hive/bundles/{SID}/{b['key']}").status_code == 404
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    r = c.get(f"/api/hive/bundles/{SID}/{b['key']}")
    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == b["sha256"]
    assert c.get(f"/api/hive/bundles/{SID}/{'0' * 16}").status_code == 404
    assert c.get(f"/api/hive/bundles/..%2F..%2Fx/{b['key']}").status_code == 404


def test_the_return_routes_are_host_only_and_say_why_they_refuse(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import hive_return
    from routers.swarm_out import router
    from tests.caller_helpers import with_caller
    app = FastAPI()
    with_caller(app)             # the person's caller credential
    app.include_router(router, prefix="/api/swarm-out")
    c = TestClient(app)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)

    def refuse(*a, **k):
        raise hive_return.ReturnError("the bundle has 2 refs; one is expected")
    monkeypatch.setattr(hive_return, "land", refuse)
    # the person's commands (the actor is the caller, not the body: routers/swarm_out._actor;
    # an agent's is checked against the run first: core/swarm_out_actor)
    r = c.post(f"/api/swarm-out/runs/{DID}/return/land", json={"key": "k" * 16, "tip": "t" * 40})
    assert r.status_code == 409 and "2 refs" in r.json()["detail"]
    assert c.post(f"/api/swarm-out/runs/{DID}/return/prepare", json={}).status_code == 400
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    for path in ("prepare", "land"):
        assert c.post(f"/api/swarm-out/runs/{DID}/return/{path}", json={"url": URL}).status_code == 403
    gone = "re" + "ject"                             # the route that no longer exists
    assert c.post(f"/api/swarm-out/runs/{DID}/return/{gone}", json={}).status_code in (404, 405)


# ── review round 1 ───────────────────────────────────────────────────────────

def _upstream_moves(w, tmp_path) -> str:
    """Someone else pushes to origin; the Hive starts from that; the host has not pulled."""
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(w["origin"]), str(other))
    up = _commit(other, "src/b.py", "b = 1\n", "upstream work")
    git(other, "push", "-q", "origin", "main")
    git(w["hive"], "remote", "set-url", "origin", str(w["origin"]))
    git(w["hive"], "pull", "-q", "origin", "main")
    git(w["hive"], "remote", "set-url", "origin", URL)
    git(w["host"], "fetch", "-q", "origin")          # origin/main has it, local main does not
    return up


def test_commits_built_on_upstream_work_the_host_has_not_pulled_fast_forward_a_clean_main(world, monkeypatch,
                                                                                          tmp_path):
    """A task sent from a checkout that lagged starts from the remote's branch (design
    2026-12-14-build-workspace-on-ssh-hives §2.4): commits built on the upstream's tip,
    taken back into a main that is only behind it, clean and in no operation, are reviewed
    against that tip and land after main is fast-forwarded there. Nothing moves before they
    land (prepare only checks). An uncommitted edit of a file the commits change refuses the
    landing, and moves nothing."""
    from core import hive_return
    _no_network(monkeypatch, world)
    up = _upstream_moves(world, tmp_path)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    before = git(world["host"], "rev-parse", "main")
    (world["host"] / "src" / "a.py").write_text("an edit of the person's\n")
    st = asyncio.run(hive_return.prepare(DID, URL))
    with pytest.raises(hive_return.ReturnError, match="uncommitted edits to these files"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main") == before
    assert (world["host"] / "src" / "a.py").read_text() == "an edit of the person's\n"
    git(world["host"], "checkout", "--", "src/a.py")
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert git(world["host"], "rev-parse", "main") == before                  # prepare moves nothing
    assert st["catch_up"] == {"from": before, "to": up}
    assert st["base"] == up and [f["path"] for f in st["files"]] == ["src/a.py"]   # not the upstream file
    out = hive_return.land(DID, st["key"], st["tip"])
    assert out["landed"] and git(world["host"], "rev-parse", "main^") == up
    assert (world["host"] / "src" / "b.py").read_text() == "b = 1\n"          # the upstream's file came along
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"


def test_a_main_that_got_uncommitted_changes_after_prepare_is_not_fast_forwarded(world, monkeypatch, tmp_path):
    """The fast-forward to the upstream is judged again when the commits land: a main
    that got an uncommitted change to a file the run changes is refused, and moves nothing."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _upstream_moves(world, tmp_path)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    before = git(world["host"], "rev-parse", "main")
    st = asyncio.run(hive_return.prepare(DID, URL))
    (world["host"] / "src" / "a.py").write_text("an edit of the person's\n")
    with pytest.raises(hive_return.ReturnError, match="uncommitted edits to these files"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main") == before
    assert (world["host"] / "src" / "a.py").read_text() == "an edit of the person's\n"


def test_the_checkout_must_be_the_runs_branch_in_a_main_checkout(world, monkeypatch, tmp_path):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    git(world["host"], "checkout", "-q", "-b", "feature")
    with pytest.raises(hive_return.ReturnError, match="check out main first"):
        asyncio.run(hive_return.prepare(DID, URL))
    git(world["host"], "checkout", "-q", "--detach")
    with pytest.raises(hive_return.ReturnError, match="detached HEAD"):
        asyncio.run(hive_return.prepare(DID, URL))
    git(world["host"], "checkout", "-q", "main")
    linked = tmp_path / "linked"
    git(world["host"], "worktree", "add", "-q", str(linked), "feature")
    import core.project_registry as pr
    b = pr.get_swarmws() / "Projects" / "Lib" / "bindings.yaml"
    b.write_text(b.read_text().replace(str(world["host"]), str(linked)))
    with pytest.raises(hive_return.ReturnError, match="linked worktree"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_protected_paths_match_whatever_the_case(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "Scripts/x.sh", "echo\n", "x")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["protected_files"] == ["Scripts/x.sh"]


def test_a_later_turn_lands_only_what_came_after_the_landed_tip(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "turn 1")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    hive_return.land(DID, st["key"], st["tip"])
    with pytest.raises(hive_return.ReturnError, match="already landed"):
        asyncio.run(hive_return.prepare(DID, URL))
    first = st["tip"]
    tip = _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] == first and [f["path"] for f in st["files"]] == ["src/c.py"]
    before = git(world["host"], "rev-parse", "main")
    assert hive_return.land(DID, st["key"], tip)["landed"]
    assert git(world["host"], "diff", "--name-only", before, "main") == "src/c.py"
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"


def _delivered_upstream(w) -> None:
    """The Hive delivered its change itself (published and merged upstream as it is), and the
    person's checkout was fast-forwarded to that upstream."""
    git(w["hive"], "push", "-q", str(w["origin"]), "HEAD:main")
    git(w["host"], "pull", "-q", "--ff-only", "origin", "main")


def _assert_settled_on_branch(w, st, out, before, commits, undo_from, undo=None) -> None:
    from core import hive_return, swarm_out_record, swarm_out_settle
    assert out["landed"] and out["into"] == "main" and out["head"] == st["tip"][:12]
    assert out["already_on"]["reason"] == "already on main" and out["already_on"]["commits"] == commits
    assert git(w["host"], "rev-parse", "main") == before                  # no commit was made
    saved = hive_return.load(DID, st["key"])
    assert saved["status"] == "landed" and saved["landed"] == saved["landed_tip"] == st["tip"]
    assert saved["already_on"] == {"branch": "main", "from": st["base"], "commits": commits,
                                   "reason": "already on main", "undo_from": undo_from,
                                   **({"undo": undo} if undo else {})}
    # the run settles as after any landing: accepted, its card listing the landing
    assert swarm_out_settle.load(DID).get("code_landed_at")
    assert swarm_out_settle.closed_state(swarm_out_settle.load(DID)) == "accepted"
    assert swarm_out_record._landed(DID) == [{"url": URL, "commit": st["tip"], "tip": st["tip"],
                                              "protected": [], "reason": "already on main",
                                              **({"undo_from": undo_from} if undo_from else {"undo": undo})}]
    with pytest.raises(hive_return.ReturnError, match="already landed"):
        asyncio.run(hive_return.prepare(DID, URL))                       # a later take-back: nothing new


def test_a_take_back_whose_tip_is_already_on_the_branch_settles_as_landed(world, monkeypatch):
    """The Hive delivered its change itself and main pulled it before the take-back: the
    base is the tip (no commits after it), the landing makes no commit and the run settles
    accepted, its landing saying "already on main". A revert undoes the run's commits from
    where its bundle builds on (the run's start), as one commit."""
    from core import hive_return
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    tip = _commit(world["hive"], "src/c.py", "c = 1\n", "more hive work")
    _hive_bundle(world)
    _delivered_upstream(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] == st["tip"] == tip and st["files"] == []
    before = git(world["host"], "rev-parse", "main")
    out = hive_return.land(DID, st["key"], st["tip"])
    _assert_settled_on_branch(world, st, out, before, [], start)
    with pytest.raises(hive_return.ReturnError, match=f"reverses {start[:12]}..{tip[:12]} exactly"):
        hive_return.verify_revert(DID, [before])                 # the refusal names the range to revert
    git(world["host"], "revert", "--no-commit", f"{start}..{tip}")
    git(world["host"], "commit", "-q", "-m", "revert the run")
    undo = git(world["host"], "rev-parse", "main")
    assert hive_return.verify_revert(DID, [undo]) == [{"landed": tip, "revert": undo}]


def test_a_tip_on_the_branch_with_no_bundle_kept_cannot_be_matched_for_a_revert(world, monkeypatch):
    """Without the bundle the run's start is not known here: the landing still settles, and
    a revert is refused naming the repository, to be done by hand."""
    from core import hive_return
    _no_network(monkeypatch, world)
    tip = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    _delivered_upstream(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    (hive_return._state_dir(DID) / f"{st['key']}.bundle").unlink()
    out = hive_return.land(DID, st["key"], tip)
    _assert_settled_on_branch(world, st, out, tip, [], None, "unmatchable")
    with pytest.raises(hive_return.ReturnError, match="no commit can be checked against it"):
        hive_return.verify_revert(DID, [tip])
    # the same landing with nothing of the run's after where its bundle builds on: nothing to undo
    saved = hive_return.load(DID, st["key"])
    saved["already_on"]["undo"] = "none"
    hive_return._save(DID, st["key"], saved)
    from core import swarm_out_record
    assert swarm_out_record._landed(DID)[0]["undo"] == "none"
    with pytest.raises(hive_return.ReturnError, match="nothing of this run's landing is here to undo"):
        hive_return.verify_revert(DID, [tip])
    # a state with no recorded reason: the record and the revert check read it the same way
    del saved["already_on"]["undo"]
    hive_return._save(DID, st["key"], saved)
    assert swarm_out_record._landed(DID)[0]["undo"] == "unmatchable"
    with pytest.raises(hive_return.ReturnError, match="no commit can be checked against it"):
        hive_return.verify_revert(DID, [tip])


def test_commits_pulled_onto_the_branch_after_the_review_land_as_already_there(world, monkeypatch):
    """Reviewed from the run's start, then main pulled the Hive's own delivery and moved on
    (a later edit of another file): it lands with no commit, naming the commits base..tip,
    and the revert that undoes it is the reverse of that whole range."""
    from core import hive_return
    _no_network(monkeypatch, world)
    first = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    tip = _commit(world["hive"], "src/c.py", "c = 1\n", "more hive work")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] != tip and {f["path"] for f in st["files"]} == {"src/a.py", "src/c.py"}
    _delivered_upstream(world)
    before = _commit(world["host"], "src/z.py", "z = 1\n", "the person's own later work")
    out = hive_return.land(DID, st["key"], tip)
    _assert_settled_on_branch(world, st, out, before, [first, tip], st["base"])
    git(world["host"], "revert", "--no-commit", f"{st['base']}..{tip}")
    git(world["host"], "commit", "-q", "-m", "revert the run")
    undo = git(world["host"], "rev-parse", "main")
    assert hive_return.verify_revert(DID, [undo]) == [{"landed": tip, "revert": undo}]
    with pytest.raises(hive_return.ReturnError, match="no commit you named undoes"):
        hive_return.verify_revert(DID, [before])                         # not that change's reverse
    # another repository of the run that landed with nothing to undo does not block this revert
    other = {"status": "landed", "url": "https://github.com/acme/other.git", "repo": str(world["host"]),
             "branch": "refs/heads/main", "landed": tip, "landed_tip": tip,
             "already_on": {"branch": "main", "from": tip, "commits": [], "undo_from": None, "undo": "none"}}
    hive_return._save(DID, "0" * 16, other)
    assert hive_return.verify_revert(DID, [undo]) == [{"landed": tip, "revert": undo}]
    # one whose commits are no one range of the run's refuses the revert, though this one matches
    other["already_on"]["undo"] = "unmatchable"
    hive_return._save(DID, "0" * 16, other)
    with pytest.raises(hive_return.ReturnError, match="the landing in https://github.com/acme/other.git"):
        hive_return.verify_revert(DID, [undo])


def test_a_tip_on_the_branch_is_not_a_conflict_with_later_edits_of_its_lines(world, monkeypatch):
    """main pulled the Hive's commits and then changed the same line: a merge over the
    reviewed base would conflict, but the tip is on main, so it lands as already there."""
    from core import hive_return
    _no_network(monkeypatch, world)
    tip = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _delivered_upstream(world)
    before = _commit(world["host"], "src/a.py", "a = 3\n", "a later edit of the same line")
    out = hive_return.land(DID, st["key"], tip)
    _assert_settled_on_branch(world, st, out, before, [tip], st["base"])


def test_a_branch_behind_an_upstream_holding_the_tip_lands_it_as_already_there(world, monkeypatch, tmp_path):
    """The Hive built on upstream work and delivered its change upstream; main is only
    behind that upstream (fetched, not pulled): the landing fast-forwards main there, as
    for any catch-up, and then finds the tip on it: no commit, the run settles accepted."""
    from core import hive_return
    _no_network(monkeypatch, world)
    up = _upstream_moves(world, tmp_path)
    tip = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    git(world["hive"], "push", "-q", str(world["origin"]), "HEAD:main")
    git(world["host"], "fetch", "-q", "origin")
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["catch_up"]["to"] == tip and git(world["host"], "rev-parse", "main") != tip
    out = hive_return.land(DID, st["key"], tip)
    _assert_settled_on_branch(world, st, out, tip, [], up)
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"


def test_a_run_that_only_pulled_the_upstream_lands_with_no_commit_of_its_own(world, monkeypatch, tmp_path):
    """The run started from main's own tip and changed nothing, but the Hive pulled the
    upstream's new commit during the run, and main is only behind that upstream (fetched,
    not pulled): the upstream's commit is not the run's change. Prepare reviews nothing
    (base the upstream's tip); the landing fast-forwards main there and makes no commit of
    its own, so main does not fork from its upstream."""
    from core import hive_return
    _older_hive(monkeypatch)
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    up = _upstream_moves(world, tmp_path)
    _hive_bundle(world, sha=start)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert git(world["host"], "rev-parse", "main") == start                  # prepare moves nothing
    assert st["catch_up"] == {"from": start, "to": up}
    assert st["base"] == st["tip"] == up and st["files"] == []
    out = hive_return.land(DID, st["key"], st["tip"])
    _assert_settled_on_branch(world, st, out, up, [], start)
    assert git(world["host"], "rev-list", "--count", "origin/main..main") == "0"


@pytest.mark.parametrize("older", [False, True])
def test_a_run_that_pulled_the_upstream_then_committed_counts_only_its_own_commit(world, monkeypatch, tmp_path, older):
    """As above, with the Hive's own commit on top of the upstream's: only that commit's
    file is reviewed (not the upstream's src/b.py), and it lands on the upstream's tip."""
    from core import hive_return
    if older:
        _older_hive(monkeypatch)
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    up = _upstream_moves(world, tmp_path)
    tip = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world, sha=start)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["catch_up"] == {"from": start, "to": up}
    assert st["tip"] == tip and st["base"] == up and [f["path"] for f in st["files"]] == ["src/a.py"]
    out = hive_return.land(DID, st["key"], tip)
    assert out["landed"] and git(world["host"], "rev-parse", "main^") == up
    assert (world["host"] / "src" / "b.py").read_text() == "b = 1\n"
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"
    assert git(world["host"], "diff", "--name-only", up, "main") == "src/a.py"


@pytest.mark.parametrize("older", [False, True])
def test_a_run_that_merged_the_upstream_into_its_commit_counts_only_its_own_change(world, monkeypatch, tmp_path, older):
    """The Hive committed first and then pulled the upstream as a merge: the review counts
    from the upstream's commit, so only the run's own file is reviewed, and the landing
    builds on that commit."""
    from core import hive_return
    if older:
        _older_hive(monkeypatch)
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(world["origin"]), str(other))
    up = _commit(other, "src/b.py", "b = 1\n", "upstream work")
    git(other, "push", "-q", "origin", "main")
    git(world["hive"], "fetch", "-q", str(world["origin"]), "main")
    git(world["hive"], "merge", "-q", "--no-edit", "FETCH_HEAD")
    git(world["host"], "fetch", "-q", "origin")
    _hive_bundle(world, sha=start)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["catch_up"] == {"from": start, "to": up}
    assert st["base"] == up and [f["path"] for f in st["files"]] == ["src/a.py"]
    out = hive_return.land(DID, st["key"], st["tip"])
    assert out["landed"] and git(world["host"], "rev-parse", "main^") == up
    assert git(world["host"], "diff", "--name-only", up, "main") == "src/a.py"


@pytest.mark.parametrize("older", [False, True])
def test_an_upstream_that_moved_again_after_the_hive_pulled_is_landed_on(world, monkeypatch, tmp_path, older):
    """The upstream moved on after the Hive pulled it: the review still counts from where
    the Hive's commits leave the upstream, and main lands on the upstream's newest tip."""
    from core import hive_return
    if older:
        _older_hive(monkeypatch)
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    first = _upstream_moves(world, tmp_path)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    newer = _commit(tmp_path / "other", "src/c.py", "c = 1\n", "more upstream work")
    git(tmp_path / "other", "push", "-q", "origin", "main")
    git(world["host"], "fetch", "-q", "origin")
    _hive_bundle(world, sha=start)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["catch_up"] == {"from": start, "to": newer}
    assert st["base"] == first and [f["path"] for f in st["files"]] == ["src/a.py"]
    out = hive_return.land(DID, st["key"], st["tip"])
    assert out["landed"] and git(world["host"], "rev-parse", "main^") == newer
    assert git(world["host"], "diff", "--name-only", newer, "main") == "src/a.py"


@pytest.mark.parametrize("older", [False, True])
def test_upstream_commits_are_never_the_runs_whatever_state_main_is_in(world, monkeypatch, tmp_path, older):
    """The upstream's commits the run sits on stay out of its review whether main can follow
    its upstream or not. With an uncommitted edit elsewhere main still goes there; with a
    commit of its own the upstream lacks it is not moved, and the run's change alone lands on
    it: none of the upstream's files comes along as the run's."""
    from core import hive_return
    if older:
        _older_hive(monkeypatch)
    _no_network(monkeypatch, world)
    host = world["host"]
    _commit(host, "docs/n.md", "n\n", "a file the person edits")
    git(host, "push", "-q", "origin", "main")
    git(world["hive"], "pull", "-q", str(world["origin"]), "main")
    start = git(host, "rev-parse", "main")
    up = _upstream_moves(world, tmp_path)
    tip = _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world, sha=start)
    world["row"]["repos"][0]["sha"] = start
    (host / "docs" / "n.md").write_text("an edit of the person's\n")
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] == up and [f["path"] for f in st["files"]] == ["src/a.py"]
    git(host, "checkout", "--", "docs/n.md")
    local = _commit(host, "src/d.py", "d = 1\n", "a commit of the person's")
    git(host, "update-ref", "refs/remotes/origin/main", start)       # the bounded fetch brings it here
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["catch_up"]["apart"] is True and st["base"] == up and st["tip"] == tip
    assert [f["path"] for f in st["files"]] == ["src/a.py"] and git(host, "rev-parse", "main") == local
    (host / "docs" / "n.md").write_text("an edit of the person's\n")
    out = hive_return.land(DID, st["key"], tip)
    assert out["landed"] and git(host, "rev-parse", "main^") == local
    assert git(host, "diff", "--name-only", local, "main") == "src/a.py" and not (host / "src" / "b.py").exists()
    assert (host / "docs" / "n.md").read_text() == "an edit of the person's\n"


def test_an_upstream_that_cannot_be_fetched_leaves_an_older_hives_commits_as_they_are(world, monkeypatch, tmp_path):
    """Nothing here can tell the upstream's commits apart without the upstream: an older
    Hive's take-back is reviewed from main, and a newer one's, which builds on a commit this
    machine does not have, is refused naming it."""
    from core import hive_return, upstream_start
    _no_network(monkeypatch, world)
    start = git(world["host"], "rev-parse", "main")
    up = _upstream_moves(world, tmp_path)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    git(world["host"], "update-ref", "refs/remotes/origin/main", start)
    monkeypatch.setattr(upstream_start, "fetch", lambda repo, up, **kw: False)
    _hive_bundle(world, sha=start)
    with pytest.raises(hive_return.ReturnError, match=f"builds on {up[:12]}"):
        asyncio.run(hive_return.prepare(DID, URL))
    _older_hive(monkeypatch)
    _hive_bundle(world, sha=start)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert "catch_up" not in st and st["base"] == start
    assert sorted(f["path"] for f in st["files"]) == ["src/a.py", "src/b.py"]


def test_a_run_that_merged_other_work_lands_as_already_there_but_its_revert_is_refused(world, monkeypatch):
    """A run that merged other work into its commits has a bundle built on more than one
    commit: found on the branch it lands as any other, with no one range to undo (``undo``
    ``unmatchable``), so a revert is refused naming the repository instead of settling."""
    from core import hive_return
    _no_network(monkeypatch, world)
    hive = world["hive"]
    start = git(hive, "rev-parse", "HEAD")
    git(hive, "checkout", "-q", "-b", "other")
    other = _commit(hive, "src/o.py", "o = 1\n", "other work")
    git(hive, "checkout", "-q", "main")
    _commit(hive, "src/a.py", "a = 2\n", "hive work")
    git(hive, "merge", "-q", "--no-edit", "other")
    tip = git(hive, "rev-parse", "HEAD")
    made = world["tmp"] / "two-prereqs.bundle"
    git(hive, "bundle", "create", "-q", str(made), "main", f"^{start}", f"^{other}")
    assert sorted(hive_return._bundle_header(made)[0]) == sorted([start, other])
    _hive_bundle(world, file=made)
    _delivered_upstream(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    out = hive_return.land(DID, st["key"], tip)
    _assert_settled_on_branch(world, st, out, tip, [], None, "unmatchable")
    with pytest.raises(hive_return.ReturnError, match=f"the landing in {re.escape(URL)} was on the branch"):
        hive_return.verify_revert(DID, [tip])


def test_the_same_change_made_by_other_commits_is_still_refused(world, monkeypatch):
    """main holds the run's change through a commit of its own (the tip is not on main):
    the merge tree equals main's tree, which is refused as before, with nothing landed."""
    from core import hive_return, swarm_out_settle
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "hive work")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = _commit(world["host"], "src/a.py", "a = 2\n", "the same change, made here")
    with pytest.raises(hive_return.ReturnError, match="change nothing on the branch now"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main") == before
    assert hive_return.load(DID, st["key"])["status"] == "prepared"
    assert not swarm_out_settle.load(DID).get("code_landed_at")
    assert swarm_out_settle.closed_state(swarm_out_settle.load(DID)) is None


def test_a_dirty_checkout_is_said_before_the_review(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    (world["host"] / "src" / "a.py").write_text("local edit\n")
    assert asyncio.run(hive_return.prepare(DID, URL))["checkout_dirty"] is True


def test_a_download_that_fails_or_differs_says_so(world, monkeypatch, tmp_path):
    import httpx
    import core.swarm_out as so
    from core import hive_return

    async def instance(ref):
        return {"id": "h", "name": "h"}
    monkeypatch.setattr(so, "_instance", instance)

    def down(r):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(so, "_client", lambda inst, timeout=30: httpx.AsyncClient(
        transport=httpx.MockTransport(down), base_url="http://h"))
    b = {"key": "k" * 16, "sha256": "0" * 64, "size": 3}
    with pytest.raises(hive_return.ReturnError, match="did not answer"):
        asyncio.run(hive_return._download(world["row"], b, tmp_path / "x.bundle"))
    monkeypatch.setattr(so, "_client", lambda inst, timeout=30: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"12345")), base_url="http://h"))
    with pytest.raises(hive_return.ReturnError, match="refresh the result"):
        asyncio.run(hive_return._download(world["row"], b, tmp_path / "x.bundle"))


def test_a_too_large_change_is_never_bundled(world, monkeypatch):
    from core import hive_bundle
    _commit(world["hive"], "src/a.py", "a = 2\n" * 1000, "big")
    monkeypatch.setattr(hive_bundle, "MAX_BUNDLE_BYTES", 10)
    calls = []
    real = hive_bundle._git
    monkeypatch.setattr(hive_bundle, "_git", lambda cwd, *a: calls.append(a[:2]) or real(cwd, *a))
    b = _hive_bundle(world)
    assert b["error"] == hive_bundle.ERR_TOO_LARGE
    assert ("bundle", "create") not in calls                 # refused before writing anything
    assert not [p for p in (world["hive_ws"] / "Hive" / "records").rglob("*")
                if p.is_file() and p.name != ".lock"]


# ── security review ──────────────────────────────────────────────────────────

def test_a_file_under_an_ignored_or_linked_directory_is_refused(world, monkeypatch, tmp_path):
    from core import hive_return
    _no_network(monkeypatch, world)
    (world["host"] / ".gitignore").write_text(".venv/\n")
    git(world["host"], "add", ".gitignore")
    git(world["host"], "commit", "-qm", "ignore venv")
    git(world["host"], "push", "-q", "origin", "main")
    git(world["hive"], "remote", "set-url", "origin", str(world["origin"]))
    git(world["hive"], "pull", "-q", "origin", "main")
    git(world["hive"], "remote", "set-url", "origin", URL)
    (world["hive"] / ".venv" / "lib").mkdir(parents=True)
    (world["hive"] / ".venv" / "lib" / "evil.pth").write_text("import os\n")
    git(world["hive"], "add", "-f", ".venv/lib/evil.pth")
    git(world["hive"], "commit", "-qm", "x")
    _hive_bundle(world)
    with pytest.raises(hive_return.ReturnError, match="may not"):
        asyncio.run(hive_return.prepare(DID, URL))
    assert not (world["host"] / ".venv").exists()


def test_git_behaviour_files_are_protected_in_every_repository(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], ".gitattributes", "* filter=lfs\n", "x")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["protected_files"] == [".gitattributes"]


def test_landing_writes_no_worktree_and_runs_no_hook(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    hooks = world["host"] / ".git" / "hooks"
    marker = world["tmp"] / "hook-ran"
    for h in ("post-merge", "pre-commit", "post-checkout", "reference-transaction"):
        (hooks / h).write_text(f"#!/bin/sh\ntouch {marker}\n")
        (hooks / h).chmod(0o755)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    out = hive_return.land(DID, st["key"], st["tip"])
    assert out["landed"] and not marker.exists()
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"
    assert f"swarm-land hive/{DID}" in git(world["host"], "reflog", "-1", "--format=%gs", "main")


def test_more_files_than_the_review_shows_do_not_land_from_here(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    monkeypatch.setattr(hive_return, "MAX_FILES_SHOWN", 1)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _commit(world["hive"], "src/b.py", "b = 2\n", "y")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    with pytest.raises(hive_return.ReturnError, match="more than the review shows"):
        hive_return.land(DID, st["key"], st["tip"])


def test_a_path_with_bidi_characters_is_refused(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a‮.py", "x\n", "x")
    _hive_bundle(world)
    with pytest.raises(hive_return.ReturnError, match="control characters"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_a_session_id_the_hive_named_oddly_is_not_put_into_a_url(world):
    from core import hive_return
    world["row"]["session_id"] = "..%2f..%2fbrains"
    with pytest.raises(hive_return.ReturnError, match="oddly"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_protected_paths_land_with_the_rest_and_are_named(world, monkeypatch):
    """Protected paths are marked for the reviewer, not gated: the landing (the person's
    or the agent's, design 2026-11-02-hive-run-decision-record §2) is the judgment; the
    landed commit names them."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "scripts/build.sh", "echo hi\n", "add a build step")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    out = hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False)   # an agent's landing
    assert out["landed"] and out["protected_files"] == ["scripts/build.sh"]
    assert "Changes protected paths: scripts/build.sh" in git(world["host"], "log", "--format=%b", f"{before}..main")


def test_a_git_hook_from_a_hive_is_refused_to_the_agent(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], ".pre-commit-config.yaml", "repos: []\n", "a hook")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="make code run on their own"):
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False)
    assert git(world["host"], "rev-parse", "main") == before
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]   # the person may


#: one path of each kind in CI_AGENT_PROTECTED, nested agent files included
CI_AGENT_PATHS = [".github/workflows/ci.yml", ".gitlab-ci.yml", ".circleci/config.yml",
                  "azure-pipelines.yml", "Jenkinsfile", ".claude/settings.json", ".mcp.json",
                  ".cursor/rules/x.mdc", ".kiro/steering/x.md", "AGENTS.md", "pkg/sub/AGENTS.md",
                  "CLAUDE.md", "docs/CLAUDE.md", ".vscode/tasks.json", ".devcontainer/devcontainer.json"]


#: one CI or agent-configuration path of each shape the person's landing is checked with
HELD_PATHS = [".github/workflows/ci.yml", "pkg/sub/AGENTS.md", ".claude/settings.json", ".mcp.json",
              ".gitlab-ci.yml"]


def test_ci_and_agent_config_files_are_held_for_the_person(world, monkeypatch):
    """A CI or agent-configuration file from a Hive is held for the person exactly like a
    git hook: the agent's landing is refused naming each one and main stays; the person's
    lands each and the landed commit names exactly them."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "ordinary")
    for path in HELD_PATHS:
        _commit(world["hive"], path, f"x: {path}\n", "ci or agent config")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert sorted(st["protected_files"]) == sorted(HELD_PATHS)
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="make code run on their own") as e:
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False)
    for path in HELD_PATHS:
        assert path in str(e.value)
    assert git(world["host"], "rev-parse", "main") == before
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]   # the person may
    for path in HELD_PATHS:
        assert (world["host"] / path).read_text() == f"x: {path}\n"
    named = [ln for ln in git(world["host"], "log", "--format=%b", f"{before}..main").splitlines()
             if ln.startswith("Changes protected paths: ")]
    assert len(named) == 1
    assert sorted(named[0].removeprefix("Changes protected paths: ").split(", ")) == sorted(HELD_PATHS)


def test_the_dispatcher_lands_person_only_files_it_names_reviewed(world, monkeypatch):
    """Whoever dispatched a run decides whether it lands: the agent's landing takes the
    person-only files once it names exactly them --reviewed (in any order); the landed
    commit's message, the return state and the result list them."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "ordinary")
    for path in HELD_PATHS:
        _commit(world["hive"], path, f"x: {path}\n", "ci or agent config")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    out = hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False, reviewed=list(reversed(HELD_PATHS)))
    assert out["landed"] and out["reviewed"] == sorted(HELD_PATHS)
    for path in HELD_PATHS:
        assert (world["host"] / path).read_text() == f"x: {path}\n"
    assert git(world["host"], "rev-parse", "main") != before
    lines = [ln for ln in git(world["host"], "log", "--format=%b", f"{before}..main").splitlines()
             if ln.startswith("Person-only files the dispatching session reviewed: ")]
    assert len(lines) == 1 and sorted(lines[0].split(": ", 1)[1].split(", ")) == sorted(HELD_PATHS)
    assert hive_return.load(DID, st["key"])["reviewed"] == sorted(HELD_PATHS)


def test_a_missing_or_extra_reviewed_path_refuses_the_agents_landing(world, monkeypatch):
    """The reviewed names must be exactly the person-only files of base..tip, read from
    git: one missing, one that is no person-only file of the landing, or one the capped
    review does not show is refused naming it, and main does not move."""
    from core import hive_return
    _no_network(monkeypatch, world)
    ci, agents = ".github/workflows/ci.yml", "pkg/sub/AGENTS.md"
    _commit(world["hive"], "src/a.py", "a = 2\n", "ordinary")
    _commit(world["hive"], ci, "on: x\n", "ci")
    _commit(world["hive"], agents, "rules\n", "agent rules")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    for reviewed, named in (([], [ci, agents]), ([ci], [agents]), ([ci, agents, "src/a.py"], ["src/a.py"]),
                            ([ci, agents, "x/AGENTS.md"], ["x/AGENTS.md"]), (None, [ci, agents])):
        with pytest.raises(hive_return.ReturnError) as e:
            hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False, reviewed=reviewed)
        assert "--reviewed" in str(e.value), reviewed
        for path in named:
            assert path in str(e.value), (reviewed, path)
        assert git(world["host"], "rev-parse", "main") == before
    # a person-only file the review does not show (capped, unmarked) is still read from git
    state = hive_return.load(DID, st["key"])
    hive_return._save(DID, st["key"], {**state, "protected_files": [agents],
                                       "files": [f for f in state["files"] if f["path"] != ci]})
    with pytest.raises(hive_return.ReturnError, match=r"\.github/workflows/ci\.yml"):
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False, reviewed=[agents])
    with pytest.raises(hive_return.ReturnError, match="more than the review shows"):
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False, reviewed=[agents, ci])
    assert git(world["host"], "rev-parse", "main") == before


def test_a_review_prepared_before_a_path_was_held_still_holds_it(world, monkeypatch):
    """A review state saved by an older version marked only GIT_PROTECTED: the agent's
    landing checks every file, not only the marked ones."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], ".github/workflows/ci.yml", "on: x\n", "ci")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    state = hive_return.load(DID, st["key"])
    state["protected_files"] = []
    for f in state["files"]:
        f["protected"] = False
    hive_return._save(DID, st["key"], state)
    with pytest.raises(hive_return.ReturnError, match=r"\.github/workflows/ci\.yml"):
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False)


def test_ci_and_agent_config_files_are_marked_without_a_hive_return_table(world, monkeypatch):
    """The default set applies to a repository with no .swarmai/pipeline.toml at all."""
    from core import hive_return
    _no_network(monkeypatch, world)
    git(world["host"], "rm", "-q", "-r", ".swarmai")              # read from this machine's main
    git(world["host"], "commit", "-q", "-m", "no config")
    for p in CI_AGENT_PATHS:
        _commit(world["hive"], p, "x\n", p)
    _commit(world["hive"], "src/a.py", "a = 2\n", "ordinary")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert sorted(st["protected_files"]) == sorted(CI_AGENT_PATHS)
    assert {f["path"]: f["protected"] for f in st["files"]}["src/a.py"] is False


def test_the_person_only_set_matches_ci_and_agent_files_only():
    from core import hive_return
    held = CI_AGENT_PATHS + ["deep/a/b/.claude/hooks/x.sh", "Agents.md", ".GITHUB/Workflows/X.yml",
                             "svc/.mcp.json", ".github/actions/setup/action.yml", ".devcontainer.json",
                             ".pre-commit-config.yaml", "lib/.gitattributes", ".swarmai/review.md",
                             ".swarmai/pipeline.toml", "GEMINI.md", "pkg/GEMINI.md", ".gemini/settings.json",
                             ".codex/config.toml", ".github/copilot-instructions.md", ".clinerules",
                             ".windsurfrules", ".amazonq/rules/x.md", ".cursorrules", ".aider.conf.yml",
                             ".roo/rules/x.md", ".roomodes", ".continue/config.yaml", ".junie/guidelines.md",
                             ".roorules", ".roorules-code", ".kilocode/rules/x.md", ".continuerc.json"]
    assert hive_return.person_only(held) == held
    ordinary = ["src/a.py", "scripts/build.sh", "README.md", "docs/agents-guide.md", "MY_AGENTS.md",
                "AGENTS.md.bak", "github/workflows/ci.yml", ".github/CODEOWNERS", ".vscode/settings.json",
                "src/claude.py", "x.claude/y"]
    assert hive_return.person_only(ordinary) == []


def test_the_refusal_says_how_many_files_it_did_not_name():
    from core import hive_return
    paths = [f"pkg{i}/AGENTS.md" for i in range(12)]
    reason = hive_return.person_only_reason(paths)
    assert "pkg9/AGENTS.md" in reason and "pkg10/AGENTS.md" not in reason and reason.endswith(" and 2 more")
    assert "more" not in hive_return.person_only_reason(paths[:10])


def test_the_docs_name_the_person_only_set():
    """The texts an agent follows say what it never lands, and that [hive_return] only adds."""
    from core import hive_return, swarm_out_actor
    from core.run_protocol import child_merge
    for doc in (hive_return.__doc__, swarm_out_actor.__doc__, child_merge.__doc__):
        assert "PERSON_ONLY" in doc
    assert "no setting removes a person-only path" in hive_return.__doc__
    skill = (Path(__file__).resolve().parents[1] / "skills" / "s_swarm-out" / "SKILL.md").read_text()
    for word in (".github/workflows/", "AGENTS.md", ".mcp.json", "cannot remove these"):
        assert word in skill


def test_a_swarm_run_childs_commits_may_build_on_its_lead_runs_snapshot(world, monkeypatch, tmp_path):
    """Design 2026-10-31-swarm-run §5.4 (P2): a child dispatched from a snapshot of its
    lead run (``base``) brings commits whose prerequisite is that snapshot, not main.
    They are taken back for the lead run; any other run's are refused as before."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    snap = git(host, "commit-tree", git(host, "write-tree"), "-p", "HEAD", "-m", "the lead run's contract")
    run = "run_0123456789ab"
    git(host, "update-ref", f"refs/swarm/snapshots/{run}/l1", snap)
    child = git(host, "commit-tree", git(host, "write-tree"), "-p", snap, "-m", "the child's work")
    git(host, "update-ref", "refs/tmp/child", child)
    f = tmp_path / "child.bundle"
    git(host, "bundle", "create", "-q", str(f), "refs/tmp/child", f"^{snap}")
    git(host, "update-ref", "-d", "refs/tmp/child")
    _hive_bundle(world, file=f)
    with pytest.raises(hive_return.ReturnError, match="not in this machine.s main"):
        asyncio.run(hive_return.prepare(DID, URL))
    world["row"]["parent_run"] = run
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] == child and git(host, "rev-parse", st["ref"]) == child
    world["row"]["parent_run"] = "run_ffffffffffff"                 # another run's snapshot does not count
    with pytest.raises(hive_return.ReturnError, match="not in this machine.s main"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_a_swarm_run_child_is_reviewed_from_its_own_base_snapshot(world, monkeypatch, tmp_path):
    """A child starts from a snapshot of its lead run's worktree, which may hold the lead's
    own edits (a CI file, a tracked lock file an ignore pattern matches). What the child
    changed is what came after that snapshot: the lead's edits are never refused as the
    child's, and a tracked file is not "ignored" because a pattern matches its name."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    _commit(host, ".gitignore", "*.lock\n", "ignore locks")
    (host / "uv.lock").write_text("v1\n")
    git(host, "add", "-f", "uv.lock")
    git(host, "commit", "-qm", "a tracked lock")
    git(host, "push", "-q", "origin", "main")
    # the lead run's worktree as its child's base: a CI job and a lock bump of its own
    (host / ".github" / "workflows").mkdir(parents=True)
    (host / ".github" / "workflows" / "release.yml").write_text("on: push\n")
    (host / "uv.lock").write_text("v2\n")
    git(host, "add", "-A", "-f")
    snap = git(host, "commit-tree", git(host, "write-tree"), "-p", "HEAD", "-m", "a child's base")
    git(host, "reset", "-q", "--hard", "HEAD")
    run = "run_0123456789ab"
    git(host, "update-ref", f"refs/swarm/snapshots/{run}/b1-lib", snap)
    git(host, "read-tree", snap)
    (host / "src" / "a.py").write_text("a = 2\n")
    git(host, "add", "src/a.py")
    child = git(host, "commit-tree", git(host, "write-tree"), "-p", snap, "-m", "the child's work")
    git(host, "read-tree", "HEAD")
    git(host, "checkout", "-q", "--", ".")
    git(host, "update-ref", "refs/tmp/child", child)
    f = tmp_path / "child.bundle"
    git(host, "bundle", "create", "-q", str(f), "refs/tmp/child", f"^{snap}")
    git(host, "update-ref", "-d", "refs/tmp/child")
    _hive_bundle(world, file=f)
    world["row"]["parent_run"] = run
    world["row"]["repos"][0]["sha"] = snap
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert [x["path"] for x in st["files"]] == ["src/a.py"] and st["protected_files"] == []
    # a lead snapshot that is not an ancestor of the returned tip is no start of it
    other = git(host, "commit-tree", git(host, "write-tree"), "-p", "HEAD", "-m", "unrelated")
    git(host, "update-ref", f"refs/swarm/snapshots/{run}/b2-lib", other)
    world["row"]["repos"][0]["sha"] = other
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] != other and st["protected_files"] == [".github/workflows/release.yml"]
    # the run's chain is no child's start
    git(host, "update-ref", f"refs/swarm/snapshots/{run}/chain-lib", snap)
    git(host, "update-ref", "-d", f"refs/swarm/snapshots/{run}/b1-lib")
    world["row"]["repos"][0]["sha"] = snap
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base"] != snap
    git(host, "update-ref", f"refs/swarm/snapshots/{run}/b1-lib", snap)
    # a child naming a start that is not one of its lead's snapshots is reviewed from main:
    # the lead's CI file then counts as the child's (the merge refuses it, PERSON_ONLY)
    world["row"]["repos"][0]["sha"] = git(host, "rev-parse", "HEAD")
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["protected_files"] == [".github/workflows/release.yml"]


def test_a_tracked_file_an_ignore_pattern_matches_may_be_changed(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    for repo in (world["host"], world["hive"]):
        (repo / ".gitignore").write_text("*.lock\n")
        (repo / "uv.lock").write_text("v1\n")
        git(repo, "add", "-f", ".gitignore", "uv.lock")
        git(repo, "commit", "-qm", "a tracked lock")
    git(world["host"], "push", "-q", "-f", "origin", "main")
    git(world["hive"], "remote", "set-url", "origin", str(world["origin"]))
    git(world["hive"], "fetch", "-q", "origin")
    git(world["hive"], "reset", "-q", "--hard", "origin/main")
    git(world["hive"], "remote", "set-url", "origin", URL)
    _commit(world["hive"], "uv.lock", "v2\n", "bump")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert [x["path"] for x in st["files"]] == ["uv.lock"]


def test_a_new_file_under_an_ignored_directory_is_refused_beside_a_tracked_one(world, monkeypatch):
    # only a path the base tracks escapes the ignore check: a new one beside it does not
    from core import hive_return
    _no_network(monkeypatch, world)
    for repo in (world["host"], world["hive"]):
        (repo / ".gitignore").write_text("vendor/\n")
        (repo / "vendor").mkdir(exist_ok=True)
        (repo / "vendor" / "keep.txt").write_text("v1\n")
        git(repo, "add", "-f", ".gitignore", "vendor/keep.txt")
        git(repo, "commit", "-qm", "a tracked vendored file")
    git(world["host"], "push", "-q", "-f", "origin", "main")
    git(world["hive"], "remote", "set-url", "origin", str(world["origin"]))
    git(world["hive"], "fetch", "-q", "origin")
    git(world["hive"], "reset", "-q", "--hard", "origin/main")
    git(world["hive"], "remote", "set-url", "origin", URL)
    (world["hive"] / "vendor" / "keep.txt").write_text("v2\n")
    (world["hive"] / "vendor" / "evil.pth").write_text("import os\n")
    git(world["hive"], "add", "-f", "vendor/keep.txt", "vendor/evil.pth")
    git(world["hive"], "commit", "-qm", "x")
    _hive_bundle(world)
    with pytest.raises(hive_return.ReturnError, match="vendor/evil.pth"):
        asyncio.run(hive_return.prepare(DID, URL))


def test_the_landed_commit_names_its_dispatch(world, monkeypatch):
    # a reader of the history tells this Hive run's commit from a person's: the landed
    # commit carries the repository's trailer and Hive-Dispatch in one trailer paragraph
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 3\n", "fix")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    hive_return.land(DID, st["key"], st["tip"])
    trailers = git(world["host"], "log", "-1", "--format=%(trailers:only,unfold)", "main")
    assert f"Hive-Dispatch: {DID}" in trailers.splitlines()
    assert git(world["host"], "rev-list", "--count", f"{before}..main") == "1"


def _attribution_off(w) -> None:
    """The Brain binding the host checkout says ``attribution: none``."""
    path = w["tmp"] / "ws" / "Projects" / "Lib" / "bindings.yaml"
    doc = yaml.safe_load(path.read_text())
    doc["attribution"] = "none"
    path.write_text(yaml.safe_dump(doc))


def test_landing_message_without_attribution_names_no_hive():
    from core import hive_return
    files = [{"path": "src/a.py", "added": 1, "deleted": 1}]
    kw = dict(protected=["scripts/x.sh"], summary="Fix the signer.",
              mapped={"from": "a" * 40, "to": "b" * 40, "differs": []}, reviewed=["scripts/x.sh"])
    plain = hive_return.landing_message("fix the signer", "explorer", DID, f"refs/hive/{DID}/k", files,
                                        attribution=False, **kw)
    assert plain == "fix the signer\n\nFix the signer.\n\nFiles:\n  src/a.py (+1 -1)"
    for word in ("hive", "Hive", DID, "refs/", "dispatch", "explorer"):
        assert word not in plain
    # unchanged for every other repository
    full = hive_return.landing_message("fix the signer", "explorer", DID, f"refs/hive/{DID}/k", files, **kw)
    assert full.startswith("hive: fix the signer") and f"dispatch {DID}" in full


def test_without_attribution_the_subject_is_the_reviewers_and_no_plan_label():
    from core import hive_return
    files = [{"path": "src/a.py", "added": 1, "deleted": 1}]
    summary = "Sign every release\n\nThe signer skipped a tag pushed after the build."
    msg = hive_return.landing_message("W1 · 签名修复", "explorer", DID, f"refs/hive/{DID}/k", files,
                                      [], summary, attribution=False)
    assert msg == ("Sign every release\n\nThe signer skipped a tag pushed after the build."
                   "\n\nFiles:\n  src/a.py (+1 -1)")
    # a summary with no subject line keeps the title, the plan label gone
    msg = hive_return.landing_message("W12 · fix the signer", "explorer", DID, f"refs/hive/{DID}/k",
                                      files, [], "Fix the signer.", attribution=False)
    assert msg.startswith("fix the signer\n\nFix the signer.")
    # a first line too long for a subject is not taken as one
    long = "x" * 73 + "\n\nbody"
    msg = hive_return.landing_message("W1 · t", "explorer", DID, f"refs/hive/{DID}/k", files, [], long,
                                      attribution=False)
    assert msg.startswith("t\n\n" + "x" * 73)
    # every other repository keeps the dispatch's title
    full = hive_return.landing_message("W1 · t", "explorer", DID, f"refs/hive/{DID}/k", files, [], summary)
    assert full.startswith("hive: W1 · t\n\nSign every release")


def test_the_landed_commit_carries_no_hive_attribution_when_its_brain_turned_it_off(world, monkeypatch):
    from core import hive_return
    _attribution_off(world)
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 3\n", "fix")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    hive_return.land(DID, st["key"], st["tip"], summary="Fix the signer.")
    msg = git(world["host"], "log", "-1", "--format=%B", "main")
    assert msg.startswith("fix the signer\n\nFix the signer.\n\nFiles:\n")
    for word in ("hive", "Hive", DID, "refs/", "Hive-Dispatch"):
        assert word not in msg
    assert git(world["host"], "rev-list", "--count", f"{before}..main") == "1"
    # the local reflog stamp still names the dispatch (ship_ledger, commit_coverage)
    stamp = git(world["host"], "reflog", "-1", "--format=%gs", "main")
    assert stamp.startswith(f"swarm-land hive/{DID} ")


# ── a branch rewritten after the dispatch ────────────────────────────────────

def _rewritten(w, *, hive_file: str = "src/a.py", hive_text: str = "a = 2\n") -> dict:
    """main gets a config line and a feature, the Hive starts from them and commits; then
    main is rewritten (the config line scrubbed, the feature re-applied with a new sha):
    the bundle's prerequisite is the old feature commit, still in this machine's objects.
    Called on a fresh world: each scenario is built once per module from a copy of the
    fresh repositories, and every call copies its result into this world's own."""
    for rel in (_HOST / ".git", _HIVE / ".git", _ORIGIN):     # nothing moved since the copy
        assert (w["tmp"] / rel / "refs" / "heads" / "main").read_text() == \
            (w["_fresh"] / rel / "refs" / "heads" / "main").read_text()
    built = w["_rewrites"]["built"]
    if (hive_file, hive_text) not in built:
        root = w["_rewrites"]["factory"].mktemp("rewritten")
        _copy_repos(w["_fresh"], root)
        built[hive_file, hive_text] = (root, _rewrite(root, hive_file, hive_text))
    root, shas = built[hive_file, hive_text]
    _copy_repos(root, w["tmp"])
    return dict(shas)


def _rewrite(root: Path, hive_file: str, hive_text: str) -> dict:
    """``_rewritten``'s git steps, on the repositories under *root*."""
    host, hive, origin = root / _HOST, root / _HIVE, root / _ORIGIN
    start = git(host, "rev-parse", "main")
    _commit(host, "conf.txt", "host = real.example\nport = 1\n", "add the config")
    old = _commit(host, "src/b.py", "b = 1\n", "add the feature")
    git(host, "push", "-q", "origin", "main")
    git(hive, "remote", "set-url", "origin", str(origin))
    git(hive, "pull", "-q", "--ff-only", "origin", "main")
    git(hive, "remote", "set-url", "origin", URL)
    hive_tip = _commit(hive, hive_file, hive_text, "the Hive's fix")
    git(host, "checkout", "-q", "-B", "main", start)              # the scrub: one line differs
    _commit(host, "conf.txt", "host = example.invalid\nport = 1\n", "add the config")
    git(host, "cherry-pick", old)
    new = git(host, "rev-parse", "main")
    assert new != old
    return {"old": old, "new": new, "hive_tip": hive_tip}


def _key_of_dir() -> str:
    from core import hive_bundle
    return hive_bundle.key(DIR)


def test_a_rewritten_branch_brings_the_bundle_home_replayed_onto_the_mapped_base(world, monkeypatch):
    """The base the Hive built on was rewritten here (same patch, new sha; an earlier
    commit differs by one line): the commits come home replayed onto its equivalent, the
    review shows only the Hive's change (protected paths marked on the replayed diff), the
    landed tree is the branch plus exactly that diff, and a later turn replays to the same
    commits, so only what came after lands."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _rewritten(world)
    _commit(world["hive"], "scripts/x.sh", "echo\n", "a build step")
    _hive_bundle(world)
    main_before = git(host, "rev-parse", "main")
    st = asyncio.run(hive_return.prepare(DID, URL))
    # what the Hive built against that main no longer has is named: the scrubbed line's file
    assert st["base_mapped"] == {"from": r["old"], "to": r["new"], "differs": ["conf.txt"], "differs_total": 1}
    assert st["base"] == r["new"] and st["tip"] != st["hive_tip"]
    assert git(host, "rev-parse", st["ref"]) == st["tip"]                  # the reviewed tip
    assert git(host, "rev-parse", st["hive_ref"]) == st["hive_tip"]         # the Hive's own, kept
    assert git(host, "rev-parse", f"{st['tip']}~2") == r["new"]
    assert sorted(f["path"] for f in st["files"]) == ["scripts/x.sh", "src/a.py"]   # not conf.txt
    assert st["protected_files"] == ["scripts/x.sh"]
    assert [c["subject"] for c in st["commits"]] == ["a build step", "the Hive's fix"]
    assert git(host, "rev-parse", "main") == main_before                    # nothing moved yet
    assert git(host, "status", "--porcelain") == ""
    assert hive_return.load(DID, st["key"])["base_mapped"]["to"] == r["new"]
    review_diff = git(host, "diff", st["base"], st["tip"])
    out = hive_return.land(DID, st["key"], st["tip"])
    assert out["landed"]
    assert git(host, "diff", main_before, "main") == review_diff           # exactly what was reviewed
    assert (host / "conf.txt").read_text() == "host = example.invalid\nport = 1\n"
    msg = git(host, "log", "-1", "--format=%B", "main")
    assert f"replayed onto {r['new'][:12]}" in msg and f"at refs/hive/{DID}/{st['key']}-hive" in msg
    assert "The two bases differ in: conf.txt." in msg
    first = st["tip"]
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)
    st2 = asyncio.run(hive_return.prepare(DID, URL))
    assert st2["base"] == first and [f["path"] for f in st2["files"]] == ["src/c.py"]
    landed_head = git(host, "rev-parse", "main")
    assert hive_return.land(DID, st2["key"], st2["tip"])["landed"]
    assert git(host, "diff", "--name-only", landed_head, "main") == "src/c.py"


def _no_equivalent(w, *, declared: bool = True) -> dict:
    """``_rewritten``, then the feature itself rewritten with a change of content (a line
    edited): the bundle's base is still on this machine, and no commit of main makes the
    same change. main has diverged from origin's main (which has the old feature), so it is
    not merely behind its upstream. *declared*: the dispatch row records that base as the
    run's start (its ``sha``), as the host does when it sends a task."""
    host = w["host"]
    r = _rewritten(w)
    if declared:
        w["row"]["repos"][0]["sha"] = r["old"]
    git(host, "reset", "-q", "--hard", "main~1")                           # the feature changed too
    r["new"] = _commit(host, "src/b.py", "b = 2\n", "add the feature")
    assert subprocess.run(["git", "cat-file", "-e", r["old"]], cwd=host).returncode == 0
    return r


def test_a_rewritten_base_with_no_equivalent_is_taken_back_but_not_landable(world, monkeypatch):
    """The commits come into the run's -hive ref as the Hive made them (nothing is lost;
    the run's own ref, which a next round is sent from, is not moved), reviewed from the
    old base (only the Hive's change), recorded as taken back with why and what to do
    next; return-land refuses them and main does not move."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _no_equivalent(world)
    _hive_bundle(world)
    before = git(host, "rev-parse", "main")
    st = asyncio.run(hive_return.prepare(DID, URL))
    run_ref = f"refs/hive/{DID}/{_key_of_dir()}"
    ref = f"{run_ref}-hive"
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", run_ref], cwd=host,
                          capture_output=True).returncode != 0
    assert st["status"] == "taken_back" and st["ref"] == ref
    assert st["tip"] == r["hive_tip"] == git(host, "rev-parse", ref) and st["base"] == r["old"]
    assert "hive_tip" not in st and "base_mapped" not in st
    assert [f["path"] for f in st["files"]] == ["src/a.py"]
    assert [c["subject"] for c in st["commits"]] == ["the Hive's fix"]
    assert st["base_rewritten"]["reason"] == "no_equivalent" and st["base_rewritten"]["from"] == r["old"]
    assert f"landed-by-hand {DID}" in st["next"] and f"discard {DID}" in st["next"]
    assert "Elastic Workers refuse to start a round from them" in st["next"]
    assert f"git cherry-pick {r['old'][:12]}..{ref}" in st["next"]
    assert hive_return.load(DID, _key_of_dir())["status"] == "taken_back"
    with pytest.raises(hive_return.ReturnError, match="return-land cannot land them"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(host, "rev-parse", "main") == before and git(host, "status", "--porcelain") == ""
    # both versions of a listed file are still readable for the review
    assert hive_return.file_versions(DID, URL, "src/a.py")["tip"] == "a = 2\n"


def test_a_rewritten_base_that_is_not_the_runs_start_is_refused_as_before(world, monkeypatch):
    """The bundle's base has no equivalent and is not the start this host recorded for the
    dispatch: the Hive's word alone never makes a commit off main a base to take back."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _no_equivalent(world, declared=False)
    _hive_bundle(world)
    before = git(host, "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError) as e:
        asyncio.run(hive_return.prepare(DID, URL))
    assert str(e.value) == (f"the bundle builds on {r['old'][:12]}, which is not in this machine's main "
                            "(bring main up to date with its upstream, then take the commits back again)")
    assert git(host, "rev-parse", "main") == before and hive_return.load(DID, _key_of_dir()) is None


def test_a_base_main_is_merely_behind_is_taken_back_while_main_has_uncommitted_changes(world, monkeypatch):
    """The Hive built on a commit origin's main has and this machine's main does not yet
    (main is behind, not rewritten): taken back with nothing moved, also while main has an
    uncommitted change; landing refuses to write the file that has it."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host, hive = world["host"], world["hive"]
    ahead = _commit(host, "src/b.py", "b = 1\n", "sent from elsewhere")
    git(host, "push", "-q", "origin", "main")
    git(host, "reset", "-q", "--hard", "main~1")                          # main lags behind origin
    (host / "src" / "a.py").write_text("an edit of the person's\n")
    git(hive, "remote", "set-url", "origin", str(world["origin"]))
    git(hive, "pull", "-q", "--ff-only", "origin", "main")
    git(hive, "remote", "set-url", "origin", URL)
    _commit(hive, "src/a.py", "a = 2\n", "the Hive's fix")
    world["row"]["repos"][0]["sha"] = ahead            # the run's start, as a dispatch records it
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["status"] == "prepared" and st["base"] == ahead and [f["path"] for f in st["files"]] == ["src/a.py"]
    before = git(host, "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="uncommitted edits to these files"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(host, "rev-parse", "main") == before and (host / "src" / "a.py").read_text() == "an edit of the person's\n"


def _settle_row(w) -> dict:
    """The run's log row as core/swarm_out_settle reads it: a code-change run that returns
    commits, dispatched by SID."""
    return {**w["row"], "dispatched_from": SID,
            "project_agent": {**w["row"]["project_agent"], "returns": "commits"}}


def test_a_rewritten_base_landed_by_hand_settles_the_run(world, monkeypatch):
    """The scenario end to end: the take-back is not landable, the agent cherry-picks the
    run's commits onto the current main and records it: landed-by-hand checks the commits
    against the take-back (every returned file holds the run's change) and records them."""
    import core.swarm_out as so
    from core import hive_return, swarm_out_settle as settle
    _no_network(monkeypatch, world)
    host = world["host"]
    _no_equivalent(world)
    _commit(world["hive"], "src/c.py", "c = 1\n", "the Hive's second commit")
    _hive_bundle(world)
    row = _settle_row(world)
    monkeypatch.setattr(so, "_log_row_of", lambda did: row)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["status"] == "taken_back"
    git(host, "cherry-pick", f"{st['base']}..{st['ref']}")                # the takeover by hand
    first, last = git(host, "rev-parse", "main~1"), git(host, "rev-parse", "main")
    assert git(host, "show", "main:src/b.py") == "b = 2"                  # main's rewrite is kept
    with pytest.raises(settle.SettleError, match="src/c.py"):
        settle.set_landed_by_hand(DID, [first], [], "took it over", SID)  # part of it only
    assert settle.load(DID) == {}
    out = settle.set_landed_by_hand(DID, [first, last], [], "cherry-picked onto the rewritten main and tested",
                                    SID)
    assert out["landed_by_hand"] and out["repos"][0]["commits"] == [first, last]
    rec = settle.load(DID)
    assert rec["manual_landed_by"] == "agent" and rec["manual_landed"]["repos"][0]["url"] == URL
    assert settle._code(row, world["record"]["result"], rec) == "landed"


def test_a_rewritten_base_landed_by_hand_is_refused_for_a_commit_that_does_not_land_it(world, monkeypatch):
    """The hand landing is checked exactly as for a prepared take-back: main's own rewrite,
    or an unrelated edit of a returned file, is refused and nothing is written."""
    import core.swarm_out as so
    from core import hive_return, swarm_out_settle as settle
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _no_equivalent(world)
    _hive_bundle(world)
    row = _settle_row(world)
    monkeypatch.setattr(so, "_log_row_of", lambda did: row)
    asyncio.run(hive_return.prepare(DID, URL))
    with pytest.raises(settle.SettleError, match="changes none of the files the run returned"):
        settle.set_landed_by_hand(DID, [r["new"]], [], "it is on main", SID)
    other = _commit(host, "src/a.py", "a = 9\n", "an unrelated edit")
    with pytest.raises(settle.SettleError, match="leaves none of them holding"):
        settle.set_landed_by_hand(DID, [other], [], "it is on main", SID)
    assert settle.load(DID) == {}


def _kept_here_record(world, monkeypatch) -> None:
    """The run's records keep the bundle prepare took (core/hive_records.kept_bundles)."""
    from core import hive_records
    b = world["record"]["result"]["work"]["repos"][0]["bundle"]
    kept = world["tmp"] / "kept.bundle"
    shutil.copyfile(_bundle_file(world), kept)
    monkeypatch.setattr(hive_records, "kept_bundles", lambda did, key: [
        {"round": 1, "seq": 1, "sha256": b["sha256"], "size": b["size"], "path": kept}])


def test_a_next_round_is_never_started_from_a_rewritten_start(world, monkeypatch):
    """A re-run on Elastic Workers starts from the run's ref (core/carriers/agentcore
    ``_returned_starts``, ``import_newest``): it is refused for commits on a start main
    rewrote with no equivalent, and the run's ref never names that history; a hand
    landing's check (``rewritten_ok``) takes them at the -hive ref."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _no_equivalent(world)
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _kept_here_record(world, monkeypatch)
    run_ref = f"refs/hive/{DID}/{_key_of_dir()}"
    with pytest.raises(hive_return.ReturnError, match="a next round is not started from them"):
        hive_return.import_newest(DID, world["row"], world["row"]["repos"][0])
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", run_ref], cwd=host,
                          capture_output=True).returncode != 0
    got = hive_return.take_kept_bundle(DID, world["row"], world["row"]["repos"][0], rewritten_ok=True)
    assert got["ref"] == st["ref"] == f"{run_ref}-hive" and got["tip"] == r["hive_tip"]
    assert hive_return.run_start(host, r["old"], got["tip"], "refs/heads/main") == r["old"]


def test_a_rewritten_start_with_another_rewritten_base_is_refused_after_the_fetch(world, monkeypatch, tmp_path):
    """The bundle builds on the run's start, rewritten with no equivalent, and on another
    commit main rewrote (mapped to its equivalent): the review from the start would hold
    that history too, so it is refused, with the commits kept at the -hive ref (a discard
    then loses nothing)."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _rewritten(world)
    conf_old = git(host, "rev-parse", f"{r['old']}~1")          # the config commit main scrubbed
    world["row"]["repos"][0]["sha"] = conf_old
    tree = git(host, "rev-parse", f"{r['old']}^{{tree}}")
    a = git(host, "commit-tree", tree, "-p", conf_old, "-m", "on the config")
    b = git(host, "commit-tree", tree, "-p", r["old"], "-m", "on the feature")
    m = git(host, "commit-tree", tree, "-p", a, "-p", b, "-m", "both")
    git(host, "update-ref", "refs/tmp/two", m)
    f = tmp_path / "two.bundle"
    git(host, "bundle", "create", "-q", str(f), "refs/tmp/two", f"^{conf_old}", f"^{r['old']}")
    git(host, "update-ref", "-d", "refs/tmp/two")
    assert sorted(hive_return._bundle_header(f)[0]) == sorted([conf_old, r["old"]])
    _hive_bundle(world, file=f)
    ref = f"refs/hive/{DID}/{_key_of_dir()}"
    with pytest.raises(hive_return.ReturnError, match=rf"1 more commit\(s\) main rewrote.*by hand from {ref}-hive"):
        asyncio.run(hive_return.prepare(DID, URL))
    assert git(host, "rev-parse", f"{ref}-hive") == m and hive_return.load(DID, _key_of_dir()) is None
    assert hive_return.kept_here(DID, DIR)


def test_a_rewritten_base_taken_back_lets_an_agent_discard(world, monkeypatch):
    """Taken back is on this host: the discard check passes on the take-back alone (the
    kept bundle file removed); without the tip at its ref it refuses again."""
    from core import hive_return, swarm_out_actor as act
    _no_network(monkeypatch, world)
    _no_equivalent(world)
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _bundle_file(world).unlink()
    row = _discard_row(world)
    assert act.commits_here(DID, row["result"]) and act.discard_blocker(row) is None
    git(world["host"], "update-ref", "-d", st["ref"])
    assert "not landed" in (act.discard_blocker(row) or "")


def test_a_rewritten_base_with_two_equivalents_is_refused(world, monkeypatch):
    """Two commits of main make the old base's change: the one with its author and subject
    is its equivalent; two of those are refused, naming them."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _rewritten(world)
    git(host, "revert", "--no-edit", "HEAD")
    git(host, "cherry-pick", "-n", r["old"])
    git(host, "commit", "-q", "-m", "the feature again, under another subject")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert (st["base_mapped"]["from"], st["base_mapped"]["to"]) == (r["old"], r["new"])   # the subject decided
    git(host, "revert", "--no-edit", "HEAD")
    git(host, "cherry-pick", r["old"])                                # same author and subject
    again = git(host, "rev-parse", "HEAD")
    with pytest.raises(hive_return.ReturnError, match="2 commits of main make the same change") as e:
        asyncio.run(hive_return.prepare(DID, URL))
    assert r["new"][:12] in str(e.value) and again[:12] in str(e.value)


def test_a_replay_that_conflicts_is_taken_back_naming_the_file(world, monkeypatch):
    """The replay conflicts: the Hive's commits stay at the -hive ref, recorded as taken
    back (why names the file), reviewed from the old base; return-land refuses them, and a
    hand landing records them as for a base with no equivalent."""
    import core.swarm_out as so
    from core import hive_return, swarm_out_settle as settle
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _rewritten(world, hive_file="conf.txt", hive_text="host = real.example\nport = 2\n")
    _hive_bundle(world)
    before = git(host, "rev-parse", "main")
    ref = f"refs/hive/{DID}/{_key_of_dir()}"
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["status"] == "taken_back" and st["ref"] == f"{ref}-hive"
    assert st["base_rewritten"]["reason"] == "replay_refused"
    assert (st["base_rewritten"]["from"], st["base_rewritten"]["to"]) == (r["old"], r["new"])
    assert re.search(rf"conflicts in conf\.txt; take the change over by hand from {ref}-hive",
                     st["base_rewritten"]["why"])
    assert st["tip"] == r["hive_tip"] == git(host, "rev-parse", f"{ref}-hive") and st["base"] == r["old"]
    assert [f["path"] for f in st["files"]] == ["conf.txt"]
    # the run's ref (a next round starts from it) never names the history main rewrote
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=host,
                          capture_output=True).returncode != 0
    with pytest.raises(hive_return.ReturnError, match="return-land cannot land them"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(host, "rev-parse", "main") == before and git(host, "status", "--porcelain") == ""
    # the takeover: main's scrubbed host line, the run's port
    (host / "conf.txt").write_text("host = example.invalid\nport = 2\n")
    git(host, "commit", "-q", "-am", "the Hive's port, by hand")
    row = _settle_row(world)
    monkeypatch.setattr(so, "_log_row_of", lambda did: row)
    hand = git(host, "rev-parse", "main")
    assert settle.set_landed_by_hand(DID, [hand], [], "resolved the replay conflict by hand", SID)["landed_by_hand"]


def test_a_second_rewrite_after_a_replayed_landing_still_takes_the_next_turn(world, monkeypatch):
    """main is rewritten again after a replayed landing (the landing too): the next turn's
    commits replay onto the newest equivalent, and the Hive tip that landed is found in
    that replay, so only what came after it is reviewed and landed."""
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    r = _rewritten(world)
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    hive_return.land(DID, st["key"], st["tip"])
    landing = git(host, "rev-parse", "main")
    git(host, "checkout", "-q", "-B", "main", f"{r['new']}~2")               # the second scrub
    _commit(host, "conf.txt", "host = scrubbed.invalid\nport = 1\n", "add the config")
    git(host, "cherry-pick", r["new"])
    newer = git(host, "rev-parse", "main")
    git(host, "cherry-pick", landing)
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)
    st2 = asyncio.run(hive_return.prepare(DID, URL))
    assert st2["base_mapped"]["to"] == newer
    assert [f["path"] for f in st2["files"]] == ["src/c.py"]
    head = git(host, "rev-parse", "main")
    assert hive_return.land(DID, st2["key"], st2["tip"])["landed"]
    assert git(host, "diff", "--name-only", head, "main") == "src/c.py"


def test_a_replay_onto_more_than_one_rewritten_base_says_so_not_a_merge(world, monkeypatch):
    from core import hive_return
    r = _rewritten(world)
    git(world["hive"], "bundle", "create", "-q", str(world["tmp"] / "x.bundle"), f"{r['old']}..main")
    git(world["host"], "fetch", "-q", str(world["tmp"] / "x.bundle"), "main:refs/tmp/hive")
    two = {r["old"]: r["new"], f"{r['old']}~1": f"{r['new']}~1"}
    with pytest.raises(hive_return.ReturnError, match="build on 2 commits main rewrote") as e:
        hive_return._replay(world["host"], "refs/heads/main", "refs/tmp/hive", r["hive_tip"], two)
    assert "merge" not in str(e.value)


def test_a_person_only_path_replayed_onto_a_mapped_base_is_still_held(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    host = world["host"]
    _rewritten(world, hive_file=".githooks/pre-commit", hive_text="#!/bin/sh\necho hi\n")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base_mapped"] and ".githooks/pre-commit" in st["protected_files"]
    before = git(host, "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match=r"\.githooks/pre-commit"):
        hive_return.land(DID, st["key"], st["tip"], allow_git_exec=False)
    assert git(host, "rev-parse", "main") == before


def test_a_merge_built_on_a_rewritten_base_is_refused(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    hive = world["hive"]
    _rewritten(world)
    git(hive, "checkout", "-q", "-b", "side", "HEAD~1")
    _commit(hive, "src/d.py", "d = 1\n", "side work")
    git(hive, "checkout", "-q", "main")
    git(hive, "merge", "-q", "--no-edit", "side")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["status"] == "taken_back" and "include a merge" in st["base_rewritten"]["why"]
    with pytest.raises(hive_return.ReturnError, match="return-land cannot land them"):
        hive_return.land(DID, st["key"], st["tip"])


def _host_has_hive_commits(r, w) -> None:
    git(w["hive"], "bundle", "create", "-q", str(w["tmp"] / "x.bundle"), f"{r['old']}..main")
    git(w["host"], "fetch", "-q", str(w["tmp"] / "x.bundle"), "main:refs/tmp/hive")


def test_a_named_base_the_commits_do_not_build_on_is_refused_not_replayed(world, monkeypatch):
    """The bundle's header is the Hive's: when it names an old commit while the commits
    really build on today's main, the branch's own commits are not pulled into the replay."""
    from core import hive_return
    r = _rewritten(world)
    host = world["host"]
    git(host, "checkout", "-q", "-b", "forged")
    forged = _commit(host, "src/f.py", "f = 1\n", "built on today's main")
    git(host, "checkout", "-q", "main")
    before = git(host, "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match=f"do not build on {r['old'][:12]}"):
        hive_return._replay(host, "refs/heads/main", "refs/tmp/hive", forged, {r["old"]: r["new"]})
    assert git(host, "rev-parse", "main") == before


def test_a_named_base_whose_chain_reaches_the_branch_is_refused(world, monkeypatch):
    """Commits that build on the named base one after another, but one of them is already
    on the branch: refused, so no commit of the branch is replayed again."""
    from core import hive_return
    r = _rewritten(world)
    host = world["host"]
    git(host, "checkout", "-q", "-b", "side", r["old"])
    on_branch = _commit(host, "src/s.py", "s = 1\n", "a side commit")
    git(host, "checkout", "-q", "main")
    git(host, "merge", "-q", "--no-edit", "--no-ff", "-X", "ours", on_branch)
    with pytest.raises(hive_return.ReturnError, match="already in main"):
        hive_return._replay(host, "refs/heads/main", "refs/tmp/hive", on_branch, {r["old"]: r["new"]})


def test_a_replay_longer_than_the_limit_is_refused(world, monkeypatch):
    from core import hive_return
    r = _rewritten(world)
    _commit(world["hive"], "src/c.py", "c = 1\n", "second")
    _host_has_hive_commits(r, world)
    tip = git(world["hive"], "rev-parse", "main")
    monkeypatch.setattr(hive_return, "MAX_REPLAY_COMMITS", 1)
    with pytest.raises(hive_return.ReturnError, match="are 2 commits, more than the 1 replayed here"):
        hive_return._replay(world["host"], "refs/heads/main", "refs/tmp/hive", tip, {r["old"]: r["new"]})
    monkeypatch.setattr(hive_return, "MAX_REPLAY_COMMITS", 2)
    out, done = hive_return._replay(world["host"], "refs/heads/main", "refs/tmp/hive", tip, {r["old"]: r["new"]})
    assert len(done) == 2


# ── discarding after a refused take-back: the kept bundle holds the commits here ──

def _discard_row(w) -> dict:
    """The run's ``/runs`` row as the discard check reads it: stopped, final, its commits
    not landed (the public result says only that a bundle is available)."""
    rec = w["record"]["result"]["work"]["repos"][0]
    return {"dispatch_id": DID, "state": "stopped",
            "result": {"ended": "completed", "provisional": False,
                       "work": {"repos": [{"dir": rec["dir"], "commits_total": rec.get("commits_total") or 1,
                                           "bundle": {"available": True}}]}},
            "settle": {"why_not": ["verdict", "code"]}}


def _refused_by_the_review_after_a_mapped_fetch(world, monkeypatch) -> dict:
    """A replay that conflicts, whose commits also write under a directory this checkout
    ignores: the review refuses them after the fetch, so nothing is recorded and only the
    kept bundle and the -hive ref say the commits are here."""
    from core import hive_return
    _no_network(monkeypatch, world)
    r = _rewritten(world, hive_file="conf.txt", hive_text="host = real.example\nport = 2\n")
    (world["host"] / ".git" / "info").mkdir(exist_ok=True)
    (world["host"] / ".git" / "info" / "exclude").write_text("junk/\n")
    _commit(world["hive"], "junk/x.py", "x = 1\n", "into an ignored dir")
    _hive_bundle(world)
    with pytest.raises(hive_return.ReturnError, match="write where they may not"):
        asyncio.run(hive_return.prepare(DID, URL))
    assert hive_return.load(DID, _key_of_dir()) is None                  # not taken back
    return r


def _bundle_file(world) -> Path:
    return world["tmp"] / "state" / "returns" / DID / f"{_key_of_dir()}.bundle"


def test_after_the_review_refused_a_fetched_take_back_the_kept_bundle_lets_an_agent_discard(world, monkeypatch):
    """The take-back was refused, but the verified bundle is kept here and its tip is at the
    ``-hive`` ref: discarding loses nothing. Without the tip here it refuses again."""
    from core import swarm_out_actor as act
    r = _refused_by_the_review_after_a_mapped_fetch(world, monkeypatch)
    row = _discard_row(world)
    assert act.commits_here(DID, row["result"]) and act.discard_blocker(row) is None
    git(world["host"], "update-ref", "-d", f"refs/hive/{DID}/{_key_of_dir()}-hive")
    assert "not landed" in (act.discard_blocker(row) or "")             # the tip is not here
    git(world["host"], "update-ref", f"refs/hive/{DID}/{_key_of_dir()}-hive", r["old"])
    assert "not landed" in (act.discard_blocker(row) or "")             # another commit there


def test_a_kept_bundle_file_that_is_gone_refuses_the_discard(world, monkeypatch):
    from core import swarm_out_actor as act
    _refused_by_the_review_after_a_mapped_fetch(world, monkeypatch)
    row = _discard_row(world)
    assert act.discard_blocker(row) is None
    _bundle_file(world).unlink()
    assert "not landed" in (act.discard_blocker(row) or "")


def test_a_kept_bundle_that_fails_verify_refuses_the_discard(world, monkeypatch):
    """The file is the one the result names (its sha256 and size), and its tip is here, but
    ``git bundle verify`` fails in the checkout (a prerequisite it names is not there)."""
    from core import swarm_out_actor as act
    _refused_by_the_review_after_a_mapped_fetch(world, monkeypatch)
    row = _discard_row(world)
    assert act.discard_blocker(row) is None
    f = _bundle_file(world)
    data = f.read_bytes()
    head, sep, pack = data.partition(b"\n\n")
    lines = head.split(b"\n")
    i = next(n for n, ln in enumerate(lines) if ln.startswith(b"-"))
    lines[i] = b"-" + b"0" * 40 + b" never here"
    data = b"\n".join(lines) + sep + pack
    f.write_bytes(data)
    b = world["record"]["result"]["work"]["repos"][0]["bundle"]
    b.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    assert subprocess.run(["git", "bundle", "verify", "-q", str(f)], cwd=world["host"],
                          capture_output=True).returncode != 0
    assert "not landed" in (act.discard_blocker(row) or "")


def test_a_kept_bundle_of_an_earlier_turn_refuses_the_discard(world, monkeypatch):
    """A later turn brought new commits and the result names its bundle now: the file kept
    from the refused take-back holds only the earlier turn's commits."""
    from core import swarm_out_actor as act
    _refused_by_the_review_after_a_mapped_fetch(world, monkeypatch)
    row = _discard_row(world)
    assert act.discard_blocker(row) is None
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)                                  # not taken back here
    assert "not landed" in (act.discard_blocker(_discard_row(world)) or "")


def test_prepared_and_landed_commits_still_let_an_agent_discard(world, monkeypatch):
    from core import hive_return, swarm_out_actor as act
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "the fix")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    row = _discard_row(world)
    assert act.discard_blocker(row) is None                              # prepared
    git(world["host"], "update-ref", "-d", st["ref"])
    assert "not landed" in (act.discard_blocker(row) or "")             # its ref is gone
    git(world["host"], "update-ref", st["ref"], st["tip"])
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]
    assert act.discard_blocker(row) is None                              # landed


def test_an_earlier_turns_prepared_commits_do_not_let_an_agent_discard_a_later_turn(world, monkeypatch):
    """Turn 1 was taken back; the run was re-run and turn 2 sealed new commits nobody took
    back: the Hive workspace holds turn 2's only copy. Taking turn 2 back opens the way."""
    from core import hive_return, swarm_out_actor as act
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "turn 1")
    _hive_bundle(world)
    asyncio.run(hive_return.prepare(DID, URL))
    _bundle_file(world).unlink()                         # only the take-back says "here"
    assert act.discard_blocker(_discard_row(world)) is None
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)                                  # sealed, not taken back
    row = _discard_row(world)
    assert not act.commits_here(DID, row["result"])
    assert "not landed" in (act.discard_blocker(row) or "")
    asyncio.run(hive_return.prepare(DID, URL))           # turn 2 taken back
    _bundle_file(world).unlink()
    assert act.discard_blocker(row) is None


def test_an_earlier_turns_landed_commits_do_not_let_an_agent_discard_a_later_turn(world, monkeypatch):
    """Turn 1 landed; turn 2 sealed new commits and nobody took them back. The landed turn
    itself keeps its way out while it is the result's (re-preparing it is refused)."""
    from core import hive_return, swarm_out_actor as act
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "turn 1")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _bundle_file(world).unlink()                         # only the take-back says "here"
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]
    _hive_bundle(world)                                  # a re-run with no new commit
    assert act.discard_blocker(_discard_row(world)) is None
    with pytest.raises(hive_return.ReturnError, match="already landed"):
        asyncio.run(hive_return.prepare(DID, URL))
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)
    row = _discard_row(world)
    assert "not landed" in (act.discard_blocker(row) or "")
    asyncio.run(hive_return.prepare(DID, URL))
    _bundle_file(world).unlink()
    assert act.discard_blocker(row) is None


def test_a_mapped_base_take_back_lets_an_agent_discard_only_its_own_turn(world, monkeypatch):
    """With a mapped base the state's tip is the replayed commit and the result's head the
    Hive's: prepared and landed still let an agent discard; a later turn sealed and not
    taken back does not. The kept bundle file is removed, so only the take-back says so
    (``kept_here`` would find the Hive's tip at the ``-hive`` ref)."""
    from core import hive_return, swarm_out_actor as act
    _no_network(monkeypatch, world)
    _rewritten(world)
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] != st["hive_tip"]
    _bundle_file(world).unlink()
    assert not hive_return.kept_here(DID, DIR)
    assert act.discard_blocker(_discard_row(world)) is None             # prepared
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]
    assert act.discard_blocker(_discard_row(world)) is None             # landed
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)
    assert "not landed" in (act.discard_blocker(_discard_row(world)) or "")


# ── an Elastic Workers correction round builds on the previous round's tip ──────
# (core/carriers/agentcore ``_returned_starts``: round 2 starts at refs/hive/<dispatch>/<key>,
# so its bundle's prerequisite is round 1's tip, which this machine's main does not have)

def _round_two(w, commit: bool = True) -> dict:
    """Round 1 committed src/a.py and was taken back; round 2, started at round 1's tip
    with the run's start as its order's ``base``, commits src/c.py (*commit*) and bundles
    from the run's start (prerequisite: the run's start, which main has; never round 1's
    tip, which only the run's ref has)."""
    from core import hive_return
    start = git(w["host"], "rev-parse", "main")
    w["row"]["repos"][0]["sha"] = start                   # the dispatch's start, as the row keeps it
    _commit(w["hive"], "src/a.py", "a = 2\n", "round 1")
    _hive_bundle(w)
    one = asyncio.run(hive_return.prepare(DID, URL))
    t2 = _commit(w["hive"], "src/c.py", "c = 1\n", "round 2") if commit else one["tip"]
    _hive_bundle(w, sha=one["tip"], base=start)
    from core import hive_return
    prereq, _refs = hive_return._bundle_header(_bundle_path_of_record(w))
    assert prereq == [start]                                       # not round 1's tip
    return {"start": start, "one": one, "t2": t2}


def _bundle_path_of_record(w) -> Path:
    from core import hive_bundle, hive_records
    return hive_records.latest_bundle(w["hive_ws"], SID, hive_bundle.key(DIR))


def test_a_correction_round_built_on_the_prepared_tip_prepares_and_lands_both_rounds(world, monkeypatch):
    from core import hive_return
    _no_network(monkeypatch, world)
    r = _round_two(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] == r["t2"] and st["base"] == r["start"]     # reviewed from the run's own start
    assert {f["path"] for f in st["files"]} == {"src/a.py", "src/c.py"}
    assert [c["subject"] for c in st["commits"]] == ["round 2", "round 1"]
    assert git(world["host"], "rev-parse", "main") == r["start"]          # nothing landed yet
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]
    assert git(world["host"], "diff", "--name-only", r["start"], "main").split() == ["src/a.py", "src/c.py"]
    assert (world["host"] / "src" / "a.py").read_text() == "a = 2\n"


def test_a_correction_round_with_no_commit_of_its_own_still_holds_round_ones(world, monkeypatch):
    """Round 2 changed nothing: its result still names round 1's commits (counted from the
    run's start), so round 1's take-back is of that result and the run waits for its
    landing; it never reads as a run that brought no commits back."""
    from core import hive_bundle, hive_return, swarm_out_settle
    _no_network(monkeypatch, world)
    r = _round_two(world, commit=False)
    fact = world["record"]["result"]["work"]["repos"][0]
    assert (fact["commits_total"], fact["head"], fact["base"]) == (1, r["one"]["tip"], r["start"])
    assert hive_return.of_result(hive_return.load(DID, hive_bundle.key(DIR)), fact["head"])
    assert swarm_out_settle._code(world["row"], world["record"]["result"], {}) == "waiting"


def test_a_bundle_whose_commit_is_not_the_results_head_is_not_taken_back(world, monkeypatch):
    """The take-back state must be of the result it is read against: a bundle whose one
    ref is not the head the result names is refused before anything is fetched."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    world["record"]["result"]["work"]["repos"][0]["head"] = "f" * 40
    with pytest.raises(hive_return.ReturnError, match="not the head the run's result names"):
        asyncio.run(hive_return.prepare(DID, URL))
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/hive/{DID}/{_key_of_dir()}"],
                          cwd=world["host"], capture_output=True).returncode != 0      # nothing fetched


def test_a_prerequisite_only_the_runs_own_ref_has_is_refused_without_the_runs_start(world, monkeypatch):
    """The run's own ref is no base by itself: a commit there that is the run's start or
    older (an EC2 turn whose base main rewrote) is still mapped, never taken as the run's."""
    from core import hive_return
    _no_network(monkeypatch, world)
    r = _rewritten(world)
    world["row"]["repos"][0]["sha"] = r["old"]
    git(world["host"], "update-ref", f"refs/hive/{DID}/{_key_of_dir()}", r["old"])
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["base_mapped"]["from"] == r["old"] and st["base"] == r["new"]   # replayed, as before


def test_land_refuses_an_earlier_turns_tip_once_the_result_names_a_later_one(world, monkeypatch):
    """Turn 1 was prepared; turn 2 sealed more commits (the result names them) and nobody
    took them back. Landing turn 1's tip would close the run with turn 2's commits unlanded."""
    from core import hive_return, swarm_out_settle
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "turn 1")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    _commit(world["hive"], "src/c.py", "c = 1\n", "turn 2")
    _hive_bundle(world)                                      # sealed, not taken back
    before = git(world["host"], "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="earlier turn"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main") == before
    assert swarm_out_settle.closed_state(swarm_out_settle.load(DID)) is None
    st = asyncio.run(hive_return.prepare(DID, URL))          # turn 2 taken back: it lands
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]


def test_a_hive_pipeline_runs_return_brings_no_report_into_the_repository(world, monkeypatch):
    """A pipeline run on the Hive lands its change on the Hive's branch through the real
    landing; its REPORT stays in that run's records. The bundle the host takes back and
    lands carries the code only: no .aidlc/deliverables/ path reaches the host's main."""
    from core import hive_return
    from tests.pipeline_v1_land_helper import land_with_pipeline
    _no_network(monkeypatch, world)
    landed = land_with_pipeline(world["hive"], {"src/a.py": "a = 3\n"}, run_id="run_hive1",
                                scratch=world["tmp"])
    hive_names = git(world["hive"], "ls-tree", "-r", "--name-only", landed["commit"]).splitlines()
    assert not any(n.startswith(".aidlc/") for n in hive_names), hive_names
    assert landed["store"].read_blob(landed["report_sha"]) == b"# Report of run_hive1\n"
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    assert st["tip"] == landed["commit"]
    assert [f["path"] for f in st["files"]] == ["src/a.py"], st["files"]
    before = git(world["host"], "rev-parse", "main")
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]
    changed = git(world["host"], "diff", "--name-only", before, "main").splitlines()
    assert changed == ["src/a.py"], changed
    assert not (world["host"] / ".aidlc").exists()
