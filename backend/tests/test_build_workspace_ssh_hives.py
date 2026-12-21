"""Build workspaces on SSH machine Hives, and work that starts from the latest code (design
docs/design/2026-12-14-build-workspace-on-ssh-hives.md §4).

Real git in temporary repositories, a fake build workspace provider
(tests/fixtures/fake_build_workspace_provider.py) behind a profile of the toolkit, a real
work order (core/hive_workspace) and real bash. One question per test:

1. Does the work order carry each repository's contract, and does ``ensure_task`` (and a
   pipeline run or a session worktree on the order's clone) give the provider that contract
   (none when it sent none), never a binding, also one of the same URL?
2. Toolkit sync (core/toolkit_sync): does an SSH machine that reaches the private network
   get the whole toolkit (profiles with their delivery, runnable programs), and no other
   Hive anything; is a changed
   digest pushed again; is a toolkit the person installed left alone; does the swap leave
   a reader the whole old version; does a provider on a Hive get only PATH, HOME, LANG?
3. task_checks: does ensure come before setup's first line, and do setup and checks run in
   the build dir; does the base run get its own build dir, removed after, and
   ``base_error`` without one; does ``--run`` use the run's build dir; is ``no_build_dir``
   recorded and shown; does reconcile remove ``t-`` and ``t-…-b<n>`` once the order ends?
4. Start points: does a clean lagging checkout dispatch the remote's branch, and one with
   its own commits its HEAD; do a run worktree and a session worktree start at the
   upstream's tip without moving the checkout (and land by fast-forwarding it); is a
   checkout in an operation, or a failed fetch, left at HEAD?
"""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import yaml

from core import build_workspace as bw
from core import hive_workspace as hw
from scripts import task_checks
from tests.test_hive_workspace import W1, _commit, _g, _repo, world  # noqa: F401 — the fixture

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fake_build_workspace_provider.py"
HOST = "git.fake.example"
URLF = f"https://{HOST}/acme/lib.git"
CONTRACT = {"remote_kind": "fake-main", "build_system": "fake-build", "branch": "main",
            "review_path": "local", "auto_send": "manual-push", "version_set": "VS/team-7"}


# ── the toolkit and its fake provider ────────────────────────────────────────
def install_toolkit(tk: Path, ws_root: Path, delivery: bool = True) -> Path:
    """A toolkit at *tk* whose profile for HOST names the fake provider (its state under
    *ws_root*, written into the program so a provider with a bare environment finds it)
    and, with *delivery*, a delivery program that is not to travel."""
    prog = tk / "bin" / "ws"
    prog.parent.mkdir(parents=True, exist_ok=True)
    prog.write_text(f"#!/bin/sh\nFAKE_WS_ROOT={shlex.quote(str(ws_root))} exec {shlex.quote(sys.executable)} "
                    f"{shlex.quote(str(FIXTURE))} \"$@\"\n", encoding="utf-8")
    prog.chmod(0o755)
    profile = {"name": "fake-host", "hosts": [HOST], "kind": "internal",
               "delivery_contract": {"remote_kind": "fake-main", "build_system": "fake-build",
                                     "review_path": "local", "auto_send": "manual-push"},
               "workspace": {"prepare": "bin/ws prepare", "list": "bin/ws list", "remove": "bin/ws remove"}}
    if delivery:
        dl = tk / "bin" / "deliver"
        dl.write_text("#!/bin/sh\necho delivered\n", encoding="utf-8")
        dl.chmod(0o755)
        profile["delivery"] = {"deliver": "bin/deliver", "readback": "bin/deliver"}
    (tk / "code-host-profiles").mkdir(parents=True, exist_ok=True)
    (tk / "code-host-profiles" / "fake.yaml").write_text(yaml.safe_dump({"profiles": [profile]}),
                                                         encoding="utf-8")
    ws_root.mkdir(parents=True, exist_ok=True)
    return prog


def _data() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def calls(ws_root: Path, cmd: str = "prepare") -> list[dict]:
    log = ws_root / ".log"
    rows = [json.loads(x) for x in log.read_text().splitlines()] if log.is_file() else []
    return [r for r in rows if r["argv"][:1] == [cmd]]


def set_mode(ws_root: Path, mode: str) -> None:
    (ws_root / ".mode").write_text(mode, encoding="utf-8")


@pytest.fixture
def hive(world, monkeypatch, tmp_path):  # noqa: F811 — the imported fixture
    """test_hive_workspace's world, with URLF served by its remote, a toolkit whose
    provider HOST matches, and task_checks reading this workspace."""
    with open(world["gitconfig"], "a", encoding="utf-8") as f:
        f.write(f'[url "{world["remote"]}"]\n\tinsteadOf = {URLF}\n')
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    ws_root = tmp_path / "provider"
    install_toolkit(_data() / "internal", ws_root)
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    world["ws_root"] = ws_root
    return world


def _order(world, checks, contract=CONTRACT):  # noqa: F811
    entry = {**_repo(world["a"], url=URLF), **({"contract": contract} if contract is not None else {})}
    return hw.prepare(world["ws"], W1, [entry], checks)


def _clone(world) -> Path:  # noqa: F811
    return world["ws"] / hw.repo_rel(W1, "lib")


def _record(world) -> list[dict]:  # noqa: F811
    return hw.checks_record(world["ws"], W1)


def _ended(world, cid):  # noqa: F811
    return [x for x in _record(world) if x.get("id") == cid and ("exit" in x or "no_build_dir" in x)]


def _task_build_dir(world) -> str:  # noqa: F811
    doc = json.loads((hw.checks_dir(world["ws"], W1) / bw.RESULT_FILE).read_text())
    return doc["repos"]["lib"]["build_dir"]


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_the_work_order_carries_each_repositorys_contract(tmp_path, monkeypatch, world):  # noqa: F811
    from core import swarm_out, task_repos, task_spec
    from tests.test_task_spec import _brain
    import core.project_registry as pr
    ws = tmp_path / "brainws"
    (ws / "Projects").mkdir(parents=True)
    monkeypatch.setattr(pr, "get_swarmws", lambda: ws)
    d = _brain(ws)
    rows = task_spec._brain_repos(d, "code-change", ["lib"])
    assert rows[0]["contract"] == {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                                   "auto_send": "manual-push"}
    sent = swarm_out._work_repos(task_repos.parse([{"url": rows[0]["url"], "ref": "main", "name": "lib",
                                                    "access": "write", "contract": rows[0]["contract"]}]))
    assert sent[0]["contract"] == rows[0]["contract"]
    order = hw.prepare(world["ws"], W1, [{**_repo(world["a"]), "contract": sent[0]["contract"]}])
    assert hw.load(world["ws"], W1)["repos"][0]["contract"] == rows[0]["contract"] == order["repos"][0]["contract"]
    for bad in (["a list"], {"k": "x" * 5000}, {1: "not a string key"}):
        with pytest.raises(hw.WorkError):
            hw.prepare(world["ws"], "so_" + "c" * 12, [{**_repo(world["a"]), "contract": bad}])


def test_ensure_task_gives_the_provider_the_orders_contract_never_a_binding(hive, monkeypatch):
    def no_binding(*a, **k):
        raise AssertionError("a binding was looked up on the Hive")
    monkeypatch.setattr(bw, "_contract_in", no_binding)
    monkeypatch.setattr(bw, "_contract_anywhere", no_binding)
    _order(hive, {"setup": [], "validations": []})
    assert task_checks.main(["setup", W1]) == 0
    got = calls(hive["ws_root"])
    assert len(got) == 1
    assert got[0]["stdin"]["owner"] == f"t-{W1}"
    assert got[0]["stdin"]["repos"] == [{"name": "lib", "worktree": str(_clone(hive)), "contract": CONTRACT}]
    # a pipeline run made on the order's clone gets the same contract (core/build_workspace)
    assert bw._run_contract(hive["ws"] / "Projects" / "Lib", _clone(hive)) == CONTRACT


OTHER = {**CONTRACT, "version_set": "VS/hive-local-9"}


def _hive_brain(world, contract=OTHER) -> Path:  # noqa: F811
    """A Brain on the Hive itself whose binding names URLF (its checkout elsewhere)."""
    d = world["ws"] / "Projects" / "Lib"
    d.mkdir(parents=True, exist_ok=True)
    (d / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "lib", "kind": "internal", "clone": URLF, "worktree": "/Users/someone/src/lib",
        "delivery_contract": contract}]}), encoding="utf-8")
    return d


def _session_on_clone(world, monkeypatch, tmp_path) -> Path:  # noqa: F811
    monkeypatch.setenv("SWARM_WORKSPACE", str(world["ws"]))
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    wt = tmp_path / "sessions" / "n1" / "lib"
    wt.parent.mkdir(parents=True)
    _g(_clone(world), "worktree", "add", "-q", "-b", "s-n1", str(wt))
    return wt


@pytest.mark.parametrize("sent", [CONTRACT, None])
def test_an_order_clone_takes_the_orders_contract_never_a_hive_binding_by_url(
        hive, monkeypatch, tmp_path, sent):
    """A Hive Brain binding the order's URL is never read for the order's clone: a pipeline
    run and a session worktree on it get what the order sent, none when it sent none."""
    _order(hive, {"setup": [], "validations": []}, contract=sent)
    d = _hive_brain(hive)
    assert bw._run_contract(d, _clone(hive)) == sent
    wt = _session_on_clone(hive, monkeypatch, tmp_path)
    assert bw.ensure_session(wt).get("ok") is True
    (call,) = calls(hive["ws_root"])
    assert call["stdin"]["repos"][0].get("contract") == sent


# ── 2 ────────────────────────────────────────────────────────────────────────
SSH_CFG = {"ssh_host": "dev-dsk-test.example.com", "remote_port": 18321, "local_port": 28411,
           "reaches_private": True}


def _ssh(**over) -> dict:
    return {"id": "s1", "name": "dev-dsk", "carrier": "ssh", "carrier_config": json.dumps({**SSH_CFG, **over})}


@pytest.fixture
def two_sides(tmp_path, monkeypatch):
    """A Host toolkit (this test's app data) and a Hive's app data reached through a mock
    transport that runs the Hive's routes' functions with the Hive's settings."""
    from core import toolkit_sync as ts
    from core.carriers import registry
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    host_data = _data()
    hive_data = tmp_path / "hive-data"
    hive_data.mkdir()
    install_toolkit(host_data / "internal", tmp_path / "provider")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        saved = {k: os.environ.get(k) for k in ("SWARM_DATA_DIR", "SWARMAI_MODE", "SWARMAI_CARRIER")}
        os.environ.update({"SWARM_DATA_DIR": str(hive_data), "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "ssh"})
        try:
            if request.method == "GET":
                return httpx.Response(200, json=ts.state())
            try:
                files = ts.unpack(request.content, request.headers["x-toolkit-digest"])
                return httpx.Response(200, json=ts.install(files, request.headers["x-toolkit-digest"]))
            except ts.ToolkitError as exc:
                return httpx.Response(exc.status, json={"detail": str(exc)})
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    return {"host": host_data / "internal", "hive": hive_data, "seen": seen}


def test_an_ssh_machine_that_reaches_the_private_network_gets_profiles_and_runnable_programs(two_sides):
    from core import toolkit_sync as ts
    old_mask = os.umask(0o077)                     # a strict umask: the modes are still set
    try:
        out = asyncio.run(ts.sync(_ssh()))
    finally:
        os.umask(old_mask)
    assert out["status"] == "synced", out
    tk = two_sides["hive"] / "internal"
    assert tk.is_symlink()
    # the whole toolkit travels (docs/design/2026-12-18-ssh-hive-parity.md G3), the delivery program too
    assert sorted(str(p.relative_to(tk)) for p in tk.rglob("*") if p.is_file()) == \
        [ts.MARKER, "bin/deliver", "bin/ws", "code-host-profiles/fake.yaml"]
    assert os.access(tk / "bin" / "ws", os.X_OK) and (tk / "bin" / "ws").stat().st_mode & 0o777 == 0o755
    assert (tk / "bin" / "deliver").stat().st_mode & 0o777 == 0o755
    assert (tk / "code-host-profiles" / "fake.yaml").stat().st_mode & 0o777 == 0o644
    doc = yaml.safe_load((tk / "code-host-profiles" / "fake.yaml").read_text())
    assert doc["profiles"][0]["delivery"] == {"deliver": "bin/deliver", "readback": "bin/deliver"}
    assert doc["profiles"][0]["workspace"]["prepare"] == "bin/ws prepare"
    run = subprocess.run([str(tk / "bin" / "ws"), "list"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    assert run.returncode == 0 and json.loads(run.stdout) == {"owners": []}
    # the profile loads there, its provider resolved inside the installed toolkit
    from core import code_host_profiles as chp
    prof = [p for p in chp.load_profiles(tk / "code-host-profiles") if p.workspace is not None]
    assert len(prof) == 1 and shlex.split(prof[0].workspace.list)[0] == os.path.realpath(tk / "bin" / "ws")


@pytest.mark.parametrize("inst", [
    {"id": "i1", "name": "ec2-one", "carrier": "ec2"},
    "elastic",
    _ssh(reaches_private=False),
    {"id": "s3", "name": "quiet", "carrier": "ssh",
     "carrier_config": json.dumps({k: v for k, v in SSH_CFG.items() if k != "reaches_private"})},
    _ssh(ssh_host=None),
])
def test_no_other_hive_gets_the_toolkit(two_sides, inst):
    from core import toolkit_sync as ts
    from core.carriers.base import RunHandle
    if inst == "elastic":
        inst = {"name": "elastic", "carrier": "ssh", "_handle": RunHandle("agentcore", "rt", 1, "run-1"),
                "carrier_config": json.dumps(SSH_CFG)}
    out = asyncio.run(ts.sync(inst))
    assert out["status"] == "skipped" and "private network" in out["reason"]
    assert two_sides["seen"] == [] and not (two_sides["hive"] / "internal").exists()


def test_a_changed_digest_is_pushed_again(two_sides):
    from core import toolkit_sync as ts
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    assert asyncio.run(ts.sync(_ssh()))["status"] == "up to date"
    assert [s for s in two_sides["seen"] if s.startswith("PUT")] == ["PUT /api/hive/toolkit"]
    prog = two_sides["host"] / "bin" / "ws"
    prog.write_text(prog.read_text() + "# a new version\n")
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    assert len([s for s in two_sides["seen"] if s.startswith("PUT")]) == 2
    assert (two_sides["hive"] / "internal" / "bin" / "ws").read_text().endswith("# a new version\n")


def test_a_toolkit_the_person_installed_is_not_overwritten(two_sides, monkeypatch):
    from core import toolkit_sync as ts
    own = two_sides["hive"] / "internal"
    (own / "code-host-profiles").mkdir(parents=True)
    (own / "code-host-profiles" / "mine.yaml").write_text("profiles: []\n")
    out = asyncio.run(ts.sync(_ssh()))
    assert out["status"] == "skipped" and "did not install" in out["reason"]
    assert not own.is_symlink() and (own / "code-host-profiles" / "mine.yaml").read_text() == "profiles: []\n"
    assert [s for s in two_sides["seen"] if s.startswith("PUT")] == []
    # the install itself refuses it too, whatever the Host decided
    monkeypatch.setenv("SWARM_DATA_DIR", str(two_sides["hive"]))
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setenv("SWARMAI_CARRIER", "ssh")
    with pytest.raises(ts.ToolkitError) as e:
        ts.install({"code-host-profiles/x.yaml": (b"profiles: []\n", 0o644)}, "0" * 64)
    assert e.value.status == 409 and not own.is_symlink()


def test_the_swap_leaves_a_reader_the_whole_old_version(two_sides, monkeypatch):
    from core import toolkit_sync as ts
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    tk = two_sides["hive"] / "internal"
    v1 = Path(os.path.realpath(tk))
    old_prog = (tk / "bin" / "ws").read_text()
    prog = two_sides["host"] / "bin" / "ws"
    prog.write_text(old_prog + "# v2\n")
    real_replace = os.replace
    during: list[tuple] = []

    def replace(src, dst):
        if str(dst) == str(tk):
            new = Path(os.readlink(src))
            # at the swap: the reader's path still gives the whole old version, the new
            # one is complete (its marker written last) before anything points at it
            during.append(((tk / "bin" / "ws").read_text(), (tk / ts.MARKER).is_file(),
                           (new / "bin" / "ws").read_text(), (new / ts.MARKER).is_file()))
        return real_replace(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    assert during == [(old_prog, True, old_prog + "# v2\n", True)]
    assert (tk / "bin" / "ws").read_text() == old_prog + "# v2\n"
    # a provider started from the old version finishes: it is kept until the next install
    assert (v1 / "bin" / "ws").read_text() == old_prog
    v2 = Path(os.path.realpath(tk))
    prog.write_text(old_prog + "# v3\n")
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    assert not v1.exists() and v2.is_dir()


def test_a_provider_on_a_hive_gets_only_path_home_and_lang(tmp_path, monkeypatch):
    out = tmp_path / "env.json"
    script = tmp_path / "dump-env"
    script.write_text(f"#!{sys.executable}\nimport json, os\n"
                      f"open({str(out)!r}, 'w').write(json.dumps(dict(os.environ)))\n")
    script.chmod(0o755)
    monkeypatch.setenv("AWS_PROFILE", "daemon-profile")             # the daemon's own settings
    monkeypatch.setenv("SWARM_HOST_TOKEN", "do-not-pass")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert bw._exec([str(script)], "", 30)[0] == 0
    got = json.loads(out.read_text())
    # what the OS adds to every process it starts (Linux: LC_CTYPE from some shells;
    # macOS: __CF_USER_TEXT_ENCODING) is not the daemon's environment
    added_by_os = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    assert set(got) - added_by_os <= set(bw.PROVIDER_ENV_KEEP)
    assert got["PATH"] == os.environ["PATH"] and got["HOME"] == os.environ["HOME"] and got["LANG"] == "C.UTF-8"
    monkeypatch.delenv("SWARMAI_MODE")                 # the person's own daemon: as it is
    assert bw._exec([str(script)], "", 30)[0] == 0
    assert json.loads(out.read_text())["AWS_PROFILE"] == "daemon-profile"


# ── 3 ────────────────────────────────────────────────────────────────────────
def _pwd_line(path: Path) -> str:
    return f'echo "$PWD" >> {shlex.quote(str(path))}'


def test_ensure_comes_before_setup_and_setup_and_checks_run_in_the_build_dir(hive, tmp_path):
    seen = tmp_path / "pwd"
    _order(hive, {"setup": [{"command": 'test -L "$PWD" && ' + _pwd_line(seen), "repo": "lib", "cwd": ""}],
                  "validations": [{"id": "where", "command": 'test -L "$PWD" && ' + _pwd_line(seen),
                                   "repo": "lib", "cwd": ""}]})
    assert task_checks.main(["setup", W1]) == 0          # its line passes only in the build dir
    assert task_checks.main(["run", W1, "where"]) == 0
    bd = _task_build_dir(hive)
    assert seen.read_text().splitlines() == [bd, bd]
    assert os.path.realpath(bd) == os.path.realpath(_clone(hive))
    assert len(calls(hive["ws_root"])) == 1                  # run reused the build dir setup made


def test_the_base_run_has_its_own_build_dir_removed_after(hive):
    # exit 3 in a build dir, 9 elsewhere: the base reads "the same failure" only from its own
    _order(hive, {"setup": [], "validations": [
        {"id": "bad", "command": 'if [ -L "$PWD" ]; then exit 3; else exit 9; fi', "repo": "lib", "cwd": ""}]})
    assert task_checks.main(["run", W1, "bad"]) == 1
    last = _ended(hive, "bad")[-1]
    assert (last["exit"], last["base_exit"]) == (3, 3)
    owners = [c["stdin"]["owner"] for c in calls(hive["ws_root"])]
    assert owners[0] == f"t-{W1}" and len(owners) == 2 and owners[1].startswith(f"t-{W1}-b")
    base_wt = calls(hive["ws_root"])[1]["stdin"]["repos"][0]["worktree"]
    assert f"/checks/{task_checks.BASE_DIR}" in base_wt and not os.path.exists(base_wt)   # clones gone
    assert [c["argv"] for c in calls(hive["ws_root"], "remove")] == [["remove", "--owner", owners[1]]]
    assert not (hive["ws_root"] / owners[1]).exists() and (hive["ws_root"] / f"t-{W1}").is_dir()
    cdir = hw.checks_dir(hive["ws"], W1)
    assert not [p for p in cdir.iterdir() if p.name.startswith(task_checks.BASE_DIR)]


def test_a_base_without_a_build_dir_records_base_error(hive):
    _order(hive, {"setup": [], "validations": [{"id": "bad", "command": "exit 3", "repo": "lib", "cwd": ""}]})
    assert task_checks.main(["setup", W1]) == 0
    set_mode(hive["ws_root"], "fail")                       # the base's prepare fails
    assert task_checks.main(["run", W1, "bad"]) == 1
    last = _ended(hive, "bad")[-1]
    assert last["exit"] == 3 and "base_exit" not in last
    assert "no build directory on the base" in last["base_error"]
    from core.swarm_out_results import _checks as host_checks
    assert host_checks([], {"validations": [{"id": "bad", "command": "exit 3"}]}, records=_record(hive)) == \
        [{"id": "bad", "status": "errored"}]


def test_a_check_without_a_build_dir_records_no_build_dir(hive):
    set_mode(hive["ws_root"], "fail")
    _order(hive, {"setup": [], "validations": [{"id": "t", "command": "true", "repo": "lib", "cwd": ""}]})
    assert task_checks.main(["setup", W1]) == 0
    assert task_checks.main(["run", W1, "t"]) == 1
    line = _ended(hive, "t")[-1]
    assert "exit" not in line and "prepare exited 3" in line["no_build_dir"]
    from core.swarm_out_results import _checks as host_checks, check_status
    assert host_checks([], {"validations": [{"id": "t", "command": "true"}]}, records=_record(hive)) == \
        [{"id": "t", "status": "no_build_dir"}]
    assert check_status("no_build_dir") == "no_build_dir"


def test_a_check_with_run_uses_the_runs_build_dir(hive, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from core import run_worktree, swarm_out
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wt"))
    seen = tmp_path / "pwd"
    _order(hive, {"setup": [], "validations": [{"id": "where", "command": 'test -L "$PWD" && ' + _pwd_line(seen),
                                                 "repo": "lib", "cwd": ""}]})
    rid = sorted(swarm_out.pipeline_run_ids(W1))[0]
    path = run_worktree.wt_path(rid, "lib")
    path.parent.mkdir(parents=True)
    _g(_clone(hive), "worktree", "add", "-q", "-b", f"run/{rid}", str(path), "HEAD")
    run_dir = tmp_path / "rundir"
    engine = SimpleNamespace(run_id=rid, run_dir=run_dir, workspace=hive["ws"], project="Lib",
                             contract={"expected_repos": ["lib"], "repo_roots": {"lib": str(_clone(hive))}},
                             projection=lambda: {"stage": "test"})
    monkeypatch.setattr(task_checks, "_run_engine", lambda ws, run_id: engine)
    assert task_checks.main(["run", W1, "where", "--run", rid]) == 0
    run_bd = json.loads((run_dir / "artifacts" / bw.RESULT_FILE).read_text())["repos"]["lib"]["build_dir"]
    assert seen.read_text().splitlines() == [run_bd]
    assert os.path.realpath(run_bd) == str(path)
    prepared = {c["stdin"]["owner"]: c["stdin"]["repos"][0] for c in calls(hive["ws_root"])}
    assert prepared[f"r-{rid}"]["worktree"] == str(path) and prepared[f"r-{rid}"]["contract"] == CONTRACT


def test_reconcile_removes_a_tasks_workspaces_once_its_order_ends(hive):
    _order(hive, {"setup": [], "validations": []})
    assert task_checks.main(["setup", W1]) == 0
    (hive["ws_root"] / ".extra-owners").write_text(json.dumps([f"t-{W1}-b42"]))   # a base a kill left
    kept = bw.reconcile(hive["ws"])
    assert {f"t-{W1}", f"t-{W1}-b42"} <= set(kept["kept"]) and kept["removed"] == []
    assert hw.release(hive["ws"], W1, lambda sid: False)
    gone = bw.reconcile(hive["ws"])
    assert {f"t-{W1}", f"t-{W1}-b42"} <= set(gone["removed"]) and not (hive["ws_root"] / f"t-{W1}").exists()



def test_reconcile_gives_back_a_lease_a_tasks_agent_named_by_its_work_id_once_its_order_ends(hive):
    """An agent that called the provider itself, naming the lease by its task's work id (as
    Hive agents did: so_<id>, hive-so_<id>, so_<id>-native), had a lease nothing gave back:
    it is that task's, kept while its order is, given back once the order is gone; a name
    holding no work id is no one's this module knows and stays."""
    _order(hive, {"setup": [], "validations": []})
    other = "so_" + "e" * 12                                   # a work id this Hive holds no order of
    named = [W1, f"hive-{W1}", f"{W1}-native", f"{other}-dk", "build-by-hand"]
    (hive["ws_root"] / ".extra-owners").write_text(json.dumps(named))
    kept = bw.reconcile(hive["ws"])
    assert {W1, f"hive-{W1}", f"{W1}-native", "build-by-hand"}.isdisjoint(kept["removed"])
    assert {W1, f"hive-{W1}", f"{W1}-native"} <= set(kept["kept"])
    assert kept["removed"] == [f"{other}-dk"]                  # its order is not on this Hive
    assert hw.release(hive["ws"], W1, lambda sid: False)
    gone = bw.reconcile(hive["ws"])
    assert {W1, f"hive-{W1}", f"{W1}-native"} <= set(gone["removed"])
    assert "build-by-hand" not in gone["removed"] + gone["kept"]   # not a task's: not touched

# ── 4 ────────────────────────────────────────────────────────────────────────
@pytest.fixture
def lagging(tmp_path, monkeypatch):
    """A bare remote at C (A, a merge M of a side branch, C on top) and the person's
    checkout at A: clean, with nothing of its own, behind its upstream."""
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    remote = tmp_path / "remote.git"
    _g(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    gitconfig = tmp_path / "gitconfig"
    url = "https://github.com/acme/lib.git"
    gitconfig.write_text(f'[url "{remote}"]\n\tinsteadOf = {url}\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    person = tmp_path / "person"
    _g(tmp_path, "clone", "-q", url, str(person))
    _g(person, "checkout", "-q", "-b", "main")
    a = _commit(person, "a")
    _g(person, "push", "-q", "-u", "origin", "main")
    other = tmp_path / "other"
    _g(tmp_path, "clone", "-q", url, str(other))
    _g(other, "checkout", "-q", "-b", "side")
    _commit(other, "s")
    _g(other, "checkout", "-q", "main")
    _commit(other, "b")
    _g(other, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    c = _commit(other, "c")
    _g(other, "push", "-q", "origin", "main")
    return {"person": person, "other": other, "remote": remote, "url": url, "a": a, "c": c, "tmp": tmp_path}


def _head(repo) -> str:
    return _g(repo, "rev-parse", "HEAD")


def test_a_clean_lagging_checkout_dispatches_the_remotes_branch(lagging, tmp_path, monkeypatch):
    from core import task_spec
    import core.project_registry as pr
    ws = tmp_path / "ws"
    d = ws / "Projects" / "Lib"
    d.mkdir(parents=True)
    monkeypatch.setattr(pr, "get_swarmws", lambda: ws)
    (d / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "lib", "kind": "external", "clone": lagging["url"], "worktree": str(lagging["person"]),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                              "auto_send": "manual-push"}}]}))
    _g(lagging["person"], "fetch", "-q", "origin")          # origin/main at C, main at A
    row = task_spec._brain_repos(d, "code-change", ["lib"])[0]
    assert (row["sha"], row["ref"], row.get("from_remote"), row["checkout"]) == \
        (None, "main", True, str(lagging["person"]))
    assert _head(lagging["person"]) == lagging["a"]
    mine = _commit(lagging["person"], "mine")                # a commit of its own: its HEAD goes
    row = task_spec._brain_repos(d, "code-change", ["lib"])[0]
    assert row["sha"] == mine and not row.get("from_remote")
    _g(lagging["person"], "reset", "-q", "--hard", lagging["a"])
    (lagging["person"] / "a").write_text("edited")           # uncommitted: its HEAD goes, as before
    row = task_spec._brain_repos(d, "code-change", ["lib"])[0]
    assert row["sha"] == lagging["a"] and row["dirty"] == 1 and not row.get("from_remote")


def test_a_run_worktree_starts_at_the_upstream_tip_and_lands_by_fast_forwarding(lagging, tmp_path, monkeypatch):
    from core import run_worktree as rw
    from core.run_protocol import facts
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wt"))
    person = lagging["person"]
    entry = rw.create("run_abc", "lib", person)
    wt = rw.wt_path("run_abc", "lib")
    assert entry["base"] == lagging["c"] == _head(wt) and entry["start"]["from"] == "upstream"
    assert _head(person) == lagging["a"] and not (person / "c").exists()       # not moved
    assert facts.resolve_base(wt, person, "refs/heads/main") == lagging["c"]      # its change only
    assert rw.sync("run_abc", entry, person)["status"] == "noop"
    (wt / "c").write_text("the run's change")
    landed = rw.land("run_abc", entry, person, "the change", rw.change_tree(wt, "run_abc"))
    assert _g(person, "rev-parse", "HEAD^") == lagging["c"] and _head(person) == landed["sha"]
    assert landed["files"] == ["c"] and (person / "c").read_text() == "the run's change"
    assert _g(person, "rev-list", "--count", "--merges", "HEAD") == "1"       # the upstream's merge kept


def test_a_checkout_with_its_own_commits_or_a_failed_fetch_starts_at_head(lagging, tmp_path, monkeypatch):
    from core import run_worktree as rw
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wt"))
    person = lagging["person"]
    _g(person, "remote", "set-url", "origin", str(tmp_path / "no-such-remote.git"))
    e = rw.create("run_one", "lib", person)
    assert e["base"] == lagging["a"] and e["start"]["from"] == "head" and "fetch" in e["start"]["why"]
    _g(person, "remote", "set-url", "origin", lagging["url"])
    mine = _commit(person, "mine")
    e = rw.create("run_two", "lib", person)
    assert e["base"] == mine and "commits its upstream lacks" in e["start"]["why"]


@pytest.mark.parametrize("op", ["merge", "cherry-pick", "rebase", "bisect"])
def test_a_checkout_in_an_operation_is_left_at_head(lagging, op, monkeypatch):
    from core import upstream_start
    person = lagging["person"]
    fetched: list = []
    monkeypatch.setattr(upstream_start, "fetch", lambda *a, **k: fetched.append(a) or True)
    _g(person, "checkout", "-q", "-b", "topic")
    (person / "a").write_text("topic")
    _g(person, "commit", "-qam", "topic")
    _g(person, "checkout", "-q", "main")
    (person / "a").write_text("main")
    _g(person, "commit", "-qam", "main side")
    head = _head(person)
    if op == "bisect":
        _g(person, "bisect", "start")
    else:
        args = {"merge": ["merge", "topic"], "cherry-pick": ["cherry-pick", "topic"],
                "rebase": ["rebase", "topic"]}[op]
        assert subprocess.run(["git", "-C", str(person), *args], capture_output=True).returncode != 0
    got = upstream_start.start_point(person)
    # a rebase that stopped has HEAD detached: not on a branch, which refuses as well
    assert got["from"] == "head" and fetched == []
    assert ("not on a branch" if op == "rebase" else "middle of") in got["why"]
    assert got["sha"] == _head(person) and (op == "rebase" or got["sha"] == head)


def test_a_session_worktree_starts_at_the_upstream_tip_and_lands_without_a_rebase(lagging, tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sw"))
    monkeypatch.setattr(sw, "_build_dirs", lambda path: None)
    person = lagging["person"]
    out = sw.create(str(person), "fix")
    wt = Path(out["path"])
    assert _head(wt) == lagging["c"] and out["start"]["from"] == "upstream"
    assert _head(person) == lagging["a"]                                   # not moved
    _commit(wt, "fix")
    tip = _head(wt)
    got = sw.land(str(wt))
    # onto is what the branch's own commits sit on, so the card counts only the fix, not
    # the upstream's commits the fast-forward brought along
    assert got["landed"] is True and _head(person) == tip and got["onto"] == lagging["c"]
    assert _g(person, "rev-list", "--count", "--merges", "HEAD") == "1"   # no rebase flattened it


def test_a_session_worktree_from_the_upstream_onto_a_diverged_main_is_refused(lagging, tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sw"))
    monkeypatch.setattr(sw, "_build_dirs", lambda path: None)
    person = lagging["person"]
    wt = Path(sw.create(str(person), "fix")["path"])
    _commit(wt, "fix")
    mine = _commit(person, "mine")                                         # main diverged meanwhile
    with pytest.raises(sw.Refused, match="commits its upstream lacks"):
        sw.land(str(wt))
    assert _head(person) == mine


def test_a_main_reset_behind_a_run_that_started_at_its_own_head_is_not_moved_back(lagging, tmp_path, monkeypatch):
    """Only a base the upstream has is fast-forwarded to: a run that started at a commit of
    main's own, which the person then reset away, is refused as before, not landed onto
    the dropped commit."""
    from core import run_worktree as rw
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wt"))
    person = lagging["person"]
    _g(person, "fetch", "-q", "origin")
    _g(person, "merge", "-q", "--ff-only", "origin/main")
    dropped = _commit(person, "dropped")                              # a commit of main's own
    entry = rw.create("run_reset", "lib", person)
    assert entry["base"] == dropped and entry["start"]["from"] == "head"
    wt = rw.wt_path("run_reset", "lib")
    _g(person, "reset", "-q", "--hard", "HEAD~1")                      # the person drops it
    with pytest.raises(rw.WorktreeError, match="was it rewritten"):
        rw.sync("run_reset", entry, person)
    (wt / "c").write_text("the run's change")
    with pytest.raises(rw.WorktreeError) as e:
        rw.land("run_reset", entry, person, "the change", rw.change_tree(wt, "run_reset"))
    assert e.value.code == "needs_resync" and _head(person) == lagging["c"]


def test_on_a_hive_work_starts_where_the_order_put_it(lagging, monkeypatch):
    from core import upstream_start
    fetched: list = []
    monkeypatch.setattr(upstream_start, "fetch", lambda *a, **k: fetched.append(a) or True)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    got = upstream_start.start_point(lagging["person"])
    assert (got["sha"], got["from"], fetched) == (lagging["a"], "head", [])


def _tar(members) -> bytes:
    """A tar.gz of (TarInfo, bytes) members, as a hostile Host could send it."""
    import gzip
    import io
    import tarfile
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for info, body in members:
                tar.addfile(info, io.BytesIO(body) if body is not None else None)
    return buf.getvalue()


def _member(name, body=b"x", kind=None, target=""):
    import tarfile
    info = tarfile.TarInfo(name)
    info.size = len(body) if kind is None else 0
    info.mode = 0o755
    if kind is not None:
        info.type, info.linkname = kind, target
    return info, (body if kind is None else None)


@pytest.mark.parametrize("members", [
    [_member("bin/ws", kind=b"2", target="/etc/passwd")],                     # a symlink
    [_member("bin/ws", kind=b"1", target="code-host-profiles/a.yaml")],       # a hard link
    [_member("../x")], [_member("bin/../../x")], [_member("/abs/x")],
    [_member("bin/ws"), _member("bin/ws")],                                    # twice
    [_member("code-host-profiles/sub/a.yaml")], [_member("code-host-profiles/a.sh")],
    "too many",
    [_member(".swarmai-toolkit.json")],                                        # the marker
])
def test_a_hostile_package_is_refused_and_nothing_is_written(members, tmp_path, monkeypatch):
    from core import toolkit_sync as ts
    if members == "too many":
        members = [_member(f"bin/p{i}") for i in range(ts.MAX_MEMBERS + 1)]
    data = _tar(members)
    files = {m[0].name: (m[1] or b"", 0o755) for m in members if m[1] is not None}
    with pytest.raises(ts.ToolkitError, match="not accepted|too many files"):
        ts.unpack(data, ts.digest(files))
    assert not (_data() / ts.VERSIONS).exists() and not (_data() / "internal").exists()


def test_a_package_that_is_not_its_digest_or_too_large_is_refused():
    import gzip
    from core import toolkit_sync as ts
    good = {"bin/ws": (b"#!/bin/sh\n", 0o755)}
    with pytest.raises(ts.ToolkitError, match="does not match its digest"):
        ts.unpack(ts.pack(good), "0" * 64)
    with pytest.raises(ts.ToolkitError, match="names no digest"):
        ts.unpack(ts.pack(good), "not-a-digest")
    bomb = gzip.compress(b"\0" * (ts.MAX_UNPACKED_BYTES + ts.MAX_MEMBERS * 1536 + 2 * 1024 * 1024), mtime=0)
    with pytest.raises(ts.ToolkitError) as e:
        ts.unpack(bomb, ts.digest(good))
    assert e.value.status == 413


def test_the_toolkit_routes_are_the_hosts_and_answer_only_on_a_hive(monkeypatch):
    from fastapi import HTTPException
    from core import swarm_out_ops
    from core.swarm_out_ops import HOST
    from routers import hive_brains
    for method in ("PUT", "GET"):
        op = swarm_out_ops.match(method, "/api/hive/toolkit")
        assert op is not None and set(op.callers) == {HOST}
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_brains.toolkit_state())
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:                 # refused before the body is read
        asyncio.run(hive_brains.put_toolkit(None))
    assert e.value.status_code == 404
