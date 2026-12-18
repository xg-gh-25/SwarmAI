"""A dispatched task verifies each work-order check once per code tree (scripts/task_checks
``--run`` and the reuse of a pass on the same trees).

Real git, a real work order (core/hive_workspace ``prepare``, the fixtures of
test_hive_workspace), a real linked worktree of the order's clone at the path a pipeline
run's worktree has (core/run_worktree ``wt_path``), real bash. Each check appends a line
to a counter file, so a test sees whether its command ran. Questions:
(1) does ``--run`` run a check on the run's worktree, and record the run and the trees;
(2) is ``--run`` refused, with nothing run or recorded, for a run that is not the order's,
    a path that is not a linked worktree of the order's clone, a symlink, no worktree;
(3) after the landing, does the closing call on the clone reuse the worktree's pass without
    running the command, and does every Host reader read that line as a pass;
(4) does changed code (a commit, an edit, a new file), a cut-off run or a changed command
    run the check again;
(5) does a failure still run on the base, and is it never reused;
(6) does TEST's next step name the order's task_checks command for a run on the order's
    clone, and keep the local text otherwise.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import hive_workspace as hw
from core import run_worktree
from core.swarm_out import pipeline_run_id
from scripts import task_checks
from tests.test_hive_workspace import W1, _g, _repo, _ship, world  # noqa: F401 — the fixture

RUN = pipeline_run_id(W1)


@pytest.fixture
def rig(world, monkeypatch, tmp_path):  # noqa: F811 — the imported fixture
    """An order with checks that count their runs, and a helper to make the run's worktree."""
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "wts"))
    count = tmp_path / "count"
    monkeypatch.setenv("COUNT_FILE", str(count))
    sha = _ship(world)
    validations = [
        # passes only where the change's file is (the run's worktree, then the landed clone)
        {"id": "has-change", "command": 'echo has-change >> "$COUNT_FILE"; test -f feature.txt',
         "repo": "lib", "cwd": ""},
        # fails on the change, passes on the base
        {"id": "no-change", "command": 'echo no-change >> "$COUNT_FILE"; test ! -f feature.txt',
         "repo": "lib", "cwd": ""},
    ]
    hw.prepare(world["ws"], W1, [_repo(sha)], {"setup": [], "validations": validations})
    clone = world["ws"] / hw.repo_rel(W1, "lib")

    def worktree(run_id: str = RUN) -> Path:
        path = run_worktree.wt_path(run_id, "lib")
        path.parent.mkdir(parents=True, exist_ok=True)
        _g(clone, "worktree", "add", "-q", "-b", f"run/{run_id}", str(path))
        return path

    def runs() -> list[str]:
        return count.read_text().split() if count.exists() else []

    return SimpleNamespace(ws=world["ws"], clone=clone, worktree=worktree, runs=runs, world=world)


def _lines(ws, cid=None):
    return [x for x in hw.checks_record(ws, W1) if cid is None or x.get("id") == cid]


def _land(r, wt: Path, run_id: str = RUN) -> None:
    """What a landing did before 2026-12-15 (a Hive on an older backend still does it):
    commit the worktree's change with the run's REPORT under ``.aidlc/deliverables/<run>/``
    and fast-forward the clone's branch to it. ``_code_tree`` leaves that directory out,
    so the tested tree and the landed one still match."""
    report = wt / run_worktree.deliverable_prefix(run_id) / "REPORT.md"
    report.parent.mkdir(parents=True)
    report.write_text("# REPORT\n")
    _g(wt, "add", "-A")
    _g(wt, "commit", "-q", "-m", "the change")
    _g(r.clone, "merge", "-q", "--ff-only", f"run/{run_id}")


def test_a_check_runs_on_the_orders_own_run_worktree(rig):
    wt = rig.worktree()
    (wt / "feature.txt").write_text("new")                  # the change, not yet committed
    assert task_checks.main(["run", W1, "has-change", "--run", RUN]) == 0
    assert rig.runs() == ["has-change"]
    end = _lines(rig.ws, "has-change")[-1]
    assert end["exit"] == 0 and end["run_id"] == RUN
    assert set(end["trees"]) == {"lib"} and len(end["trees"]["lib"]) == 40
    assert end["trees"]["lib"] == task_checks._code_tree(wt)          # the worktree's code
    assert end["trees"]["lib"] != task_checks._code_tree(rig.clone)   # not the clone's
    assert end["command_sha"] and "reused_from" not in end
    # the same check on the clone (no change there) fails: it ran where --run said
    assert task_checks.main(["run", W1, "has-change"]) == 1


def test_a_run_worktree_made_before_setup_gets_the_dependency_links(rig, monkeypatch, capsys):
    """A dispatched pipeline task's run worktree is made when its session starts, before
    setup installs the dirs the repository declares to link (``[worktree] link``): setup,
    and a check run on the worktree, make those links, never over one already there."""
    monkeypatch.setattr(run_worktree, "dep_links", lambda repo, rev="HEAD": ("deps",))
    wt = rig.worktree()                                       # made first, as at session start
    assert not (wt / "deps").exists()
    (rig.clone / "deps" / "pkg").mkdir(parents=True)          # what setup installs in the clone
    assert task_checks.main(["setup", W1]) == 0
    assert f"into the pipeline run's worktree: {RUN}/lib/deps" in capsys.readouterr().out
    assert (wt / "deps" / "pkg").is_symlink() and (wt / "deps" / "pkg").resolve() == (rig.clone / "deps" / "pkg")
    assert task_checks._link_into_runs(rig.ws, task_checks._order(rig.ws, W1)) == []   # already there
    # a check on the worktree makes them too, for a worktree made after setup ran
    other = pipeline_run_id(W1, 1)
    wt2 = rig.worktree(other)
    assert task_checks.main(["run", W1, "has-change", "--run", other]) == 1     # no change there
    assert (wt2 / "deps" / "pkg").is_symlink()


@pytest.mark.parametrize("how", ["not_the_orders_run", "no_worktree", "plain_clone",
                                 "symlink", "another_repos_worktree"])
def test_run_refuses_a_worktree_not_bound_to_the_order(rig, tmp_path, how, capsys):
    run_id = RUN
    if how == "not_the_orders_run":
        rig.worktree("run_deadbeef")
        run_id = "run_deadbeef"
    elif how == "plain_clone":
        path = run_worktree.wt_path(RUN, "lib")
        path.parent.mkdir(parents=True)
        _g(tmp_path, "clone", "-q", str(rig.clone), str(path))      # a repo, not a linked worktree
    elif how == "symlink":
        real = tmp_path / "elsewhere"
        _g(rig.clone, "worktree", "add", "-q", "-b", "other", str(real))
        path = run_worktree.wt_path(RUN, "lib")
        path.parent.mkdir(parents=True)
        path.symlink_to(real)                                       # a linked worktree, through a link
    elif how == "another_repos_worktree":
        other = tmp_path / "other-repo"
        _g(tmp_path, "init", "-q", "-b", "main", str(other))
        _g(other, "commit", "-q", "--allow-empty", "-m", "x")
        path = run_worktree.wt_path(RUN, "lib")
        path.parent.mkdir(parents=True)
        _g(other, "worktree", "add", "-q", "-b", "w", str(path))
    assert task_checks.main(["run", W1, "has-change", "--run", run_id]) == 2
    assert "nothing was run" in capsys.readouterr().err
    assert rig.runs() == [] and _lines(rig.ws) == []                # nothing ran, nothing recorded


def test_a_pass_on_the_same_code_is_reused_after_landing(rig, capsys):
    wt = rig.worktree()
    (wt / "feature.txt").write_text("new")
    assert task_checks.main(["run", W1, "has-change", "--run", RUN]) == 0      # TEST
    tested = _lines(rig.ws, "has-change")[-1]
    _land(rig, wt)
    capsys.readouterr()
    assert task_checks.main(["run", W1, "has-change"]) == 0                    # the closing call
    assert rig.runs() == ["has-change"]                                        # the command ran once
    assert "not run again" in capsys.readouterr().out
    mine = _lines(rig.ws, "has-change")
    assert len(mine) == 3                                    # TEST's start + end, the reused end line
    reused = mine[-1]
    assert reused["exit"] == 0 and reused["reused_from"] == tested["started_at"]
    assert reused["trees"] == tested["trees"] and reused["log"] == tested["log"]
    assert "run_id" not in reused                            # the closing call names no run
    # once more: still reused, still naming the run that passed
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"]
    assert _lines(rig.ws, "has-change")[-1]["reused_from"] == tested["started_at"]


def test_a_reused_pass_reads_as_ran_on_every_reader(rig, monkeypatch):
    from core import swarm_out_actor, swarm_out_results
    from core.carriers import agentcore
    wt = rig.worktree()
    (wt / "feature.txt").write_text("new")
    assert task_checks.main(["run", W1, "has-change", "--run", RUN]) == 0
    _land(rig, wt)
    assert task_checks.main(["run", W1, "has-change"]) == 0
    raw = _lines(rig.ws)
    assert "reused_from" in raw[-1]
    kept = swarm_out_results.check_lines(raw)
    assert set(kept[-1]) == set(kept[-2]) == {"id", "exit", "started_at", "ended_at"}   # one shape
    assert agentcore._check_lines({"orders": [{"work_id": W1, "checks": raw}]}, W1) == kept
    agent = {"validations": [{"id": "has-change", "command": "x"}]}
    checks = swarm_out_results._checks([], agent, records=kept)
    assert checks == [{"id": "has-change", "status": "ran"}]
    monkeypatch.setattr(swarm_out_results, "load", lambda did: {"result": {"checks": checks}})
    assert swarm_out_actor.land_blocker(W1) is None


def test_changed_code_runs_the_check_again(rig):
    wt = rig.worktree()
    (wt / "feature.txt").write_text("new")
    assert task_checks.main(["run", W1, "has-change", "--run", RUN]) == 0
    _land(rig, wt)
    # main moved / a correction: a commit on the clone after the landing
    (rig.clone / "more.txt").write_text("x")
    _g(rig.clone, "add", "more.txt")
    _g(rig.clone, "commit", "-q", "-m", "more")
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"] * 2
    assert "reused_from" not in _lines(rig.ws, "has-change")[-1]
    # an edit nobody committed, then a new file nobody added: each is other code
    (rig.clone / "more.txt").write_text("y")
    assert task_checks.main(["run", W1, "has-change"]) == 0
    (rig.clone / "untracked.txt").write_text("z")
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"] * 4
    # the same code again: reused
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"] * 4
    # a run cut off after that pass (its start line is last): it runs
    with open(hw.checks_dir(rig.ws, W1) / hw.CHECKS_FILE, "a") as fh:
        fh.write(json.dumps({"id": "has-change", "started_at": "2026-11-30T00:00:00Z"}) + "\n")
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"] * 5
    # the order's command for the check changed: it runs
    order = hw.load(rig.ws, W1)
    order["checks"]["validations"][0]["command"] += " && true"
    hw._write_order(order)
    assert task_checks.main(["run", W1, "has-change"]) == 0
    assert rig.runs() == ["has-change"] * 6


def test_a_setup_that_collected_something_else_runs_the_check_again(rig):
    assert task_checks.main(["run", W1, "no-change"]) == 0
    assert task_checks.main(["run", W1, "no-change"]) == 0
    assert rig.runs() == ["no-change"]                                    # reused
    env = hw.checks_dir(rig.ws, W1) / task_checks.ENV_FILE               # what setup --again wrote
    env.write_text(json.dumps({"path": [], "env": {"TOOL_VERSION": "2"}}))
    assert task_checks.main(["run", W1, "no-change"]) == 0
    assert rig.runs() == ["no-change"] * 2


def test_the_code_is_read_once_until_a_check_runs(rig, monkeypatch):
    assert task_checks.main(["run", W1, "no-change"]) == 0
    reads = []
    real = task_checks._code_tree
    monkeypatch.setattr(task_checks, "_code_tree", lambda root: reads.append(root) or real(root))
    assert task_checks.main(["run", W1, "no-change", "no-change"]) == 0   # two reused passes
    assert len(reads) == 1 and rig.runs() == ["no-change"]
    reads.clear()
    assert task_checks.main(["run", W1, "has-change", "no-change"]) == 1  # one ran: read again
    assert len(reads) == 2


def test_a_line_without_trees_is_never_reused(rig):
    hw.checks_dir(rig.ws, W1).mkdir(parents=True, exist_ok=True)
    with open(hw.checks_dir(rig.ws, W1) / hw.CHECKS_FILE, "a") as fh:     # written before this change
        fh.write(json.dumps({"id": "no-change", "exit": 0, "started_at": "t", "ended_at": "t"}) + "\n")
    assert task_checks.main(["run", W1, "no-change"]) == 0
    assert rig.runs() == ["no-change"]


def test_a_failure_still_runs_on_the_base_and_is_not_reused(rig):
    wt = rig.worktree()
    (wt / "feature.txt").write_text("new")
    assert task_checks.main(["run", W1, "no-change", "--run", RUN]) == 1
    # the check, then the same check on the base (where it passes)
    assert rig.runs() == ["no-change", "no-change"]
    last = _lines(rig.ws, "no-change")[-1]
    assert (last["exit"], last["base_exit"], last["run_id"]) == (1, 0, RUN)
    assert task_checks.main(["run", W1, "no-change", "--run", RUN]) == 1      # the same tree: runs again
    assert rig.runs() == ["no-change"] * 4


def _engine(ws, roots, run_id=RUN, checks=()):
    return SimpleNamespace(contract={"repo_roots": roots}, workspace=ws, run_id=run_id,
                           brain_checks=lambda: list(checks), brain_mode=lambda: "code-change")


def test_test_step_names_the_work_orders_checks(rig, tmp_path):
    from core.run_protocol import next_step
    brain = [{"id": "has-change", "command": "x"}, {"id": "no-change", "command": "y"}]
    out = {"why": "run the final verification"}
    next_step._note_test_checks(_engine(rig.ws, {"lib": str(rig.clone)}, checks=brain), out)
    assert f"scripts.task_checks run {W1} <id> --run {RUN} --detach --wait <seconds>" in out["why"]
    assert "outside your Bash call" in out["why"] and "task_checks wait" in out["why"]
    assert "has-change, no-change" in out["why"] and "not the suites by hand" in out["why"]
    assert "once, now that the work is done" in out["why"]
    assert "run the ones this change touches" not in out["why"]
    assert out["brain_checks"] == brain
    # a local run (its repo is no work order's clone): today's text
    local = {"why": "run the final verification"}
    next_step._note_test_checks(_engine(rig.ws, {"lib": str(tmp_path / "repo")}, checks=brain), local)
    assert "run the ones this change touches" in local["why"] and "task_checks" not in local["why"]
    # an order sent without checks is no work order of task_checks
    order = hw.load(rig.ws, W1)
    del order["checks"]
    hw._write_order(order)
    assert hw.order_for_repo(rig.ws, rig.clone) is None
    assert next_step._work_order(_engine(rig.ws, {"lib": str(rig.clone)})) is None


def test_the_test_card_says_one_thing():
    card = (Path(__file__).resolve().parents[1] / "skills" / "s_autonomous-pipeline" / "stages"
            / "test.md").read_text(encoding="utf-8")
    assert "scripts.task_checks run <work_id> <id> --run <R> --detach --wait <seconds>" in card
    assert "task_checks wait <work_id> <call>" in card
    assert "Do not run the same suites again by hand" in card
    # the checks are the end of the work, not BUILD's inner loop: both cards say so
    assert "the wider checks run, once, when the work is done" in card
    build = _stage_card("build.md")
    assert "run only the tests of what you change and of its direct callers" in build
    assert "the wider checks run once, in TEST" in build


def _stage_card(name):
    return (Path(__file__).resolve().parents[1] / "skills" / "s_autonomous-pipeline" / "stages"
            / name).read_text(encoding="utf-8")


def test_a_real_runs_test_step_names_its_work_orders_checks(tmp_path, monkeypatch):
    """The engine's own contract (``repo_roots``, resolved at create) and workspace, on a
    run created on a work order's clone, reach the TEST step's text."""
    from tests.pipeline_v1_rig import Rig
    r = Rig(tmp_path / "a", monkeypatch, profile="full")
    clone = r.ws / hw.repo_rel(W1, "repo")
    clone.parent.mkdir(parents=True)
    _g(tmp_path, "clone", "-q", str(r.repo), str(clone))
    _g(clone, "checkout", "-q", "-B", "main")
    r.repo = clone
    hw._write_order({"work_id": W1, "repos": [{"name": "repo", "dir": hw.repo_rel(W1, "repo")}],
                     "checks": {"setup": [], "validations": [
                         {"id": "unit", "command": "true", "repo": "repo", "cwd": ""}]}})
    r.create()
    r.drive(until="build")
    # BUILD's inner loop is the changed code's tests; the checks wait for TEST
    build_why = r.v1("status")["next"]["why"]
    assert "run only the tests of what you change and of its direct callers" in build_why
    assert "the wider checks run once, in TEST" in build_why
    r.drive(until="test")
    why = r.v1("status")["next"]["why"]
    assert f"scripts.task_checks run {W1} <id> --run {r.run_id}" in why and "Its checks: unit" in why
