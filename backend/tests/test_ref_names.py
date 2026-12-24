"""The titles of the ids a chat reply names (core/ref_names, POST /api/swarm-out/names).

Questions:
1. does each kind answer with its title: a dispatch (a settled one too), a plan, a
   pipeline run (its requirement's first line), a dispatch's ``source_ref`` whatever it
   names, a commit with its repository?
2. is an unknown, malformed or option-like id absent, with git never started for it, and
   is a hash two repositories give different subjects for absent?
3. is git started only when a hash is asked for, once per repository however many hashes,
   with an argument list and no shell?
4. does a bound repository's own configuration run nothing (a signature program, a
   transport for a commit a partial clone lacks), and is git's time and a title's length
   bounded?
5. are more than fifty ids refused; may the person and the owner's agent ask, and is a
   caller with no key or a non-owner channel's agent refused; does it answer on a Hive?

The records are real files read by their own readers; the repositories are real.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from core import ref_names, repo_changes, swarm_out

SO, PL, RUN = "so_0123456789ab", "pl_0a1b2c3d", "run_0a1b2c3d"


def _git(repo, *args) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
           "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def _repo(path, *subjects) -> "list[str]":
    path.mkdir()
    _git(path, "init", "-q")
    out = []
    for s in subjects:
        _git(path, "commit", "-q", "--allow-empty", "-m", s + "\n\nbody")
        out.append(_git(path, "rev-parse", "HEAD"))
    return out


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A dispatch log, a plan, two projects' runs and two bound repositories on disk."""
    state = tmp_path / "state"
    (state / "plans").mkdir(parents=True)
    rows = [
        {"dispatch_id": SO, "title": "Fix the signer timeout", "hive_id": "h", "source_ref": "tracker#42"},
        {"dispatch_id": "so_00000000000b", "title": "Same object, sent again", "source_ref": "tracker#42"},
        {"dispatch_id": "so_00000000000c", "title": "By key", "source_ref": "PROJ-7"},
    ]
    (state / "dispatches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (state / "plans" / f"{PL}.json").write_text(json.dumps(
        {"plan": PL, "title": "Three part cleanup", "session": "s-one", "packages": []}))
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": [
        {"dispatch_id": SO, "stage": "closed", "why": "discarded"}]})
    ws = tmp_path / "ws"

    def run(project, run_id, requirement):
        d = ws / "Projects" / project / ".artifacts" / "runs" / run_id
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"id": "run_ffffffff", "status": "active", "requirement": requirement}))
    run("Lib", RUN, "\n  Retry a dropped upload \nand a second line")
    run("Lib", "run_0000000d", "in one project")
    run("Other", "run_0000000d", "in another")
    monkeypatch.setattr("config.get_swarmws", lambda: ws)
    a = _repo(tmp_path / "a", "feat: one", "fix: two\tparts")
    b = _repo(tmp_path / "b", "docs: three")
    monkeypatch.setattr(repo_changes, "allowed_roots",
                        lambda: {str(tmp_path / "a"): "alpha", str(tmp_path / "b"): "beta"})
    calls: list = []
    real = subprocess.run

    def spy(cmd, *args, **kw):
        calls.append((cmd, kw))
        return real(cmd, *args, **kw)
    monkeypatch.setattr(ref_names.subprocess, "run", spy)

    class W:
        pass
    w = W()
    w.a, w.b, w.calls, w.tmp = a, b, calls, tmp_path
    return w


def test_each_record_kind_answers_with_its_title(world):
    got = ref_names.lookup([SO, PL, RUN, "tracker#42", "PROJ-7"])
    assert got[SO] == {"kind": "dispatch", "title": "Fix the signer timeout", "dispatch_id": SO,
                       "state": "closed", "why": "discarded"}
    assert got[PL] == {"kind": "plan", "title": "Three part cleanup", "owner": "s-one"}
    # an old run or one without a protected contract is named, and said not to be listed
    assert got[RUN] == {"kind": "run", "title": "Retry a dropped upload", "state": "running", "listed": False}
    # the newest dispatch of the value; no snapshot row, no state
    assert got["tracker#42"] == {"kind": "dispatch", "title": "Same object, sent again",
                                 "dispatch_id": "so_00000000000b"}
    assert got["PROJ-7"]["title"] == "By key"
    assert world.calls == []              # no hash was asked for: git never ran


def test_a_listed_run_says_so(world, monkeypatch):
    monkeypatch.setattr("core.pipeline_metrics.is_v1", lambda run_id: True)
    assert ref_names.lookup([RUN])[RUN]["listed"] is True


def test_a_source_ref_is_compared_exactly(world):
    assert ref_names.lookup(["tracker#4", "TRACKER#42", "tracker#42 ", "proj-7"]) == {}


def test_an_ids_own_record_comes_before_a_dispatch_that_names_it(world):
    with open(world.tmp / "state" / "dispatches.jsonl", "a") as f:
        for i, ref in enumerate((SO, PL, RUN, world.a[0], "so_ffffffffffff")):
            f.write(json.dumps({"dispatch_id": f"so_{i:012x}", "title": f"about {ref}", "source_ref": ref}) + "\n")
    got = ref_names.lookup([SO, PL, RUN, world.a[0], "so_ffffffffffff"])
    assert [got[i]["title"] for i in (SO, PL, RUN, world.a[0])] == [
        "Fix the signer timeout", "Three part cleanup", "Retry a dropped upload", "feat: one"]
    assert got["so_ffffffffffff"]["title"] == "about so_ffffffffffff"     # no record of its own


def test_a_long_title_is_cut_and_git_never_returns_it_whole(world):
    _git(world.tmp / "a", "commit", "-q", "--allow-empty", "-m", "x" * 60_000)
    sha = _git(world.tmp / "a", "rev-parse", "HEAD")
    assert ref_names.lookup([sha])[sha]["title"] == "x" * 500 + "…"
    root = str(world.tmp / "a")
    assert len(ref_names._subjects(root, [sha], 5)[0][1]) < 600


def test_a_repositorys_own_configuration_runs_nothing(world):
    """A signed commit with a signature program, and a partial clone asked for a commit it
    lacks, whose transport is a program: neither runs, and the known commit still answers."""
    repo, marker = world.tmp / "a", world.tmp / "ran"
    program = world.tmp / "program.sh"
    program.write_text(f"#!/bin/sh\necho $0 >> {marker}\nexit 1\n")
    program.chmod(0o755)
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    raw = (f"tree {tree}\nauthor a <a@example.com> 1 +0000\ncommitter a <a@example.com> 1 +0000\n"
           "gpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\nsigned\n")
    (world.tmp / "raw").write_text(raw)
    signed = _git(repo, "hash-object", "-t", "commit", "-w", str(world.tmp / "raw"))
    for key, value in (("log.showSignature", "true"), ("gpg.program", str(program)), ("core.fsmonitor", str(program)),
                       ("core.sshCommand", str(program)), ("protocol.allow", "always"),
                       ("remote.origin.url", "ssh://example.com/x"), ("remote.origin.promisor", "true"),
                       ("remote.origin.partialclonefilter", "tree:0"), ("core.repositoryformatversion", "1"),
                       ("extensions.partialClone", "origin")):
        _git(repo, "config", key, value)
    assert ref_names.lookup([signed, "1" * 40]) == {signed: {"kind": "commit", "title": "signed", "repo": "alpha"}}
    assert not marker.exists()


def test_git_time_is_bounded_per_call_and_in_all(world, monkeypatch):
    ref_names.lookup([world.a[0]])
    assert [kw["timeout"] <= ref_names.GIT_TIMEOUT_S for _, kw in world.calls] == [True, True]
    world.calls.clear()
    monkeypatch.setattr(ref_names, "GIT_BUDGET_S", 0)
    assert ref_names.lookup([world.a[0]]) == {} and world.calls == []


def test_a_commit_answers_with_its_subject_and_repository(world):
    full, short, other = world.a[1], world.a[0][:9], world.b[0][:7].upper()
    got = ref_names.lookup([full, short, other, "0" * 40])
    assert got == {full: {"kind": "commit", "title": "fix: two parts", "repo": "alpha"},
                   short: {"kind": "commit", "title": "feat: one", "repo": "alpha"},
                   other: {"kind": "commit", "title": "docs: three", "repo": "beta"}}
    # one process per repository for four hashes, an argument list, no shell
    assert len(world.calls) == 2
    for cmd, kw in world.calls:
        assert isinstance(cmd, list) and not kw.get("shell")
        assert kw["env"]["GIT_NO_LAZY_FETCH"] == "1"


def test_a_hash_with_two_subjects_is_ambiguous_and_one_with_the_same_is_not(world, monkeypatch):
    h, same = "abcdef12", "abcdef34"
    answers = {"a": [(h + "0" * 32, "one"), (same + "0" * 32, "same")],
               "b": [(h + "1" * 32, "two"), (same + "0" * 32, "same")]}
    monkeypatch.setattr(ref_names, "_subjects", lambda root, hashes, timeout: answers[os.path.basename(root)])
    assert ref_names.lookup([h, same]) == {same: {"kind": "commit", "title": "same", "repo": "alpha"}}


def test_a_branch_named_like_a_hash_is_not_that_commit(world):
    _git(world.tmp / "a", "branch", "deadbeef1")
    assert ref_names.lookup(["deadbeef1"]) == {}


@pytest.mark.parametrize("bad", [
    "--help", "--output=/tmp/x", "-h", "", " ", "so_", "so_XYZ", "so_0123456789ab; ls", "pl_../../x", "pl_0a1b2c3d\n",
    "run_../../etc", "abc123", "g" * 8, "a" * 41, "HEAD", "deadbee^", "deadbee..beadfee", "x" * 5000, "\0abcdef1",
])
def test_a_malformed_or_option_like_id_is_absent_and_starts_no_git(world, bad):
    assert ref_names.lookup([bad]) == {}
    assert world.calls == []


def test_unknown_ids_are_absent_and_do_not_hide_the_known_ones(world):
    got = ref_names.lookup(["so_ffffffffffff", "pl_ffffffff", "run_ffffffff", "run_0000000d", "1234567", SO])
    assert set(got) == {SO}               # run_ffffffff is only what a file calls itself; run_…0d is in two projects


def test_a_repository_that_fails_hides_nothing_of_the_others(world, monkeypatch):
    monkeypatch.setattr(repo_changes, "allowed_roots",
                        lambda: {str(world.tmp / "gone"): "gone", str(world.tmp / "b"): "beta"})
    assert ref_names.lookup([world.b[0]])[world.b[0]]["repo"] == "beta"


# ── the route ───────────────────────────────────────────────────────────────

def _client(caller=None):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from core import caller_identity
    from middleware.caller_identity import CallerIdentityMiddleware
    from routers.ref_names import router
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out/names")
    app.add_middleware(CallerIdentityMiddleware)

    @app.exception_handler(caller_identity.CallerRefused)
    async def refused(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=403, content={"detail": str(exc)})
    return TestClient(app)


def _as(monkeypatch, caller):
    monkeypatch.setattr("middleware.caller_identity.resolve_scope", lambda scope: (caller, False))


def test_the_route_answers_the_person_and_the_owners_agent(world, monkeypatch):
    from core.caller_identity import PERSON, Caller
    for caller in (PERSON, Caller("agent", "s-one")):
        _as(monkeypatch, caller)
        r = _client().post("/api/swarm-out/names", json={"ids": [SO, "--help"]})
        assert r.status_code == 200
        assert set(r.json()["names"]) == {SO}


def test_the_route_answers_on_a_hive_too(world, monkeypatch):
    from core.caller_identity import PERSON
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    _as(monkeypatch, PERSON)
    assert set(_client().post("/api/swarm-out/names", json={"ids": [RUN]}).json()["names"]) == {RUN}


def test_the_route_refuses_no_credential_and_a_non_owner_channel(world, monkeypatch):
    from core.caller_identity import NONE, Caller
    body = {"ids": [SO]}
    _as(monkeypatch, NONE)
    assert _client().post("/api/swarm-out/names", json=body).status_code == 401
    _as(monkeypatch, Caller("agent", "s-guest", restricted=True))
    assert _client().post("/api/swarm-out/names", json=body).status_code == 403


def test_more_than_fifty_ids_are_refused(world, monkeypatch):
    from core.caller_identity import PERSON
    _as(monkeypatch, PERSON)
    c = _client()
    ids = [f"so_{i:012x}" for i in range(50)]
    assert c.post("/api/swarm-out/names", json={"ids": ids}).status_code == 200
    assert c.post("/api/swarm-out/names", json={"ids": [*ids, SO]}).status_code == 422


def test_the_lookup_runs_off_the_event_loop(world, monkeypatch):
    import threading

    from core.caller_identity import PERSON
    _as(monkeypatch, PERSON)
    seen = []
    monkeypatch.setattr(ref_names, "lookup", lambda ids: seen.append(threading.current_thread().name) or {})
    assert _client().post("/api/swarm-out/names", json={"ids": [SO]}).json() == {"names": {}}
    assert seen[0].startswith("swarm-io")
