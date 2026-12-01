"""A dispatched task runs only the work-order checks its change can affect
(scripts/task_checks ``_not_affected``).

Real git, a real work order (core/hive_workspace ``prepare``, the fixtures of
test_hive_workspace) whose repository has two directories, ``sub`` and ``subx``, a real
linked worktree at a pipeline run's path, real bash. Each check appends its id to a
counter file, so a test sees whether its command ran. Questions:
(1) is a check declared in ``sub`` recorded ``not_affected``, without running, when the
    change touches only other files (another directory, a sibling whose name starts the
    same, the root, an ignored file under ``sub``), with ``--run`` and on the clone;
(2) does a change under ``sub`` (committed, staged, unstaged, untracked, deleted) run it;
(3) does a check declared at the root always run;
(4) does it run when the base or the code tree cannot be read, or the directory is new;
(5) is a ``not_affected`` line never a pass to reuse, and does a failure still run on the base;
(6) does every Host reader keep ``not_affected`` as its own status, and land_blocker let it land;
(7) do the task text, TEST's next step and the TEST card say the program decides.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core import hive_workspace as hw
from core import run_worktree
from core.swarm_out import pipeline_run_id
from scripts import task_checks
from tests.test_hive_workspace import W1, _g, _repo, _ship, world  # noqa: F401 — the fixture
from tests.test_task_spec import ws  # noqa: F401 — the fixture

RUN = pipeline_run_id(W1)


@pytest.fixture
def rig(world, monkeypatch, tmp_path):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    count = tmp_path / "count"
    monkeypatch.setenv("COUNT_FILE", str(count))
    host = world["host"]
    for rel in ("sub/a.txt", "subx/b.txt"):
        (host / rel).parent.mkdir(parents=True, exist_ok=True)
        (host / rel).write_text(rel)
    _g(host, "add", "-A")
    _g(host, "commit", "-q", "-m", "two directories")
    sha = _ship(world)
    validations = [
        {"id": "in-sub", "command": 'echo in-sub >> "$COUNT_FILE"', "repo": "lib", "cwd": "sub"},
        {"id": "at-root", "command": 'echo at-root >> "$COUNT_FILE"', "repo": "lib", "cwd": ""},
        # fails once the change adds sub/bad.txt, passes on the base
        {"id": "sub-fails", "command": 'echo sub-fails >> "$COUNT_FILE"; test ! -f bad.txt',
         "repo": "lib", "cwd": "sub"},
    ]
    hw.prepare(world["ws"], W1, [_repo(sha)], {"setup": [], "validations": validations})
    clone = world["ws"] / hw.repo_rel(W1, "lib")

    def worktree() -> Path:
        path = run_worktree.wt_path(RUN, "lib")
        path.parent.mkdir(parents=True, exist_ok=True)
        _g(clone, "worktree", "add", "-q", "-b", f"run/{RUN}", str(path))
        return path

    def runs() -> list[str]:
        return count.read_text().split() if count.exists() else []

    return SimpleNamespace(ws=world["ws"], clone=clone, worktree=worktree, runs=runs, sha=sha)


def _lines(ws, cid=None):  # noqa: F811 — a workspace path here, not the fixture
    return [x for x in hw.checks_record(ws, W1) if cid is None or x.get("id") == cid]


def _set_order(r, **repo):
    order = hw.load(r.ws, W1)
    order["repos"][0].update(repo)
    hw._write_order(order)


def test_a_subdirectory_check_the_change_does_not_touch_is_not_run(rig, capsys):
    wt = rig.worktree()
    # the change: a commit in a sibling whose name starts the same, an edit at the root,
    # a new file nobody added, and an ignored file under the check's own directory
    (wt / "subx" / "b.txt").write_text("changed")
    _g(wt, "commit", "-qam", "subx")
    (wt / "a").write_text("edited")
    (wt / "new.txt").write_text("new")
    exclude = Path(_g(wt, "rev-parse", "--git-common-dir"))
    exclude = (exclude if exclude.is_absolute() else wt / exclude) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("*.log\n")
    (wt / "sub" / "build.log").write_text("ignored")
    capsys.readouterr()
    assert task_checks.main(["run", W1, "in-sub", "--run", RUN]) == 0
    assert rig.runs() == []                                         # its command did not run
    out = capsys.readouterr().out
    assert "in-sub: not affected" in out and "lib/sub" in out and "not run" in out
    line = _lines(rig.ws, "in-sub")[-1]
    assert line["not_affected"] == {"dir": "sub", "base": rig.sha}
    assert "exit" not in line and line["run_id"] == RUN and line["trees"]["lib"]
    assert len(_lines(rig.ws, "in-sub")) == 1                       # one end line, no start line
    # the order's base, when it names one, is what it compares against
    _set_order(rig, base=rig.sha)
    assert task_checks.main(["run", W1, "in-sub"]) == 0             # the clone: no change at all
    assert rig.runs() == []
    assert _lines(rig.ws, "in-sub")[-1]["not_affected"] == {"dir": "sub", "base": rig.sha}


@pytest.mark.parametrize("how", ["committed", "staged", "unstaged", "untracked", "deleted"])
def test_a_change_under_the_directory_runs_it(rig, how):
    wt = rig.worktree()
    f = wt / "sub" / ("new.txt" if how in ("staged", "untracked") else "a.txt")
    if how == "deleted":
        f.unlink()
    else:
        f.write_text("changed")
    if how == "committed":
        _g(wt, "commit", "-qam", "sub")
    elif how == "staged":
        _g(wt, "add", str(f))
    assert task_checks.main(["run", W1, "in-sub", "--run", RUN]) == 0
    assert rig.runs() == ["in-sub"]
    end = _lines(rig.ws, "in-sub")[-1]
    assert end["exit"] == 0 and "not_affected" not in end


def test_a_root_check_always_runs(rig):
    assert task_checks.main(["run", W1, "at-root"]) == 0             # no change at all
    assert task_checks.main(["run", W1]) == 0                       # every check: the root one runs
    assert rig.runs().count("at-root") == 1                         # the second call reused its pass
    assert "not_affected" not in _lines(rig.ws, "at-root")[0]
    assert all("not_affected" in x for x in _lines(rig.ws, "in-sub"))


@pytest.mark.parametrize("how", ["base_not_a_commit", "base_not_in_repo", "tree_unreadable", "new_directory"])
def test_an_unknown_base_or_tree_runs_it(rig, monkeypatch, how):
    cid = "in-sub"
    if how == "base_not_a_commit":
        _set_order(rig, base="HEAD")                # resolves in git, but names no commit
    elif how == "base_not_in_repo":
        _set_order(rig, base="0" * 40)
    elif how == "tree_unreadable":
        monkeypatch.setattr(task_checks, "_code_tree", lambda root: None)
    else:
        (rig.clone / "fresh").mkdir()
        (rig.clone / "fresh" / "f.txt").write_text("new")
        order = hw.load(rig.ws, W1)
        order["checks"]["validations"].append(
            {"id": "in-fresh", "command": 'echo in-fresh >> "$COUNT_FILE"', "repo": "lib", "cwd": "fresh"})
        hw._write_order(order)
        cid = "in-fresh"
    assert task_checks.main(["run", W1, cid]) == 0
    assert rig.runs() == [cid]
    assert "not_affected" not in _lines(rig.ws, cid)[-1]


def test_not_affected_is_never_a_reused_pass_and_a_failure_still_runs_on_the_base(rig):
    assert task_checks.main(["run", W1, "in-sub"]) == 0
    line = _lines(rig.ws, "in-sub")[-1]
    assert "not_affected" in line
    code_of = {k: line[k] for k in ("trees", "command_sha", "env_sha")}
    assert task_checks._reusable(line, line["trees"], code_of) is False
    # the change breaks a check under sub: it runs, fails, and runs once more on the base
    (rig.clone / "sub" / "bad.txt").write_text("x")
    assert task_checks.main(["run", W1, "sub-fails"]) == 1
    last = _lines(rig.ws, "sub-fails")[-1]
    assert last["exit"] == 1 and last["base_exit"] == 0
    assert rig.runs() == ["sub-fails", "sub-fails"]                # the change, then the base
    # put back as the base has it: not affected again, not run
    (rig.clone / "sub" / "bad.txt").unlink()
    assert task_checks.main(["run", W1, "sub-fails"]) == 0
    assert rig.runs() == ["sub-fails", "sub-fails"]
    assert "not_affected" in _lines(rig.ws, "sub-fails")[-1]


def test_not_affected_reads_as_its_own_status_on_every_reader(rig, monkeypatch):
    from core import swarm_out_actor, swarm_out_results
    from core.carriers import agentcore
    assert task_checks.main(["run", W1, "in-sub", "at-root"]) == 0
    raw = _lines(rig.ws)
    kept = swarm_out_results.check_lines(raw)
    assert kept[-1]["id"] == "at-root" and "not_affected" not in kept[-1]
    mine = [k for k in kept if k["id"] == "in-sub"]
    assert mine == [{"id": "in-sub", "exit": None, "started_at": mine[0]["started_at"],
                     "ended_at": mine[0]["ended_at"], "not_affected": {"dir": "sub", "base": rig.sha}}]
    assert agentcore._check_lines({"orders": [{"work_id": W1, "checks": raw}]}, W1) == kept
    # a malformed not_affected is not kept: the line reads as before it existed (unknown)
    bad = swarm_out_results.check_line({"id": "x", "not_affected": {"dir": "sub", "base": "main"}})
    assert "not_affected" not in bad
    agent = {"validations": [{"id": "in-sub", "command": "x"}, {"id": "at-root", "command": "y"}]}
    checks = swarm_out_results._checks([], agent, records=kept)
    assert checks == [{"id": "in-sub", "status": "not_affected"}, {"id": "at-root", "status": "ran"}]
    assert swarm_out_results._checks([], agent, records=[bad])[0]["status"] == "not_seen"
    assert swarm_out_results.check_status("not_affected") == "not_affected"
    public = swarm_out_results._public_agent({"checks": checks}, {"brain": "Lib", **agent})
    assert public["checks"] == checks
    monkeypatch.setattr(swarm_out_results, "load", lambda did: {"result": {"checks": checks}})
    assert swarm_out_actor.land_blocker(W1) is None
    errored = [*checks, {"id": "z", "status": "errored"}]
    monkeypatch.setattr(swarm_out_results, "load", lambda did: {"result": {"checks": errored}})
    assert "(z)" in swarm_out_actor.land_blocker(W1)


def test_the_task_text_card_and_next_step_say_the_program_decides(rig, ws):  # noqa: F811
    from core import task_spec
    from core.run_protocol import next_step
    from tests.test_task_spec import _brain, _build
    _brain(ws)
    text = task_spec.segment(_build(ws, "Lib", "x", "the signer test passes"), None, work_id=W1)
    assert "Call every check: the program decides which ones the change can affect" in text
    assert "never pick checks yourself" in text
    out = {"why": "run the final verification"}
    engine = SimpleNamespace(contract={"repo_roots": {"lib": str(rig.clone)}}, workspace=rig.ws, run_id=RUN,
                             brain_checks=lambda: [], brain_mode=lambda: "code-change")
    next_step._note_test_checks(engine, out)
    assert "Call every check: task_checks decides which ones the change can affect" in out["why"]
    assert "never pick checks yourself" in out["why"]
    # a not-affected check ran nothing: no report row, so the audit counts no "not run"
    assert "give it no report row" in out["why"] and "not_run" not in out["why"]
    card = (Path(__file__).resolve().parents[1] / "skills" / "s_autonomous-pipeline" / "stages"
            / "test.md").read_text(encoding="utf-8")
    assert "Call every check; never pick which: task_checks decides" in card
    assert "Such a check ran nothing: give it no report row" in card
