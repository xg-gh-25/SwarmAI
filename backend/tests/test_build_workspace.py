"""Build workspace provider (design docs/design/2026-12-14-build-workspace-provider.md §6,
tests 1-5, 7 and 8): a code host profile of the internal toolkit names a provider, and
core/build_workspace runs it for a run's or a session's worktree.

What is tested, one question per test:
- 1: does a pipeline command call ``ensure`` before it takes the run's lock, with one
  ``prepare`` carrying both matched repos, writing ``artifacts/build-dirs.json`` (never
  under ``WT_ROOT/<run>/``), and does ``next`` show the build dirs (and not prepare again)?
- 1: does TEST's ``next`` list each check with its repo and build dir, ``repo`` / ``cwd``
  kept by ``mode_checks``?
- 2: is each bad build dir (not a link, pointing elsewhere, a link inside the worktree,
  the worktree itself, one dir for two repos), bad output (not JSON, exit not 0) and bad
  reason (a newline, too long) dropped or cut; is the contract passed on stdin only?
- 3: does a failed ``prepare`` leave the run going, with the reason in ``next``, and does
  the next command try again and succeed; does a restored or resumed worktree get one?
- 4: does a slow ``prepare`` leave a Cancel from another process unblocked?
- 5: does the sweep keep a live run's and a session's workspaces, remove an ended run's,
  remove one of a session's two repos only, and raise Needs You on a failed remove?
- 7: does a profile load without and with ``workspace``, and is a replaced provider
  program checked again?
- 8: does a repo no provider matches behave as before (nothing called, nothing written)?
Methodology: the real CLI through the pipeline rig, a fake provider
(tests/fixtures/fake_build_workspace_provider.py) installed in the rig's toolkit, and the
in-process functions for validation and the sweep.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from tests.pipeline_v1_rig import PROJECT, Rig, _git

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fake_build_workspace_provider.py"
HOST = "git.fake.example"
CONTRACT = {"remote_kind": "fake-main", "build_system": "fake-build", "branch": "main",
            "review_path": "local", "auto_send": "manual-push", "version_set": "VS/secret-7"}


def install_provider(data: Path, ws_root: Path, name: str = "fake-host") -> Path:
    """The toolkit (``<data>/internal``) with a profile for HOST that names the fake provider."""
    tk = data / "internal"
    prog = tk / "bin" / "ws"
    prog.parent.mkdir(parents=True, exist_ok=True)
    prog.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FIXTURE))} "
                    "\"$@\"\n", encoding="utf-8")
    prog.chmod(0o755)
    (tk / "code-host-profiles").mkdir(parents=True, exist_ok=True)
    (tk / "code-host-profiles" / "fake.yaml").write_text(yaml.safe_dump({"profiles": [{
        "name": name, "hosts": [HOST], "kind": "internal",
        "delivery_contract": {"remote_kind": "fake-main", "build_system": "fake-build",
                              "review_path": "local", "auto_send": "manual-push"},
        "workspace": {"prepare": "bin/ws prepare", "list": "bin/ws list",
                      "remove": "bin/ws remove"}}]}), encoding="utf-8")
    ws_root.mkdir(parents=True, exist_ok=True)
    return prog


def set_mode(ws_root: Path, mode: str) -> None:
    (ws_root / ".mode").write_text(mode, encoding="utf-8")


def calls(ws_root: Path, cmd: str = "prepare") -> list[dict]:
    log = ws_root / ".log"
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.is_file() else []
    return [r for r in rows if r["argv"][:1] == [cmd]]


def with_origin(repo: Path, name: str = "pkg") -> None:
    _git(repo, "remote", "add", "origin", f"https://{HOST}/team/{name}.git")


def second_repo(r: Rig, name: str = "two") -> Path:
    repo = r.root / name
    (repo / "README.md").parent.mkdir(parents=True)
    (repo / "README.md").write_text("two\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def provider_rig(tmp_path: Path, monkeypatch, profile: str = "direct") -> "tuple[Rig, Path]":
    r = Rig(tmp_path, monkeypatch, profile=profile)
    ws_root = tmp_path / "provider"
    install_provider(r.data, ws_root)
    r.env["FAKE_WS_ROOT"] = str(ws_root)
    r.env["FAKE_WS_AUDIT"] = str(r.data / "state" / "pipeline_agent_audit")
    monkeypatch.setenv("FAKE_WS_ROOT", str(ws_root))
    with_origin(r.repo)
    return r, ws_root


def build_dirs_file(r: Rig) -> Path:
    return r.ws / "Projects" / PROJECT / ".artifacts" / "runs" / str(r.run_id) / "artifacts" \
        / "build-dirs.json"


def wt_dir(r: Rig) -> Path:
    return Path(r.env["SWARM_WORKTREE_ROOT"]) / str(r.run_id)


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_next_ensures_before_the_lock_with_one_prepare_for_both_repos(tmp_path, monkeypatch):
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    two = second_repo(r)
    with_origin(two, "two")
    set_mode(ws_root, "lockprobe")
    out = r.v1("create", "--project", PROJECT, "--profile", "direct", "--repo", f"repo={r.repo}",
               "--repo", f"two={two}", "--requirement", "swap the operands")
    assert out.get("ok") is True, out
    assert calls(ws_root) == []                        # create made the worktrees under its lock
    before = sorted(p.name for p in wt_dir(r).iterdir())
    # a mutating command (it takes the run's lock, and is refused: no change yet)
    r.v1("stage-complete", "--artifact", json.dumps({"reports": []}))
    prepared = calls(ws_root)
    assert len(prepared) == 1, prepared
    assert prepared[0]["lock_free"] is True             # ensure ran before the lock was taken
    assert prepared[0]["stdin"]["owner"] == f"r-{r.run_id}"
    assert sorted(x["name"] for x in prepared[0]["stdin"]["repos"]) == ["repo", "two"]
    recorded = json.loads(build_dirs_file(r).read_text())["repos"]
    assert set(recorded) == {"repo", "two"} and all("build_dir" in v for v in recorded.values())
    assert sorted(p.name for p in wt_dir(r).iterdir()) == before      # nothing added there
    step = r.v1("status")["next"]
    assert step["build_dirs"] == {n: recorded[n]["build_dir"] for n in ("repo", "two")}
    assert f"repo's build directory is {recorded['repo']['build_dir']}" in step["why"]
    assert len(calls(ws_root)) == 1                     # valid build dirs: not prepared again


def test_test_lists_each_check_with_its_repo_and_build_dir(tmp_path, monkeypatch):
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    (r.ws / "Projects" / PROJECT / "project-agent.yaml").write_text(yaml.safe_dump({
        "schema": 2, "identity": {"summary": "A demo Brain"}, "default_mode": "code-change",
        "modes": [{"id": "code-change", "when": "a change", "validations": [
            {"id": "unit", "command": "make test", "source": "ci.yml", "repo": "repo",
             "cwd": "backend"},
            {"id": "lint", "command": "make lint", "source": "ci.yml"}]}]}), encoding="utf-8")
    r.create()
    checks = r.engine().contract["project_agent"]["checks"]
    assert checks[0] == {"id": "unit", "command": "make test", "repo": "repo", "cwd": "backend"}
    r.drive(until="test")
    step = r.v1("status")["next"]
    bd = json.loads(build_dirs_file(r).read_text())["repos"]["repo"]["build_dir"]
    assert step["brain_checks"][0] == {"id": "unit", "command": "make test", "repo": "repo",
                                       "cwd": "backend", "build_dir": bd}
    assert step["brain_checks"][1]["repo"] == "repo"   # the run's one repo
    assert f"unit: `make test` (repo repo; run in {bd}, cwd backend from there)" in step["why"]


# ── 2 ────────────────────────────────────────────────────────────────────────
def _plain_run(tmp_path: Path, monkeypatch, names=("repo",),
               contract: "dict | None" = None) -> "tuple[Path, dict, Path]":
    """A run id's worktree dirs and main checkouts with the fake host origin, in process."""
    from core.run_worktree import wt_path
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    ws_root = tmp_path / "provider"
    from config import get_app_data_dir
    install_provider(Path(get_app_data_dir()), ws_root)
    monkeypatch.setenv("FAKE_WS_ROOT", str(ws_root))
    project = tmp_path / "ws" / "Projects" / "P"
    project.mkdir(parents=True)
    mains, bindings = {}, []
    for name in names:
        main = tmp_path / "mains" / name
        main.mkdir(parents=True)
        _git(main, "init", "-q", "-b", "main")
        with_origin(main, name)
        wt_path("run_t1", name).mkdir(parents=True)
        mains[name] = str(main)
        bindings.append({"repo": name, "kind": "internal", "clone": f"fake-clone {name}",
                         "worktree": str(main), "delivery_contract": contract or CONTRACT})
    (project / "bindings.yaml").write_text(yaml.safe_dump({"bindings": bindings}), encoding="utf-8")
    return ws_root, mains, project


def _ensure(tmp_path, project, mains):
    from core import build_workspace
    return build_workspace.ensure_run(run_id="run_t1", run_dir=tmp_path / "rundir",
                                      project_dir=project, repos=mains)


@pytest.mark.parametrize("mode", ["notlink", "elsewhere", "subdir", "self", "nonjson", "fail"])
def test_a_bad_build_dir_or_output_gives_no_build_dir(tmp_path, monkeypatch, mode):
    ws_root, mains, project = _plain_run(tmp_path, monkeypatch)
    set_mode(ws_root, mode)
    rows = _ensure(tmp_path, project, mains)["repos"]
    assert "build_dir" not in rows["repo"] and rows["repo"]["reason"], rows
    if mode == "fail":
        assert "prepare exited 3: the provider broke" in rows["repo"]["reason"]


def test_one_build_dir_for_two_repos_is_dropped_and_a_good_one_kept(tmp_path, monkeypatch):
    ws_root, mains, project = _plain_run(tmp_path, monkeypatch, names=("alpha", "beta"))
    set_mode(ws_root, "same")
    rows = _ensure(tmp_path, project, mains)["repos"]
    assert all("build_dir" not in rows[n] for n in ("alpha", "beta")), rows
    assert "more than one repository" in rows["alpha"]["reason"]
    set_mode(ws_root, "ok")
    rows = _ensure(tmp_path, project, mains)["repos"]
    from core.run_worktree import wt_path
    for n in ("alpha", "beta"):
        bd = rows[n]["build_dir"]
        assert os.path.islink(bd) and os.path.realpath(bd) == os.path.realpath(wt_path("run_t1", n))


def test_a_reason_is_one_short_printable_line(tmp_path, monkeypatch):
    ws_root, mains, project = _plain_run(tmp_path, monkeypatch)
    set_mode(ws_root, "longreason")
    reason = _ensure(tmp_path, project, mains)["repos"]["repo"]["reason"]
    assert "\n" not in reason and len(reason) <= 200 and reason.startswith("line one line two")


def test_the_contract_goes_on_stdin_never_in_argv(tmp_path, monkeypatch):
    ws_root, mains, project = _plain_run(tmp_path, monkeypatch)
    _ensure(tmp_path, project, mains)
    (call,) = calls(ws_root)
    assert call["stdin"]["repos"][0]["contract"] == CONTRACT
    assert call["argv"] == ["prepare"] and "VS/secret-7" not in json.dumps(call["argv"])



def test_a_contract_field_the_product_does_not_know_reaches_the_provider(tmp_path, monkeypatch):
    """The provider decides from fields only it reads (a build mode, say): the binding model
    must keep them, not drop them as unknown."""
    own = {**CONTRACT, "build": "sandbox"}
    ws_root, mains, project = _plain_run(tmp_path, monkeypatch, contract=own)
    _ensure(tmp_path, project, mains)
    (call,) = calls(ws_root)
    assert call["stdin"]["repos"][0]["contract"] == own

# ── 3 ────────────────────────────────────────────────────────────────────────
def test_a_failed_prepare_never_stops_the_run_and_the_next_command_retries(tmp_path, monkeypatch):
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    set_mode(ws_root, "fail")
    r.create()
    out = r.v1("status")
    assert out["state"]["status"] == "active" and out["next"]["build_dirs"] == {"repo": None}
    assert "repo has no build directory: prepare exited 3: the provider broke" in out["next"]["why"]
    set_mode(ws_root, "ok")
    out = r.v1("status")
    bd = out["next"]["build_dirs"]["repo"]
    assert bd and os.path.realpath(bd) == os.path.realpath(r.worktree)
    assert len(calls(ws_root)) == 2


def test_a_restored_or_resumed_worktree_gets_its_build_dir(tmp_path, monkeypatch):
    import shutil
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    r.create()
    r.edit(r.CHANGE)
    r.v1("status")
    assert len(calls(ws_root)) == 1
    # resume: a stopped run whose build workspace went away (a crash, a remove)
    r.stop_session()
    shutil.rmtree(ws_root / f"r-{r.run_id}")
    out = r.v1("resume")
    assert out.get("ok") is True, out
    assert len(calls(ws_root)) == 2 and r.v1("status")["next"]["build_dirs"]["repo"]
    # restore: an abandoned run's snapshot comes back as a new worktree
    out = r.v1("abandon", "--reason", "test")
    assert out.get("ok") is True, out
    assert not (wt_dir(r) / "repo").exists()
    shutil.rmtree(ws_root / f"r-{r.run_id}")
    out = r.v1("restore")
    assert out.get("ok") is True, out
    r.v1("resume")                                     # a restored run comes back paused
    step = r.v1("status")["next"]
    bd = step["build_dirs"]["repo"]
    assert bd and os.path.realpath(bd) == os.path.realpath(wt_dir(r) / "repo")


# ── 4 ────────────────────────────────────────────────────────────────────────
def test_a_slow_prepare_never_holds_up_a_cancel(tmp_path, monkeypatch):
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    r.create()
    set_mode(ws_root, "slow")
    argv = [str(r.program), "pipeline-v1", "stage-complete", "--project", PROJECT,
            "--run-id", str(r.run_id), "--artifact", json.dumps({"reports": []})]
    proc = subprocess.Popen(argv, env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, cwd=str(r.root))
    try:
        deadline = time.monotonic() + 60
        while not (ws_root / ".started").exists():
            assert proc.poll() is None and time.monotonic() < deadline, "prepare never started"
            time.sleep(0.05)
        started = time.monotonic()
        r.engine().abandon(reason="cancelled by the person")       # the Cancel route's call
        assert time.monotonic() - started < 10
        assert r.engine().projection()["status"] == "abandoned"
    finally:
        (ws_root / ".release").touch()
        proc.communicate(timeout=120)


# ── 5 ────────────────────────────────────────────────────────────────────────
def test_the_sweep_removes_only_what_is_gone_and_says_when_it_cannot(tmp_path, monkeypatch):
    from core import attention_authority, build_workspace
    from scripts import session_worktree as sw
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    r.create()
    r.v1("status")                                     # the run's build workspace
    run_owner = f"r-{r.run_id}"
    # a session with two repos under one name
    mains = {}
    for name in ("alpha", "beta"):
        main = r.root / name
        main.mkdir()
        (main / "f.txt").write_text(name, encoding="utf-8")
        _git(main, "init", "-q", "-b", "main")
        _git(main, "add", "-A")
        _git(main, "commit", "-q", "-m", "init")
        with_origin(main, name)
        mains[name] = main
    made = {n: sw.create(str(m), "s1") for n, m in mains.items()}
    assert made["alpha"]["build_dirs"]["alpha"]["build_dir"]
    owners = {n: build_workspace.session_owner("s1", n) for n in mains}
    assert owners["alpha"].startswith("s-s1-alpha-") and owners["alpha"] != owners["beta"]

    rep = build_workspace.reconcile(r.ws)
    assert rep["removed"] == [] and set(rep["kept"]) == {run_owner, *owners.values()}
    sw.land(made["alpha"]["path"])                     # land keeps the worktree
    assert build_workspace.reconcile(r.ws)["removed"] == []

    sw.remove(made["alpha"]["path"])                   # one of the two repos goes
    rep = build_workspace.reconcile(r.ws)
    assert rep["removed"] == [owners["alpha"]]
    assert not (ws_root / owners["alpha"]).exists()
    assert not build_workspace.session_result_file(owners["alpha"]).exists()
    beta_bd = made["beta"]["build_dirs"]["beta"]["build_dir"]
    assert os.path.realpath(beta_bd) == os.path.realpath(made["beta"]["path"])
    assert build_workspace.session_result_file(owners["beta"]).exists()

    out = r.v1("abandon", "--reason", "done")          # the run ends; its worktree goes
    assert out.get("ok") is True, out
    rep = build_workspace.reconcile(r.ws)
    assert rep["removed"] == [run_owner] and not build_dirs_file(r).exists()

    (ws_root / ".remove-fail").touch()                 # the provider refuses a remove
    sw.land(made["beta"]["path"])
    sw.remove(made["beta"]["path"])
    rep = build_workspace.reconcile(r.ws)
    assert rep["failed"] == [owners["beta"]] and (ws_root / owners["beta"]).exists()
    (item,) = attention_authority._collect_build_workspaces()
    assert owners["beta"] in item.dispatch["message"] and "read-only" in item.detail
    (ws_root / ".remove-fail").unlink()
    rep = build_workspace.reconcile(r.ws)
    assert rep["removed"] == [owners["beta"]] and attention_authority._collect_build_workspaces() == []


# ── 7 ────────────────────────────────────────────────────────────────────────
def test_profiles_with_and_without_workspace_load_and_a_replaced_program_is_checked(tmp_path):
    from core import code_host_profiles as chp
    install_provider(tmp_path, tmp_path / "provider")
    tk = tmp_path / "internal"
    profiles_dir = tk / "code-host-profiles"
    (profiles_dir / "plain.yaml").write_text(yaml.safe_dump({"profiles": [{
        "name": "plain", "hosts": ["git.plain.example"], "kind": "internal",
        "delivery_contract": {"remote_kind": "plain-main", "review_path": "local",
                              "auto_send": "manual-push"}}]}), encoding="utf-8")
    loaded = {p.name: p for p in chp.load_profiles(profiles_dir)}
    assert loaded["plain"].workspace is None
    ws = loaded["fake-host"].workspace
    program = str(tk / "bin" / "ws")
    assert ws.prepare == f"{program} prepare" and ws.remove == f"{program} remove"
    os.unlink(program)                                 # the provider program is replaced...
    os.symlink(sys.executable, program)                # ...by a link: refused when read again
    with pytest.raises(chp.ProfileError, match="workspace prepare command"):
        chp.load_profiles(profiles_dir)


def test_an_unknown_workspace_key_refuses_the_profile_file(tmp_path):
    from core import code_host_profiles as chp
    install_provider(tmp_path, tmp_path / "provider")
    f = tmp_path / "internal" / "code-host-profiles" / "fake.yaml"
    doc = yaml.safe_load(f.read_text())
    doc["profiles"][0]["workspace"]["build"] = "bin/ws build"
    f.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(chp.ProfileError):
        chp.load_profiles(f.parent)


# ── 8 ────────────────────────────────────────────────────────────────────────
def test_a_repo_no_provider_matches_is_left_as_before(tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    r = Rig(tmp_path, monkeypatch)
    ws_root = tmp_path / "provider"
    install_provider(r.data, ws_root)
    r.env["FAKE_WS_ROOT"] = str(ws_root)
    monkeypatch.setenv("FAKE_WS_ROOT", str(ws_root))
    _git(r.repo, "remote", "add", "origin", "https://github.com/someone/pkg.git")
    r.create()
    step = r.v1("status")["next"]
    assert "build_dirs" not in step and not build_dirs_file(r).exists()
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    made = sw.create(str(r.repo), "plain")
    assert "build_dirs" not in made
    assert calls(ws_root) == []


@pytest.mark.parametrize("with_root", [False, True])
def test_the_worktree_sweep_job_reconciles_after_the_sweep(monkeypatch, tmp_path, with_root):
    from core import build_workspace, run_worktree
    from jobs.handlers import worktree_sweep
    seen = []
    monkeypatch.setattr(build_workspace, "reconcile",
                        lambda ws: seen.append(ws) or {"removed": ["r-run_x"], "kept": [],
                                                       "failed": [], "errors": []})
    swept = []
    real_sweep = run_worktree.sweep
    monkeypatch.setattr(run_worktree, "sweep", lambda *a, **k: swept.append(1) or real_sweep(*a, **k))
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    if with_root:                                      # the sweep itself runs first
        (tmp_path / "wts").mkdir()
    out = worktree_sweep.run_worktree_sweep()
    assert len(seen) == 1 and out["build_workspaces_removed"] == 1
    assert swept == ([1] if with_root else [])


def test_session_owners_never_collide():
    from core.build_workspace import OWNER_RE, session_owner
    a, b = session_owner("a-b", "c"), session_owner("a", "b-c")
    assert a != b and OWNER_RE.fullmatch(a) and OWNER_RE.fullmatch(b)
    assert session_owner("n" * 64, "r" * 300).startswith("s-") and OWNER_RE.fullmatch(
        session_owner("n" * 64, "weird name/../x"))


def test_the_sweep_acts_only_on_owners_of_the_contract_shape(tmp_path, monkeypatch):
    from core import build_workspace
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    (ws_root / ".extra-owners").write_text(json.dumps(["../x", "--all", "r-run_gone", 7]),
                                           encoding="utf-8")
    rep = build_workspace.reconcile(r.ws)
    assert rep["removed"] == ["r-run_gone"], rep
    assert [c["argv"] for c in calls(ws_root, "remove")] == [["remove", "--owner", "r-run_gone"]]
    assert sorted(p.name for p in (build_workspace.state_dir() / "locks").iterdir()) == ["r-run_gone"]
    assert not (build_workspace.state_dir().parent / "x").exists()


def test_ensure_session_refuses_what_is_not_a_session_worktree(tmp_path, monkeypatch):
    from core import build_workspace
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    (tmp_path / "sessions" / "n1" / "repo" / "deeper").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    for bad in (tmp_path / "elsewhere", tmp_path / "sessions" / "n1",
                tmp_path / "sessions" / "n1" / "repo" / "deeper"):
        with pytest.raises(ValueError, match="not a session worktree"):
            build_workspace.ensure_session(bad)


def test_a_stage_calls_a_failing_provider_twice_at_most_and_never_for_an_abandon(tmp_path, monkeypatch):
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    set_mode(ws_root, "fail")
    r.create()
    for _ in range(4):
        r.v1("status")
    assert len(calls(ws_root)) == 2                     # the first and one retry
    out = r.bash(f'"$SWARM_BACKEND_BIN" py -m scripts.build_workspace ensure --run {r.run_id} '
                 f'--project {PROJECT}')
    assert out.get("ok") is True and len(calls(ws_root)) == 3     # by hand: always
    r2, ws2 = provider_rig(tmp_path / "second", monkeypatch)
    set_mode(ws2, "fail")
    r2.create()
    assert r2.v1("abandon", "--reason", "not needed").get("ok") is True
    assert calls(ws2) == []


def test_a_session_create_says_when_another_ensure_is_running(tmp_path, monkeypatch):
    from core import build_workspace
    from core.run_lock import try_run_lock
    from scripts import session_worktree as sw
    r, ws_root = provider_rig(tmp_path, monkeypatch)
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    import threading
    owner = build_workspace.session_owner("s9", r.repo.name)
    held, done = threading.Event(), threading.Event()

    def other_ensure():                                # another ensure of this owner
        with try_run_lock(build_workspace._lock_dir(owner)) as got:
            assert got
            held.set()
            done.wait(60)
    t = threading.Thread(target=other_ensure)
    t.start()
    try:
        assert held.wait(30)
        made = sw.create(str(r.repo), "s9")
    finally:
        done.set()
        t.join(30)
    assert "another ensure" in made["build_dirs"][r.repo.name]["reason"]
    assert calls(ws_root) == []
