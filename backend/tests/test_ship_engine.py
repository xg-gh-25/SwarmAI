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
  created; the person's pre-push hook runs and can refuse; a failing scan holds the
  first failing landing and pushes none of it, and the hold goes when the scan passes;
  no force push can be produced;
- the [ship]-change guard (part B's open HIGH): a landing setting ``ci = "echo pass"``
  waits for the person, an agent cannot release it, and it ships after the confirmation;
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
from core import caller_identity, ship_engine, ship_ledger, ship_policy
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
    ship_policy.set_grant(PERSON, repo, ship, "main")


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
    assert ship_policy.ship_grant(repo) == "off"           # nobody answered: off
    out = _pass(repo)
    assert out["outcome"] == "off" and out["pushed"] is None
    rows = ship_ledger.refresh_all()                        # the loop's pass refreshes only
    assert rows[0]["landings"] == 1 and "ship" not in rows[0]
    _grant(repo, "off")
    assert _pass(repo)["outcome"] == "off"
    assert calls == [] and _origin(repo) == before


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
    ship_policy.set_grant(PERSON, r, "auto", "main")
    out = ship_engine.ship_pass(r, "main", now=LATER)
    assert out["outcome"] == "no_remote_branch"
    assert _g(origin, "for-each-ref") == ""


def test_pre_push_hook_runs_and_can_refuse(repo, tmp_path):
    _grant(repo)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    marker = tmp_path / "pre-push-ran"
    hook = hooks / "pre-push"
    hook.write_text(f"#!/bin/sh\necho ran >> '{marker}'\nexit ${{SHIP_TEST_HOOK_EXIT:-0}}\n")
    hook.chmod(0o755)
    _g(repo, "config", "core.hooksPath", str(hooks))          # the person's own hooks
    before = _origin(repo)
    tip = _land(repo, "one")
    os.environ["SHIP_TEST_HOOK_EXIT"] = "1"
    try:
        out = _pass(repo)
    finally:
        del os.environ["SHIP_TEST_HOOK_EXIT"]
    assert out["outcome"] == "push_failed" and marker.read_text().count("ran") == 1
    assert _origin(repo) == before and ship_ledger.load(repo)["pushes"] == []
    out = _pass(repo)                     # the automatic pass does not repeat the same push
    assert out["outcome"] == "push_failed" and marker.read_text().count("ran") == 1
    out = ship_engine.ship_now(AGENT, repo)            # an explicit ship now tries again
    assert out["outcome"] == "pushed" and marker.read_text().count("ran") == 2
    assert _origin(repo) == tip


def test_every_push_is_a_plain_fast_forward(repo, monkeypatch):
    _grant(repo)
    _land(repo, "one")
    seen = []
    real = ship_engine._run
    monkeypatch.setattr(ship_engine, "_run", lambda r, args, *a, **k: (seen.append(list(args)),
                                                                        real(r, args, *a, **k))[1])
    assert _pass(repo)["outcome"] == "pushed"
    pushes = [a for a in seen if a and a[0] == "push"]
    assert pushes == [["push", "origin", f"{_head(repo)}:refs/heads/main"]]
    every = [t for a in seen for t in a]
    assert not any(t.startswith("+") or t.startswith("--force") or t in ("-f", "--mirror")
                   or "hooksPath" in t for t in every)


@settings(max_examples=300, deadline=None)
@given(sha=st.one_of(st.text(max_size=70), st.from_regex(r"[0-9a-f]{40}", fullmatch=True)),
       branch=st.one_of(st.text(max_size=40), st.from_regex(r"[+-]?[A-Za-z0-9._/-]{1,30}",
                                                             fullmatch=True)))
def test_push_argv_never_forces(sha, branch):
    try:
        argv = ship_engine.push_argv(sha, branch)
    except (ship_engine.ShipError, ship_ledger.LedgerError):
        return
    assert argv == ["push", "origin", f"{sha}:refs/heads/{branch}"]
    assert not any(t.startswith(("+", "-")) for t in argv[1:])
    assert ":" in argv[2] and not argv[2].startswith(("+", ":"))


def test_fetch_never_forces():
    argv = ship_engine.fetch_argv("main")
    assert not any(t.startswith("+") or t.startswith("--force") or t == "-f" for t in argv)
    with pytest.raises(ship_ledger.LedgerError):
        ship_engine.fetch_argv("+main")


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
    # dropping the scan from [ship] in the same range: origin's [ship] decides, and the
    # change itself waits for the person
    lid = _land(repo, "both", files={"LEAK": "x", ".swarmai/pipeline.toml": "[ship]\nscans = []\n"})
    out = _pass(repo)
    assert out["pushed"] is None and _origin(repo) == before
    assert _landing(repo, lid)["hold"]["by"] == "ship_change"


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
    guarded = ship_settings_of(data)[0].guarded
    assert ".swarmai/range-scan-allowlist.txt" in guarded        # a false positive waits for the person
    assert ship_settings_of({})[0].scans == ()                      # every other repo: none


# ── the [ship]-change guard (part B's open HIGH) ────────────────────────────

def test_ship_table_change_waits_for_the_person(repo):
    _publish_settings(repo, '[ship]\nci_workflows = ["CI"]\n')
    _grant(repo)
    below = _land(repo, "below")
    loosen = _land(repo, "loosen", files={".swarmai/pipeline.toml": '[ship]\nci = "echo pass"\n'})
    out = _pass(repo)
    assert out["pushed"] == below and _origin(repo) == below
    held = _landing(repo, loosen)
    assert held["state"] == "held" and held["hold"]["by"] == "ship_change"
    # the next pass finds the same fact: the hold (and its Needs You item's age) is unchanged
    later = ship_ledger._now() + 500
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ship_ledger, "_now", lambda: later)
        assert _pass(repo)["outcome"] == "ship_change"
    assert _landing(repo, loosen)["hold"] == held["hold"]
    assert _landing(repo, loosen)["history"] == held["history"]
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_release(AGENT, repo, held["id"])
    ship_ledger.release_hold(repo, held["id"])            # even a direct release: held again
    assert _pass(repo)["outcome"] == "ship_change" and _origin(repo) == below
    for caller in (AGENT, Caller("job", "j"), caller_identity.SYSTEM):
        with pytest.raises(caller_identity.NotThePerson):
            ship_engine.confirm_settings(caller, repo, held["id"])
    ship_engine.confirm_settings(PERSON, repo, held["id"])
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == loosen


def test_an_unchanged_table_is_no_change(repo):
    _publish_settings(repo, '[ship]\nci_workflows = ["CI"]\n')
    _grant(repo)
    # the file changes, its [ship] table does not
    tip = _land(repo, "other", files={".swarmai/pipeline.toml":
                                      '[landing]\nauthor = "repo"\n\n[ship]\nci_workflows = ["CI"]\n'})
    assert _pass(repo)["pushed"] == tip


def test_digest_tells_tables_apart(repo):
    head = _head(repo)
    assert ship_engine.ship_table_digest(repo, head) == ship_engine.ship_table_digest(repo, head)
    a = _land(repo, "a", files={".swarmai/pipeline.toml": '[ship]\nci = "echo pass"\n'})
    b = _land(repo, "b", files={".swarmai/pipeline.toml": "not toml [[[\n"})
    digests = {ship_engine.ship_table_digest(repo, s) for s in (head, a, b)}
    assert len(digests) == 3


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


# ── Needs You: one item per owner hold and per [ship] change ────────────────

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

def test_cli_maps_each_command_to_its_route(repo, monkeypatch):
    from core import ship_cli
    calls = []
    monkeypatch.setattr(ship_cli, "_call", lambda m, p, b, q, t: (calls.append((m, p, b, q)), 0)[1])
    monkeypatch.chdir(repo)
    assert ship_cli.main(["now"]) == 0
    assert ship_cli.main(["hold", "--landing", "l_1", "--why", "sure?"]) == 0
    assert ship_cli.main(["release", "--landing", "l_1", "--repo", str(repo)]) == 0
    assert ship_cli.main(["status"]) == 0
    r = str(repo)
    assert calls == [
        ("POST", "/api/ship/now", {"repo": r}, None),
        ("POST", "/api/ship/hold", {"repo": r, "landing": "l_1", "why": "sure?"}, None),
        ("POST", "/api/ship/release", {"repo": r, "landing": "l_1"}, None),
        ("GET", "/api/ship/status", None, {"repo": r})]
    assert ship_cli.main(["hold", "--landing", "l_1"]) == 64          # --why is required
    assert ship_cli.main(["push"]) == 64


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


# ── review round 1: the scanner cannot be rewritten by what it scans ────────

def test_a_landing_rewriting_the_scan_script_waits_for_the_person(repo):
    _with_scans(repo)
    _grant(repo)
    before = _origin(repo)
    # the leak and a scanner that passes everything, in one landing
    lid = _land(repo, "neuter", files={"LEAK": "secret\n", "check.py": "raise SystemExit(0)\n"})
    out = _pass(repo)
    assert out["pushed"] is None and _origin(repo) == before
    held = _landing(repo, lid)
    assert held["hold"]["by"] == "ship_change" and "check.py" in held["hold"]["why"]


def test_a_guarded_file_change_waits_for_the_person(repo):
    (repo / "baseline.json").write_text("{}\n")
    _publish_settings(repo, '[ship]\nguarded = ["baseline.json"]\n')
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "suppress", files={"baseline.json": '{"fingerprints": ["mine"]}\n'})
    assert _pass(repo)["pushed"] is None and _origin(repo) == before
    assert _landing(repo, tip)["hold"]["by"] == "ship_change"
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, tip)["id"])
    assert _pass(repo)["pushed"] == tip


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
    def flaky_tree(r, sha):
        if broken["on"]:
            yield None
        else:
            with real_tree(r, sha) as t:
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


# ── TEST visit: a line that switches the scan off waits for the person ─────

def test_a_landing_adding_a_suppression_waits_for_the_person(repo):
    (repo / "check.py").write_text(
        "import pathlib, sys\n"
        "bad = [p for p in pathlib.Path('.').glob('*.txt')\n"
        "       if 'SECRET' in p.read_text() and 'allow-me' not in p.read_text()]\n"
        "sys.exit(1 if bad else 0)\n")
    _publish_settings(repo, '[ship]\nscans = ["python check.py"]\nsuppressions = ["allow-me"]\n')
    _grant(repo)
    before = _origin(repo)
    tip = _land(repo, "quiet", files={"k.txt": "SECRET=1  # allow-me\n"})
    assert _pass(repo)["pushed"] is None and _origin(repo) == before    # the scan passes, but
    held = _landing(repo, tip)
    assert held["hold"]["by"] == "ship_change" and "allow-me" in held["hold"]["why"]
    ship_engine.confirm_settings(PERSON, repo, held["id"])
    assert _pass(repo)["pushed"] == tip
    # a later landing with no new suppression line ships on the confirmed rules
    nxt = _land(repo, "plain")
    assert _pass(repo)["pushed"] == nxt


def test_swarmai_guards_its_scanner_and_its_suppressions():
    from core.repo_pipeline_config import ship_settings_of
    import tomllib
    root = Path(__file__).resolve().parents[2]
    s = ship_settings_of(tomllib.loads((root / ".swarmai" / "pipeline.toml").read_text()))[0]
    assert {"bandit-baseline.json", ".secrets.baseline", "cors-baseline.json",
            "backend/.bandit"} <= set(s.guarded)
    assert s.suppressions == (r"(?i)pragma:\s*(allow|white)list", r"(?i)#\s*nosec")


# ── review visit 2: every form the scanner honours, the line under it, per file ──

def _swarmai_suppressions():
    from core.repo_pipeline_config import ship_settings_of
    import tomllib
    root = Path(__file__).resolve().parents[2]
    return ship_settings_of(tomllib.loads((root / ".swarmai" / "pipeline.toml").read_text()))[0].suppressions


@pytest.mark.parametrize("line", [
    "k = 'x'  # pragma: allowlist secret",
    "k = 'x'  # pragma:allowlist secret",
    "k = 'x'  # pragma: " + "white" + "list secret",
    "k = 'x'  # PRAGMA: Allowlist secret",
    "run(c, shell=True)  # nosec",
    "run(c, shell=True)  #nosec B602",
])
def test_every_form_of_an_inline_allowlist_is_held(repo, line):
    import json as _json
    marks = _json.dumps(list(_swarmai_suppressions()))
    _publish_settings(repo, f"[ship]\nsuppressions = {marks}\n")
    _grant(repo)
    tip = _land(repo, "quiet", files={"k.py": line + "\n"})
    assert _pass(repo)["pushed"] is None
    assert _landing(repo, tip)["hold"]["by"] == "ship_change"


def test_changing_the_line_under_a_confirmed_nextline_pragma_is_held_again(repo):
    _publish_settings(repo, '[ship]\nsuppressions = ["allow-next"]\n')
    _grant(repo)
    first = _land(repo, "pragma", files={"k.py": "# allow-next\nk = 'harmless'\n"})
    assert _pass(repo)["pushed"] is None
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, first)["id"])
    assert _pass(repo)["pushed"] == first
    # the pragma line is on origin now; a landing rewrites the line it covers
    second = _land(repo, "covered", files={"k.py": "# allow-next\nk = 'AKIAREALSECRET'\n"})
    assert _pass(repo)["pushed"] is None
    assert _landing(repo, second)["hold"]["by"] == "ship_change"


def test_a_confirmation_covers_its_own_lines_only(repo):
    _publish_settings(repo, '[ship]\nsuppressions = ["allow-me"]\n')
    _grant(repo)
    a = _land(repo, "a", files={"a.txt": "x  # allow-me\n"})
    _pass(repo)
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, a)["id"])
    assert _pass(repo)["pushed"] == a
    b = _land(repo, "b", files={"b.txt": "x  # allow-me\n"})          # the same text elsewhere
    out = _pass(repo)
    assert out["pushed"] is None and _landing(repo, b)["hold"]["by"] == "ship_change"


def test_a_failed_read_of_the_settings_is_never_absent(repo, monkeypatch):
    from core import repo_pipeline_config as rpc
    _publish_settings(repo, "[ship]\nscans = []\n")
    head = _head(repo)
    real = rpc._git
    monkeypatch.setattr(rpc, "_git", lambda root, *a: (
        subprocess.CompletedProcess(a, 128, b"", b"boom") if a[:1] == ("show",) else real(root, *a)))
    with pytest.raises(ship_ledger.LedgerError):
        ship_engine.ship_table_digest(repo, head)


# ── review visit 3: a copy of a confirmed suppressed line in the same file ──

def test_a_copy_of_a_confirmed_line_in_the_same_file_is_held(repo):
    _publish_settings(repo, '[ship]\nsuppressions = ["allow-me"]\n')
    _grant(repo)
    a = _land(repo, "a", files={"a.txt": "head\np\nx  # allow-me\n"})
    _pass(repo)
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, a)["id"])
    assert _pass(repo)["pushed"] == a
    # the same line again, under the same line above, in the same file, nothing added under
    # it: the added lines alone equal the confirmed ones; the file's count of them does not
    b = _land(repo, "b", files={"a.txt": "p\nx  # allow-me\nhead\np\nx  # allow-me\n"})
    assert _pass(repo)["pushed"] is None
    assert _landing(repo, b)["hold"]["by"] == "ship_change"


def test_swapping_one_suppression_for_a_copy_of_a_confirmed_one_is_held(repo):
    _publish_settings(repo, '[ship]\nsuppressions = ["allow-me"]\n')
    _grant(repo)
    base = _land(repo, "base", files={"a.txt": "head\nq\ny  # allow-me\n"})
    _pass(repo)
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, base)["id"])
    _pass(repo)
    a = _land(repo, "a", files={"a.txt": "head\nq\ny  # allow-me\np\nx  # allow-me\n"})
    _pass(repo)
    ship_engine.confirm_settings(PERSON, repo, _landing(repo, a)["id"])
    assert _pass(repo)["pushed"] == a
    # drop the older suppression and add a second copy of the confirmed one
    b = _land(repo, "b", files={"a.txt": "head\np\nx  # allow-me\nq\np\nx  # allow-me\n"})
    assert _pass(repo)["pushed"] is None
    assert _landing(repo, b)["hold"]["by"] == "ship_change"


def test_status_lists_only_landings_the_branch_still_holds(repo):
    """A landing whose commits left the branch (its history was rewritten: reset, rebase)
    is in the reflog, so the ledger keeps it, but it is no longer the branch's work: status
    does not count it as waiting to ship, so the person is never shown ghost landings."""
    gone = _land(repo, "gone")
    _g(repo, "reset", "-q", "--hard", "HEAD~1")         # rewrites the branch below the landing
    kept = _land(repo, "kept")
    ship_ledger.refresh(repo, "main")
    news = {lg["new"] for lg in ship_ledger.load(repo)["landings"]}
    assert gone in news and kept in news                # the ledger keeps both
    rows = ship_engine.status(repo)["unshipped"]
    assert [r["new"] for r in rows] == [kept]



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


def _with_range_scans(repo, scans):
    (repo / "scripts").mkdir(exist_ok=True)
    for name in ("ship_range_scan.py", "security_scan.py"):
        (repo / "scripts" / name).write_text((_SCRIPTS / name).read_text())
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
    assert _origin(repo) == before and ship_ledger.load(repo)["pushes"] == []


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
    calls = []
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
    ship_policy.set_grant(PERSON, repo, "auto", None)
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
    real = ship_engine._run
    fail = {"on": True}

    def run(r, args, *a, **k):
        if args[0] == "push" and fail["on"]:
            return 1, "refused"
        return real(r, args, *a, **k)
    monkeypatch.setattr(ship_engine, "_run", run)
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
