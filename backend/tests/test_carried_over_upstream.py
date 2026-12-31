"""What passed on a task's change stands after newer upstream commits came in under it, while
it is still the same change, whatever files they changed too (core/task_upstream ``carried``):
a check is not run again (scripts/task_checks), a page walk is not replayed
(scripts/feature_map). A pipeline landing's TEST report: test_pipeline_v1_base_moved.

Real git end to end: the bare remote, the host's checkout and the Hive's clone of
test_return_onto_moved_upstream, moved with the task's own command. Each check appends a line
to a file and the replay is a stub that counts, so a test sees whether anything ran.

Questions: after the move, with (1) no common file, (2) a common file (a document, a list both
sides appended to, code), (3) a conflict resolved to the same change or to another one, (4) an
earlier failure or none: does it run or stand; what
do the call, the record, the card and ``return-prepare`` say; does a second move keep the
commit the check really ran on; is git that cannot answer ever "the same change"?
"""
from __future__ import annotations

import json

import pytest

from core import hive_workspace as hw, run_worktree, swarm_out_actor, swarm_out_results as sor, task_upstream
from scripts import feature_map, task_checks
from tests.test_return_onto_moved_upstream import DID, commit, git, w  # noqa: F401 — the fixture

FEATURES = ("schema: 2\nfeatures:\n"
            "  - {id: a-page-x1, title: A, target: web, spec: specs/a.spec.ts, owns: [a.txt]}\n"
            "  - {id: d-page-x2, title: D, target: web, spec: specs/d.spec.ts, owns: [d.txt]}\n")
#: a.txt: the run changes its last line; UPPER is someone else's edit far above it
BODY = "".join(f"{n}\n" for n in range(1, 12))
UPPER = "0\n" + BODY + "end\n"
SPEC = "import { test } from '@playwright/test';\ntest('t', async () => {});\n"


@pytest.fixture
def task(w, monkeypatch, tmp_path):  # noqa: F811
    """A task with one check, whose clone holds the change as a commit."""
    from tests.feature_map_fixtures import TARGET, no_metadata_service
    monkeypatch.setattr(task_checks, "_workspace", lambda: w.hive_ws)
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "appdata"))
    no_metadata_service(monkeypatch)
    count = tmp_path / "count"
    monkeypatch.setenv("COUNT_FILE", str(count))
    commit(w.host, {".swarmai/features/features.yaml": FEATURES,
                    ".swarmai/features/targets/web.yaml": TARGET.replace("root: site/\n", ""),
                    ".swarmai/features/specs/a.spec.ts": SPEC,
                    ".swarmai/features/specs/d.spec.ts": SPEC, "d.txt": "d\n", "a.txt": BODY + "end\n"}, "features")
    git(w.host, "push", "-q", "origin", "main")
    w.start()
    w.order["checks"] = {"setup": [], "validations": [
        {"id": "suite", "command": 'echo x >> "$COUNT_FILE"; test ! -f broken.txt', "repo": "lib", "cwd": ""}]}
    hw._write_order(w.order)
    w.row["project_agent"]["validations"] = [{"id": "suite", "command": "x"}]
    w.mine = commit(w.clone, {"a.txt": BODY + "mine\n"}, "the run's change")
    w.check = lambda: task_checks.main(["run", DID, "suite"])
    w.ran = lambda: len(count.read_text().split()) if count.exists() else 0
    w.line = lambda: hw.checks_record(w.hive_ws, DID)[-1]
    w.replayed, w.verdict = [], "pass"

    def replay(fmap, root, sel, keep=False, **_k):
        w.replayed += [f.id for f in sel.features]
        return [{"feature": f.id, "walk": "t", "project": "regular", "result": w.verdict} for f in sel.features], None
    monkeypatch.setattr(feature_map, "replay", replay)
    return w


def _stood(task) -> None:
    """The check passed and stood over a first move: what each case below then breaks."""
    assert task.check() == 0
    task.upstream({"z.txt": "z\n"}, "far from it")
    assert task.bring() == 0
    assert task.check() == 0 and task.ran() == 1 and task.line()["carried"]["came"] == 1


def _walks(task, capsys) -> tuple[int, dict]:
    git(task.clone, "remote", "set-head", "origin", "main")
    capsys.readouterr()
    code = feature_map.main(["replay", "--affected", "--repo-root", str(task.clone), "--project", "Lib", "--repo", "lib"])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


# ── checks ───────────────────────────────────────────────────────────────────

def test_the_same_change_reports_the_earlier_pass_and_runs_nothing(task, capsys):
    assert task.check() == 0
    first = task.line()
    assert first["commit"] == task.mine
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    task.upstream({"c.txt": "c\n"}, "and more")
    assert task.bring() == 0
    capsys.readouterr()
    assert task.check() == 0 and task.ran() == 1
    said, = capsys.readouterr().out.strip().splitlines()
    assert task.mine[:12] in said and "2 commit(s) came in since, and your change is still the same" in said and "not run again" in said
    assert task.line()["carried"] == {"commit": task.mine, "came": 2} and task.line()["exit"] == 0
    assert task.line()["reused_from"] == first["started_at"]
    # asked once more on that code, and after one more move: still the commit it ran on
    assert task.check() == 0 and task.line()["carried"] == {"commit": task.mine, "came": 2}
    task.upstream({"b.txt": "again\n"}, "a third")
    assert task.bring() == 0
    assert task.check() == 0 and task.ran() == 1 and task.line()["carried"] == {"commit": task.mine, "came": 3}


def test_the_card_and_return_prepare_show_it_as_run_with_its_commit(task, monkeypatch):
    task.check()
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    task.bring()
    task.check()
    want = [{"id": "suite", "status": "ran", "carried": {"commit": task.mine, "came": 1}}]
    kept = sor.check_lines(hw.checks_record(task.hive_ws, DID))
    checks = sor._checks([], task.row["project_agent"], records=kept)
    assert checks == want
    task.end_turn()
    task.record["result"]["checks"] = checks
    assert task.listed()["result"]["checks"] == want
    assert task.take_back()["checks"] == want
    assert swarm_out_actor.land_blocker(DID) is None
    # another shape from the Hive is not shown, and the check still reads as run
    for bad in ({"commit": task.mine, "came": "1"}, {"came": 0}, "x", {"commit": "../x", "came": 1}):
        got = sor.check_line({**hw.checks_record(task.hive_ws, DID)[-1], "carried": bad})
        assert got["exit"] == 0 and got.get("carried") in (None, {"commit": None, "came": 1})


WALK = "  - {{id: {0}-page-x9, title: N, target: web, spec: specs/a.spec.ts, owns: [{0}.txt]}}\n"
GUIDE = "# Guide\n\n## One\n\nfirst\n\n## Two\n\nsecond\n\n## Three\n\nthird\n"
LIST = ".swarmai/features/features.yaml"


@pytest.mark.parametrize("path, before, mine, theirs", [
    ("AGENTS.md", GUIDE, GUIDE.replace("first", "first, and mine"), GUIDE.replace("third", "third, and theirs")),
    # both append at the file's end: the union driver keeps both, so what stands above my
    # line is another one after the move, and my change is still that one line
    (LIST, FEATURES, FEATURES + WALK.format("m"), FEATURES + WALK.format("t")),
    ("mod.py", BODY, BODY.replace("3\n", "3\nx = 1\n"), BODY.replace("9\n", "nine\n")),
    # right beside my line: only the lines around it differ
    ("mod.py", BODY, BODY.replace("3\n", "3\nx = 1\n"), BODY.replace("5\n", "five\n")),
], ids=["a document", "a list both appended to", "code", "code beside it"])
def test_a_file_both_sides_changed_does_not_matter(task, capsys, path, before, mine, theirs):
    commit(task.host, {".gitattributes": "features.yaml merge=union\n", path: before}, "the file")
    git(task.host, "push", "-q", "origin", "main")
    assert task.bring() == 0
    commit(task.clone, {path: mine}, "my part of it")
    assert task.check() == 0 and task.ran() == 1
    task.upstream({path: theirs}, "their part of it")
    capsys.readouterr()
    assert task.bring() == 0
    said = capsys.readouterr().out
    assert f"both sides changed {path}" in said and "never the whole check set" in said
    assert "stands while it is the same change" in said
    both = (task.clone / path).read_text()
    assert set(mine.splitlines()) - set(before.splitlines()) <= set(both.splitlines())
    assert set(theirs.splitlines()) - set(before.splitlines()) <= set(both.splitlines())
    assert task.check() == 0 and task.ran() == 1 and task.line()["carried"]["came"] == 1


def test_a_conflict_resolved_to_the_same_change_stands(task):
    _stood(task)
    task.upstream({"a.txt": BODY + "theirs\nend\n"}, "a line right above mine")
    assert task.bring() == 1
    (task.clone / "a.txt").write_text(BODY + "theirs\nmine\n")         # still: -end +mine
    git(task.clone, "add", "a.txt")
    git(task.clone, "rebase", "--continue")
    assert task.bring() == 0
    assert task.check() == 0 and task.ran() == 1 and task.line()["carried"]["came"] == 2


def test_a_change_that_a_resolution_or_an_edit_made_another_one_runs_it(task):
    commit(task.clone, {"d.txt": "d and more\n"}, "more of it")
    _stood(task)
    task.upstream({"a.txt": BODY + "theirs\n"}, "the same line")
    assert task.bring() == 1
    (task.clone / "a.txt").write_text(BODY + "theirs and mine\n")
    git(task.clone, "add", "a.txt")
    git(task.clone, "rebase", "--continue")
    assert task.bring() == 0
    assert task.check() == 0 and task.ran() == 2
    # nothing to resolve this time, but the change got one more file
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    assert task.bring() == 0
    commit(task.clone, {"new.txt": ""}, "an empty file")
    assert task.check() == 0 and task.ran() == 3 and "carried" not in task.line()


CALLS = "def drop(user):\n    log(user)\n    delete_all(user)\n    log(user)\n\n\ndef keep(user):\n    log(user)\n"
GUARD = "    require_admin(user)\n"


@pytest.mark.parametrize("how", ["by the resolution of a conflict", "by an edit after the move",
                                 "by an edit beside a function like it"])
def test_the_same_line_put_in_another_place_is_another_change(task, how):
    """A check of the user before the call it guards, or after it: the same added line."""
    guarded = CALLS.replace("    delete_all", GUARD + "    delete_all")
    useless = CALLS.replace("delete_all(user)\n", "delete_all(user)\n" + GUARD)
    commit(task.host, {"mod.py": CALLS}, "the module")
    git(task.host, "push", "-q", "origin", "main")
    assert task.bring() == 0
    commit(task.clone, {"mod.py": guarded}, "guard it")
    assert task.check() == 0 and task.ran() == 1
    if how != "by the resolution of a conflict":
        more = CALLS.replace("drop", "purge").replace("keep", "hold") if "like it" in how else ""
        task.upstream({"b.txt": "theirs\n", "mod.py": CALLS + more}, "someone else")
        assert task.bring() == 0
        assert (task.clone / "mod.py").read_text() == guarded + more
        assert task.check() == 0 and task.ran() == 1                 # in its place: it stands
        commit(task.clone, {"mod.py": useless + more}, "moved")
    else:
        task.upstream({"mod.py": CALLS.replace("    delete_all", "    count(user)\n    delete_all")}, "beside it")
        assert task.bring() == 1
        (task.clone / "mod.py").write_text(useless.replace("    delete_all", "    count(user)\n    delete_all"))
        git(task.clone, "add", "mod.py")
        git(task.clone, "rebase", "--continue")
        assert task.bring() == 0
    assert task.check() == 0 and task.ran() == 2 and "carried" not in task.line()


def test_an_earlier_failure_or_none_runs_it(task):
    _stood(task)
    commit(task.clone, {"broken.txt": "x"}, "broken")
    assert task.check() == 1
    n = task.ran()                                         # it, and once more on the base
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    assert task.bring() == 0
    assert task.check() == 1 and task.ran() == n + 2
    hw.checks_dir(task.hive_ws, DID).joinpath(hw.CHECKS_FILE).unlink()
    assert task.check() == 1 and task.ran() == n + 4


@pytest.mark.parametrize("edit", ["  mine\n", "mine\r\n"], ids=["indentation", "line endings"])
def test_an_edit_of_whitespace_only_is_another_change(task, edit):
    _stood(task)
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    assert task.bring() == 0
    (task.clone / "a.txt").write_bytes((BODY + edit).encode())
    git(task.clone, "commit", "-qam", "whitespace")
    assert task.check() == 0 and task.ran() == 2 and "carried" not in task.line()


def test_a_change_with_text_that_is_not_utf8_stands_too(task):
    (task.clone / "l.txt").write_bytes(b"caf\xe9\n")
    git(task.clone, "add", "l.txt")
    git(task.clone, "commit", "-qm", "latin-1")
    _stood(task)


def test_a_task_that_changed_nothing_has_no_pass_to_carry(task):
    git(task.clone, "reset", "-q", "--hard", "HEAD^")
    # the base tracks a pipeline run's REPORT, which no code tree holds: no change of the task
    task.upstream({".aidlc/deliverables/run_1/REPORT.md": "r\n"}, "a report")
    task.bring()
    assert task.check() == 0
    task.upstream({"broken.txt": "x\n"}, "breaks it")
    task.bring()
    assert task.check() == 1 and "carried" not in task.line()


def test_git_that_cannot_answer_is_never_the_same_change(task, monkeypatch, capsys):
    _stood(task)
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    monkeypatch.setattr(task_upstream, "changed", lambda *_a: None)

    def cannot(*_a, **_k):
        raise run_worktree.WorktreeError("git_failed", "no answer (test)")
    monkeypatch.setattr(run_worktree, "same_change", cannot)
    before = (git(task.clone, "merge-base", "HEAD", "origin/main"), git(task.clone, "rev-parse", "HEAD"))
    capsys.readouterr()
    assert task.bring() == 0
    said = capsys.readouterr().out
    assert "could not be read" in said and "no file changed on both sides" not in said
    now = (git(task.clone, "merge-base", "HEAD", "origin/main"), git(task.clone, "rev-parse", "HEAD"))
    assert task_upstream.carried(task.clone, before, now) is None
    assert task.check() == 0 and task.ran() == 2


def test_a_clone_with_no_commit_of_the_task_yet_says_so(task, capsys):
    """A pipeline run before its landing: its change is in the run's worktree, so the clone
    cannot say that nothing is shared with what came in."""
    git(task.clone, "reset", "-q", "--hard", "HEAD^")
    task.upstream({"a.txt": UPPER}, "a file the run changes too")
    capsys.readouterr()
    assert task.bring() == 0
    said = capsys.readouterr().out
    assert "no commit of this task is here yet" in said and "no file changed on both sides" not in said


# ── page walks ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("theirs", [{"b.txt": "theirs\n"}, {"a.txt": UPPER}], ids=["another file", "the same file"])
def test_walks_of_the_same_change_are_not_replayed(task, capsys, theirs):
    code, out = _walks(task, capsys)
    assert code == 0 and task.replayed == ["a-page-x1"] and "carried" not in out
    task.upstream(theirs, "someone else")
    assert task.bring() == 0
    code, out = _walks(task, capsys)
    assert code == 0 and task.replayed == ["a-page-x1"] and out["results"] == []
    c, = out["carried"]
    assert (c["feature"], c["result"], c["commit"], c["came"]) == ("a-page-x1", "pass", task.mine, 1)
    assert task.mine[:12] in out["note"] and "1 commit(s) came in since" in out["note"]
    # named, it is replayed: the person or the agent asks for that very walk
    feature_map.main(["replay", "a-page-x1", "--repo-root", str(task.clone), "--project", "Lib", "--repo", "lib"])
    assert task.replayed == ["a-page-x1"] * 2


@pytest.mark.parametrize("why", ["changed patch", "earlier failure", "uncommitted"])
def test_walks_are_replayed_when_the_pass_does_not_stand(task, capsys, why):
    _walks(task, capsys)
    task.upstream({"z.txt": "z\n"}, "far from it")
    task.bring()
    assert "carried" in _walks(task, capsys)[1] and task.replayed == ["a-page-x1"]        # it stood
    if why in ("earlier failure", "uncommitted"):
        # the newest replay is of an edit: it failed, or it passed and the edit was dropped
        (task.clone / "a.txt").write_text(BODY + "mine, edited\n")
        task.verdict = "fail" if why == "earlier failure" else "pass"
        if why == "earlier failure":
            git(task.clone, "commit", "-qam", "edited")
        _walks(task, capsys)
        if why == "uncommitted":
            git(task.clone, "checkout", "-q", "a.txt")
        task.verdict = "pass"
    task.replayed.clear()
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    assert task.bring() == 0
    if why == "changed patch":
        commit(task.clone, {"a.txt": BODY + "mine, edited\n"}, "edited")
    code, out = _walks(task, capsys)
    assert code == 0 and task.replayed == ["a-page-x1"] and "carried" not in out


def test_a_walk_left_failing_in_the_small_window_is_not_carried(task, capsys):
    from core.feature_map import ledger
    _walks(task, capsys)
    row = ledger.read("Lib", "lib")[-1]
    older = {**row, "project": "compact", "key": ledger.walk_key("a-page-x1", "t", "compact"), "result": "fail",
             "commit": "0" * 40}
    path = ledger.ledger_dir("Lib", "lib") / "ledger.jsonl"
    path.write_text(json.dumps(older) + "\n" + path.read_text())
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    task.bring()
    code, out = _walks(task, capsys)
    assert task.replayed == ["a-page-x1"] * 2 and out["open_failures"]["walks"] == ["a-page-x1::t::compact"]


def test_only_the_walks_that_do_not_stand_are_replayed(task, capsys):
    """A feature the change reaches that has no pass yet runs; the other one stands."""
    commit(task.clone, {"d.txt": "d and more\n"}, "more of it")
    _walks(task, capsys)
    assert sorted(task.replayed) == ["a-page-x1", "d-page-x2"]
    from core.feature_map import ledger
    path = ledger.ledger_dir("Lib", "lib") / "ledger.jsonl"
    path.write_text("".join(x + "\n" for x in path.read_text().splitlines() if '"d-page-x2"' not in x))
    task.upstream({"b.txt": "theirs\n"}, "someone else")
    task.bring()
    task.replayed.clear()
    code, out = _walks(task, capsys)
    assert code == 0 and task.replayed == ["d-page-x2"] and [c["feature"] for c in out["carried"]] == ["a-page-x1"]
