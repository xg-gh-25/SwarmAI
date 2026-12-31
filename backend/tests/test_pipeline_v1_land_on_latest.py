"""A local pipeline run lands on the latest upstream (design
docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.2, §4 test 4).

One question per test, through real runs (tests/pipeline_v1_rig.py) on a checkout whose
branch tracks a bare ``origin``:
- the checkout is only behind and the fetch works: is the worktree rebased onto the fetched
  commit, does a move under the same change keep the TEST report (E2), and
  does the person's checkout end on the landed commit, whose parent is that commit, with
  the fast-forward to it a move of its own?
- the upstream makes a part of the run's change itself, so that what is left is another
  change: does LG-1 ask for a new TEST report, and
  does the next attempt land on the same kept commit without fetching again?
- a fetch that fails, a checkout with commits of its own, a checkout in an operation, a
  kept commit the checkout has since moved past: does the run land as before (on the
  checkout's HEAD), with the reason in ``landing_onto``?
- on a Hive: is nothing fetched and the reason said?
- the upstream's commits conflict with the run: is it the ``merge_conflict`` path?
- LG-4 on the path that existed before: a run that started from the upstream's tip while the
  checkout stayed behind lands (the automatic and the person's landing), the checkout
  fast-forwarded to that start first.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.pipeline_v1_rig import SWARM, Rig, _git, write

pytestmark = pytest.mark.timeout(600)

BIG = "".join(f"value_{i} = {i}\n" for i in range(40))
REFLECT = {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path / "case", monkeypatch, profile="direct", extra={"backend/core/big.py": BIG})
    r.CHANGE = {**Rig.CHANGE, "backend/core/big.py": BIG.replace("value_1 = 1", "value_1 = 10").replace("value_20 = 20", "value_20 = 200")}
    origin = r.root / "origin.git"
    _git(r.root, "clone", "-q", "--bare", str(r.repo), str(origin))
    _git(r.repo, "remote", "add", "origin", str(origin))
    _git(r.repo, "fetch", "-q", "origin")
    _git(r.repo, "branch", "-q", "--set-upstream-to=origin/main", "main")
    r.other = r.root / "other"
    _git(r.root, "clone", "-q", str(origin), str(r.other))
    yield r
    if r.run_id:
        assert r.v1("status").get("ok") is True, "the event log no longer folds"


def _push(r: Rig, files: dict[str, str], message: str = "upstream moves") -> str:
    write(r.other, files)
    _git(r.other, "add", "-A")
    _git(r.other, "commit", "-q", "-m", message)
    _git(r.other, "push", "-q", "origin", "main")
    return _git(r.other, "rev-parse", "HEAD")


def _to_deliver(r: Rig) -> None:
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", REFLECT))


def _land(r: Rig) -> dict:
    return r.v1("land", "--message", "fix: swap the operands" + SWARM)


def _head(r: Rig, ref: str = "HEAD") -> str:
    return _git(r.repo, "rev-parse", ref)


def _check(r: Rig, check_id: str) -> dict:
    return [e["payload"] for e in r.events() if e["kind"] == "check"
            and e["payload"].get("check_id") == check_id][-1]


def _pin(r: Rig) -> dict:
    return json.loads((r.data / "state" / "pipeline_agent_audit" / "runs" / str(r.run_id)
                       / "landing_onto.json").read_text())


def _upstream_takes() -> str:
    """big.py as the upstream has it after it made one of the run's two edits itself (and one of
    its own): the rebase is clean, and what is left of the run's change is another change."""
    return BIG.replace("value_20 = 20", "value_20 = 200").replace("value_30 = 30", "value_30 = 300")


def test_a_checkout_only_behind_lands_on_the_fetched_upstream(rig):
    r = rig
    _to_deliver(r)
    start = _head(r)
    up = _push(r, {"elsewhere.py": "y = 1\n"})
    assert _head(r, "refs/remotes/origin/main") == start      # the checkout knows nothing yet
    out = _land(r)
    assert r.state()["landing"] == "landed", out
    assert out["landing_onto"]["repo"].startswith("onto the latest upstream, origin/main"), out
    assert _pin(r)["repo"]["sha"] == up
    assert _head(r, "HEAD^") == up and (r.repo / "elsewhere.py").is_file()
    lg1 = _check(r, "LG-1")
    assert lg1["passed"] and "tests carried over a main move" in lg1["detail"], lg1   # E2
    reflog = _git(r.repo, "reflog", "--format=%gs", "main")
    assert "swarm: fast-forward to the upstream the work started from" in reflog, reflog


def test_an_upstream_move_that_changes_the_runs_change_tests_again_and_never_fetches_again(rig):
    r = rig
    _to_deliver(r)
    up = _push(r, {"backend/core/big.py": _upstream_takes()})
    out = _land(r)
    assert out.get("ok") is False and str(out["failed"]["LG-1"]).startswith("base_moved:"), out
    step = r.v1("status")["next"]
    assert "report-tests" in step["command"] and step["landing_onto"]["repo"].startswith(
        "onto the latest upstream"), step
    later = _push(r, {"elsewhere.py": "y = 2\n"}, "upstream moves again")
    r.v1("report-tests", "--artifact", r.artifact("t1", r.report()))
    out = _land(r)
    assert r.state()["landing"] == "landed", out
    assert _head(r, "refs/remotes/origin/main") == up != later, "fetched again"
    assert _head(r, "HEAD^") == up


def test_a_kept_commit_the_checkout_moved_past_gives_way_to_its_head(rig):
    """The person pulled between two attempts: the kept commit no longer holds
    (upstream_start.landing_point_holds), so the landing rebases onto the checkout's HEAD,
    as before, and says why."""
    r = rig
    _to_deliver(r)
    _push(r, {"backend/core/big.py": _upstream_takes()})
    out = _land(r)
    assert out.get("ok") is False and str(out["failed"]["LG-1"]).startswith("base_moved:"), out
    later = _push(r, {"elsewhere.py": "y = 2\n"}, "upstream moves again")
    _git(r.repo, "pull", "-q", "--ff-only")
    assert _head(r) == later
    r.v1("report-tests", "--artifact", r.artifact("t1", r.report()))
    out = _land(r)
    assert r.state()["landing"] == "landed", out
    assert "moved past" in out["landing_onto"]["repo"], out
    assert _head(r, "HEAD^") == later


@pytest.mark.parametrize("case", ["fetch_fails", "own_commits", "in_operation"])
def test_a_checkout_that_may_not_follow_lands_as_before_and_says_why(rig, case):
    r = rig
    _to_deliver(r)
    _push(r, {"elsewhere.py": "y = 1\n"})
    why = {"fetch_fails": "fetching origin/main failed",
           "own_commits": "the main checkout has commits origin/main lacks",
           "in_operation": "in the middle of BISECT_LOG"}[case]
    if case == "fetch_fails":
        _git(r.repo, "remote", "set-url", "origin", str(r.root / "gone.git"))
    elif case == "own_commits":
        r.commit_on_main({"mine.py": "m = 1\n"}, "the person's own commit")
    else:
        (Path(_git(r.repo, "rev-parse", "--absolute-git-dir")) / "BISECT_LOG").write_text("")
    before = _head(r)
    out = _land(r)
    assert r.state()["landing"] == "landed", out
    assert why in out["landing_onto"]["repo"], out
    assert _head(r, "HEAD^") == before                  # on the checkout's HEAD, as before
    assert not (r.repo / "elsewhere.py").exists()


def test_a_conflict_with_the_upstream_is_the_merge_conflict_path(rig):
    r = rig
    _to_deliver(r)
    _push(r, {"backend/core/mod.py": "def add(a, b):\n    return a + b + 0\n"})
    out = _land(r)
    assert out.get("ok") is False and str(out["failed"]["LG-4"]).startswith("merge_conflict:"), out
    assert _check(r, "LG-4").get("cause") == "merge_conflict"


def test_on_a_hive_a_landing_never_fetches(tmp_path, monkeypatch):
    from core import upstream_start
    r = Rig(tmp_path / "case", monkeypatch, profile="direct")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "clone", "-q", "--bare", str(r.repo), str(origin))
    _git(r.repo, "remote", "add", "origin", str(origin))
    _git(r.repo, "fetch", "-q", "origin")
    _git(r.repo, "branch", "-q", "--set-upstream-to=origin/main", "main")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(origin), str(other))
    write(other, {"up.py": "u = 1\n"})
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "up")
    _git(other, "push", "-q", "origin", "main")
    known = _git(r.repo, "rev-parse", "refs/remotes/origin/main")
    head = _git(r.repo, "rev-parse", "HEAD")
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    got = upstream_start.landing_point(r.repo, "refs/heads/main", head)
    assert got == {"sha": None, "why": "on a Hive a landing never fetches its upstream"}
    assert _git(r.repo, "rev-parse", "refs/remotes/origin/main") == known
    monkeypatch.delenv("SWARMAI_MODE")
    assert upstream_start.landing_point(r.repo, "refs/heads/main", head)["sha"] == \
        _git(other, "rev-parse", "HEAD")


@pytest.mark.parametrize("how", ["land", "run-land"])
def test_a_run_started_from_the_upstream_tip_lands_with_the_checkout_behind(rig, how):
    """LG-4 on the main-behind path: ``landing_bases`` is the run base when the checkout
    is only behind it on its upstream (run_worktree.landing_base), as ``run_bases`` is."""
    from tests.pipeline_v1_e2e_common import _prepare, _request
    r = rig
    behind = _head(r)
    up = _push(r, {"up.py": "u = 1\n"})                 # before create: the run starts at it
    r.create()
    if how == "land":
        r.drive(until="deliver")
        r.v1("reflect-prepare", "--artifact", r.artifact("reflect", REFLECT))
        out = _land(r)
    else:
        r.edit(Rig.CHANGE)
        assert r.v1("abandon", "--reason", "the person lands it").get("ok") is True
        out = _request(r, _prepare(r))
    assert out.get("ok") is True, out
    assert _check(r, "LG-4")["passed"], _check(r, "LG-4")
    assert _head(r, "HEAD^") == up and _git(r.repo, "merge-base", "--is-ancestor", behind, up) == ""


# ── review round 1 (correctness, security, concurrency) ─────────────────────────────────────
def _land_until_landed(r: Rig, tries: int = 4) -> dict:
    out: dict = {}
    for i in range(tries):
        out = _land(r)
        if r.state()["landing"] == "landed":
            return out
        assert "report-tests" in r.v1("status")["next"]["command"], out
        r.v1("report-tests", "--artifact", r.artifact(f"again{i}", r.report()))
    raise AssertionError(out)


def test_a_commit_of_the_persons_after_a_landing_on_the_upstream_is_landed_onto(rig):
    """The worktree was put on the kept upstream commit, that landing failed, then the
    person committed on main: the run goes back onto main's HEAD with only its own change
    (rebase --onto), as before this change, never refused."""
    r = rig
    _to_deliver(r)
    _push(r, {"backend/core/big.py": _upstream_takes()})
    out = _land(r)
    assert out.get("ok") is False and str(out["failed"]["LG-1"]).startswith("base_moved:"), out
    mine = r.commit_on_main({"mine.py": "m = 1\n"}, "the person's own commit")
    r.v1("report-tests", "--artifact", r.artifact("t1", r.report()))
    out = _land_until_landed(r)
    assert "moved past" in out["landing_onto"]["repo"], out
    assert _head(r, "HEAD^") == mine
    assert "value_30 = 30\n" in (r.repo / "backend/core/big.py").read_text()   # not upstream's
    assert "value_1 = 10\n" in (r.repo / "backend/core/big.py").read_text()    # the run's own


def test_a_failed_fetch_is_asked_again_at_the_next_attempt(rig):
    """A fetch that lost (a broken remote here; a ref lock held by the person's own fetch
    or another run's in life) keeps nothing: the next attempt fetches again."""
    r = rig
    _to_deliver(r)
    up = _push(r, {"elsewhere.py": "y = 1\n"})
    url = _git(r.repo, "remote", "get-url", "origin")
    _git(r.repo, "remote", "set-url", "origin", str(r.root / "gone.git"))
    r.v1("report-tests", "--artifact", r.artifact("red", r.report("fail")))
    out = _land(r)
    assert out.get("ok") is False and "fetching origin/main failed" in out["landing_onto"]["repo"], out
    _git(r.repo, "remote", "set-url", "origin", url)
    r.v1("report-tests", "--artifact", r.artifact("green", r.report()))
    out = _land(r)
    assert r.state()["landing"] == "landed", out
    assert _head(r, "HEAD^") == up and _pin(r)["repo"]["sha"] == up


def test_a_tracking_ref_written_from_the_worktree_never_moves_the_checkout(rig):
    """Security: a run's own commit X written into refs/remotes/origin/main makes it look
    like an upstream commit (the run's base then is X, hiding X's code from review); the
    landing accepts a base the checkout is behind only when the engine itself saw it after
    its own fetch (the run's recorded start, the kept landing commit)."""
    import os
    import subprocess
    r = rig
    r.create()
    start = _head(r)
    wt = r.worktree
    r.edit({**Rig.CHANGE, "hidden.py": "evil = 1\n"})
    env = {**os.environ, "GIT_INDEX_FILE": str(r.root / "forge.idx")}

    def g(*args: str, data: "str | None" = None) -> str:
        return subprocess.run(["git", "-C", str(wt), *args], env=env, input=data, text=True,
                              capture_output=True, check=True).stdout.strip()
    g("read-tree", start)
    blob = g("hash-object", "-w", "--stdin", data="evil = 1\n")
    g("update-index", "--add", "--cacheinfo", f"100644,{blob},hidden.py")
    forged = g("commit-tree", g("write-tree"), "-p", start, "-m", "upstream, honestly")
    _git(wt, "update-ref", "refs/remotes/origin/main", forged)
    _git(wt, "reset", "-q", "--soft", forged)
    assert r.v1("abandon", "--reason", "the person lands it").get("ok") is True
    out = r.v1("run-land", "--prepare", "--skip-tests", "--note", "accepted by XG")
    assert out.get("ok") is not True, out
    assert _check(r, "LG-4")["passed"] is False, _check(r, "LG-4")
    assert _head(r) == start and not (r.repo / "hidden.py").exists()


def test_catch_up_moves_the_checkout_only_to_a_trusted_base_it_is_behind(rig):
    from core.run_protocol import landing
    r = rig
    start = _head(r)
    up = _push(r, {"elsewhere.py": "y = 1\n"})
    _git(r.repo, "fetch", "-q", "origin")
    branch = "refs/heads/main"
    with pytest.raises(landing.LandingError, match="moved since the run's base"):
        landing._catch_up(str(r.repo), branch, up, ())            # not one the engine saw
    _git(r.repo, "update-ref", "refs/remotes/origin/main", start)  # the upstream dropped it
    with pytest.raises(landing.LandingError, match="moved since the run's base"):
        landing._catch_up(str(r.repo), branch, up, (up,))
    _git(r.repo, "update-ref", "refs/remotes/origin/main", up)
    assert _head(r) == start
    assert landing._catch_up(str(r.repo), branch, up, (up,)) is True and _head(r) == up
    assert landing._catch_up(str(r.repo), branch, up, (up,)) is False
    r.commit_on_main({"mine.py": "m = 1\n"})                     # moved on since phase 1
    with pytest.raises(landing.LandingError):
        landing._catch_up(str(r.repo), branch, up, (up,))
