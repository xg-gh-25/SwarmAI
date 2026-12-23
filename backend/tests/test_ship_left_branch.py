"""Tests for the landings whose commits left the branch (core/ship_ledger
``_reconcile_left`` and ``unshipped``) and the readers of what is still unshipped
(core/ship_ci ``status``, core/ship_engine ``status``, core/swarm_out_wake ``_recorded``).

Method: real git repositories in tmp_path, with a local bare repository as ``origin``; a
"re-land" resets the local branch and makes the same change again under another sha, which
then reaches origin (as a session re-landing after an exposure-scan hold, or SHIP rebasing
before its push, does). Questions answered:
- a landing re-landed with a reworded message (the same patch) closes as shipped, naming the
  origin commit;
- a landing whose patch changed but whose change is in origin's tree closes as shipped;
- a landing reset away with nothing on origin keeps its state and is reported left_branch,
  by both status readers, and counted apart;
- a scan-held landing whose change reached origin under another sha closes and its hold
  clears;
- a landing still on the branch is untouched; one back on the branch is no longer left;
- a landing whose commits are gone is left_branch, with no tree check;
- the decision is made once per origin tip (no git for it again on the same tip), with at
  most one merge-tree per landing, and never writes a ref, the index or the working tree;
- ship_ci.status and ship_engine.status agree on the same ledger;
- a red's re-wake names only a held landing the local branch still holds, and says when the
  fix itself was closed (its change reached origin) or left the branch;
- an owner's hold is never dropped: the landing keeps it (``reached``) and closes once
  released; a git failure, a branch moving or a hold changing during the decision decides
  nothing; the decisions are bounded per pass and stop after the re-check window.
"""
from __future__ import annotations

import hashlib
import os
import subprocess

import pytest

from core import app_session_id as asi
from core import ship_ci, ship_engine, ship_ledger

SID = "11111111-2222-3333-4444-555555555555"
KEY = asi.session_key(SID)


def _g(cwd, *a, env=None):
    return subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *a], check=True,
                          capture_output=True, text=True, env={**os.environ, **(env or {})}).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    for k in ("SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION", "SWARMAI_MODE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(ship_ci, "live_sessions", lambda: {})


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """A checkout whose origin is a local bare repository holding its first commit, bound
    to a Brain (ship_ledger.bound_repos stubbed to it)."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    _g(r, "checkout", "-q", "-B", "main")
    (r / "a.txt").write_text("a\n")
    _g(r, "add", "-A")
    _g(r, "commit", "-qm", "init")
    _g(r, "push", "-q", "origin", "main")
    _g(r, "branch", "-q", "--set-upstream-to=origin/main", "main")
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    monkeypatch.setattr(ship_ci, "_bound", lambda: [(r, "main")])
    return r


def _head(repo, ref="main") -> str:
    return _g(repo, "rev-parse", ref).strip()


def _land(repo, name, files=None) -> str:
    """One session landing on main (session_worktree's stamp); returns the new tip."""
    onto = _head(repo)
    branch = f"session/{KEY}-{name}"
    _g(repo, "checkout", "-q", "-b", branch)
    for path, text in (files or {f"{name}.txt": name + "\n"}).items():
        (repo / path).write_text(text)
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", name)
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", branch,
       env={"GIT_REFLOG_ACTION": f"swarm-land {branch} session={KEY} turn=none onto={onto}"})
    return _head(repo)


def _to_origin(repo, files, msg) -> str:
    """One commit with *files* on origin's tip, pushed to origin (as SHIP's push would) and
    fetched; the local branch is not moved. Returns its sha."""
    _g(repo, "fetch", "-q", "origin")
    _g(repo, "checkout", "-q", "-B", "side", "origin/main")
    for path, text in files.items():
        (repo / path).write_text(text)
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", msg)
    sha = _head(repo, "side")
    _g(repo, "push", "-q", "origin", "side:main")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "branch", "-q", "-D", "side")
    _g(repo, "fetch", "-q", "origin")
    return sha


def _follow_origin(repo) -> None:
    """The local branch rewritten to origin's tip (the re-land's reset)."""
    _g(repo, "reset", "-q", "--hard", "origin/main")


def _lg(repo, new) -> dict:
    return next(lg for lg in ship_ledger.load(repo)["landings"] if lg["new"] == new)


def _ci_repo(repo) -> dict:
    return ship_ci.status(None, session=None, person=True)["repos"][0]


# ── closing what reached origin ─────────────────────────────────────────────

def test_relanded_with_reworded_message_closes_as_shipped(repo):
    a = _land(repo, "one")
    ship_ledger.refresh(repo, "main")
    # another change reaches origin first; the landing is reset away for the re-land
    there = _to_origin(repo, {"two.txt": "two\n"}, "two")
    _follow_origin(repo)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "landed" and lg["left_branch"] is True
    # the session re-lands the same patch with another message, and it reaches origin
    _g(repo, "cherry-pick", a)
    _g(repo, "commit", "-q", "--amend", "-m", "one: reworded after the scan hold")
    same = _head(repo)
    _g(repo, "push", "-q", "origin", "main")
    _g(repo, "fetch", "-q", "origin")
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "shipped"
    assert f"reached origin as {same[:12]}" in lg["why"]
    assert lg["history"][-1]["state"] == "shipped" and lg["history"][-1]["why"] == lg["why"]
    assert lg["left_branch"] is False
    assert there != same


def test_rebased_with_changed_patch_closes_when_its_change_is_in_origins_tree(repo):
    b = _land(repo, "b", {"b.txt": "b\n"})
    ship_ledger.refresh(repo, "main")
    # its one added file reached origin folded into another commit (a different patch-id)
    _to_origin(repo, {"b.txt": "b\n", "c.txt": "c\n"}, "c, with b folded in")
    _follow_origin(repo)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, b)
    assert lg["state"] == "shipped"
    assert "its change is in origin's tree" in lg["why"]
    assert lg["history"][-1]["state"] == "shipped"


def test_scan_held_landing_whose_change_reached_origin_closes_and_its_hold_clears(repo):
    a = _land(repo, "one")
    led = ship_ledger.refresh(repo, "main")
    lid = next(lg["id"] for lg in led["landings"] if lg["new"] == a)
    ship_ledger.hold(repo, lid, "the terms scan found an internal name", by="scan",
                     facts={"logs": [], "missing": []})
    assert _lg(repo, a)["state"] == "held"
    _follow_origin(repo)
    _g(repo, "cherry-pick", a)
    _g(repo, "commit", "-q", "--amend", "-m", "one, without the internal name in its message")
    _g(repo, "push", "-q", "origin", "main")
    _g(repo, "fetch", "-q", "origin")
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "shipped" and lg["hold"] is None
    assert "scan hold is moot" in lg["why"]


# ── what stays ──────────────────────────────────────────────────────────────

def test_reset_away_with_nothing_on_origin_stays_and_is_left_branch(repo):
    gone = _land(repo, "gone")
    ship_ledger.refresh(repo, "main")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, gone)
    assert lg["state"] == "landed"
    assert lg["left_branch"] is True and lg["left_checked"] == _head(repo, "origin/main")
    assert "its work may be lost" in lg["history"][-1]["why"]
    # both readers show it, as left the branch, never as waiting
    r = _ci_repo(repo)
    assert [(x["last"], x["left_branch"]) for x in r["landings"]] == [(gone[:12], True)]
    assert r["counts"] == {"left_branch": 1}
    rows = ship_engine.status(repo)["unshipped"]
    assert [(x["new"], x["left_branch"]) for x in rows] == [(gone, True)]


def test_landing_still_on_the_branch_is_untouched(repo):
    kept = _land(repo, "kept")
    ship_ledger.refresh(repo, "main")
    _to_origin(repo, {"other.txt": "o\n"}, "someone else's work")     # origin moves
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, kept)
    assert lg["state"] == "landed" and lg["history"] == []
    assert "left_branch" not in lg and "left_checked" not in lg
    r = _ci_repo(repo)
    assert [(x["last"], x["left_branch"]) for x in r["landings"]] == [(kept[:12], False)]
    assert r["counts"] == {"landed": 1}


def test_a_landing_back_on_the_branch_is_no_longer_left(repo):
    a = _land(repo, "one")
    ship_ledger.refresh(repo, "main")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    ship_ledger.refresh(repo, "main")
    assert _lg(repo, a)["left_branch"] is True
    _g(repo, "reset", "-q", "--hard", a)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["left_branch"] is False and "left_checked" not in lg
    assert lg["history"][-1]["why"] == "back on the branch"


def test_left_landing_whose_commits_are_gone_is_left_branch_without_a_tree_check(repo, monkeypatch):
    a = _land(repo, "one")
    ship_ledger.refresh(repo, "main")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    _g(repo, "branch", "-q", "-D", f"session/{KEY}-one")
    _g(repo, "reflog", "expire", "--expire=now", "--all")
    _g(repo, "gc", "-q", "--prune=now")
    assert subprocess.run(["git", "-C", str(repo), "cat-file", "-e", a]).returncode != 0
    calls = []
    real = ship_ledger._git
    monkeypatch.setattr(ship_ledger, "_git", lambda r, *a, **k: (calls.append(a[0]), real(r, *a, **k))[1])
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "landed" and lg["left_branch"] is True
    assert "merge-tree" not in calls


# ── cost and side effects ───────────────────────────────────────────────────

def _count_git(monkeypatch) -> dict:
    """The git processes the reconcile runs (``git``: each ``_git`` call's subcommand;
    ``patch_ids``: each ``_patch_ids`` call, two processes), not refresh's own reflog reads."""
    seen = {"git": [], "patch_ids": 0, "inside": False}
    real_git, real_pids, real_rec = ship_ledger._git, ship_ledger._patch_ids, ship_ledger._reconcile_left

    def git(r, *a, **k):
        if seen["inside"]:
            seen["git"].append(a[0])
        return real_git(r, *a, **k)

    def rec(*a, **k):
        seen["inside"] = True
        try:
            return real_rec(*a, **k)
        finally:
            seen["inside"] = False
    monkeypatch.setattr(ship_ledger, "_reconcile_left", rec)

    def pids(*a, **k):
        seen["patch_ids"] += 1
        return real_pids(*a, **k)
    monkeypatch.setattr(ship_ledger, "_git", git)
    monkeypatch.setattr(ship_ledger, "_patch_ids", pids)
    return seen


def test_the_decision_is_not_recomputed_for_the_same_origin_tip(repo, monkeypatch):
    lost = []
    for name in ("x", "y", "z"):        # three landings, each reset away before the next
        lost.append(_land(repo, name))
        _g(repo, "reset", "-q", "--hard", "HEAD~1")
    seen = _count_git(monkeypatch)
    ship_ledger.refresh(repo, "main")
    # at most one merge-tree per landing, the rest shared by the pass
    assert seen["git"].count("merge-tree") == 3
    shared = [c for c in seen["git"] if c != "merge-tree"]
    assert len(shared) <= 8 and seen["patch_ids"] == 2      # the pass's own, whatever the count
    assert all(_lg(repo, n)["left_branch"] for n in lost)
    # the same origin tip: nothing is decided again
    seen["git"].clear()
    seen["patch_ids"] = 0
    ship_ledger.refresh(repo, "main")
    assert "merge-tree" not in seen["git"] and seen["patch_ids"] == 0
    # a new origin tip: each is decided once more against it
    tip = _to_origin(repo, {"o.txt": "o\n"}, "origin moves")
    seen["git"].clear()
    ship_ledger.refresh(repo, "main")
    assert seen["git"].count("merge-tree") == 3
    assert len([c for c in seen["git"] if c != "merge-tree"]) == len(shared)
    assert all(_lg(repo, n)["left_checked"] == tip for n in lost)


def test_the_decision_leaves_worktree_index_and_refs_alone(repo):
    b = _land(repo, "b", {"b.txt": "b\n"})
    ship_ledger.refresh(repo, "main")
    _to_origin(repo, {"b.txt": "b\n", "c.txt": "c\n"}, "c, with b folded in")
    _follow_origin(repo)
    (repo / "wip.txt").write_text("the person's uncommitted work\n")
    _g(repo, "add", "wip.txt")
    (repo / "a.txt").write_text("edited, not staged\n")
    refs = _g(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    status = _g(repo, "status", "--porcelain")
    index = hashlib.sha256((repo / ".git" / "index").read_bytes()).hexdigest()
    ship_ledger.refresh(repo, "main")
    assert _lg(repo, b)["state"] == "shipped"           # the tree check ran
    assert _g(repo, "for-each-ref", "--format=%(refname) %(objectname)") == refs
    assert _g(repo, "status", "--porcelain") == status
    assert hashlib.sha256((repo / ".git" / "index").read_bytes()).hexdigest() == index


# ── one predicate, every reader ─────────────────────────────────────────────

def test_ci_status_and_engine_status_agree(repo):
    lost = _land(repo, "lost")
    ship_ledger.refresh(repo, "main")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    closed = _land(repo, "closed")
    ship_ledger.refresh(repo, "main")
    _follow_origin(repo)
    _g(repo, "cherry-pick", closed)
    _g(repo, "commit", "-q", "--amend", "-m", "closed, reworded")
    _g(repo, "push", "-q", "origin", "main")
    _g(repo, "fetch", "-q", "origin")
    kept = _land(repo, "kept")
    ship_ledger.refresh(repo, "main")
    assert _lg(repo, closed)["state"] == "shipped"
    ci = _ci_repo(repo)
    engine = ship_engine.status(repo)["unshipped"]
    led = ship_ledger.load(repo)
    by_id = {lg["id"]: lg for lg in led["landings"]}
    ci_above = [(x["id"], x["left_branch"]) for x in ci["landings"] if not x["on_remote"]]
    engine_rows = [(x["id"], x["left_branch"]) for x in reversed(engine)]
    assert ci_above == engine_rows
    assert {by_id[i]["new"]: left for i, left in ci_above} == {kept: False, lost: True}
    assert _lg(repo, closed)["id"] not in {i for i, _ in ci_above}
    # the counts the desktop sums are exactly the rows listed
    assert sum(n for k, n in ci["counts"].items() if k != "shipped") == len(ci["landings"])
    assert ci["counts"]["left_branch"] == 1 and ci["counts"]["shipped"] >= 1


def test_a_rewake_names_only_a_held_landing_the_branch_still_holds(repo):
    from core import swarm_out_wake
    h = _land(repo, "h")
    led = ship_ledger.refresh(repo, "main")
    held_id = next(lg["id"] for lg in led["landings"] if lg["new"] == h)
    ship_ledger.hold(repo, held_id, "not sure the schema change is safe")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")      # the held work left the branch
    f = _land(repo, "fix")
    led = ship_ledger.refresh(repo, "main")
    fix_id = next(lg["id"] for lg in led["landings"] if lg["new"] == f)
    red = {"repo": str(repo), "branch": "main", "fixes": [{"landing": fix_id, "at": 1}]}
    text = swarm_out_wake._recorded(red)
    assert held_id not in text and "SHIP pushes it on a coming pass" in text
    # held on the branch, it is named
    ship_ledger.hold(repo, fix_id, "wait for the migration")
    assert fix_id in swarm_out_wake._recorded(red).split("SHIP holds the landing", 1)[1]


# ── review fixes: owner holds, failures, races, bounds, the fix's own state ─

def _relanded(repo, new, msg):
    """*new*'s patch re-landed under another sha and pushed; the branch follows origin."""
    _follow_origin(repo)
    _g(repo, "cherry-pick", new)
    _g(repo, "commit", "-q", "--amend", "-m", msg)
    _g(repo, "push", "-q", "origin", "main")
    _g(repo, "fetch", "-q", "origin")


def test_an_owner_held_landing_keeps_its_hold_until_released_then_closes(repo):
    a = _land(repo, "one")
    led = ship_ledger.refresh(repo, "main")
    lid = next(lg["id"] for lg in led["landings"] if lg["new"] == a)
    ship_ledger.hold(repo, lid, "not sure the schema change is safe")
    _relanded(repo, a, "one, reworded")
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "held" and lg["hold"]["by"] == "owner"       # the owner's to release
    assert "reached origin as" in lg["reached"] and lg["left_branch"] is False
    # its change is on origin: neither status reader shows it as unshipped
    assert lid not in {x["id"] for x in _ci_repo(repo)["landings"]}
    assert lid not in {x["id"] for x in ship_engine.status(repo)["unshipped"]}
    ship_ledger.release_hold(repo, lid)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "shipped" and "reached" not in lg


def test_contained_raises_when_git_cannot_answer(repo, monkeypatch):
    a = _land(repo, "one")
    real = ship_ledger._git
    monkeypatch.setattr(ship_ledger, "_git", lambda r, *x, **k: (128, "") if x[0] == "rev-list"
                        else real(r, *x, **k))
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger._contained(repo, [a], _head(repo))


def test_a_git_failure_decides_nothing(repo, monkeypatch):
    kept = _land(repo, "kept")
    ship_ledger.refresh(repo, "main")
    before = _lg(repo, kept)

    def broken(*a, **k):
        raise ship_ledger.LedgerError("git rev-list failed in work")
    monkeypatch.setattr(ship_ledger, "_contained", broken)
    assert ship_ledger._reconcile_left(repo, "main", _head(repo, "origin/main")) is None
    assert _lg(repo, kept) == before


def test_nothing_is_written_when_the_branch_moves_during_the_decision(repo, monkeypatch):
    gone = _land(repo, "gone")
    ship_ledger.refresh(repo, "main")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    real = ship_ledger._decide_left

    def moving(*a, **k):
        out = real(*a, **k)
        _land(repo, "meanwhile")                 # a session lands while git decides
        return out
    monkeypatch.setattr(ship_ledger, "_decide_left", moving)
    assert ship_ledger._reconcile_left(repo, "main", _head(repo, "origin/main")) is None
    assert "left_branch" not in _lg(repo, gone)


def test_a_hold_changed_during_the_decision_waits_for_the_next_pass(repo, monkeypatch):
    a = _land(repo, "one")
    led = ship_ledger.refresh(repo, "main")
    lid = next(lg["id"] for lg in led["landings"] if lg["new"] == a)
    _relanded(repo, a, "one, reworded")
    real = ship_ledger._decide_left

    def holding(*x, **k):
        out = real(*x, **k)
        ship_ledger.hold(repo, lid, "wait: I am not sure")   # the owner holds it meanwhile
        return out
    monkeypatch.setattr(ship_ledger, "_decide_left", holding)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "held" and lg["hold"]["by"] == "owner" and "left_checked" not in lg


def test_the_decisions_are_bounded_per_pass_and_in_time(repo, monkeypatch):
    lost = []
    for name in ("x", "y", "z"):
        lost.append(_land(repo, name))
        _g(repo, "reset", "-q", "--hard", "HEAD~1")
    monkeypatch.setattr(ship_ledger, "LEFT_MAX_PER_PASS", 2)
    ship_ledger.refresh(repo, "main")
    # the newest two first; the oldest waits, shown as left the branch meanwhile
    assert ["left_checked" in _lg(repo, n) for n in lost] == [False, True, True]
    assert all(x["left_branch"] for x in _ci_repo(repo)["landings"])
    ship_ledger.refresh(repo, "main")
    assert all("left_checked" in _lg(repo, n) for n in lost)
    # past the re-check window, a new origin tip decides nothing again
    monkeypatch.setattr(ship_ledger, "LEFT_RECHECK_S", -1)
    seen = _count_git(monkeypatch)
    _to_origin(repo, {"o.txt": "o\n"}, "origin moves")
    ship_ledger.refresh(repo, "main")
    assert "merge-tree" not in seen["git"] and seen["patch_ids"] == 0


def test_a_first_decision_goes_before_re_checks(repo, monkeypatch):
    monkeypatch.setattr(ship_ledger, "LEFT_MAX_PER_PASS", 1)
    older = _land(repo, "older")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    newer = _land(repo, "newer")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    ship_ledger.refresh(repo, "main")             # the one decision: the newest
    assert "left_checked" in _lg(repo, newer) and "left_checked" not in _lg(repo, older)
    _to_origin(repo, {"o.txt": "o\n"}, "origin moves")   # the newer one is due a re-check
    ship_ledger.refresh(repo, "main")
    assert "left_checked" in _lg(repo, older)


def test_a_rewake_says_so_when_the_branch_cannot_be_read(repo, monkeypatch):
    from core import swarm_out_wake
    f = _land(repo, "fix")
    led = ship_ledger.refresh(repo, "main")
    fix_id = next(lg["id"] for lg in led["landings"] if lg["new"] == f)

    def broken(*a, **k):
        raise ship_ledger.LedgerError("git rev-list failed in work")
    monkeypatch.setattr(ship_ledger, "unshipped", broken)
    text = swarm_out_wake._recorded(_fix_red(repo, fix_id))
    assert "could not be read" in text and "SHIP pushes it" not in text


def _fix_red(repo, fix_id):
    return {"repo": str(repo), "branch": "main", "fixes": [{"landing": fix_id, "at": 1}]}


def test_a_rewake_says_a_closed_fix_reached_origin(repo):
    from core import swarm_out_wake
    f = _land(repo, "fix")
    led = ship_ledger.refresh(repo, "main")
    fix_id = next(lg["id"] for lg in led["landings"] if lg["new"] == f)
    _relanded(repo, f, "fix, reworded")
    ship_ledger.refresh(repo, "main")
    text = swarm_out_wake._recorded(_fix_red(repo, fix_id))
    assert "reached origin under another commit" in text and "SHIP pushes it" not in text


def test_a_rewake_says_a_fix_that_left_the_branch_must_land_again(repo):
    from core import swarm_out_wake
    f = _land(repo, "fix")
    led = ship_ledger.refresh(repo, "main")
    fix_id = next(lg["id"] for lg in led["landings"] if lg["new"] == f)
    _g(repo, "reset", "-q", "--hard", "HEAD~1")
    ship_ledger.refresh(repo, "main")
    text = swarm_out_wake._recorded(_fix_red(repo, fix_id))
    assert "left the branch" in text and "landed again" in text


# ── closed by hand (ship_engine.owner_close) ────────────────────────────────

from core.caller_identity import PERSON, Caller, CallerRefused  # noqa: E402


def _edited_reland(repo, name):
    """A landing held by a scan, then reset away and landed again with its content edited
    (the internal name taken out), which reaches origin: neither the patch-ids nor the tree
    check can match it. Returns (its landing id, its sha, the origin commit)."""
    a = _land(repo, name, {f"{name}.txt": "uses internal-name\n"})
    led = ship_ledger.refresh(repo, "main")
    lid = next(lg["id"] for lg in led["landings"] if lg["new"] == a)
    ship_ledger.hold(repo, lid, "the terms scan found an internal name", by="scan",
                     facts={"logs": [], "missing": []})
    _follow_origin(repo)
    there = _to_origin(repo, {f"{name}.txt": "uses a placeholder\n"}, f"{name}, scrubbed")
    _follow_origin(repo)
    ship_ledger.refresh(repo, "main")
    lg = _lg(repo, a)
    assert lg["state"] == "held" and lg["left_branch"] is True          # SHIP cannot tell
    return lid, a, there


def test_an_edited_reland_is_closed_by_naming_its_origin_commit(repo):
    lid, a, there = _edited_reland(repo, "one")
    out = ship_engine.owner_close(Caller("agent", SID), repo, lid, [there[:10]])
    lg = _lg(repo, a)
    assert out["landing"]["state"] == "shipped" and lg["state"] == "shipped"
    assert lg["hold"] is None and lg["left_branch"] is False
    assert f"reached origin as {there[:12]}" in lg["why"] and "scan hold is moot" in lg["why"]
    assert lg["closed"]["as"] == [there] and lg["closed"]["was"]["state"] == "held"
    assert ship_engine.status(repo)["unshipped"] == []
    ship_ledger.refresh(repo, "main")                                      # stays closed
    assert _lg(repo, a)["state"] == "shipped"


def test_a_close_is_refused_unless_the_named_commits_are_where_its_change_went(repo):
    lid, a, there = _edited_reland(repo, "one")
    other = _to_origin(repo, {"elsewhere.txt": "x\n"}, "another change")
    _follow_origin(repo)
    local = _land(repo, "local-only")                                      # not on origin
    ship_ledger.refresh(repo, "main")
    agent = Caller("agent", SID)
    for commits, says in (([other], "do not change one.txt"), ([local], "not on origin"),
                          (["0" * 40], "no commit"), ([], "name the origin commit")):
        with pytest.raises(ship_engine.ShipError, match=says):
            ship_engine.owner_close(agent, repo, lid, commits)
    with pytest.raises(ship_engine.ShipError, match="still on main"):     # SHIP sends it
        ship_engine.owner_close(agent, repo, _lg(repo, local)["id"], [there])
    with pytest.raises(CallerRefused):
        ship_engine.owner_close(Caller("job", "j"), repo, lid, [there])
    assert _lg(repo, a)["state"] == "held"                                 # nothing written
    ship_engine.owner_close(PERSON, repo, lid, [there])
    with pytest.raises(ship_engine.ShipError, match="already on origin"):
        ship_engine.owner_close(agent, repo, lid, [there])
