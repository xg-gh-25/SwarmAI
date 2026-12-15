"""Where a Hive's work orders really live (design
docs/design/2026-12-14-build-workspace-on-ssh-hives.md §6).

A Hive's workspace lies in its app data dir, a hidden folder, and some tools skip every
file of a repository whose real path has a hidden folder on it. So with the hive-work root
in effect (core/worktree_base ``hive_root``), ``Hive/work/<work_id>`` is a link to
``<worktree base>/hive-work/<work_id>``, and the name the Host and the Hive exchange stays
``Hive/work/<work_id>/repos/<name>``.

Real git, a real work order (core/hive_workspace ``prepare``, test_hive_workspace's
fixtures), real bash, the app data dir and the workspace inside a hidden folder. One
question per test:
- is a new order's clone, checks dir and base clone at a real path with no hidden folder,
  under its wire name?
- does the hive-work pointer switch only on a Hive, and wait while an order lives in it?
- with no root in effect (none, or one refused or behind a link), is the order made in
  the workspace as before?
- is the root among the agent's directories?
- do the readers accept a new-layout clone, by its wire name and by its real path?
- is a re-pointed link (or a link below it) never followed, by readers or by release?
- do release and the records sweep remove the link and the physical directory?
- does an order made before the root existed keep working, checks and release included?
- do task_checks' lines, checks and base re-run run at real paths with no hidden folder?
- does the build workspace provider get the clone's real path, its build dir checked
  against it?
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import time
from pathlib import Path

import pytest

from core import build_workspace as bw, hive_bundle, hive_workspace as hw, task_repos, worktree_base as wb
from scripts import task_checks
from tests.test_hive_workspace import URL, W1, W2, _commit, _facts, _g, _repo, _ship, world  # noqa: F401

W3 = "so_" + "c" * 12
SID = "sess-12345678"


@pytest.fixture
def hidden(world, monkeypatch):  # noqa: F811 — the imported fixture
    """test_hive_workspace's world on a Hive whose app data dir (and so its workspace) is
    a hidden folder, with a worktree base of its own that is not."""
    tmp = world["remote"].parent
    data = tmp / ".appdata"
    ws = data / "SwarmWS"
    ws.mkdir(parents=True)
    base = tmp / "base"
    base.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.delenv("SWARM_WORKTREE_ROOT", raising=False)
    monkeypatch.delenv("SWARM_SESSION_WORKTREE_ROOT", raising=False)
    monkeypatch.setattr(task_checks, "_workspace", lambda: ws)
    world.update(ws=ws, data=data, base=base, tmp=tmp)
    return world


def _switch(w) -> Path:
    """The daemon start that puts the hive-work root under the base; that root."""
    wb.switch_at_start(str(w["base"]))
    return w["base"] / wb.HIVE_DIR


def _hidden(w, path) -> list[str]:
    """The hidden folders on *path*'s real path below the test's own directory."""
    real = Path(os.path.realpath(str(path)))
    return [p for p in real.relative_to(os.path.realpath(str(w["tmp"]))).parts if p.startswith(".")]


def _no_checks() -> dict:
    return {"setup": [], "validations": []}


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_a_new_order_lives_under_the_hive_work_root_with_no_hidden_folder(hidden, monkeypatch):
    root = _switch(hidden)
    ws = hidden["ws"]
    assert _hidden(hidden, ws) == [".appdata"]                  # the workspace is hidden here
    sha = _ship(hidden)
    order = hw.prepare(ws, W1, [_repo(sha)], _no_checks())
    rel = order["repos"][0]["dir"]
    # the wire name is the one it always was
    assert rel == f"Hive/work/{W1}/repos/lib" == hw.load(ws, W1)["repos"][0]["dir"]
    assert task_repos._WORK_DIR_RE.fullmatch(rel)
    assert task_repos.parse(hw.task_repos_of(order))[0]["dir"] == rel
    assert order["outputs"] == f"Outputs/{W1}" and (ws / "Outputs" / W1).is_dir()
    # where it was made is the Hive's own record, not part of the reply to the Host
    assert "home" not in order and hw.load(ws, W1)["home"] == str(root / W1)
    # behind one link, to the order's directory in the root
    link = ws / "Hive" / "work" / W1
    assert link.is_symlink() and os.readlink(link) == str(root / W1)
    clone = ws / rel
    assert os.path.realpath(clone) == str(root / W1 / "repos" / "lib")
    assert _g(clone, "rev-parse", "HEAD") == sha
    assert _g(clone, "symbolic-ref", "--short", "HEAD") == f"hive/{W1}"
    # the checks dir, and a base clone made in it, are there too
    cdir = task_checks._checks_dir(ws, W1)
    target = cdir / "base-x" / "lib"
    target.parent.mkdir()
    hw.base_clone(ws, hw.load(ws, W1), "lib", target)
    for p in (clone, cdir, target):
        assert _hidden(hidden, p) == [], p
    # a root on another file system (the staging dir's rename fails with EXDEV): the clone
    # is copied there, links kept, and the staging copy goes
    import errno
    real_rename = os.rename

    def cross_device(src, dst, *a, **k):
        if Path(str(dst)).parent == root / W2 / "repos":
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_rename(src, dst, *a, **k)
    monkeypatch.setattr(os, "rename", cross_device)
    hw.prepare(ws, W2, [_repo(sha)])
    monkeypatch.setattr(os, "rename", real_rename)
    copied = root / W2 / "repos" / "lib"
    assert copied.is_dir() and not copied.is_symlink() and _g(copied, "rev-parse", "HEAD") == sha
    assert not (hw._state() / "staging" / W2 / "lib").exists()


# ── 2 ────────────────────────────────────────────────────────────────────────
def test_the_hive_work_pointer_switches_on_a_hive_only_and_waits_while_orders_live(hidden, monkeypatch):
    base = hidden["base"]
    monkeypatch.setenv("SWARMAI_MODE", "desktop")                # off a Hive
    wb.switch_at_start(str(base))
    assert wb.run_root() == base / wb.RUN_DIR                    # the other roots did switch
    assert wb.hive_root() is None and not (base / wb.HIVE_DIR).exists()
    assert not wb.pointer_file(wb.HIVE_DIR).exists()
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    wb.switch_at_start(str(base))
    root = base / wb.HIVE_DIR
    assert wb.hive_root() == root and (root / wb.ROOT_MARKER).is_file()
    assert wb.pointer_file(wb.HIVE_DIR).read_text().strip() == str(base)
    # an order lives in the root: a new base waits for it, the other roots do not
    (root / W1).mkdir()
    other = hidden["tmp"] / "other"
    other.mkdir()
    st = wb.switch_at_start(str(other))
    assert wb.hive_root() == root
    assert wb.run_root() == other / wb.RUN_DIR
    assert str(root / W1) in st["pending"] and st["active"] is False
    (root / W1).rmdir()
    st = wb.switch_at_start(str(other))
    assert wb.hive_root() == other / wb.HIVE_DIR and st["active"] is True


# ── 3 ────────────────────────────────────────────────────────────────────────
def test_without_a_hive_work_root_an_order_is_made_in_the_workspace(hidden):
    ws = hidden["ws"]
    sha = _ship(hidden)
    hw.prepare(ws, W1, [_repo(sha)])                             # no pointer yet
    d = ws / "Hive" / "work" / W1
    assert d.is_dir() and not d.is_symlink()
    assert not (hidden["data"] / wb.HIVE_DIR).exists()           # never the app data dir's
    # a pointer naming a base it refuses (in a hidden folder): the workspace again
    bad = hidden["tmp"] / ".hiddenbase"
    (bad / wb.HIVE_DIR).mkdir(parents=True)
    wb.pointer_file(wb.HIVE_DIR).write_text(f"{bad}\n")
    assert wb.hive_root() is None
    hw.prepare(ws, W2, [_repo(sha)])
    d2 = ws / "Hive" / "work" / W2
    assert d2.is_dir() and not d2.is_symlink() and not any((bad / wb.HIVE_DIR).iterdir())
    # a pointer naming a base reached through a link: the workspace again
    _switch(hidden)
    via = hidden["tmp"] / "via"
    via.symlink_to(hidden["base"])
    wb.pointer_file(wb.HIVE_DIR).write_text(f"{via}\n")
    assert wb.hive_root() is None
    hw.prepare(ws, W3, [_repo(sha)])
    d3 = ws / "Hive" / "work" / W3
    assert d3.is_dir() and not d3.is_symlink() and not (hidden["base"] / wb.HIVE_DIR / W3).exists()


# ── 4 ────────────────────────────────────────────────────────────────────────
def test_the_hive_work_root_is_in_the_agents_allowed_directories(hidden):
    from core import prompt_builder
    root = _switch(hidden)
    assert str(root) in prompt_builder.worktree_roots()
    assert str(root) in prompt_builder.additional_dirs({})
    assert str(root) in prompt_builder.owner_allowed_directories(str(hidden["ws"]), {})


# ── 5 ────────────────────────────────────────────────────────────────────────
def test_readers_accept_a_new_layout_clone(hidden, monkeypatch):
    root = _switch(hidden)
    ws = hidden["ws"]
    sha = _ship(hidden)
    order = hw.prepare(ws, W1, [{**_repo(sha), "contract": {"k": "v"}}], _no_checks())
    rel = order["repos"][0]["dir"]
    clone, real = ws / rel, root / W1 / "repos" / "lib"
    for given in (clone, real):                                  # by its wire name and its real path
        assert hw.wire_rel(ws, given) == rel
        assert hw.order_for_repo(ws, given) == W1
        assert hw.contract_of_clone(ws, given) == {"k": "v"}
    assert hw.work_path(ws, rel) == real
    assert hw.wire_rel(ws, "bad\x00path") is None and hw.order_for_repo(ws, "bad\x00path") is None
    assert hw.latest_worktree(ws, URL) == rel
    # the turn end's facts and bundle
    x = _commit(clone, "x")
    facts = _facts(hidden, monkeypatch, order)
    assert (facts[0]["present"], facts[0]["error"], facts[0]["commits"]) == (True, None, [x])
    made = hive_bundle.make(ws, SID, facts[0])
    assert made and "error" not in made and Path(made["tmp"]).is_file()
    # the session's environment file and the check record
    env = hw.task_session_env(ws, None, W1)
    stub = Path(env[hw.CLAUDE_ENV_FILE])
    assert stub.is_file() and _hidden(hidden, stub) == []
    (hw.checks_dir(ws, W1) / hw.CHECKS_FILE).write_text('{"id": "a", "exit": 0}\n')
    assert hw.checks_record(ws, W1) == [{"id": "a", "exit": 0}]
    # code intelligence: the newest order's clone is the binding's repository
    proj = ws / "Projects" / "P"
    proj.mkdir(parents=True)
    (proj / "bindings.yaml").write_text(
        f"bindings:\n  - repo: lib\n    kind: external\n    clone: {URL}\n"
        "    delivery_contract:\n      remote_kind: self-hosted-main\n      build_system: local-script\n"
        "      branch: main\n      review_path: none\n      auto_send: manual-push\n")
    monkeypatch.setattr("config.get_swarmws", lambda: ws)
    from core.code_intel.local_roots import hive_task_clones
    assert hive_task_clones(proj) == [("lib", real)]
    # the worktree gate: a run made on the clone has the clone's real path as its main
    # checkout, and a write named through the link is judged as one there
    from core import worktree_write_gate as gate
    wt = hidden["base"] / "wt-lib"
    _g(real, "worktree", "add", "-q", "-b", "run/x", str(wt))
    own = gate._Own("run_x", [("lib", str(wt))])
    assert own.mains == {"lib": str(real)}
    assert own.main_hit(gate._real(str(clone / "a.py"), str(ws))) == ("lib", str(wt / "a.py"))


# ── 6 ────────────────────────────────────────────────────────────────────────
def test_a_repointed_link_is_never_followed(hidden, monkeypatch):
    root = _switch(hidden)
    ws = hidden["ws"]
    sha = _ship(hidden)
    order = hw.prepare(ws, W1, [{**_repo(sha), "contract": {"k": "v"}}], _no_checks())
    rel = order["repos"][0]["dir"]
    other = hidden["tmp"] / "other"
    shutil.copytree(root / W1, other, symlinks=True)            # a whole copy, clone and all
    (other / "checks").mkdir(exist_ok=True)
    (other / "checks" / hw.CHECKS_FILE).write_text('{"id": "a", "exit": 0}\n')
    keep = other / "keep"
    keep.write_text("the person's")
    link = ws / "Hive" / "work" / W1
    link.unlink()
    link.symlink_to(other)
    assert hw.order_dir(ws, W1) is None and hw.work_path(ws, rel) is None
    for given in (ws / rel, other / "repos" / "lib"):
        assert hw.wire_rel(ws, given) is None
        assert hw.order_for_repo(ws, given) is None and hw.contract_of_clone(ws, given) is None
    assert hw.checks_record(ws, W1) == [] and hw.task_session_env(ws, None, W1) == {}
    assert hw.latest_worktree(ws, URL) is None
    with pytest.raises(hw.WorkError):
        hw.base_clone(ws, hw.load(ws, W1), "lib", hidden["tmp"] / "b")
    with pytest.raises(SystemExit):
        task_checks.main(["run", W1])
    facts = _facts(hidden, monkeypatch, order)
    assert facts[0]["error"] == task_repos.ERR_OUTSIDE
    assert hive_bundle.make(ws, SID, {**facts[0], "error": None, "commits_total": 1,
                                      "base": sha, "head": sha}) is None
    # nor one to a directory shaped like the Hive's own (in a SwarmAI root) that is not
    # where the order was made
    twin = hidden["tmp"] / "twin"
    wb.switch_at_start(str(hidden["base"]))
    (twin / wb.HIVE_DIR).mkdir(parents=True)
    (twin / wb.HIVE_DIR / wb.ROOT_MARKER).touch()
    shutil.copytree(root / W1, twin / wb.HIVE_DIR / W1, symlinks=True)
    link.unlink()
    link.symlink_to(twin / wb.HIVE_DIR / W1)
    assert hw.order_dir(ws, W1) is None and hw.wire_rel(ws, twin / wb.HIVE_DIR / W1 / "repos" / "lib") is None
    # and the order's record rewritten to name it too: not in a root SwarmAI made (no
    # marker), or under a base the rules refuse (a hidden folder): still no order directory
    rec = hw.load(ws, W1)
    for fake, marker in ((hidden["tmp"] / "nomark", False), (hidden["tmp"] / ".hid", True)):
        (fake / wb.HIVE_DIR).mkdir(parents=True)
        if marker:
            (fake / wb.HIVE_DIR / wb.ROOT_MARKER).touch()
        shutil.copytree(root / W1, fake / wb.HIVE_DIR / W1, symlinks=True)
        hw._write_order({**rec, "home": str(fake / wb.HIVE_DIR / W1)})
        link.unlink()
        link.symlink_to(fake / wb.HIVE_DIR / W1)
        assert hw.order_dir(ws, W1) is None, fake
    hw._write_order(rec)
    # the record rewritten to name any other directory: release never removes it
    victim = hidden["tmp"] / "victim" / "data"
    victim.mkdir(parents=True)
    (victim / "f").write_text("the person's")
    hw._write_order({**rec, "home": str(victim)})
    assert hw.release(ws, W1, lambda sid: False)
    assert (victim / "f").read_text() == "the person's"
    hw.prepare(ws, W1, [{**_repo(sha), "contract": {"k": "v"}}], _no_checks())
    # a link below the order's own: not followed either
    link.unlink()
    link.symlink_to(root / W1)
    assert hw.work_path(ws, rel) == root / W1 / "repos" / "lib"
    shutil.rmtree(root / W1 / "repos" / "lib")
    (root / W1 / "repos" / "lib").symlink_to(other / "repos" / "lib")
    assert hw.work_path(ws, rel) is None and hw.order_for_repo(ws, other / "repos" / "lib") is None
    # release unlinks, never follows: the other directory is untouched
    link.unlink()
    link.symlink_to(other)
    assert hw.release(ws, W1, lambda sid: False)
    assert not os.path.lexists(link) and not os.path.lexists(root / W1)
    assert keep.read_text() == "the person's" and (other / "repos" / "lib" / ".git").exists()


# ── 7 ────────────────────────────────────────────────────────────────────────
def _age(ws: Path, root: Path, wid: str, at: float, clone_too: bool) -> None:
    """Make order *wid* look last changed at *at* (core/hive_workspace ``_last_change``)."""
    order = hw.load(ws, wid)
    order["prepared_at"] = at
    hw._write_order(order)
    out = ws / "Outputs" / wid
    paths = [out, *out.iterdir()]
    if clone_too:
        g = root / wid / "repos" / "lib" / ".git"
        paths += [g / "HEAD", g / "index", g / "logs" / "HEAD"]
    for p in paths:
        os.utime(p, (at, at), follow_symlinks=False)


def test_release_and_the_sweep_remove_the_link_and_the_physical_order(hidden, monkeypatch):
    root = _switch(hidden)
    ws = hidden["ws"]
    sha = _ship(hidden)
    for w in (W1, W2):
        hw.prepare(ws, w, [_repo(sha)])
    assert hw.release(ws, W1, lambda sid: False)
    assert not os.path.lexists(ws / "Hive" / "work" / W1) and not os.path.lexists(root / W1)
    assert not (ws / "Outputs" / W1).exists() and hw.load(ws, W1) is None
    assert (root / W2 / "repos" / "lib" / ".git").is_dir()       # the other order is untouched
    # the records sweep: an order worked on in its clone (read through the link) stays
    import routers.hive_brains as hb
    monkeypatch.setattr(hb, "session_busy", lambda sid: False)
    from jobs.handlers.records_sweep import run_records_sweep
    old = time.time() - (hw.RETENTION_DAYS + 1) * 86400
    _age(ws, root, W2, old, clone_too=False)
    assert run_records_sweep()["work_released"] == 0 and hw.load(ws, W2) is not None
    _age(ws, root, W2, old, clone_too=True)
    assert run_records_sweep()["work_released"] == 1
    assert not os.path.lexists(ws / "Hive" / "work" / W2) and not os.path.lexists(root / W2)
    # a directory no order names (a prepare stopped before it wrote the order)
    orphan, fresh = root / W3, root / ("so_" + "d" * 12)
    (orphan / "repos").mkdir(parents=True)
    fresh.mkdir()
    for p in (orphan / "repos", orphan):
        os.utime(p, (old, old))
    with monkeypatch.context() as m:                          # one it cannot remove is not counted
        m.setattr(hw, "_rm_tree", lambda root_, rel: None)
        assert hw.sweep(ws, lambda sid: False) == 0 and orphan.is_dir()
    for p in (orphan / "repos", orphan):
        os.utime(p, (old, old))
    assert hw.sweep(ws, lambda sid: False) == 1
    assert not orphan.exists() and fresh.is_dir()
    # a link left to nothing (a stop between the two removals): the next release removes it
    hw.prepare(ws, W1, [_repo(sha)])
    shutil.rmtree(root / W1)
    assert hw.release(ws, W1, lambda sid: False)
    assert not os.path.lexists(ws / "Hive" / "work" / W1)
    # and only the physical directory left (the order file and the link gone): released too
    (root / W3 / "repos").mkdir(parents=True)
    assert hw.release(ws, W3, lambda sid: False) and not os.path.lexists(root / W3)
    # an entry of the root that is a link (the agent swapped the order's directory): the
    # link goes, what it names stays, and the sweep counts it once
    keep = hidden["tmp"] / "keep"
    keep.mkdir()
    (keep / "f").write_text("the person's")
    hw.prepare(ws, W1, [_repo(sha)])
    shutil.rmtree(root / W1)
    (root / W1).symlink_to(keep)
    assert hw.release(ws, W1, lambda sid: False)
    assert not os.path.lexists(root / W1) and (keep / "f").read_text() == "the person's"
    (root / W3).symlink_to(keep)
    os.utime(root / W3, (old, old), follow_symlinks=False)
    assert hw.sweep(ws, lambda sid: False) == 1 and not os.path.lexists(root / W3)
    assert hw.sweep(ws, lambda sid: False) == 0 and (keep / "f").is_file()


# ── 8 ────────────────────────────────────────────────────────────────────────
def test_an_old_layout_order_still_loads_checks_and_releases(hidden, monkeypatch):
    ws = hidden["ws"]
    sha = _ship(hidden)
    order = hw.prepare(ws, W1, [{**_repo(sha), "contract": {"k": "v"}}], {
        "setup": [{"command": "true", "repo": "lib", "cwd": ""}],
        "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""},
                        {"id": "bad", "command": "exit 3", "repo": "lib", "cwd": ""}]})
    root = _switch(hidden)                     # the upgrade: the root in effect, the order made
    assert wb.hive_root() == root
    d = ws / "Hive" / "work" / W1
    clone = ws / order["repos"][0]["dir"]
    assert d.is_dir() and not d.is_symlink()
    assert hw.load(ws, W1)["repos"] == order["repos"]
    assert hw.order_for_repo(ws, clone) == W1 and hw.contract_of_clone(ws, clone) == {"k": "v"}
    assert task_checks.main(["setup", W1]) == 0
    assert task_checks.main(["run", W1]) == 1
    ended = {x["id"]: (x["exit"], x.get("base_exit")) for x in hw.checks_record(ws, W1) if "exit" in x}
    assert ended == {"ok": (0, None), "bad": (3, 3)}
    x = _commit(clone, "x")
    facts = _facts(hidden, monkeypatch, order)
    assert facts[0]["error"] is None and facts[0]["commits"] == [x]
    assert Path(hive_bundle.make(ws, SID, facts[0])["tmp"]).is_file()
    # a new order is made in the root beside it
    hw.prepare(ws, W2, [_repo(sha)])
    assert (ws / "Hive" / "work" / W2).is_symlink()
    assert hw.release(ws, W1, lambda sid: False) and not d.exists() and not (ws / "Outputs" / W1).exists()
    assert (ws / "Hive" / "work" / W2).is_symlink() and (root / W2 / "repos" / "lib").is_dir()


# ── 9 ────────────────────────────────────────────────────────────────────────
def test_task_checks_run_on_a_new_layout_order_with_its_base_clone_outside_hidden_folders(hidden):
    root = _switch(hidden)
    ws = hidden["ws"]
    (hidden["host"] / "sub").mkdir()
    _commit(hidden["host"], "sub/x")                           # a directory a check can run in
    sha = _ship(hidden)
    seen = hidden["tmp"] / "cwds"
    line = f"pwd -P >> {shlex.quote(str(seen))}"
    hw.prepare(ws, W1, [_repo(sha)], {
        "setup": [{"command": line + "; touch made-by-setup", "repo": "lib", "cwd": ""}],
        "validations": [{"id": "bad", "command": line + "; exit 3", "repo": "lib", "cwd": ""},
                        {"id": "ok", "command": "true", "repo": "lib", "cwd": ""},
                        {"id": "in-sub", "command": "true", "repo": "lib", "cwd": "sub"}]})
    assert task_checks.main(["setup", W1]) == 0
    assert seen.read_text().splitlines() == [str(root / W1 / "repos" / "lib")]
    cdir = hw.checks_dir(ws, W1)
    # what setup made in the clone is known, so setup --again can clean it
    assert json.loads((cdir / task_checks.STATE_FILE).read_text())["made"] == {"lib": ["made-by-setup"]}
    # a pass on the same code is reused; a directory the change does not touch is not run
    assert task_checks.main(["run", W1, "ok"]) == 0
    assert task_checks.main(["run", W1, "ok"]) == 0
    assert "reused_from" in [x for x in hw.checks_record(ws, W1) if x.get("id") == "ok"][-1]
    assert task_checks.main(["run", W1, "in-sub"]) == 0
    assert "not_affected" in [x for x in hw.checks_record(ws, W1) if x.get("id") == "in-sub"][-1]
    # --run: a pipeline run's worktree of the order's clone
    from core import run_worktree
    from core.swarm_out import pipeline_run_ids
    rid = sorted(pipeline_run_ids(W1))[0]
    wt = run_worktree.wt_path(rid, "lib")
    wt.parent.mkdir(parents=True)
    _g(root / W1 / "repos" / "lib", "worktree", "add", "-q", "--detach", str(wt))
    assert task_checks.main(["run", W1, "ok", "--run", rid]) == 0
    assert [x for x in hw.checks_record(ws, W1) if x.get("id") == "ok"][-1]["run_id"] == rid
    seen.write_text("")
    assert task_checks.main(["run", W1, "bad"]) == 1
    rows = seen.read_text().splitlines()
    # the check, then on the base its setup and the check
    assert len(rows) == 3 and all(_hidden(hidden, r) == [] for r in rows), rows
    assert rows[0] == str(root / W1 / "repos" / "lib")
    base = Path(rows[2])
    assert rows[1] == rows[2] and base.name == "lib" and base.parent.parent == root / W1 / "checks"
    last = [x for x in hw.checks_record(ws, W1) if x.get("id") == "bad"][-1]
    assert (last["exit"], last["base_exit"]) == (3, 3)
    assert last["log"].startswith(f"Hive/work/{W1}/checks/") and (ws / last["log"]).is_file()
    assert not base.exists()                                  # the base clones went with the call


# ── 10 ───────────────────────────────────────────────────────────────────────
def test_the_provider_gets_the_clones_real_path_and_its_build_dir_is_checked_against_it(hidden, monkeypatch):
    from tests.test_build_workspace_ssh_hives import CONTRACT, URLF, _data, calls, install_toolkit
    with open(hidden["gitconfig"], "a", encoding="utf-8") as f:
        f.write(f'[url "{hidden["remote"]}"]\n\tinsteadOf = {URLF}\n')
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    provider = hidden["tmp"] / "provider"
    install_toolkit(_data() / "internal", provider)
    root = _switch(hidden)
    ws = hidden["ws"]
    hw.prepare(ws, W1, [{**_repo(hidden["a"], url=URLF), "contract": CONTRACT}],
               {"setup": [], "validations": [{"id": "bad", "command": "exit 3", "repo": "lib", "cwd": ""}]})
    assert task_checks.main(["setup", W1]) == 0
    real = root / W1 / "repos" / "lib"
    got = calls(provider)
    assert len(got) == 1
    assert got[0]["stdin"]["repos"] == [{"name": "lib", "worktree": str(real), "contract": CONTRACT}]
    # the base clones of a failed check: their real path too, inside the order's directory
    assert task_checks.main(["run", W1, "bad"]) == 1
    base = calls(provider)[-1]["stdin"]
    assert base["owner"].startswith(f"t-{W1}-b")
    where = Path(base["repos"][0]["worktree"])
    assert os.path.realpath(where) == str(where) and _hidden(hidden, where) == []
    assert where.name == "lib" and where.parent.parent == root / W1 / "checks"
    last = [x for x in hw.checks_record(ws, W1) if x.get("id") == "bad"][-1]
    assert last.get("base_exit") == 3, last
    result = hw.checks_dir(ws, W1) / bw.RESULT_FILE
    bd = json.loads(result.read_text())["repos"]["lib"]["build_dir"]
    assert os.path.realpath(bd) == str(real) and _hidden(hidden, bd) == []
    by_wire = ws / hw.repo_rel(W1, "lib")
    assert bw.read_build_dirs(result, {"lib": by_wire}) == {"lib": {"build_dir": bd}}
    assert bw.valid_build_dir(bd, by_wire) and bw.valid_build_dir(bd, real)
    # a link to another directory (the hidden workspace's own copy of the path) is refused
    stray = hidden["tmp"] / "stray"
    stray.symlink_to(hidden["data"])
    assert not bw.valid_build_dir(str(stray), by_wire)


# ── 11 ───────────────────────────────────────────────────────────────────────
def test_an_order_keeps_its_directory_when_the_pointer_changes_while_it_lives(hidden, monkeypatch):
    """The pointer is a file a session can write: an order made under one root keeps
    being read, checked and released there when it names another root, or none."""
    root = _switch(hidden)
    ws = hidden["ws"]
    sha = _ship(hidden)
    for w in (W1, W2):
        hw.prepare(ws, w, [{**_repo(sha), "contract": {"k": "v"}}],
                   {"setup": [], "validations": [{"id": "ok", "command": "true", "repo": "lib", "cwd": ""}]})
    clone = ws / hw.repo_rel(W1, "lib")
    # another valid base, written straight into the pointer
    other = hidden["tmp"] / "other"
    (other / wb.HIVE_DIR).mkdir(parents=True)
    (other / wb.HIVE_DIR / wb.ROOT_MARKER).touch()
    wb.pointer_file(wb.HIVE_DIR).write_text(f"{other}\n")
    assert wb.hive_root() == other / wb.HIVE_DIR
    assert hw.work_path(ws, hw.repo_rel(W1, "lib")) == root / W1 / "repos" / "lib"
    assert hw.order_for_repo(ws, clone) == W1 and hw.contract_of_clone(ws, root / W1 / "repos" / "lib") == {"k": "v"}
    assert task_checks.main(["run", W1, "ok"]) == 0
    assert [x["exit"] for x in hw.checks_record(ws, W1) if "exit" in x] == [0]
    facts = _facts(hidden, monkeypatch, hw.load(ws, W1))
    assert facts[0]["present"] is True and facts[0]["error"] is None
    assert hw.release(ws, W1, lambda sid: False)
    assert not os.path.lexists(root / W1) and not os.path.lexists(ws / "Hive" / "work" / W1)
    assert hw.load(ws, W1) is None
    # a pointer it refuses (in a hidden folder): no root in effect, the order still released,
    # also once its link is gone (the order's record says where it was made)
    (ws / "Hive" / "work" / W2).unlink()
    bad = hidden["tmp"] / ".bad"
    (bad / wb.HIVE_DIR).mkdir(parents=True)
    wb.pointer_file(wb.HIVE_DIR).write_text(f"{bad}\n")
    assert wb.hive_root() is None
    assert hw.release(ws, W2, lambda sid: False)
    assert not os.path.lexists(root / W2) and hw.load(ws, W2) is None
    # a home that could not be removed keeps the order, so a later release tries again
    wb.pointer_file(wb.HIVE_DIR).write_text(f"{hidden['base']}\n")
    hw.prepare(ws, W3, [_repo(sha)])
    monkeypatch.setattr(hw, "_rm_tree", lambda root_, rel: None)
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: None)
    assert hw.release(ws, W3, lambda sid: False)
    assert (root / W3).is_dir() and hw.load(ws, W3) is not None
