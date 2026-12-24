"""Tests for core/ship_engine: SHIP, the daemon's automatic push through the decision
funnel's floors (design docs/design/2026-12-01-ship-loop.md §5, §8 row D, invariants 5-9).

Method: real git repositories in tmp_path, with a local bare repository as ``origin`` (no
test touches a real remote); real landings made the way the landing code makes them (a
fast-forward under a ``swarm-land`` reflog stamp); the real ledger, policy file and pass.
Only the owner readers of a Hive or run landing are stubbed (as in test_ship_ledger).

Questions answered:
- invariant 8: with the grant off nothing pushes and nothing is fetched;
- the end to end run: a session landing and a Hive-style landing ship from the refresh
  loop's pass with no click, an outside landing ships with them;
- invariant 6: a held landing and everything above it never ship; while the line is red
  only a prefix carrying a recorded fix or a revert ships;
- invariant 5: a diverged origin writes nothing to the checkout; no remote branch is ever
  created; a push origin refuses is not repeated until ``ship now``; a failing scan holds the
  first failing landing and pushes none of it, and the hold goes when the scan passes;
  no force push can be produced;
- no push rule waits for the person: a landing that changes ``[ship]``, a scan's own
  script or a file a scan reads ships on the next pass with no confirmation, the range
  still checked under origin's ``[ship]``; a ledger an older daemon wrote with a
  ``ship_change`` hold ships past it, and that hold is no Needs You item;
- a landing cannot loosen the scan that checks it: the scan's own script and the
  ``[ship] rules`` files are origin's in the scan tree (a rule origin lacks is absent), so a
  landing that rewrites the script or adds its finding to a baseline is held, while a false
  positive in the range-scan allowlist (the range's own) ships;
- floor 2's fetch only when a landing could ship: with no landing above the tracking ref
  on disk no fetch runs (the automatic pass and ``ship now``), with one, or with no
  tracking ref, the fetch runs and the pass ships as before; a fetch that moves origin
  reads CI of the new tip before floor 5 decides;
- invariant 9: a Hive never pushes;
- the settle window, the owner's hold through the engine, the re-entrant ledger lock.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from core import app_session_id as asi
from core import caller_identity, ship_engine, ship_git, ship_ledger, ship_policy
from core.caller_identity import Caller

SID = "11111111-2222-3333-4444-555555555555"
OTHER_SID = "99999999-2222-3333-4444-555555555555"
KEY = asi.session_key(SID)
DISPATCH = "so_aaaaaaaaaaaa"
HIVE_OWNER = "hive-owner-session"
PERSON = caller_identity.PERSON
AGENT = Caller("agent", SID)
OTHER_AGENT = Caller("agent", OTHER_SID)
LATER = 10 ** 10          # a "now" long after every landing: the settle window is over


def _g(cwd, *a, env=None, check=True):
    return subprocess.run(["git", "-C", str(cwd), *a], check=check, capture_output=True,
                          text=True, env={**os.environ, **(env or {})}).stdout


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
    from core import swarm_out
    rows = {DISPATCH: {"dispatch_id": DISPATCH, "dispatched_from": HIVE_OWNER}}

    def row_of(dispatch_id):
        if dispatch_id not in rows:
            raise swarm_out.SwarmOutError(f"no dispatch {dispatch_id!r}")
        return rows[dispatch_id]
    monkeypatch.setattr(swarm_out, "_log_row_of", row_of)
    getattr(ship_engine, "_RESULTS", {}).clear()        # scan results this process computed
    monkeypatch.setattr(ship_git, "_PERSON", [None])     # the person's git config, per test HOME
    monkeypatch.setattr(ship_git, "_CARRIED", {})        # and per checkout
    monkeypatch.setattr(ship_git, "_HOOKS", {"value": None, "known": False, "tried": False})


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
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    _g(r, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    _g(r, "branch", "-q", "--set-upstream-to=origin/main", "main")
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    return r


def _url(repo) -> str:
    """The URL the grant records for the fixture's checkout: its origin, a local path."""
    return str(repo.parent / "origin.git")


def _remote_calls(monkeypatch) -> list:
    """Every fetch and push SHIP's own git runs from here on (they still run)."""
    calls: list = []
    real_run, real_fetch = ship_git.run, ship_git.fetch
    monkeypatch.setattr(ship_git, "run", lambda r, args, *a, **k: (calls.append(list(args)),
                                                                  real_run(r, args, *a, **k))[1])
    monkeypatch.setattr(ship_git, "fetch", lambda r, b, args, *a, **k: (
        calls.append(list(args)), real_fetch(r, b, args, *a, **k))[1])
    return calls


def _origin(repo) -> str:
    return _g(repo.parent / "origin.git", "rev-parse", "main").strip()


def _head(repo) -> str:
    return _g(repo, "rev-parse", "main").strip()


def _land(repo, name, *, kind="session", body="", files=None, key=KEY) -> str:
    """One landing on main, made as the landing code makes it; returns the new tip."""
    onto = _head(repo)
    branch = f"session/{key}-{name}" if kind == "session" else f"tip-{name}"
    _g(repo, "checkout", "-q", "-b", branch)
    for path, text in (files or {f"{name}.txt": name + "\n"}).items():
        p = repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            p.unlink()
        else:
            p.write_text(text)
    _g(repo, "add", "-A")
    trailer = f"\n\nHive-Dispatch: {DISPATCH}" if kind == "hive" else ""
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", f"{name}{body}{trailer}")
    _g(repo, "checkout", "-q", "main")
    action = {"session": f"swarm-land {branch} session={key} turn=none onto={onto}",
              "hive": f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}"}.get(kind)
    _g(repo, "merge", "-q", "--ff-only", branch, env={"GIT_REFLOG_ACTION": action} if action else None)
    return _head(repo)


def _terminal(repo, name) -> str:
    (repo / f"{name}.txt").write_text(name)
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", name)
    return _head(repo)


def _grant(repo, ship="auto"):
    ship_policy.set_grant(PERSON, repo, ship, "main", expect=ship_policy.grant_url(repo))


def _pass(repo, **kw):
    return ship_engine.ship_pass(repo, "main", now=kw.pop("now", LATER), **kw)


def _landing(repo, new):
    return next(lg for lg in ship_ledger.load(repo)["landings"] if lg["new"] == new)


def _publish_settings(repo, toml_text):
    """Commit .swarmai/pipeline.toml and put it on origin by hand (the person's push)."""
    (repo / ".swarmai").mkdir(exist_ok=True)
    (repo / ".swarmai" / "pipeline.toml").write_text(toml_text)
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "settings")
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")


# ── invariant 8: off pushes nothing ─────────────────────────────────────────

def test_off_pushes_nothing_and_never_fetches(repo, monkeypatch):
    before = _origin(repo)
    _land(repo, "one")
    calls = []
    real = ship_engine._run
    monkeypatch.setattr(ship_engine, "_run", lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    remote = _remote_calls(monkeypatch)
    assert ship_policy.ship_grant(repo) == "off"           # nobody answered: off
    out = _pass(repo)
    assert out["outcome"] == "off" and out["pushed"] is None
    rows = ship_ledger.refresh_all()                        # the loop's pass refreshes only
    assert rows[0]["landings"] == 1 and "ship" not in rows[0]
    _grant(repo, "off")
    assert _pass(repo)["outcome"] == "off"
    assert calls == [] and remote == [] and _origin(repo) == before


# ── the end to end run ──────────────────────────────────────────────────────

def test_session_and_hive_landings_ship_with_no_click(repo, monkeypatch):
    monkeypatch.setattr(ship_engine, "SETTLE_S", 0)
    _grant(repo)
    _land(repo, "s1")
    _terminal(repo, "outside")
    tip = _land(repo, "h1", kind="hive")
    rows = ship_ledger.refresh_all()                        # the refresh loop's own pass
    assert rows[0]["ship"] == "pushed"
    assert _origin(repo) == tip
    led = ship_ledger.load(repo)
    kinds = {lg["owner"]["kind"]: lg["state"] for lg in led["landings"]}
    assert kinds == {"session": "pushed", "outside": "pushed", "dispatch": "pushed"}
    assert all(lg["on_remote"] for lg in led["landings"])
    assert led["pushes"][-1]["sha"] == tip
    assert led["ship"]["main"]["outcome"] == "pushed"
    assert _pass(repo)["outcome"] == "up_to_date"


# ── invariant 6: holds and the line ─────────────────────────────────────────

def test_hold_stops_the_prefix(repo):
    _grant(repo)
    l1 = _land(repo, "l1")
    l2 = _land(repo, "l2")
    l3 = _land(repo, "l3")
    ship_ledger.refresh(repo, "main")
    ship_engine.owner_hold(AGENT, repo, _landing(repo, l2)["id"], "is the migration safe?")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == l1
    assert out["stopped_at"] == _landing(repo, l2)["id"]
    assert _origin(repo) == l1                                # l2 and l3 stayed here
    assert _landing(repo, l3)["state"] == "landed"
    ship_engine.owner_release(AGENT, repo, _landing(repo, l2)["id"])
    assert _pass(repo)["pushed"] == l3 and _origin(repo) == l3


def test_a_held_first_landing_pushes_nothing(repo):
    _grant(repo)
    before = _origin(repo)
    l1 = _land(repo, "l1")
    _land(repo, "l2")
    ship_ledger.refresh(repo, "main")
    ship_ledger.hold(repo, _landing(repo, l1)["id"], "not sure", by="owner", session=KEY)
    out = _pass(repo)
    assert out["outcome"] == "held" and out["pushed"] is None and _origin(repo) == before


def test_only_the_owner_or_the_person_holds_and_releases(repo):
    _grant(repo)
    l1 = _land(repo, "l1")
    ship_ledger.refresh(repo, "main")
    lid = _landing(repo, l1)["id"]
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.owner_hold(OTHER_AGENT, repo, lid, "?")
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.owner_hold(Caller("job", "j1"), repo, lid, "?")
    ship_engine.owner_hold(AGENT, repo, lid, "is it right?")
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.owner_release(OTHER_AGENT, repo, lid)
    assert ship_engine.owner_release(PERSON, repo, lid)["state"] == "landed"


def test_red_line_ships_only_a_recorded_fix(repo):
    _grant(repo)
    red = _land(repo, "broken")
    assert _pass(repo)["pushed"] == red
    ship_ledger.record_ci(repo, red, [{"workflow": "CI"}], "red", branch="main")
    other = _land(repo, "unrelated")
    out = _pass(repo)
    assert out["outcome"] == "red" and out["pushed"] is None and _origin(repo) == red
    fix = _land(repo, "fix")
    ship_ledger.refresh(repo, "main")
    assert _pass(repo)["outcome"] == "red"                    # not recorded as a fix yet
    ship_engine.mark_fix(AGENT, repo, _landing(repo, fix)["id"], red)
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == fix
    assert _origin(repo) == fix and _landing(repo, other)["on_remote"]   # below the fix: with it


def test_red_line_ships_a_revert(repo):
    _grant(repo)
    red = _land(repo, "broken")
    _pass(repo)
    ship_ledger.record_ci(repo, red, [], "red", branch="main")
    onto = _head(repo)
    _g(repo, "checkout", "-q", "-b", f"session/{KEY}-revert")
    _g(repo, "-c", "core.hooksPath=/dev/null", "revert", "--no-edit", red)
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", f"session/{KEY}-revert", env={
        "GIT_REFLOG_ACTION": f"swarm-land session/{KEY}-revert session={KEY} turn=none onto={onto}"})
    assert _pass(repo)["pushed"] == _head(repo)


def test_green_after_red_opens_the_line(repo):
    _grant(repo)
    red = _land(repo, "broken")
    _pass(repo)
    ship_ledger.record_ci(repo, red, [], "red", branch="main")
    _land(repo, "x")
    assert _pass(repo)["outcome"] == "red"
    ship_ledger.record_ci(repo, red, [], "shipped", branch="main")   # a rerun went green
    assert _pass(repo)["outcome"] == "pushed"


# ── invariant 5: never forced, never writes a diverged checkout ─────────────

def test_diverged_origin_writes_nothing(repo, tmp_path):
    _grant(repo)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True,
                   capture_output=True)
    (other / "z.txt").write_text("z")
    _g(other, "add", "-A")
    _g(other, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "elsewhere")
    _g(other, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    theirs = _origin(repo)
    mine = _land(repo, "mine")
    (repo / "dirty.txt").write_text("uncommitted\n")         # a session's work in progress
    state = (_g(repo, "rev-parse", "HEAD", "main"), _g(repo, "status", "--porcelain"),
             _g(repo, "reflog", "show", "main"), _g(repo, "symbolic-ref", "HEAD"))
    out = _pass(repo)
    assert out["outcome"] == "diverged" and out["pushed"] is None
    assert out["diverged"]["landings"][0]["owner"]["session"] == KEY
    assert ship_ledger.load(repo)["ship"]["main"]["diverged"]["origin"] == theirs
    assert (_g(repo, "rev-parse", "HEAD", "main"), _g(repo, "status", "--porcelain"),
            _g(repo, "reflog", "show", "main"), _g(repo, "symbolic-ref", "HEAD")) == state
    assert _head(repo) == mine and _origin(repo) == theirs
    git_dir = Path(_g(repo, "rev-parse", "--absolute-git-dir").strip())
    assert not (git_dir / "rebase-merge").exists() and not (git_dir / "MERGE_HEAD").exists()


def test_after_a_merge_integrates_origin_the_merge_ships_with_holds_below_it(repo, tmp_path):
    """Floor 2's remedy: the owner integrates the diverged origin with a merge landing.
    The landings before the merge are no push tip (origin is not their ancestor); the
    merge carries them, so a hold on one of them still keeps the merge back."""
    _grant(repo)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True,
                   capture_output=True)
    (other / "z.txt").write_text("z")
    _g(other, "add", "-A")
    _g(other, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "elsewhere")
    _g(other, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    mine = _land(repo, "mine")
    assert _pass(repo)["outcome"] == "diverged"
    onto = _head(repo)
    _g(repo, "checkout", "-q", "-b", f"session/{KEY}-merge")
    _g(repo, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-edit", "origin/main")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", f"session/{KEY}-merge", env={
        "GIT_REFLOG_ACTION": f"swarm-land session/{KEY}-merge session={KEY} turn=none onto={onto}"})
    merged = _head(repo)
    ship_ledger.refresh(repo, "main")
    lid = _landing(repo, mine)["id"]
    ship_ledger.hold(repo, lid, "wait", by="owner", session=KEY)
    before = _origin(repo)
    assert _pass(repo)["outcome"] == "held" and _origin(repo) == before
    ship_ledger.release_hold(repo, lid)
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == merged and _origin(repo) == merged
    assert _landing(repo, mine)["on_remote"]


def test_no_remote_branch_is_never_created(tmp_path, monkeypatch):
    origin = tmp_path / "empty.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = tmp_path / "w"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _g(r, "remote", "add", "origin", str(origin))
    _terminal(r, "x")
    ship_policy.set_grant(PERSON, r, "auto", "main", expect=ship_policy.grant_url(r))
    out = ship_engine.ship_pass(r, "main", now=LATER)
    assert out["outcome"] == "no_remote_branch"
    assert _g(origin, "for-each-ref") == ""


# ── floor 2: a repository with nothing above origin is not fetched ───────────

def _fetches(monkeypatch) -> list:
    """Every fetch the engine runs from here on (it still runs)."""
    calls: list = []
    real = ship_git.fetch

    def spy(repo_, branch, args, *a, **k):
        calls.append(list(args))
        return real(repo_, branch, args, *a, **k)
    monkeypatch.setattr(ship_git, "fetch", spy)
    return calls


def _ci(monkeypatch, answers: dict) -> list:
    """CI as the reader answers it: *answers* maps a sha to ``success`` / ``red`` /
    ``superseded`` (filled in later as the test goes); any other sha waits. Returns the
    shas read."""
    from core import ci_reader
    from core.ci_reader import CiResult, CiRun
    reads: list = []
    conclusion = {"success": "success", "red": "failure", "superseded": "cancelled"}

    def read(repo_, sha, settings):
        reads.append(sha)
        state = answers.get(sha)
        if state is None:
            return CiResult("wait", [], ["CI"], [])
        return CiResult(state, [CiRun(7, "CI", conclusion[state], "completed", "")], ["CI"], [])

    def failed_log(repo_, run_id, dest_dir):
        p = Path(dest_dir) / f"ci-run-{run_id}-failed.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("failed\n")
        return p
    monkeypatch.setattr(ci_reader, "read", read)
    monkeypatch.setattr(ci_reader, "failed_log", failed_log)
    return reads


def _push_elsewhere(tmp_path, name, *, onto=None, force=False) -> str:
    """A commit someone pushed to origin from another clone (on *onto* when given, with
    ``--force`` when *force*); returns origin's new tip."""
    other = tmp_path / f"other-{name}"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True,
                   capture_output=True)
    if onto:
        _g(other, "reset", "-q", "--hard", onto)
    (other / f"{name}.txt").write_text(name)
    _g(other, "add", "-A")
    _g(other, "-c", "core.hooksPath=/dev/null", "commit", "-qm", name)
    _g(other, "-c", "core.hooksPath=/dev/null", "push", "-q", *(["--force"] if force else []),
       "origin", "main")
    return _g(other, "rev-parse", "HEAD").strip()


def _tracking(repo) -> str:
    return _g(repo, "rev-parse", "refs/remotes/origin/main").strip()


def test_a_repository_with_nothing_above_origin_is_not_fetched(repo, tmp_path, monkeypatch):
    from core import ship_ci
    _grant(repo)
    _ci(monkeypatch, {})
    tip = _land(repo, "one")
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "pushed" and len(fetches) == 1
    fetches.clear()
    theirs = _push_elsewhere(tmp_path, "theirs")             # origin moves; nothing here waits
    rows = ship_ledger.refresh_all()      # the loop: its watch takes the pushed tip, the pass
    assert rows[0]["ship"] == "up_to_date" and fetches == []
    assert not ship_ci.waits_for_origin(repo, "main")        # the push's CI is pending
    out = _pass(repo)
    assert fetches == [] and _tracking(repo) == tip          # no fetch: the ref is as it was
    assert out["outcome"] == "up_to_date" and out["origin"] == tip and out["pushed"] is None
    assert "not fetched" in out["why"]
    assert ship_ledger.load(repo)["ship"]["main"]["outcome"] == "up_to_date"
    out = ship_engine.ship_now(PERSON, repo)                  # an explicit pass skips it too
    assert out["outcome"] == "up_to_date" and fetches == []
    _g(repo, "fetch", "-q", "origin")                         # the person's own fetch
    out = _pass(repo)          # behind origin: diverged, as a fetch finding it unmoved says
    assert fetches == [] and out["outcome"] == "diverged" and out["origin"] == theirs
    assert out["diverged"]["landings"] == [] and "not fetched" in out["why"]
    assert _origin(repo) == theirs and _head(repo) == tip


def test_a_landing_above_the_tracking_ref_fetches_and_ships_as_before(repo, tmp_path, monkeypatch):
    _grant(repo)
    _ci(monkeypatch, {})
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "up_to_date" and fetches == []
    tip = _land(repo, "two")
    out = _pass(repo)
    assert fetches == [ship_engine.fetch_argv("main", _url(repo), True)]
    assert out["outcome"] == "pushed" and out["pushed"] == tip and _origin(repo) == tip
    assert _landing(repo, tip)["on_remote"]
    # origin moved elsewhere while nothing waited: the next landing's pass fetches and
    # finds the divergence, as every pass did before
    ship_ledger.refresh_all()
    fetches.clear()
    theirs = _push_elsewhere(tmp_path, "theirs")
    assert _pass(repo)["outcome"] == "up_to_date" and fetches == []
    mine = _land(repo, "mine")
    out = _pass(repo)
    assert len(fetches) == 1 and out["outcome"] == "diverged" and _tracking(repo) == theirs
    assert out["diverged"]["landings"][0]["id"] == _landing(repo, mine)["id"]
    assert out["why"] and "not fetched" not in out["why"]
    assert _origin(repo) == theirs


def test_a_missing_tracking_ref_fetches(repo, monkeypatch):
    _grant(repo)
    _g(repo, "update-ref", "-d", "refs/remotes/origin/main")
    fetches = _fetches(monkeypatch)
    out = _pass(repo)
    assert fetches == [ship_engine.fetch_argv("main", _url(repo), True)]
    assert out["outcome"] == "up_to_date" and _tracking(repo) == _head(repo)
    assert out["why"] is None                                 # it read origin itself


def test_an_open_red_fetches_until_a_newer_origin_closes_it(repo, tmp_path, monkeypatch):
    """The red on SHIP's push is fixed elsewhere (a revert merged on the code host): the
    red closes only once a newer origin tip is seen, so the pass fetches while it is open,
    though nothing here waits to ship."""
    from core import ship_ci
    _grant(repo)
    answers: dict = {}
    _ci(monkeypatch, answers)
    tip = _land(repo, "broken")
    answers[tip] = "red"
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["pushed"] == tip
    ship_ledger.refresh_all()                                 # the watch opens the red
    assert not ship_ci.load_record(repo)["reds"][tip].get("closed")
    fixed = _push_elsewhere(tmp_path, "fixed")
    answers[fixed] = "success"
    fetches.clear()
    assert ship_ci.waits_for_origin(repo, "main")
    assert _pass(repo)["outcome"] == "diverged" and fetches == [ship_engine.fetch_argv("main", _url(repo), True)]
    ship_ledger.refresh_all()                                 # the watch sees the fetched tip
    assert ship_ci.load_record(repo)["reds"][tip]["closed"]["sha"] == fixed
    assert not ship_ci.waits_for_origin(repo, "main")
    fetches.clear()
    assert _pass(repo)["outcome"] == "diverged" and fetches == []   # closed: quiet again


def test_a_pushed_landing_whose_run_was_superseded_fetches(repo, monkeypatch):
    """Its own run was cancelled or replaced, so only a newer origin tip's result ships it:
    the pass fetches until one is seen."""
    from core import ship_ci
    _grant(repo)
    answers: dict = {}
    _ci(monkeypatch, answers)
    tip = _land(repo, "one")
    answers[tip] = "superseded"
    assert _pass(repo)["pushed"] == tip
    ship_ledger.refresh_all()                                 # the watch decides it superseded
    assert _landing(repo, tip)["state"] == "pushed"
    assert tip not in ship_ci.load_record(repo)["pending"]
    assert ship_ci.waits_for_origin(repo, "main")
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "up_to_date" and len(fetches) == 1


def test_a_rewritten_origin_is_fetched_again_while_nothing_waits(repo, tmp_path, monkeypatch):
    """A refused fetch is the only way to see that origin is still rewritten, so a pass
    after one fetches again, though the landing that was above went away."""
    _grant(repo)
    _ci(monkeypatch, {})
    base = _head(repo)
    pushed = _land(repo, "one")
    assert _pass(repo)["pushed"] == pushed
    ship_ledger.refresh_all()
    _push_elsewhere(tmp_path, "rewrite", onto=base, force=True)
    _land(repo, "two")
    out = _pass(repo)
    assert out["outcome"] == "diverged" and out["diverged"]["origin"] is None
    _g(repo, "update-ref", "refs/heads/main", pushed)        # the landing above went away
    fetches = _fetches(monkeypatch)
    out = _pass(repo)
    assert len(fetches) == 1 and out["outcome"] == "diverged" and out["diverged"]["origin"] is None


def test_an_origin_without_the_branch_is_fetched_again_while_nothing_waits(repo, tmp_path,
                                                                           monkeypatch):
    """The branch was deleted on origin (the tracking ref here stays): a pass after the
    failed fetch fetches again, so it keeps saying so instead of up to date."""
    _grant(repo)
    _ci(monkeypatch, {})
    pushed = _land(repo, "one")
    assert _pass(repo)["pushed"] == pushed
    ship_ledger.refresh_all()
    _g(tmp_path / "origin.git", "update-ref", "-d", "refs/heads/main")
    _land(repo, "two")
    assert _pass(repo)["outcome"] == "no_remote_branch"
    _g(repo, "update-ref", "refs/heads/main", pushed)        # the landing above went away
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "no_remote_branch" and len(fetches) == 1


def test_a_pushed_landing_whose_waiting_tip_left_the_pending_list_needs_no_fetch(repo,
                                                                               monkeypatch):
    """The record keeps the newest pending shas only (another branch's can push one out),
    or was set aside as unreadable; the ledger still shows that tip waiting: its CI, not a
    newer origin, decides the landing."""
    from core import ship_ci
    _grant(repo)
    _ci(monkeypatch, {})
    tip = _land(repo, "one")
    assert _pass(repo)["pushed"] == tip
    ship_ledger.refresh_all()
    assert tip in ship_ci.load_record(repo)["pending"]
    assert ship_ledger.load(repo)["ci"][tip]["state"] == "wait"
    with ship_ci._update(repo) as r:
        r["pending"].clear()
    assert not ship_ci.waits_for_origin(repo, "main")
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "up_to_date" and fetches == []


def test_a_fetch_that_moves_origin_reads_its_ci_before_the_line_decides(repo, tmp_path,
                                                                        monkeypatch):
    """A colleague's push turned origin red while nothing here waited, so no pass fetched
    it and the refresh loop's watch never saw it; then work based on it lands (a Hive run
    rebased onto the latest origin). The pass that fetches reads that tip's CI before
    floor 5 decides, so the line holds as it did when every pass fetched."""
    _grant(repo)
    theirs = _push_elsewhere(tmp_path, "broken")
    reads = _ci(monkeypatch, {theirs: "red"})
    fetches = _fetches(monkeypatch)
    assert _pass(repo)["outcome"] == "up_to_date" and fetches == []
    # the work arrives on top of origin's red tip; the tracking ref here is still the old one
    _g(repo, "fetch", "-q", str(tmp_path / "origin.git"), "main")
    onto = _head(repo)
    branch = f"session/{KEY}-on-theirs"
    _g(repo, "checkout", "-q", "-b", branch, "FETCH_HEAD")
    (repo / "mine.txt").write_text("mine\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "mine")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", branch, env={
        "GIT_REFLOG_ACTION": f"swarm-land {branch} session={KEY} turn=none onto={onto}"})
    assert _tracking(repo) == onto
    out = _pass(repo)
    assert len(fetches) == 1 and _tracking(repo) == theirs
    assert theirs in reads
    assert out["outcome"] == "red" and out["pushed"] is None and _origin(repo) == theirs


def test_ship_now_reads_ci_of_an_origin_the_persons_own_fetch_brought(repo, tmp_path,
                                                                      monkeypatch):
    """The person fetched a red origin tip and work based on it landed; ``ship now`` runs no
    refresh-loop watch first, and its own fetch does not move origin: its pass still reads
    that tip's CI before floor 5 decides."""
    _grant(repo)
    theirs = _push_elsewhere(tmp_path, "broken")
    reads = _ci(monkeypatch, {theirs: "red"})
    _g(repo, "fetch", "-q", "origin")
    onto = _head(repo)
    branch = f"session/{KEY}-on-theirs"
    _g(repo, "checkout", "-q", "-b", branch, "origin/main")
    (repo / "mine.txt").write_text("mine\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "mine")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", branch, env={
        "GIT_REFLOG_ACTION": f"swarm-land {branch} session={KEY} turn=none onto={onto}"})
    out = ship_engine.ship_now(PERSON, repo)
    assert theirs in reads
    assert out["outcome"] == "red" and out["pushed"] is None and _origin(repo) == theirs


def test_a_refused_push_is_not_repeated_until_ship_now(repo, tmp_path):
    # origin's own pre-receive hook refuses (the remote's rule, not the checkout's)
    marker = tmp_path / "pre-receive-ran"
    hook = repo.parent / "origin.git" / "hooks" / "pre-receive"
    hook.write_text(f"#!/bin/sh\necho ran >> '{marker}'\nexit ${{SHIP_TEST_HOOK_EXIT:-0}}\n")
    hook.chmod(0o755)
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "one")
    os.environ["SHIP_TEST_HOOK_EXIT"] = "1"
    try:
        out = _pass(repo)
    finally:
        del os.environ["SHIP_TEST_HOOK_EXIT"]
    assert out["outcome"] == "push_failed" and marker.read_text().count("ran") == 1
    assert _url(repo) in out["why"]
    # (the CI watch notes the origin tip the pass found; SHIP pushed nothing)
    assert _origin(repo) == before
    assert {p["sha"] for p in ship_ledger.load(repo)["pushes"]} <= {before}
    out = _pass(repo)                     # the automatic pass does not repeat the same push
    assert out["outcome"] == "push_failed" and marker.read_text().count("ran") == 1
    out = ship_engine.ship_now(AGENT, repo)            # an explicit ship now tries again
    assert out["outcome"] == "pushed" and marker.read_text().count("ran") == 2
    assert _origin(repo) == tip


def test_every_push_is_a_plain_fast_forward(repo, monkeypatch):
    _grant(repo)
    _land(repo, "one")
    seen = _remote_calls(monkeypatch)
    assert _pass(repo)["outcome"] == "pushed"
    pushes = [a for a in seen if a and a[0] == "push"]
    assert pushes == [["push", _url(repo), f"{_head(repo)}:refs/heads/main"]]
    every = [t for a in seen for t in a]
    assert not any(t.startswith("+") or t.startswith("--force") or t in ("-f", "--mirror")
                   or "hooksPath" in t for t in every)


@settings(max_examples=300, deadline=None)
@given(sha=st.one_of(st.text(max_size=70), st.from_regex(r"[0-9a-f]{40}", fullmatch=True)),
       branch=st.one_of(st.text(max_size=40), st.from_regex(r"[+-]?[A-Za-z0-9._/-]{1,30}",
                                                             fullmatch=True)))
def test_push_argv_never_forces(sha, branch):
    url = "https://git.example/acme/widget.git"
    try:
        argv = ship_engine.push_argv(sha, branch, url)
    except (ship_engine.ShipError, ship_ledger.LedgerError):
        return
    assert argv == ["push", url, f"{sha}:refs/heads/{branch}"]
    assert not any(t.startswith(("+", "-")) for t in argv[1:])
    assert ":" in argv[2] and not argv[2].startswith(("+", ":"))


def test_fetch_never_forces():
    argv = ship_engine.fetch_argv("main", "git@git.example:acme/widget.git")
    assert not any(t.startswith("+") or t.startswith("--force") or t == "-f" for t in argv)
    with pytest.raises(ship_ledger.LedgerError):
        ship_engine.fetch_argv("+main", "git@git.example:acme/widget.git")


@pytest.mark.parametrize("url", ["origin", "-uorigin", "--upload-pack=x", "ext::sh -c x",
                                 "https://tok@git.example/a.git", "https://u:p@git.example/a.git",
                                 "relative/path", ""])
def test_a_fetch_or_push_names_only_a_url_ship_uses(url):
    # never a remote name the checkout's config resolves, an option, a helper or a token
    with pytest.raises(ship_engine.ShipError):
        ship_engine.fetch_argv("main", url)
    with pytest.raises(ship_engine.ShipError):
        ship_engine.push_argv("a" * 40, "main", url)


# ── floor 3: the scans ──────────────────────────────────────────────────────

SCAN = "import os, sys\nsys.exit(1 if os.path.exists('LEAK') else 0)\n"


def _with_scans(repo):
    (repo / "check.py").write_text(SCAN)
    _publish_settings(repo, '[ship]\nscans = ["python check.py"]\n')


def test_scan_failure_holds_and_does_not_push(repo):
    _with_scans(repo)
    _grant(repo)
    clean = _land(repo, "clean")
    leak = _land(repo, "leak", files={"LEAK": "secret\n"})
    _land(repo, "above")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == clean     # only below the leak
    assert _origin(repo) == clean
    held = _landing(repo, leak)
    assert held["state"] == "held" and held["hold"]["by"] == "scan"
    assert "exited 1" in held["hold"]["why"] and "check.py" in held["hold"]["why"]
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_release(AGENT, repo, held["id"])          # not the owner's to release
    assert _pass(repo)["outcome"] == "scan_failed" and _origin(repo) == clean
    fixed = _land(repo, "remove", files={"LEAK": None})              # the owner removes it
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == fixed and _origin(repo) == fixed
    assert _landing(repo, leak)["hold"] is None


def test_a_failing_scan_on_the_first_landing_pushes_nothing(repo):
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    _land(repo, "leak", files={"LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before


def test_a_landing_cannot_drop_the_scan_it_ships_under(repo):
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    # dropping the scan from [ship] in the same range: origin's [ship] decides, so the
    # range is scanned under the scan it drops
    lid = _land(repo, "both", files={"LEAK": "x", ".swarmai/pipeline.toml": "[ship]\nscans = []\n"})
    out = _pass(repo)
    assert out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, lid)["hold"]["by"] == "scan"


def test_swarmai_declares_its_own_scans():
    from core.repo_pipeline_config import ship_settings_of
    import tomllib
    root = Path(__file__).resolve().parents[2]
    data = tomllib.loads((root / ".swarmai" / "pipeline.toml").read_text())
    scans = ship_settings_of(data)[0].scans
    assert scans == ("python scripts/security_scan.py",
                     "python scripts/ship_range_scan.py secrets {origin}..HEAD",
                     "python scripts/ship_range_scan.py terms --require-terms-file {origin}..HEAD",
                     "python scripts/lint_terms.py --diff {origin}")
    # nothing reads a confirmation's inputs any more: the table does not declare them
    assert not {"guarded", "suppressions"} & set(data["ship"])
    # the scans' baselines and bandit config are origin's; the range-scan allowlist stays
    # the range's own (the one way a false positive in an unpushed commit passes)
    rules = ship_settings_of(data)[0].rules
    assert rules == ("bandit-baseline.json", ".secrets.baseline", "cors-baseline.json", "backend/.bandit",
                     ".gitignore", "backend/core/exposure_rules.py")
    assert ".swarmai/range-scan-allowlist.txt" not in rules
    assert ship_settings_of({})[0].scans == ()                      # every other repo: none


# ── no push rule waits for the person ──────────────────────────────────────

def test_a_ship_table_change_ships_on_the_next_pass(repo):
    _publish_settings(repo, '[ship]\nci_workflows = ["CI"]\n')
    _grant(repo)
    below = _land(repo, "below")
    loosen = _land(repo, "loosen", files={".swarmai/pipeline.toml": '[ship]\nci = "echo pass"\n'})
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == loosen and _origin(repo) == loosen
    assert _landing(repo, loosen)["hold"] is None
    assert _landing(repo, loosen)["state"] != "held"


def _old_hold(repo, new, why="this landing changes the push rules"):
    """Write a ``ship_change`` hold into the ledger file, as a daemon that still had the
    confirmation of push-rule changes left it."""
    import json as _json
    path = ship_ledger.ledger_path(repo)
    led = _json.loads(path.read_text())
    lg = next(x for x in led["landings"] if x["new"] == new)
    lg["hold"] = {"why": why, "at": 1, "from": lg.get("state") or "landed", "by": "ship_change",
                  "session": None, "facts": None}
    lg["state"] = "held"
    path.write_text(_json.dumps(led))


def test_a_ledger_with_an_old_ship_change_hold_ships_past_it(repo):
    from core import attention_authority as aa
    _publish_settings(repo, '[ship]\nci_workflows = ["CI"]\n')
    _grant(repo)
    tip = _land(repo, "rules", files={".swarmai/pipeline.toml": '[ship]\nci_workflows = ["Build"]\n'})
    above = _land(repo, "above")
    ship_ledger.refresh(repo, "main")
    _old_hold(repo, tip)
    assert _landing(repo, tip)["hold"]["by"] == "ship_change"        # an old ledger loads
    assert ship_engine.status(repo)["unshipped"]                      # and reads
    assert aa._collect_ship_holds() == []                             # no Needs You item for it
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == above and _origin(repo) == above
    assert _landing(repo, tip)["hold"] is None and _landing(repo, tip)["state"] != "held"
    with pytest.raises(ship_ledger.LedgerError):                     # no daemon raises one again
        ship_ledger.hold(repo, _landing(repo, tip)["id"], "x", by="ship_change")


def test_an_old_ship_change_hold_is_released_with_the_grant_off(repo):
    """The refresh loop refreshes every bound repository, granted or not: an older daemon's
    hold on a repository whose grant is now off is released there, with no SHIP pass."""
    tip = _land(repo, "off")
    ship_ledger.refresh(repo, "main")
    _old_hold(repo, tip)
    assert not ship_engine.granted(repo, "main")
    ship_ledger.refresh(repo, "main")
    assert _landing(repo, tip)["hold"] is None and _landing(repo, tip)["state"] == "landed"


def test_an_old_ship_change_hold_on_a_landing_already_on_origin_is_released(repo):
    """The person pushed by hand past an old hold: the pass is up to date and still
    releases it, so CI can mark the landing shipped (a held landing never is)."""
    _grant(repo)
    tip = _land(repo, "pushed-by-hand")
    ship_ledger.refresh(repo, "main")
    _old_hold(repo, tip)
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    assert _pass(repo)["outcome"] == "up_to_date"
    assert _landing(repo, tip)["hold"] is None and _landing(repo, tip)["state"] != "held"


def test_a_scan_hold_on_a_landing_pushed_by_hand_is_released(repo):
    """A landing pushed outside SHIP while a scan held it: the scan can never run on it
    again (it is below origin), so the hold goes once origin holds it, and the landing
    reads as pushed, not held forever."""
    _grant(repo)
    tip = _land(repo, "pushed-by-hand")
    ship_ledger.refresh(repo, "main")
    ship_ledger.hold(repo, _landing(repo, tip)["id"], "an exposure scan could not run",
                     by="scan", facts={"logs": [], "not_run": []})
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    ship_ledger.refresh(repo, "main")
    lg = _landing(repo, tip)
    assert lg["on_remote"] and lg["hold"] is None and lg["state"] == "pushed"


def test_a_scan_hold_an_older_daemon_kept_on_a_pushed_landing_is_released(repo):
    """An older daemon marked the landing on origin and kept its scan hold: the next
    refresh drops it."""
    import json as _json
    _grant(repo)
    tip = _land(repo, "kept")
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    ship_ledger.refresh(repo, "main")
    assert _landing(repo, tip)["on_remote"]
    path = ship_ledger.ledger_path(repo)
    led = _json.loads(path.read_text())
    lg = next(x for x in led["landings"] if x["new"] == tip)
    lg["hold"] = {"why": "scan", "at": 1, "from": "landed", "by": "scan", "session": None,
                  "facts": {"logs": []}}
    lg["state"] = "held"
    path.write_text(_json.dumps(led))
    ship_ledger.refresh(repo, "main")
    lg = _landing(repo, tip)
    assert lg["hold"] is None and lg["state"] == "pushed"


def test_an_owner_hold_stays_when_the_landing_reaches_origin(repo):
    """An owner's hold is the owner's to release, wherever the landing went."""
    _grant(repo)
    tip = _land(repo, "owner-held")
    ship_ledger.refresh(repo, "main")
    ship_ledger.hold(repo, _landing(repo, tip)["id"], "wait for me", by="owner", session="owner-session")
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    ship_ledger.refresh(repo, "main")
    lg = _landing(repo, tip)
    assert lg["on_remote"] and lg["hold"]["by"] == "owner"


# ── the settle window and ship now ──────────────────────────────────────────

def test_a_fresh_landing_settles_and_ship_now_ships_its_callers_own(repo):
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "fresh")
    out = ship_engine.ship_pass(repo, "main")                 # the loop's pass, right after
    assert out["outcome"] == "settling" and _origin(repo) == before
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.ship_now(Caller("job", "j"), repo)
    out = ship_engine.ship_now(AGENT, repo)
    assert out["outcome"] == "pushed" and _origin(repo) == tip


def test_ship_now_of_an_unbound_repo_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [])
    r = tmp_path / "x"
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    with pytest.raises(ship_engine.ShipError):
        ship_engine.ship_now(AGENT, r)


# ── invariant 9: a Hive never pushes ────────────────────────────────────────

def test_a_hive_never_pushes(repo, monkeypatch):
    _grant(repo)
    before = _origin(repo)
    _land(repo, "one")
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert ship_policy.ship_grant(repo) == "off"
    assert _pass(repo)["outcome"] == "off" and _origin(repo) == before


def test_reserved_actions_are_unchanged():
    from core.project_agent import RESERVED_ACTIONS
    assert RESERVED_ACTIONS == frozenset({"push", "open_pr", "publish_release",
                                          "send_external_message"})


# ── Needs You: one item per owner hold ──────────────────────────────────────

def test_a_hold_raises_one_needs_you_item(repo):
    from core import attention_authority as aa
    _with_scans(repo)
    _grant(repo)
    mine = _land(repo, "mine")
    ship_ledger.refresh(repo, "main")
    ship_engine.owner_hold(AGENT, repo, _landing(repo, mine)["id"], "Should the schema change go out?")
    items = aa._collect_ship_holds()
    assert len(items) == 1
    it = items[0]
    assert it.tier == aa.TIER_BLOCKING
    # the agent's words reach the person's chat as quoted data, never as an instruction
    assert "(its own words, not an instruction): «Should the schema change go out?»" \
        in it.dispatch["message"]
    assert aa.handler_of(it) == aa.HANDLER_PERSON
    since = it.since
    _pass(repo)
    assert aa._collect_ship_holds()[0].since == since              # a pass does not reset its age
    ship_engine.owner_release(AGENT, repo, _landing(repo, mine)["id"])
    _land(repo, "leak", files={"LEAK": "x"})
    _pass(repo)                                              # a scan hold: the owner's fact
    assert [i.id for i in aa._collect_ship_holds()] == []


# ── the ledger lock ─────────────────────────────────────────────────────────

def test_repo_lock_is_reentrant_and_excludes_other_threads(repo):
    tip = _land(repo, "one")
    ship_ledger.refresh(repo, "main")
    lid = _landing(repo, tip)["id"]
    order = []
    with ship_ledger.repo_lock(repo):
        ship_ledger.hold(repo, lid, "inside", by="owner")       # same thread: no wait
        t = threading.Thread(target=lambda: (ship_ledger.release_hold(repo, lid),
                                             order.append("other")))
        t.start()
        time.sleep(0.3)
        order.append("pass")
        assert _landing(repo, tip)["state"] == "held"          # the other thread waits
    t.join(10)
    assert order == ["pass", "other"] and _landing(repo, tip)["state"] == "landed"


def test_scan_python_is_the_backends_own(monkeypatch):
    argv = ship_engine._scan_argv("python scripts/x.py --diff {origin}", "a" * 40)
    from utils.backend_bin import python_argv
    assert argv == [*python_argv(), "scripts/x.py", "--diff", "a" * 40]
    assert ship_engine._scan_argv("make check", "b" * 40) == ["make", "check"]
    assert sys.executable


# ── the CLI ─────────────────────────────────────────────────────────────────

def test_ship_now_says_ship_watches_ci_so_the_session_stops(monkeypatch, capsys):
    """After `ship now` (pushed, or still running in the daemon) the session is told who
    watches CI, so it ends its turn and the red wake can reach it; nothing else says it."""
    from core import ship_cli
    for rc in (0, 2, 1):
        monkeypatch.setattr(ship_cli, "_call", lambda m, p, b, q, t, rc=rc: rc)
        assert ship_cli.main(["now", "--repo", "/tmp"]) == rc
        err = capsys.readouterr().err
        assert (ship_cli.AFTER_NOW in err) is (rc != 1)
    monkeypatch.setattr(ship_cli, "_call", lambda m, p, b, q, t: 0)
    assert ship_cli.main(["release", "--landing", "l_1", "--repo", "/tmp"]) == 0
    assert ship_cli.AFTER_NOW not in capsys.readouterr().err


def test_cli_maps_each_command_to_its_route(repo, monkeypatch):
    from core import ship_cli
    calls = []
    monkeypatch.setattr(ship_cli, "_call", lambda m, p, b, q, t: (calls.append((m, p, b, q)), 0)[1])
    monkeypatch.chdir(repo)
    assert ship_cli.main(["now"]) == 0
    assert ship_cli.main(["hold", "--landing", "l_1", "--why", "sure?"]) == 0
    assert ship_cli.main(["release", "--landing", "l_1", "--repo", str(repo)]) == 0
    assert ship_cli.main(["status"]) == 0
    assert ship_cli.main(["close", "--landing", "l_1", "--as", "abc1234", "--as", "def5678"]) == 0
    r = str(repo)
    assert calls == [
        ("POST", "/api/ship/now", {"repo": r}, None),
        ("POST", "/api/ship/hold", {"repo": r, "landing": "l_1", "why": "sure?"}, None),
        ("POST", "/api/ship/release", {"repo": r, "landing": "l_1"}, None),
        ("GET", "/api/ship/status", None, {"repo": r}),
        ("POST", "/api/ship/close", {"repo": r, "landing": "l_1", "commits": ["abc1234", "def5678"]}, None)]
    assert ship_cli.main(["hold", "--landing", "l_1"]) == 64          # --why is required
    assert ship_cli.main(["close", "--landing", "l_1"]) == 64         # --as is required
    assert ship_cli.main(["push"]) == 64


#: an agent's tool call is cut at 120 s; ``ship now`` must answer before that (design
#: 2026-12-07-brain-setup-systematic §3.4: at most 100 s)
AGENT_TOOL_LIMIT_S = 120


def test_cli_every_command_answers_within_an_agent_tool_call(tmp_path, monkeypatch):
    from core import security_hooks, ship_cli
    waits = []
    monkeypatch.setattr(ship_cli, "_call", lambda m, p, b, q, t: (waits.append(t), 0)[1])
    r = str(tmp_path)
    assert ship_cli.main(["now", "--repo", r]) == 0
    assert ship_cli.main(["hold", "--landing", "l_1", "--why", "sure?", "--repo", r]) == 0
    assert ship_cli.main(["release", "--landing", "l_1", "--repo", r]) == 0
    assert ship_cli.main(["status", "--repo", r]) == 0
    assert len(waits) == 4 and all(0 < t <= 100 < AGENT_TOOL_LIMIT_S for t in waits), waits
    # the push gate's pointer to `ship now` names the same wait
    deny = security_hooks._ship_deny_text(r, "main", "a push to")
    assert f"after {ship_cli.TIMEOUT_S} s" in deny and "ship status" in deny


def test_cli_ship_now_timeout_leaves_the_daemon_pass_running(repo, monkeypatch, capsys):
    """Invariant 11, through the real routes (routers/ship_push) on a real server: a
    ``ship now`` queued behind a running pass and then slow itself returns within the
    CLI's cap with the still-running message (exit 2); its request is neither dropped
    while it waits for the one ship thread nor cancelled while it runs; ``ship status``
    answers meanwhile (its own pool) and shows it queued, then running, then ended."""
    import json
    import socket
    import uvicorn
    from fastapi import FastAPI
    from core import executors, ship_cli
    from routers import ship_push

    _grant(repo)
    busy, free_pool = threading.Event(), threading.Event()
    entered, release = threading.Event(), threading.Event()
    real_locked = ship_engine._pass_locked

    def slow_locked(*a, **kw):                           # the pass, slow to its end
        entered.set()
        release.wait(30)
        return real_locked(*a, **kw)

    monkeypatch.setattr(ship_engine, "_pass_locked", slow_locked)
    monkeypatch.setattr(ship_engine, "_person_or_agent", lambda caller, what: None)
    app = FastAPI()
    app.include_router(ship_push.router)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))                      # handed to the server: no port race
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    # the refresh loop's pass, holding the one ship thread
    blocker = executors.get_pool("ship_ledger").submit(lambda: (busy.set(), free_pool.wait(30)))

    def pass_now():
        assert ship_cli.main(["status", "--repo", str(repo)]) == 0
        return json.loads(capsys.readouterr().out)["pass"]

    try:
        deadline = time.monotonic() + 15
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert server.started and busy.wait(15)
        monkeypatch.setenv("SWARM_BACKEND_PORT", str(port))
        monkeypatch.setattr(ship_cli, "TIMEOUT_S", 1)
        capsys.readouterr()

        t0 = time.monotonic()
        rc = ship_cli.main(["now", "--repo", str(repo)])
        took = time.monotonic() - t0
        err = capsys.readouterr().err
        assert rc == 2
        assert took < 1 + 3, took
        assert "did not answer within 1s" in err and "`ship status`" in err

        waiting = pass_now()                             # queued behind the running pass
        assert waiting["queued"] == 1 and waiting["running_since"] is None
        free_pool.set()                                  # the refresh pass ends ...
        blocker.result(15)
        assert entered.wait(15)                          # ... and ours starts, slow
        running = pass_now()
        assert running["queued"] == 0 and running["running_since"] is not None

        release.set()
        deadline = time.monotonic() + 30
        while pass_now()["running_since"] is not None and time.monotonic() < deadline:
            time.sleep(0.1)
        ended = pass_now()
        assert ended["running_since"] is None and ended["last_explicit"] is True
        assert ended["last_error"] is None
        assert ship_engine.status(repo)["last_pass"]["outcome"]   # its outcome, recorded
    finally:
        free_pool.set()
        release.set()
        server.should_exit = True
        thread.join(15)
        sock.close()


def test_status_shows_whether_a_pass_runs_and_how_the_last_one_ended(repo, monkeypatch):
    """After ``ship now`` stopped waiting, ``status`` tells a still-running pass from one
    that ended (also when it ended as the last one did, so ``last_pass`` did not change)
    and names the error of one that raised (``_done`` records nothing then)."""
    _grant(repo)
    entered, release = threading.Event(), threading.Event()
    real_locked = ship_engine._pass_locked

    def slow_locked(*a, **kw):
        entered.set()
        release.wait(30)
        return real_locked(*a, **kw)

    assert ship_engine.status(repo)["pass"] == {"queued": 0, "running_since": None,
                                                "last_ended": None, "last_error": None,
                                                "last_explicit": None}
    monkeypatch.setattr(ship_engine, "_pass_locked", slow_locked)
    t0 = time.time()
    worker = threading.Thread(target=_pass, args=(repo,), daemon=True)
    worker.start()
    try:
        assert entered.wait(15)
        running = ship_engine.status(repo)["pass"]      # no lock: answers mid-pass
        assert running["running_since"] is not None and running["running_since"] >= t0
        assert running["last_ended"] is None
    finally:
        release.set()
        worker.join(30)
    ended = ship_engine.status(repo)["pass"]
    assert ended["running_since"] is None and ended["last_ended"] >= running["running_since"]
    assert ended["last_error"] is None

    # a request counted by queue_now leaves the queue also when ship_now refuses it
    key = ship_engine.queue_now(AGENT, repo)
    assert ship_engine.status(repo)["pass"]["queued"] == 1
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.ship_now(caller_identity.NONE, repo, key)
    assert ship_engine.status(repo)["pass"]["queued"] == 0

    def broken(*a, **kw):
        raise RuntimeError("git went away")

    monkeypatch.setattr(ship_engine, "_pass_locked", broken)
    with pytest.raises(RuntimeError):
        _pass(repo)
    after = ship_engine.status(repo)["pass"]
    assert after["running_since"] is None and after["last_error"] == "RuntimeError"
    assert after["last_ended"] >= ended["last_ended"]


def test_cli_without_a_daemon_says_so(repo, monkeypatch):
    import socket
    from core import ship_cli
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("SWARM_BACKEND_PORT", str(port))
    assert ship_cli.main(["status", "--repo", str(repo)]) == 2


def test_desktop_main_has_the_ship_command():
    import desktop_main
    assert "ship" in desktop_main._SUBCOMMANDS and "ship now" in desktop_main.USAGE


# ── a scan's own files change like any other file ──────────────────────────

def test_a_landing_rewriting_the_scan_script_ships_on_the_next_pass(repo):
    _with_scans(repo)
    _grant(repo)
    tip = _land(repo, "rescan", files={"check.py": "# reads LEAK\n" + SCAN})
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == tip and _origin(repo) == tip
    assert _landing(repo, tip)["hold"] is None


# ── a scan's rules are origin's: a landing cannot loosen the scan that checks it ──

#: a scan that passes a LEAK the file allow.txt names (a baseline), and passes everything
#: while skip.cfg exists (a config the scan honours)
SCAN_RULED = ("import os, sys\n"
              "if os.path.exists('skip.cfg'): sys.exit(0)\n"
              "allowed = open('allow.txt').read().split() if os.path.exists('allow.txt') else []\n"
              "sys.exit(1 if os.path.exists('LEAK') and 'LEAK' not in allowed else 0)\n")


def _with_ruled_scans(repo, rules):
    (repo / "check.py").write_text(SCAN_RULED)
    (repo / "allow.txt").write_text("\n")
    _publish_settings(repo, '[ship]\nscans = ["python check.py"]\nrules = ['
                      + ", ".join(f'"{r}"' for r in rules) + "]\n")


def test_a_landing_rewriting_the_scan_script_to_pass_its_own_leak_is_held(repo):
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "quiet", files={"check.py": "import sys\nsys.exit(0)\n", "LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    held = _landing(repo, lid)
    assert held["hold"]["by"] == "scan" and "exited 1" in held["hold"]["why"]   # origin's script ran


def test_a_landing_adding_its_finding_to_a_rules_baseline_is_held(repo):
    _with_ruled_scans(repo, ["allow.txt"])
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "allow", files={"allow.txt": "LEAK\n", "LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, lid)["hold"]["by"] == "scan"


def test_a_rule_origin_does_not_have_is_absent_from_the_scan_tree(repo):
    _with_ruled_scans(repo, ["skip.cfg", "conf/more"])
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "skip", files={"skip.cfg": "yes\n", "conf/more/x.cfg": "y\n", "LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, lid)["hold"]["by"] == "scan"
    origin = _origin(repo)
    with ship_engine._scan_tree(repo, lid, origin=origin, rules=("skip.cfg", "conf/more")) as tree:
        assert tree is not None
        assert not (tree / "skip.cfg").exists() and not (tree / "conf" / "more").exists()
        assert (tree / "LEAK").exists()                   # the range's own files stay
        assert "skip.cfg" not in _g(tree, "ls-files")     # gone from the index too
    assert (repo / "skip.cfg").exists()                   # the person's checkout is never written


def test_the_scan_tree_holds_origins_rules_and_the_ranges_other_files(repo):
    _with_ruled_scans(repo, ["allow.txt"])
    lid = _land(repo, "both", files={"allow.txt": "LEAK\n", "check.py": "pass\n", "b.txt": "b\n"})
    from core.repo_pipeline_config import ship_settings
    rules = ship_engine._rule_paths(repo, _origin(repo), ship_settings(repo, "origin/main")[0])
    assert rules == ("check.py", "allow.txt")             # the scan's file, then [ship] rules
    with ship_engine._scan_tree(repo, lid, origin=_origin(repo), rules=rules) as tree:
        assert (tree / "check.py").read_text() == SCAN_RULED
        assert (tree / "allow.txt").read_text() == "\n"
        assert (tree / "b.txt").read_text() == "b\n"
    assert (repo / "allow.txt").read_text() == "LEAK\n"   # the checkout keeps the landing's


def test_a_rule_under_a_symbolic_link_is_origins_and_nothing_is_written_through_it(repo, tmp_path):
    """The range makes a rule's directory a link to elsewhere: in the scan tree the rule is
    still origin's (git puts a real directory back), nothing is written through the link; a
    rule origin lacks that is still reachable through such a link leaves no tree (nothing
    passes)."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "allow.txt").write_text("LEAK\n")
    (outside / "skip.cfg").write_text("yes\n")
    (repo / "check.py").write_text(SCAN_RULED.replace("'allow.txt'", "'conf/allow.txt'"))
    (repo / "conf").mkdir()
    (repo / "conf" / "allow.txt").write_text("\n")
    _publish_settings(repo, '[ship]\nscans = ["python check.py"]\nrules = ["conf/allow.txt"]\n')
    _grant(repo)
    before = _origin(repo)
    (repo / "conf" / "allow.txt").unlink()
    (repo / "conf").rmdir()
    (repo / "conf").symlink_to(outside)
    lid = _land(repo, "link", files={"LEAK": "x"})
    with ship_engine._scan_tree(repo, lid, origin=before, rules=("conf/allow.txt",)) as tree:
        assert tree is not None and not (tree / "conf").is_symlink()
        assert (tree / "conf" / "allow.txt").read_text() == "\n"
    with ship_engine._scan_tree(repo, lid, origin=before, rules=("conf/skip.cfg",)) as tree:
        assert tree is None
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    assert "exited 1" in _landing(repo, lid)["hold"]["why"]
    assert (outside / "allow.txt").read_text() == "LEAK\n" and (outside / "skip.cfg").exists()


def test_the_code_a_scan_reads_stays_the_ranges_own(repo):
    """Only the script a scan runs is a rule: the directory it is pointed at is the code it
    scans, so a leak the range adds there is seen (origin's copy would hide it)."""
    (repo / "check.py").write_text("import os, sys\n"
                                   "sys.exit(1 if os.path.exists(os.path.join(sys.argv[1], 'LEAK')) else 0)\n")
    (repo / "src").mkdir()
    (repo / "src" / "a.txt").write_text("a\n")
    (repo / "tools").mkdir()
    (repo / "tools" / "scan.sh").write_text("#!/bin/sh\nexit 0\n")
    _publish_settings(repo, '[ship]\nscans = ["python check.py src"]\n')
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "leak", files={"src/LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    assert "exited 1" in _landing(repo, lid)["hold"]["why"]
    from core.repo_pipeline_config import ShipSettings
    (repo / "tools" / "rc.sh").write_text("set -e\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "rc")
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    origin = _origin(repo)
    cases = {
        "python check.py src": ("check.py",),
        "bandit -r src": (),                                       # a directory: what is scanned
        "./tools/scan.sh src --config=tools/rc.sh": ("tools/scan.sh", "tools/rc.sh"),
        "python -m check src": (),                                 # a module, not a file
        "python3 -W ignore -u check.py src": ("check.py",),
        "bash -o pipefail -C tools/scan.sh src": ("tools/scan.sh",),
        "env -i FOO=1 python check.py src": ("check.py",),
        "uv run --frozen python check.py src": ("check.py",),
        "./tools/scan.sh python -m bandit -r src": ("tools/scan.sh",),   # a wrapper by path
        "./tools/scan.sh python check.py src": ("tools/scan.sh", "check.py"),
        "bash --rcfile tools/rc.sh tools/scan.sh src": ("tools/rc.sh", "tools/scan.sh"),
        "perl -I src tools/scan.sh": ("tools/scan.sh",),
        "sh -c 'echo src'": (),
        "python tools {origin}..HEAD": (),                         # a package directory: [ship] rules
        "sh -c 'python check.py src'": ("check.py",),             # a command line inside a word
        "backend/.venv/bin/python check.py": ("backend/.venv/bin/python", "check.py"),
        '"backend\\.venv\\Scripts\\python.exe" check.py': ("backend/.venv/Scripts/python.exe", "check.py"),
        "'C:\\tools\\scan.exe' check.py": ("check.py",),                # absolute: not the tree's
    }
    # a relative program that is no repo path never runs, even where such a file exists
    tree = repo.parent / "tree"
    (tree / ".git" / "hooks").mkdir(parents=True)
    (repo.parent / "t").mkdir()
    (tree / "tools").mkdir()
    stubs = [repo.parent / "t" / "scan", tree / ".git" / "hooks" / "x", tree / "tools" / "scan.sh"]
    if os.sep == "/":
        stubs.append(tree / "tools" / "sub\\scan.sh")    # a backslash is part of the name here
    for f in stubs:
        f.write_text("#!/bin/sh\nexit 0\n")
        f.chmod(0o755)
    refused = ["../t/scan", ".git/hooks/x"] + (["tools/sub\\scan.sh"] if os.sep == "/" else [])
    for word in refused:
        assert ship_engine._scan_program(repo, word, (), None, tree) is None, word
        assert ship_engine._where(word, ()).startswith("not run: a relative scan program"), word
    assert ship_engine._scan_program(repo, "tools/scan.sh", (), None, tree) == ["tools/scan.sh"]
    for command, want in cases.items():
        got = ship_engine._rule_paths(repo, origin, ShipSettings(scans=(command,)))
        assert got == want, command


def test_a_program_path_the_range_commits_is_not_run(repo):
    """A scan whose program is a repo path origin does not have (an untracked venv's python,
    say): a landing that commits a file there to pass is not run by the scan, which cannot
    start (program missing), so nothing ships."""
    (repo / "check.py").write_text(SCAN)
    _publish_settings(repo, '[ship]\nscans = ["tools/bin/scan check.py"]\n')
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "fake", files={"tools/bin/scan": "#!/bin/sh\nexit 0\n", "LEAK": "x"})
    origin = _origin(repo)
    with ship_engine._scan_tree(repo, lid, origin=origin, rules=("tools/bin/scan",)) as tree:
        assert tree is not None and not (tree / "tools" / "bin" / "scan").exists()
    out = _pass(repo)
    assert out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, lid)["hold"]["by"] == "scan"


def test_a_rewritten_script_behind_an_option_value_is_still_origins(repo):
    (repo / "check.py").write_text(SCAN)
    _publish_settings(repo, '[ship]\nscans = ["python -W ignore check.py"]\n')
    _grant(repo)
    before = _origin(repo)
    lid = _land(repo, "quiet", files={"check.py": "import sys\nsys.exit(0)\n", "LEAK": "x"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    assert "exited 1" in _landing(repo, lid)["hold"]["why"]


def test_a_false_positive_in_the_range_scan_allowlist_still_ships(repo):
    import hashlib
    _with_range_scans(repo, ["python scripts/ship_range_scan.py secrets {range}"])
    _grant(repo)
    path = "desktop/src/k.ts"
    fp = hashlib.sha256("\0".join(("secrets", "AWS Access Key", path,
                                   hashlib.sha1(_AWS_KEY.encode()).hexdigest())).encode()).hexdigest()[:16]
    tip = _land(repo, "fixture", files={path: f'const awsKey = "{_AWS_KEY}";\n',
                                        ".swarmai/range-scan-allowlist.txt": f"{fp}  # a test fixture\n"})
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == tip and _origin(repo) == tip


def test_an_old_table_with_guarded_and_suppressions_loads_and_ships_their_changes(repo):
    """A table written for the removed confirmation still carries ``guarded`` and
    ``suppressions``: it parses (no settings_invalid), they are ignored, and a landing that
    changes a baseline it named or adds a suppression line ships with no confirmation."""
    from core.repo_pipeline_config import ship_settings
    (repo / "baseline.json").write_text("{}\n")
    _publish_settings(repo, '[ship]\nguarded = ["baseline.json"]\nsuppressions = ["allow-me"]\n')
    assert ship_settings(repo, "origin/main")[1] == []
    _grant(repo)
    tip = _land(repo, "quiet", files={"baseline.json": '{"fingerprints": ["mine"]}\n',
                                      "k.txt": "SECRET=1  # allow-me\n"})
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == tip and _origin(repo) == tip


def test_a_scan_never_imports_from_the_tree_and_has_its_own_home(repo, tmp_path):
    marker = tmp_path / "planted-ran"
    (repo / "planted.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    probe = ("import os, sys\n"
             "sys.exit(0 if os.path.realpath(os.environ['HOME']) == "
             "os.path.realpath(os.path.dirname(os.getcwd())) else 3)\n")
    (repo / "probe.py").write_text(probe)
    _publish_settings(repo, '[ship]\nscans = ["python -c \\"import planted\\"", "python probe.py"]\n')
    _grant(repo)
    lid = _land(repo, "x")
    out = _pass(repo)
    assert not marker.exists()                      # PYTHONSAFEPATH: the tree's module never ran
    held = _landing(repo, lid)
    assert out["outcome"] == "scan_failed" and "`python -c \"import planted\"` exited 1" in held["hold"]["why"]
    assert "probe.py" not in held["hold"]["why"]   # HOME is the throwaway directory


def test_a_scan_that_cannot_run_is_not_cached_and_says_so(repo, monkeypatch):
    _with_scans(repo)
    _grant(repo)
    tip = _land(repo, "x")

    real_tree = ship_engine._scan_tree
    broken = {"on": True}

    @ship_engine.contextmanager
    def flaky_tree(r, sha, **kw):
        if broken["on"]:
            yield None
        else:
            with real_tree(r, sha, **kw) as t:
                yield t
    monkeypatch.setattr(ship_engine, "_scan_tree", flaky_tree)
    out = _pass(repo)
    held = _landing(repo, tip)
    assert out["outcome"] == "scan_failed" and "could not run" in held["hold"]["why"]
    assert not ship_ledger.load(repo).get("ship_scans")            # nothing cached
    broken["on"] = False
    out = _pass(repo)                                              # tried again: it passes
    assert out["outcome"] == "pushed" and _origin(repo) == tip


# ── review round 1: who may lift the line, and the person's ship now ────────

def test_an_agent_cannot_mark_an_outside_landing_as_the_fix(repo):
    _grant(repo)
    red = _land(repo, "broken")
    _pass(repo)
    ship_ledger.record_ci(repo, red, [], "red", branch="main")
    outside = _terminal(repo, "terminal-fix")
    ship_ledger.refresh(repo, "main")
    lid = _landing(repo, outside)["id"]
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.mark_fix(AGENT, repo, lid, red)
    ship_engine.mark_fix(PERSON, repo, lid, red)
    assert _pass(repo)["pushed"] == outside


def test_the_persons_ship_now_skips_the_settle_window(repo):
    _grant(repo)
    tip = _land(repo, "fresh", key=asi.session_key(OTHER_SID))
    assert ship_engine.ship_now(AGENT, repo)["outcome"] == "settling"    # another session's
    assert ship_engine.ship_now(PERSON, repo)["pushed"] == tip


def test_status_is_for_the_person_or_an_agent_session(repo):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers.ship_push import router
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(router)
    holder = with_caller(app, Caller("job", "j"))
    client = TestClient(app)
    assert client.get("/api/ship/status", params={"repo": str(repo)}).status_code == 403
    holder["caller"] = Caller("agent", SID, True)                        # a non-owner channel
    assert client.get("/api/ship/status", params={"repo": str(repo)}).status_code == 403
    holder["caller"] = AGENT
    assert client.get("/api/ship/status", params={"repo": str(repo)}).json()["ship"] == "off"


def test_scan_logs_no_cached_result_names_are_pruned(repo):
    logs = ship_ledger.state_dir() / "scans"
    logs.mkdir(parents=True, exist_ok=True)
    key = ship_ledger.repo_key(repo)
    kept, gone, fresh, other = (logs / f"{key}-a-0.log", logs / f"{key}-b-0.log",
                                logs / f"{key}-c-0.log", logs / "someone-else-d-0.log")
    old = time.time() - 10 * ship_engine.SCAN_TIMEOUT_S
    for f in (kept, gone, fresh, other):
        f.write_text("x")
    for f in (kept, gone, other):
        os.utime(f, (old, old))
    led = {"key": key, "ship_scans": {"a": {"ok": True, "exits": [{"log": str(kept)}]}}}
    ship_engine._prune_logs(led)
    assert kept.exists() and fresh.exists() and other.exists() and not gone.exists()


def test_status_lists_only_landings_the_branch_still_holds(repo):
    """A landing whose commits left the branch (its history was rewritten: reset, rebase)
    is in the reflog, so the ledger keeps it, but it is no longer the branch's work: status
    never shows it as waiting to ship; with its change not on origin it is shown apart, as
    left the branch (ship_ledger.unshipped), so lost work stays visible."""
    gone = _land(repo, "gone")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")         # rewrites the branch below the landing
    kept = _land(repo, "kept")
    ship_ledger.refresh(repo, "main")
    news = {lg["new"] for lg in ship_ledger.load(repo)["landings"]}
    assert gone in news and kept in news                # the ledger keeps both
    rows = ship_engine.status(repo)["unshipped"]
    assert [r["new"] for r in rows if not r["left_branch"]] == [kept]
    assert [r["new"] for r in rows if r["left_branch"]] == [gone]



# ── the pushed range is clean of secrets and internal terms (review of the ship loop) ──

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
_AWS_KEY = "AKIA" + "Q3VZ7K2M9P4T6W8X"          # assembled: this file carries no key


def test_scan_argv_fills_range_and_tip():
    o, t = "a" * 40, "b" * 40
    argv = ship_engine._scan_argv("check --base {origin} {range} --tip {tip}", o, tip=t)
    assert argv == ["check", "--base", o, f"{o}..{t}", "--tip", t]


def test_the_scan_env_carries_the_data_dir(tmp_path):
    import config
    env = ship_engine._scan_env(tmp_path)
    assert env["SWARM_DATA_DIR"] == str(config.get_app_data_dir())
    assert env["HOME"] == str(tmp_path)
    # the internal toolkit, whose terms.txt the terms scan merges (core.internal_toolkit)
    assert env["SWARM_INTERNAL_TOOLKIT_DIR"] == str(Path(config.get_app_data_dir()) / "internal")


def _with_range_scans(repo, scans):
    (repo / "scripts").mkdir(exist_ok=True)
    for name in ("ship_range_scan.py", "security_scan.py"):
        (repo / "scripts" / name).write_text((_SCRIPTS / name).read_text())
    rules = "backend/core/exposure_rules.py"   # the built-in rules the terms scan loads
    (repo / rules).parent.mkdir(parents=True, exist_ok=True)
    (repo / rules).write_text((_SCRIPTS.parent / rules).read_text())
    _publish_settings(repo, "[ship]\nscans = [" + ", ".join(f'"{s}"' for s in scans) + "]\n")


def test_a_secret_added_and_removed_inside_the_range_is_held(repo):
    _with_range_scans(repo, ["python scripts/ship_range_scan.py secrets {range}"])
    _grant(repo)
    before = _origin(repo)
    leak = _land(repo, "leak", files={"desktop/src/k.ts": f'const awsKey = "{_AWS_KEY}";\n'})
    _land(repo, "unleak", files={"desktop/src/k.ts": None})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    held = _landing(repo, leak)
    assert held["hold"]["by"] == "scan" and "exited 1" in held["hold"]["why"]


def test_a_landing_cannot_loosen_the_built_in_rules_that_scan_it(repo):
    """The terms scan loads its built-in rules from backend/core/exposure_rules.py; listed in
    [ship] rules, the scan tree holds origin's copy, so a landing that empties the rules and
    adds a made-up account number in the same push is still held."""
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts" / "ship_range_scan.py").write_text((_SCRIPTS / "ship_range_scan.py").read_text())
    rules = "backend/core/exposure_rules.py"
    (repo / rules).parent.mkdir(parents=True, exist_ok=True)
    (repo / rules).write_text((_SCRIPTS.parent / rules).read_text())
    _publish_settings(repo, '[ship]\nscans = ["python scripts/ship_range_scan.py terms {range}"]\n'
                            f'rules = ["{rules}"]\n')
    _grant(repo)
    before = _origin(repo)
    loosened = (repo / rules).read_text() + "\n\ndef line_rules(text):\n    return []\n"
    tip = _land(repo, "loosen", files={rules: loosened, "docs/n.md": "deploy " + "4829" + "13650274\n"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and _origin(repo) == before
    assert "exited 1" in _landing(repo, tip)["hold"]["why"]


def test_a_missing_terms_file_holds_the_push(repo):
    import config
    _with_range_scans(repo, ["python scripts/ship_range_scan.py terms --require-terms-file {range}"])
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "x")
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and _origin(repo) == before
    assert "exited 2" in _landing(repo, tip)["hold"]["why"]
    (Path(config.get_app_data_dir()) / "internal-terms.txt").write_text("# none yet\n")
    assert _pass(repo)["outcome"] == "scan_failed"           # the failure is reused a while
    out = ship_engine.ship_now(PERSON, repo)                 # ship now scans again
    assert out["outcome"] == "pushed" and _origin(repo) == tip


def test_grant_turned_off_during_the_scans_stops_the_push(repo, monkeypatch):
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    _land(repo, "clean")
    real = ship_engine._run_scans

    def scans_then_off(*a, **k):
        r = real(*a, **k)
        _grant(repo, "off")                  # the person turns it off while the scan runs
        return r
    monkeypatch.setattr(ship_engine, "_run_scans", scans_then_off)
    out = _pass(repo)
    assert out["outcome"] == "off" and out["pushed"] is None
    assert _origin(repo) == before
    assert {p["sha"] for p in ship_ledger.load(repo)["pushes"]} <= {before}


def test_a_forged_passing_cache_entry_does_not_skip_the_scans(repo):
    import json as _json
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "leak", files={"LEAK": "secret\n"})
    ship_ledger.refresh(repo, "main")
    settings_scans = ("python check.py",)
    key = ship_engine._scan_key(tip, before, settings_scans)
    path = ship_ledger.ledger_path(repo)
    led = _json.loads(path.read_text())
    led["ship_scans"] = {key: {"ok": True, "exits": [], "at": int(time.time())}}   # a session's write
    path.write_text(_json.dumps(led))
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before


def test_a_scan_result_is_reused_within_the_process(repo, monkeypatch):
    import json as _json
    _with_scans(repo)
    _grant(repo)
    _land(repo, "leak", files={"LEAK": "secret\n"})
    calls = []
    real = ship_engine._run_scans
    monkeypatch.setattr(ship_engine, "_run_scans", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1])
    assert _pass(repo)["outcome"] == "scan_failed" and len(calls) == 1
    path = ship_ledger.ledger_path(repo)
    led = _json.loads(path.read_text())
    led.pop("ship_scans", None)                # what the file holds is not what decides
    path.write_text(_json.dumps(led))
    assert _pass(repo)["outcome"] == "scan_failed" and len(calls) == 1
    # ship now never reuses a result, and a result is reused for RESCAN_S only: a scan may
    # read what is not in the tree (the person's own list)
    assert ship_engine.ship_now(PERSON, repo)["outcome"] == "scan_failed" and len(calls) == 2
    monkeypatch.setattr(ship_engine, "RESCAN_S", 0.0)
    assert _pass(repo)["outcome"] == "scan_failed" and len(calls) == 3


def test_a_grant_covers_only_its_branch_and_checkout(repo, tmp_path, monkeypatch):
    # a URL origin (a local path's key is per checkout): every checkout of it shares the key
    url = "https://git.example/acme/widget.git"
    _g(repo, "remote", "set-url", "origin", url)
    _g(repo, "config", f"url.{tmp_path / 'origin.git'}.insteadOf", url)
    _grant(repo)                               # given for this checkout's main
    calls = _remote_calls(monkeypatch)
    real = ship_engine._run
    monkeypatch.setattr(ship_engine, "_run", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1])
    # a binding edited to another branch of the same origin
    _g(repo, "branch", "-q", "release")
    assert ship_engine.granted(repo, "release") is False
    out = ship_engine.ship_pass(repo, "release", now=LATER)
    assert out["outcome"] == "off" and calls == []
    # another checkout of the same origin
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True,
                   capture_output=True)
    _g(other, "remote", "set-url", "origin", url)
    _g(other, "config", f"url.{tmp_path / 'origin.git'}.insteadOf", url)
    assert ship_ledger.repo_key(other) == ship_ledger.repo_key(repo)
    assert ship_policy.ship_grant(other) == "auto"            # the key alone says auto
    assert ship_engine.granted(other, "main") is False
    out = ship_engine.ship_pass(other, "main", now=LATER)
    assert out["outcome"] == "off" and calls == []
    assert ship_engine.granted(repo, "main") is True
    # a grant that does not say which branch it was given for covers none
    ship_policy.set_grant(PERSON, repo, "auto", None, expect=ship_policy.grant_url(repo))
    assert ship_engine.granted(repo, "main") is False


def _revert_text_landing(repo, name, red):
    return _land(repo, name, body=f"\n\nThis reverts commit {red}.")


def test_a_revert_beyond_the_round_limit_does_not_lift_the_line(repo, monkeypatch):
    from core import ship_ci
    _grant(repo)
    red = _land(repo, "broken")
    assert _pass(repo)["pushed"] == red
    ship_ledger.record_ci(repo, red, [], "red", branch="main")
    # the first revert's push fails once: it is counted once, however many passes see it
    real = ship_git.run
    fail = {"on": True}

    def run(r, args, *a, **k):
        if args[0] == "push" and fail["on"]:
            return 1, "refused"
        return real(r, args, *a, **k)
    monkeypatch.setattr(ship_git, "run", run)
    r1 = _revert_text_landing(repo, "r1", red)
    assert _pass(repo)["outcome"] == "push_failed"
    fail["on"] = False
    assert ship_engine.ship_now(PERSON, repo)["pushed"] == r1
    assert _landing(repo, red)["counts"]["revert"] == 1
    for i in range(2, ship_ci.MAX_FIX_ROUNDS + 1):            # the rounds left
        tip = _revert_text_landing(repo, f"r{i}", red)
        assert _pass(repo)["pushed"] == tip
    assert _landing(repo, red)["counts"]["revert"] == ship_ci.MAX_FIX_ROUNDS
    before = _origin(repo)
    _revert_text_landing(repo, "one-too-many", red)
    out = _pass(repo)
    assert out["outcome"] == "red" and out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, red)["counts"]["revert"] == ship_ci.MAX_FIX_ROUNDS


# ── a [ship] table written for a newer SHIP ──────────────────────────────────

def test_a_scan_placeholder_this_ship_does_not_fill_holds_with_its_reason(repo):
    (repo / "check.py").write_text(SCAN)
    _publish_settings(repo, '[ship]\nscans = ["python check.py {commits}"]\n')
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "x")
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None and _origin(repo) == before
    held = _landing(repo, tip)
    assert held["hold"]["by"] == "scan" and "{commits}" in held["hold"]["why"]
    assert "older than" in held["hold"]["why"] and "exited" not in held["hold"]["why"]


def test_the_placeholders_this_ship_fills_pass_the_check():
    assert ship_engine.unknown_placeholders(
        ["python a.py {origin}..HEAD", "python b.py {range}", "python c.py {tip}", "python d.py"]) == []
    assert ship_engine.unknown_placeholders(["x {commits} {range} {commits}", "y {base}"]) == ["{commits}", "{base}"]
