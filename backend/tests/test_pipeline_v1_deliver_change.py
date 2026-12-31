"""A change made in DELIVER lands tested and named, without another review (design
docs/design/2026-10-31-pipeline-review-close-and-landing-route.md, note of 2026-12-28).

What is tested, through real runs (``tests/pipeline_v1_rig.py``: CLI + hooks):

- a rebase conflict resolved in DELIVER changes the run's patch: the synced tree is tested
  again (a base-moved failure, not one of the run's three), then it lands; the REPORT names
  the resolved file with its lines and never main's own commits; twice as well as once;
- an edit in DELIVER is tested again and lands, named;
- only documents differ: they land with a fresh TEST report, listed as documents and not as
  an unreviewed change;
- a hand-made commit in the worktree is folded in (N3).
"""
from __future__ import annotations

import json

import pytest

from tests.pipeline_v1_rig import SWARM, Rig, _git, write

pytestmark = pytest.mark.timeout(300)

MESSAGE = "fix: swap the operands" + SWARM
REFLECT = {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    rigs: list[Rig] = []

    def make(profile: str = "direct", **kwargs) -> Rig:
        r = Rig(tmp_path / f"case{len(rigs)}", monkeypatch, profile=profile, **kwargs)
        rigs.append(r)
        return r
    yield make
    for r in rigs:
        if r.run_id:
            assert r.v1("status").get("ok") is True, "the event log no longer folds"
        r.close()


def _at_deliver(r: Rig) -> None:
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", REFLECT))


def _conflict_resolved(r: Rig) -> None:
    """main changes mod.py (a conflict) and other.py (none); the first land stops on the
    conflict, which is then resolved in the worktree."""
    r.commit_on_main({"backend/core/mod.py": "def add(a, b):\n    return a + b + 0\n",
                      "backend/core/other.py": "def other():\n    return 1  # main\n"})
    first = r.v1("land", "--message", MESSAGE)
    assert first.get("ok") is False and "merge_conflict" in str(first.get("failed")), first
    write(r.worktree, {"backend/core/mod.py": "def add(a, b):\n    return b + a + 0\n"})
    _git(r.worktree, "add", "backend/core/mod.py")


def _land_checks(r: Rig) -> list[dict]:
    return [e["payload"] for e in r.events() if e["kind"] == "check" and e.get("stage") == "land"]


def _tested_again_and_landed(r: Rig, tag: str) -> list[dict]:
    """Report the tests on the current tree and land; no review visit was reopened. The
    rows of the audit's changed-after-review list."""
    r.v1("report-tests", "--artifact", r.artifact(f"report-{tag}", r.report()))
    out = r.v1("land", "--message", MESSAGE)
    assert r.state().get("landing") == "landed", (out, _land_checks(r)[-4:])
    assert "review_reopen" not in r.kinds()
    assert len([e for e in r.events() if e["kind"] == "handout"]) == 1, "a new review round"
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    return audit["details"]["changed_after_review"]["rows"]


def test_a_resolved_conflict_is_tested_and_lands_named(rig):
    r = rig()
    _at_deliver(r)
    _conflict_resolved(r)
    out = r.v1("land", "--message", MESSAGE)
    assert out.get("ok") is False and r.state()["stage"] == "deliver", out
    lg1 = [c for c in _land_checks(r) if c["check_id"] == "LG-1"][-1]
    assert lg1["cause"] == "base_moved" and "rebased onto it" in str(lg1["detail"]), lg1
    assert "report-tests" in r.v1("status")["next"]["command"]
    rows = _tested_again_and_landed(r, "conflict")
    # the run's own patch of the resolved file; other.py is main's commit
    assert rows == [{"repo": "repo", "path": "backend/core/mod.py", "doc": False,
                     "lines": ["2"], "added": 1, "deleted": 1, "dropped": 1}], rows
    assert "backend/core/mod.py lines 2" in r.run_report().replace("\\", "")


def test_main_conflicting_twice_uses_up_no_landing_attempt(rig):
    r = rig()
    _at_deliver(r)
    _conflict_resolved(r)
    r.v1("land", "--message", MESSAGE)
    r.commit_on_main({"backend/core/mod.py": "def add(a, b):\n    return a + b + 0 + 0\n"})
    second = r.v1("land", "--message", MESSAGE)
    assert "merge_conflict" in str(second.get("failed")), second
    write(r.worktree, {"backend/core/mod.py": "def add(a, b):\n    return b + a + 0 + 0\n"})
    _git(r.worktree, "add", "backend/core/mod.py")
    r.v1("land", "--message", MESSAGE)
    assert [row["path"] for row in _tested_again_and_landed(r, "twice")] == ["backend/core/mod.py"]
    state = r.state()
    assert state["stage_attempts"]["land"] - state["base_moved_failures"] <= 2, state


def test_an_edit_in_deliver_is_tested_and_lands_named(rig):
    r = rig()
    _at_deliver(r)
    r.edit({"backend/core/mod.py": "def add(a, b):\n    return b + a  # edited\n"})
    step = r.v1("status")["next"]
    assert "report-tests" in step["command"] and "test again" in step["why"], step
    rows = _tested_again_and_landed(r, "edit")
    assert [(row["path"], row["lines"]) for row in rows] == [("backend/core/mod.py", ["2"])]
    quality = next(line for line in r.run_report().splitlines() if line.startswith("| Quality |"))
    assert quality.startswith("| Quality | WARN |"), quality


def test_only_documents_differ_and_nothing_is_unreviewed(rig):
    """Also while main moves a code file: main's commits never count as the run's change."""
    r = rig()
    _at_deliver(r)
    r.commit_on_main({"backend/core/other.py": "def other():\n    return 1  # main\n"})
    r.edit({"docs/notes.md": "a note\n"})
    assert r.v1("land", "--message", MESSAGE).get("ok") is False
    rows = _tested_again_and_landed(r, "docs")
    assert [(row["path"], row["doc"]) for row in rows] == [("docs/notes.md", True)], rows
    report = r.run_report()
    assert "no review saw it" not in report and "docs/notes.md" in report


def test_the_patch_comparison_counts_only_the_run_s_own_edits(tmp_path):
    """_patch_paths_changed: main's commits never count; a whitespace-only change to the
    run's own hunk does; a file in one patch only does."""
    from core.run_protocol.engine import _patch_paths_changed
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t"); _git(repo, "config", "user.name", "t")
    lines = "".join(f"line {i}\n" for i in range(40))
    write(repo, {"a.py": lines, "b.py": "def f():\n    return 1\n", "c.py": "x = 1\n"})
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "base")
    base1 = _git(repo, "rev-parse", "HEAD")

    def tree(files: dict[str, str]) -> str:
        write(repo, files)
        _git(repo, "add", "-A")
        return _git(repo, "write-tree")
    reviewed = tree({"a.py": lines.replace("line 3\n", "line 3 run\n"),
                     "b.py": "def f():\n    return 2\n"})
    _git(repo, "reset", "-q", "--hard", base1)
    # main moves: c.py and a far part of a.py, no conflict with the run
    write(repo, {"c.py": "x = 2\n", "a.py": lines.replace("line 35\n", "line 35 main\n")})
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "main")
    base2 = _git(repo, "rev-parse", "HEAD")
    moved = lines.replace("line 35\n", "line 35 main\n")
    same = tree({"a.py": moved.replace("line 3\n", "line 3 run\n"),
                 "b.py": "def f():\n    return 2\n"})
    assert _patch_paths_changed(str(repo), base1, reviewed, base2, same) == []
    spaced = tree({"b.py": "def f():\n     return 2\n"})            # indentation only
    assert _patch_paths_changed(str(repo), base1, reviewed, base2, spaced) == ["b.py"]
    extra = tree({"b.py": "def f():\n    return 2\n", "d.py": "new\n"})
    assert _patch_paths_changed(str(repo), base1, reviewed, base2, extra) == ["d.py"]
    # names git would quote or a header split would misread
    odd = tree({"my b/f.py": "x\n", "é.py": "y\n"})
    assert _patch_paths_changed(str(repo), base1, reviewed, base2, odd) == sorted(
        ["d.py", "my b/f.py", "é.py"])


DROP = "def drop(u):\n    log(u)\n    delete_all(u)\n    log(u)\n"
PURGE = "\n\ndef purge(u):\n    log(u)\n    delete_all(u)\n    log(u)\n"
GUARD = "    require_admin(u)\n"


@pytest.mark.parametrize("theirs", ["", PURGE], ids=["another file", "a function like it"])
def test_a_line_put_in_another_place_is_a_difference(tmp_path, theirs):
    """The run guards a call; after main moved, the same added line stands somewhere else. Also
    where main added a function with the same lines: git can then tell the difference between
    the two trees as main's lines put in at another point, so only its place gives it away."""
    from core.run_protocol.engine import _patch_paths_changed
    from core.run_worktree import change_patch_id
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")

    def tree(text: str, **more: str) -> str:
        write(repo, {"m.py": text, **{f"{k}.py": v for k, v in more.items()}})
        _git(repo, "add", "-A")
        return _git(repo, "write-tree")
    guarded = DROP.replace("    delete_all", GUARD + "    delete_all")
    base1, mine = tree(DROP), tree(guarded)
    base2 = tree(DROP + theirs, other="x\n")
    compare = lambda now: _patch_paths_changed(str(repo), base1, mine, base2, now)     # noqa: E731
    assert compare(tree(guarded + theirs, other="x\n")) == []
    wrong = [DROP.replace("delete_all(u)\n", "delete_all(u)\n" + GUARD) + theirs]
    if theirs:
        wrong.append(DROP + theirs.replace("    delete_all", GUARD + "    delete_all"))
    for text in wrong:
        now = tree(text, other="x\n")
        assert change_patch_id(repo, base1, mine) == change_patch_id(repo, base2, now)
        assert compare(now) == ["m.py"], text



def test_a_hand_commit_in_the_worktree_is_folded_in_at_landing(rig):
    """N3: a commit made by hand on the run branch is folded back into the change when
    the landing syncs (its content unchanged), instead of failing LG-4."""
    r = rig()
    _at_deliver(r)
    _git(r.worktree, "add", "backend/core/mod.py")
    _git(r.worktree, "commit", "-qm", "by hand")
    r.commit_on_main({"docs/notes.md": "unrelated\n"})
    out = r.v1("land", "--message", MESSAGE)
    assert r.state().get("landing") == "landed", out
    landed = _git(r.repo, "show", "main:backend/core/mod.py")
    assert "return b + a" in landed
