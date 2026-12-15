"""Tests Pipeline v1 authorized manual landing.

Methodology: real temporary main + linked worktree, generated REPORT tree, in-memory
oracle, and actual commit-tree/ff-only integration. No production repositories.
"""
from __future__ import annotations

import subprocess

import pytest

from core.run_protocol import auth, checks, events as ev, git_tree, tree
from core.run_protocol.landing import (LandingError, approve_from_event, execute_request,
                                       prepare_request)
from core.run_protocol.store import AuditStore

AT = "2026-10-22T00:00:00+00:00"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


def _rig(tmp_path):
    main = tmp_path / "main"; main.mkdir()
    _git(main, "init", "-q"); _git(main, "config", "user.email", "a@b.c"); _git(main, "config", "user.name", "T")
    (main / "a.py").write_text("old\n"); _git(main, "add", "."); _git(main, "commit", "-qm", "base")
    base = _git(main, "rev-parse", "HEAD")
    worktree = tmp_path / "wt"
    _git(main, "worktree", "add", "-qb", "run/run_one", str(worktree), base)
    (worktree / "a.py").write_text("new\n")
    authority = ev.EventAuthority()
    store = AuditStore(tmp_path / "audit", "run_one", authority)
    code_tree = tree.build_code_trees({"repo": str(worktree)}, "run_one",
                                      git_tree.write_tree, git_tree.list_reserved)["repo"]
    # the agent's TEST report on this tree (S6-1): LG-1 reads it from the events
    from core.run_protocol import validation_report as vr
    from core.run_protocol.store import NEXT
    row = vr.parse({"reports": [{"repo": "repo", "rationale": "covers a.py",
                                 "tests_changed": [], "commands": [
                                     {"command": "make test", "cwd": ".", "result": "pass"}]}]},
                   ["repo"])[0]
    store.append_new(writer=authority.writer("cli"), kind="validation_report", at=AT,
                     ordinal=NEXT, payload=vr.event_payload("test", row, code_tree))
    context = checks.make_context(
        profile="direct", requirement_variant="lite", design_variant="lite",
        requirements={}, design={}, events=store.read_events(), authority=authority,
        run={"mode": "isolated", "code_trees": {"repo": code_tree},
             "run_bases": {"repo": base},
             # S6-2: REVIEW completed this patch (LG-1 lands only a reviewed one)
             "patch_ids": {"repo": "p" * 40}, "reviewed_patches": [{"repo": "p" * 40}]},
        expected_repos={"repo"})
    return main, worktree, base, store, context


def test_prepare_approve_execute_binds_report_and_lands(tmp_path):
    main, worktree, base, store, context = _rig(tmp_path)
    prepared = prepare_request(
        store, run_id="run_one", session_id="session_1", action="land",
        repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
        integration_roots={"repo": str(main)},
        render_report=lambda request, results: f"# Report\nrequest: {request}\n".encode())
    assert prepared["request"]["binding_digest"]
    kinds = [row["kind"] for row in store.read_events()]
    assert kinds[0] == "validation_report" and kinds[1] == "stage_attempt"
    assert kinds.count("check") == 3                 # LG-1, LG-3, LG-4 (S6-1)
    assert kinds.index("land_intent") < kinds.index("render") < len(kinds) - 1
    assert kinds[-1] == "land_request"
    # an authorization is the person's or the host's: anyone else's is refused, unrecorded
    for by in ("agent", "auto", ""):
        with pytest.raises(LandingError):
            approve_from_event(store, "q1", now=0, at=AT, authorized_by=by)
    assert "auth" not in [row["kind"] for row in store.read_events()]
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")   # the daemon, after the person
    commits = execute_request(
        store, "q1", session_id="session_1",
        repos={"repo": str(worktree)}, integration_roots={"repo": str(main)},
        message="feat: land\n\nCo-Authored-By: Swarm <swarm@swarmai.dev>", at=AT, now=1)
    assert _git(main, "rev-parse", "HEAD") == commits["repo"]
    assert (main / "a.py").read_text() == "new\n"
    assert (main / ".aidlc/deliverables/run_one/REPORT.md").is_file()
    assert [row["kind"] for row in store.read_events()][-3:] == ["auth", "auth_consumed", "land"]
    assert prepared["request"] == store.read_events()[-4]["payload"]["request"]   # C1
    with pytest.raises(LandingError, match="already consumed"):
        execute_request(store, "q1", session_id="session_1",
                        repos={"repo": str(worktree)}, integration_roots={"repo": str(main)},
                        message="again", at=AT, now=2)
    assert [row["kind"] for row in store.read_events()][-1] == "integrity"


def test_tree_change_after_prepare_refuses_before_consuming(tmp_path):
    main, worktree, _base, store, context = _rig(tmp_path)
    prepared = prepare_request(
        store, run_id="run_one", session_id="session_1", action="land",
        repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
        integration_roots={"repo": str(main)},
        render_report=lambda *_: b"# Report\n")
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")
    (worktree / "a.py").write_text("changed again\n")
    with pytest.raises(LandingError, match="trees changed"):
        execute_request(store, "q1", session_id="session_1",
                        repos={"repo": str(worktree)}, integration_roots={"repo": str(main)},
                        message="x", at=AT, now=1)
    assert "auth_consumed" not in [row["kind"] for row in store.read_events()]


def test_plan_row_without_author_or_trailer_is_refused_not_filled_in():
    """No old-run compatibility (usable-by-anyone r16): a plan row missing the frozen
    author / trailer is not landed as Swarm with the Swarm trailer."""
    from core.run_protocol.landing import LandingError, _row_author, _row_message
    for row in ({"base": "b"}, {"base": "b", "author": "A <a@x>"}, {"base": "b", "trailer": ""}):
        with pytest.raises(LandingError):
            _row_message("m", row)
        with pytest.raises(LandingError):
            _row_author(row)
    assert _row_message("m", {"author": "A <a@x>", "trailer": ""}) == "m\n"


def test_landing_message_always_carries_the_project_trailer():
    from core.run_protocol.landing import LandingError, with_trailer
    TRAILER = "Co-Authored-By: Swarm <swarm@swarmai.dev>"
    assert with_trailer("feat: x", TRAILER) == f"feat: x\n\n{TRAILER}\n"
    once = with_trailer(f"feat: x\n\n{TRAILER}", TRAILER)
    assert once.count(TRAILER) == 1 and with_trailer(once, TRAILER) == once
    with pytest.raises(LandingError):
        with_trailer("  ", TRAILER)


def test_the_landed_commit_names_its_run(tmp_path):
    from core.run_protocol.landing import _row_message, run_trailer, with_trailer
    TRAILER = "Co-Authored-By: Swarm <swarm@swarmai.dev>"
    # a new plan row: the repository's trailer and Agent-Run in one trailer paragraph,
    # whether or not the message already ends in one
    row = {"author": "A <a@x>", "trailer": TRAILER, "run_trailer": run_trailer("run_one")}
    assert _row_message("feat: x", row) == f"feat: x\n\n{TRAILER}\nAgent-Run: run_one\n"
    assert _row_message(f"feat: x\n\n{TRAILER}", row) == f"feat: x\n\n{TRAILER}\nAgent-Run: run_one\n"
    assert _row_message("feat: x\n\nprose, not a trailer", row) \
        == f"feat: x\n\nprose, not a trailer\n\n{TRAILER}\nAgent-Run: run_one\n"
    # a plan row frozen before the run trailer existed lands with the message it froze
    old = {"author": "A <a@x>", "trailer": TRAILER}
    assert _row_message("feat: x", old) == with_trailer("feat: x", TRAILER) == f"feat: x\n\n{TRAILER}\n"
    # the real landing: the commit on main names its run
    main, worktree, _base, store, context = _rig(tmp_path)
    prepare_request(store, run_id="run_one", session_id="session_1", action="land",
                    repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
                    integration_roots={"repo": str(main)}, render_report=lambda *_: b"# Report\n")
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")
    execute_request(store, "q1", session_id="session_1", repos={"repo": str(worktree)},
                    integration_roots={"repo": str(main)}, message="feat: land", at=AT, now=1)
    trailers = _git(main, "log", "-1", "--format=%(trailers:only,unfold)").splitlines()
    assert "Agent-Run: run_one" in trailers


def test_the_landed_commit_names_no_run_where_attribution_is_off(tmp_path, monkeypatch):
    """A repository whose Brain says ``attribution: none`` (core/repo_attribution): the
    landing writes no Agent-Run trailer; the reflog stamp still names the run."""
    import yaml
    from core import repo_attribution
    main, worktree, _base, store, context = _rig(tmp_path)
    ws = tmp_path / "ws"
    (ws / "Projects" / "Quiet").mkdir(parents=True)
    (ws / "Projects" / "Quiet" / "bindings.yaml").write_text(yaml.safe_dump({
        "attribution": "none",
        "bindings": [{"repo": "main", "kind": "external", "clone": "https://example.com/m.git",
                      "worktree": str(main),
                      "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
                                            "review_path": "github-pr", "auto_send": "manual-push"}}]}))
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    assert repo_attribution.attribution_off(main)
    prepare_request(store, run_id="run_one", session_id="session_1", action="land",
                    repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
                    integration_roots={"repo": str(main)}, render_report=lambda *_: b"# Report\n")
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")
    execute_request(store, "q1", session_id="session_1", repos={"repo": str(worktree)},
                    integration_roots={"repo": str(main)}, message="feat: land", at=AT, now=1)
    msg = _git(main, "log", "-1", "--format=%B")
    assert "Agent-Run" not in msg and "run_one" not in msg
    assert msg == "feat: land"
    assert _git(main, "reflog", "-1", "--format=%gs").startswith("swarm-land run/run_one ")
