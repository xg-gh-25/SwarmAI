"""``session_worktree land`` lands on the latest upstream (design
docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.5).

Real git: a bare origin, the person's clone (its main checkout, behind once the other
clone pushes) and a second clone that pushes. One question per test:

1. Upstream changed other files: does the branch land on the upstream's fetched tip, the
   person's checkout stop at the landed commit, with no rebuild hint (a build dir is there)?
2. Upstream changed a file the change also changes, without a conflict: is there a rebuild
   hint naming those files and the build dir, and none without a build dir?
3. Fetch fails, main has a commit of its own, an uncommitted edit, is in an operation, has
   an untracked file where the upstream writes, on a Hive: does it land on the local main
   as before, with ``upstream`` saying why?
4. A conflict with the upstream: is main untouched and the worktree back as it was?
5. Another session lands while this landing fetched: refused, nothing merged, the branch
   back where it was?
6. A branch that started from the upstream's tip, landed without a fetch: does the stamp's
   ``onto`` leave the upstream's commits out of the landing?
7. The upstream already holds the change (squashed elsewhere): already landed, the
   checkout fast-forwarded to it, and ``remove`` agrees?
8. A branch with nothing of its own: nothing lands, nothing moves, ``remove`` agrees?
9. A branch that started from the upstream's tip and has nothing of its own, while the
   person's main is still behind: do ``remove`` and the sweep count it landed?
10. Where SHIP pushes the landing, does ``land`` say who watches CI, and say nothing where
   it does not, where nothing landed, or when the grant cannot be read?
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from core import build_workspace as bw
from scripts import session_worktree as sw

URL = "https://github.com/acme/lib.git"
LINES = "".join(f"line {i}\n" for i in range(1, 11))


def _g(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                          check=True).stdout.strip()


def _write_commit(repo: Path, name: str, text: str) -> str:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    _g(repo, "add", name)
    _g(repo, "commit", "-qm", f"{name}: {text.splitlines()[0] if text else ''}")
    return _g(repo, "rev-parse", "HEAD")


def _head(repo) -> str:
    return _g(repo, "rev-parse", "HEAD")


def _has(repo, commit) -> bool:
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, "HEAD"],
                          capture_output=True).returncode == 0


@pytest.fixture
def world(tmp_path, monkeypatch):
    """origin (bare) at A, the person's main checkout at A tracking origin/main, a second
    clone at A that pushes, and a session worktree on the person's checkout started at A."""
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    remote = tmp_path / "origin.git"
    _g(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(f'[url "{remote}"]\n\tinsteadOf = {URL}\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    person = tmp_path / "person"
    _g(tmp_path, "clone", "-q", URL, str(person))
    _g(person, "checkout", "-q", "-b", "main")
    _write_commit(person, "shared.txt", LINES)
    a = _write_commit(person, "a.txt", "a\n")
    _g(person, "push", "-q", "-u", "origin", "main")
    other = tmp_path / "other"
    _g(tmp_path, "clone", "-q", URL, str(other))
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sw"))
    monkeypatch.setattr(sw, "_build_dirs", lambda path: None)
    monkeypatch.setattr(bw, "state_dir", lambda: tmp_path / "build-dirs")
    out = sw.create(str(person), "fix")
    wt = Path(out["path"])
    assert _head(wt) == a
    return {"person": person, "other": other, "wt": wt, "a": a, "tmp": tmp_path}


def _push(world, name: str, text: str) -> str:
    other = world["other"]
    _g(other, "pull", "-q", "--ff-only", "origin", "main")
    sha = _write_commit(other, name, text)
    _g(other, "push", "-q", "origin", "main")
    return sha


def _record_build_dir(world) -> str:
    """The result ``ensure_session`` writes for the worktree, with a build dir on disk."""
    wt = world["wt"]
    d = world["tmp"] / "build" / "fix"
    d.mkdir(parents=True)
    f = bw.session_result_file(bw.session_owner(wt.parent.name, wt.name))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"repos": {wt.name: {"worktree": str(wt), "build_dir": str(d)}}}))
    return str(d)


def _edit_line(text: str, n: int, new: str) -> str:
    lines = text.splitlines(keepends=True)
    lines[n - 1] = new + "\n"
    return "".join(lines)


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_lands_on_the_upstream_tip_and_fast_forwards_the_checkout_through_it(world):
    _record_build_dir(world)
    _write_commit(world["wt"], "fix.txt", "fix\n")
    b = _push(world, "b.txt", "b\n")                       # upstream moved on other files
    got = sw.land(str(world["wt"]))
    person = world["person"]
    assert got["landed"] is True and _head(person) == got["new"]
    assert _g(person, "rev-parse", "HEAD^") == b           # on the upstream's tip, not on A
    assert (person / "b.txt").read_text() == "b\n" and (person / "fix.txt").read_text() == "fix\n"
    assert got["onto"] == b and _g(person, "rev-list", "--count", f"{b}..HEAD") == "1"
    assert got["upstream"] == f"origin/main at {b[:12]}"
    assert "rebuild" not in got and "hint" not in got      # no overlap: E2, no hint
    assert _g(person, "status", "--porcelain") == ""


def test_an_ignored_file_where_the_upstream_writes_does_not_keep_the_landing_local(world):
    """An ignored file is expendable to git's fast-forward, so the dry run lets it pass too."""
    person = world["person"]
    (person / ".gitignore").write_text("gen.out\n")
    _write_commit(world["wt"], "fix.txt", "fix\n")
    other = world["other"]
    _g(other, "pull", "-q", "--ff-only", "origin", "main")
    (other / "gen.out").write_text("upstream\n")
    _g(other, "add", "-f", "gen.out")
    _g(other, "commit", "-qm", "gen.out")
    _g(other, "push", "-q", "origin", "main")
    b = _g(other, "rev-parse", "HEAD")
    (person / ".git" / "info" / "exclude").write_text("gen.out\n.gitignore\n")
    (person / "gen.out").write_text("the person's generated file\n")
    got = sw.land(str(world["wt"]))
    assert got["landed"] is True and got["upstream"] == f"origin/main at {b[:12]}"
    assert _g(person, "rev-parse", "HEAD^") == b


# ── 2 ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("build_dir", ["there", "none", "removed"])
def test_an_upstream_change_to_the_same_file_hints_a_rebuild(world, build_dir):
    d = _record_build_dir(world) if build_dir != "none" else None
    if build_dir == "removed":                             # recorded, then swept away
        Path(d).rmdir()
    _write_commit(world["wt"], "shared.txt", _edit_line(LINES, 1, "line 1 by the fix"))
    b = _push(world, "shared.txt", _edit_line(LINES, 10, "line 10 upstream"))
    got = sw.land(str(world["wt"]))
    person = world["person"]
    assert got["landed"] is True and _g(person, "rev-parse", "HEAD^") == b
    text = (person / "shared.txt").read_text()
    assert "line 1 by the fix" in text and "line 10 upstream" in text
    if build_dir == "there":
        assert got["rebuild"] == {"files": ["shared.txt"], "build_dirs": {world["wt"].name: d}}
        assert d in got["hint"] and "SHIP" in got["hint"] and "shared.txt" in got["hint"]
    else:
        assert "rebuild" not in got and "hint" not in got


# ── 3 ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("case", ["fetch_fails", "main_has_its_own_commit", "main_uncommitted",
                                  "main_in_a_bisect", "untracked_where_upstream_writes",
                                  "untracked_file_where_upstream_makes_a_dir",
                                  "untracked_dir_where_upstream_makes_a_file", "hive"])
def test_without_a_landing_point_it_lands_on_the_local_main_as_before(world, case, monkeypatch):
    person = world["person"]
    _write_commit(world["wt"], "fix.txt", "fix\n")
    b = _push(world, "b.txt", "b\n")
    local, why = world["a"], None
    if case == "fetch_fails":
        _g(person, "remote", "set-url", "origin", str(world["tmp"] / "no-such-remote.git"))
        why = "fetching origin/main failed"
    elif case == "main_has_its_own_commit":
        local = _write_commit(person, "mine.txt", "mine\n")
        why = "the main checkout has commits origin/main lacks"
    elif case == "main_uncommitted":
        (person / "a.txt").write_text("being edited\n")
        why = "the main checkout may not follow its upstream: it has uncommitted changes"
    elif case == "main_in_a_bisect":
        _g(person, "bisect", "start")
        why = "the main checkout may not follow its upstream: it is in the middle of BISECT_LOG"
    elif case == "untracked_where_upstream_writes":
        (person / "b.txt").write_text("the person's own b\n")     # untracked; upstream adds b.txt
        why = "b.txt"
    elif case == "untracked_file_where_upstream_makes_a_dir":
        b = _push(world, "docs/x.md", "x\n")
        (person / "docs").write_text("the person's notes\n")
        why = "docs"
    elif case == "untracked_dir_where_upstream_makes_a_file":
        b = _push(world, "out", "a file now\n")
        (person / "out").mkdir()
        (person / "out" / "a").write_text("the person's build output\n")
        why = "out"
    else:
        monkeypatch.setenv("SWARMAI_MODE", "hive")
        why = "on a Hive a landing never fetches its upstream"
    got = sw.land(str(world["wt"]))
    if case.startswith("untracked_"):       # git's own words, naming the path in the way
        assert got["landed"] is True and got["upstream"].startswith(
            "a fast-forward of the main checkout to ") and f"'{why}'" in got["upstream"]
    else:
        assert got["landed"] is True and got["upstream"] == why
    assert _g(person, "rev-parse", "HEAD^") == local and got["onto"] == local
    assert not _has(person, b)                              # the upstream's commit not brought in
    if case == "main_uncommitted":
        assert (person / "a.txt").read_text() == "being edited\n"
    if case == "untracked_where_upstream_writes":
        assert (person / "b.txt").read_text() == "the person's own b\n"


# ── 4 ────────────────────────────────────────────────────────────────────────
def test_a_conflict_with_the_upstream_leaves_main_and_the_worktree_as_they_were(world):
    wt, person = world["wt"], world["person"]
    tip = _write_commit(wt, "shared.txt", _edit_line(LINES, 3, "line 3 by the fix"))
    _push(world, "shared.txt", _edit_line(LINES, 3, "line 3 upstream"))
    with pytest.raises(sw.Refused, match=r"conflict in shared\.txt"):
        sw.land(str(wt))
    assert _head(person) == world["a"] and _g(person, "status", "--porcelain") == ""
    assert _head(wt) == tip and _g(wt, "status", "--porcelain") == ""
    assert _g(wt, "symbolic-ref", "HEAD").startswith("refs/heads/session/")   # no rebase left open


# ── 5 ────────────────────────────────────────────────────────────────────────
def test_another_session_landing_while_this_one_fetched_is_refused(world, monkeypatch):
    wt, person = world["wt"], world["person"]
    _write_commit(wt, "fix.txt", "fix\n")
    _push(world, "b.txt", "b\n")
    real = sw._landing_point
    moved = {}

    def landing_point_then_another_landing(*a, **k):
        got = real(*a, **k)
        # another session fast-forwards main onto the same upstream tip plus its own commit
        _g(person, "merge", "-q", "--ff-only", "origin/main")
        moved["sha"] = _write_commit(person, "theirs.txt", "theirs\n")
        return got

    monkeypatch.setattr(sw, "_landing_point", landing_point_then_another_landing)
    tip = _head(wt)
    with pytest.raises(sw.Refused, match=r"moved while landing.*the branch is back at"):
        sw.land(str(wt))
    assert _head(person) == moved["sha"]                     # nothing merged
    assert _head(wt) == tip and _g(wt, "status", "--porcelain") == ""   # not left on the upstream



def test_a_main_checkout_switched_to_another_branch_while_landing_is_refused(world, monkeypatch):
    """The merge fast-forwards the branch HEAD names: a person who switched branches
    while the landing fetched would get the landing on that branch, reported as main's."""
    wt, person = world["wt"], world["person"]
    _write_commit(wt, "fix.txt", "fix\n")
    _push(world, "b.txt", "b\n")
    real = sw._landing_point

    def landing_point_then_a_switch(*a, **k):
        got = real(*a, **k)
        _g(person, "switch", "-q", "-c", "tmp")
        return got

    monkeypatch.setattr(sw, "_landing_point", landing_point_then_a_switch)
    before = _head(person)
    with pytest.raises(sw.Refused, match=r"no longer has main checked out"):
        sw.land(str(wt))
    assert _head(person) == before and _g(person, "rev-parse", "main") == before

# ── 6 ────────────────────────────────────────────────────────────────────────
def test_a_branch_from_the_upstream_tip_stamps_onto_its_fork_not_the_lagging_main(world):
    person = world["person"]
    c = _push(world, "c.txt", "c\n")
    wt = Path(sw.create(str(person), "later")["path"])      # starts at C; main stays at A
    assert _head(wt) == c and _head(person) == world["a"]
    _write_commit(wt, "fix.txt", "fix\n")
    _g(person, "remote", "set-url", "origin", str(world["tmp"] / "no-such-remote.git"))
    got = sw.land(str(wt))                                    # no fetch: as before, no rebase
    assert got["landed"] is True and got["upstream"] == "fetching origin/main failed"
    assert _g(person, "rev-parse", "HEAD^") == c
    assert got["onto"] == c and _g(person, "rev-list", "--count", f"{got['onto']}..HEAD") == "1"


# ── 7 ────────────────────────────────────────────────────────────────────────
def test_an_already_landed_change_stays_landed_while_another_landing_runs(world, monkeypatch):
    from core import run_worktree as rw
    from tests.test_landing_lock import _another_landing
    monkeypatch.setattr(rw, "INTEGRATE_LOCK_TIMEOUT_S", 0.2)
    wt, person = world["wt"], world["person"]
    _write_commit(wt, "fix.txt", "fix\n")
    _push(world, "b.txt", "b\n")
    _push(world, "fix.txt", "fix\n")                         # the same change, another commit
    with _another_landing(person):
        got = sw.land(str(wt))
    assert got["already_landed"] is True and "another landing" in got["fast_forward"]
    assert _head(person) == world["a"]


def test_a_change_the_upstream_already_holds_is_already_landed(world):
    wt, person = world["wt"], world["person"]
    _write_commit(wt, "fix.txt", "fix\n")
    other = world["other"]                                   # squashed with more, pushed elsewhere
    _g(other, "pull", "-q", "--ff-only", "origin", "main")
    (other / "fix.txt").write_text("fix\n")
    (other / "b.txt").write_text("b\n")
    _g(other, "add", "fix.txt", "b.txt")
    _g(other, "commit", "-qm", "squash of the fix")
    _g(other, "push", "-q", "origin", "main")
    got = sw.land(str(wt))
    assert got["landed"] is False and got["already_landed"] is True
    up = _g(person, "rev-parse", "origin/main")
    assert got["upstream"] == f"origin/main at {up[:12]}" and got["fast_forward"] == up
    assert _head(person) == up and (person / "fix.txt").read_text() == "fix\n"
    assert sw.remove(str(wt))["branch_deleted"].startswith("session/")   # remove agrees


# ── 8 ────────────────────────────────────────────────────────────────────────
def test_a_branch_with_nothing_of_its_own_lands_nothing(world):
    wt, person = world["wt"], world["person"]
    _push(world, "b.txt", "b\n")
    got = sw.land(str(wt))
    assert got["landed"] is False and "already_landed" not in got
    assert _head(person) == world["a"] and _head(wt) == world["a"]       # nothing moved
    assert sw.remove(str(wt))["branch_deleted"].startswith("session/")


# ── 9 ────────────────────────────────────────────────────────────────────────
def test_a_branch_from_the_upstream_tip_with_nothing_of_its_own_counts_landed(world):
    person = world["person"]
    c = _push(world, "c.txt", "c\n")
    wt = Path(sw.create(str(person), "idle")["path"])        # starts at C; main stays at A
    assert _head(wt) == c and _head(person) == world["a"]
    branch = _g(wt, "rev-parse", "--abbrev-ref", "HEAD")
    assert sw.landed_on(person, c, "refs/heads/main") == "ancestor"
    assert sw.remove(str(wt))["branch_deleted"] == branch
    assert _head(person) == world["a"]                       # the person's checkout untouched


@pytest.mark.parametrize("grant", ["auto", "off", "unreadable"])
def test_land_says_who_watches_ci_only_where_ship_pushes(world, monkeypatch, grant):
    from core import ship_policy

    def grants(repo, branch):
        assert (Path(repo).resolve(), branch) == (world["person"].resolve(), "main")
        if grant == "unreadable":
            raise OSError("no")
        return grant == "auto"
    monkeypatch.setattr(ship_policy, "grants_push", grants)
    assert "ci" not in sw.land(str(world["wt"]))           # nothing of its own yet
    _write_commit(world["wt"], "mine.txt", "mine\n")
    out = sw.land(str(world["wt"]))
    assert out["landed"] is True
    if grant == "auto":
        assert "end the turn" in out["ci"] and "Do not poll CI" in out["ci"], out
    else:
        assert "ci" not in out, out
