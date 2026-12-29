"""Tests Pipeline v1 authorized manual landing.

Methodology: real temporary main + linked worktree, generated REPORT tree, in-memory
oracle, and actual commit-tree/ff-only integration. No production repositories.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from core.run_protocol import checks, events as ev, git_tree, tree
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
    # the landed commit is exactly the code tree: the REPORT stays in the run's records
    bound = prepared["request"]["bindings"]["repos"]["repo"]
    assert bound["delivery_tree"] == bound["code_tree"]
    assert _git(main, "rev-parse", "HEAD^{tree}") == bound["code_tree"]
    assert not (main / ".aidlc").exists()
    assert store.read_blob(prepared["report_sha"]).startswith(b"# Report\n")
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


def test_a_request_prepared_with_the_report_in_its_delivery_tree_is_refused_clearly(
        tmp_path, monkeypatch):
    """A request prepared while a landing still committed the REPORT (delivery tree =
    code tree + REPORT) never lands that tree: execution refuses it with the reason and
    the way on, before anything is consumed or committed."""
    from core.run_protocol import landing
    main, worktree, base, store, context = _rig(tmp_path)
    real = tree.build_delivery_trees

    def old_shape(repos, run_id, code_trees, report, report_sha, list_reserved):
        out = real(repos, run_id, code_trees, report, report_sha, list_reserved)
        for name, root in repos.items():
            path = Path(root) / tree.reserved_dir(run_id) / "REPORT.md"
            path.parent.mkdir(parents=True)
            path.write_bytes(report)
            _git(root, "add", "-f", str(path))
            out[name]["delivery_tree"] = git_tree.write_tree(root, ())
            _git(root, "rm", "-q", "-f", str(path))
        return out
    monkeypatch.setattr(tree, "build_delivery_trees", old_shape)
    monkeypatch.setattr(checks, "evaluate", lambda cid, ctx: (True, "old landing"))
    prepare_request(
        store, run_id="run_one", session_id="session_1", action="land",
        repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
        integration_roots={"repo": str(main)},
        render_report=lambda request, results: b"# Report\n")
    monkeypatch.setattr(tree, "build_delivery_trees", real)
    bound = landing.request_event(store, "q1")["request"]["bindings"]["repos"]
    assert landing.prepared_with_report(bound)
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")
    with pytest.raises(LandingError, match="prepared before landings stopped committing"):
        execute_request(store, "q1", session_id="session_1",
                        repos={"repo": str(worktree)}, integration_roots={"repo": str(main)},
                        message="m", at=AT, now=1)
    assert _git(main, "rev-parse", "HEAD") == base
    assert "auth_consumed" not in [row["kind"] for row in store.read_events()]
    assert not landing.prepared_with_report(
        {"repo": {"code_tree": "1" * 40, "delivery_tree": "1" * 40, "report_sha": "3" * 64}})


def test_the_approval_card_says_a_request_prepared_with_the_report_cannot_land(monkeypatch):
    """The person is never asked to approve, as if it could land, a request bound while a
    landing still committed the REPORT: the card's first line after the title says it
    cannot land and how to go on."""
    from types import SimpleNamespace

    from core import pipeline_human, security_hooks
    from core.run_protocol import landing
    rows = {"old": {"code_tree": "1" * 40, "delivery_tree": "2" * 40, "report_sha": "3" * 64},
            "new": {"code_tree": "1" * 40, "delivery_tree": "1" * 40, "report_sha": "3" * 64}}
    engine = SimpleNamespace(store=SimpleNamespace(read_blob=lambda sha: b"# Report\n"))
    monkeypatch.setattr(pipeline_human, "load_engine", lambda run_id: engine)
    for shape, cannot in (("old", True), ("new", False)):
        payload = {"request": {"action": "land", "bindings": {"repos": {"repo": rows[shape]}}},
                   "report_sha": "3" * 64}
        monkeypatch.setattr(landing, "request_event", lambda store, rid, p=payload: p)
        card = security_hooks.v1_land_card(
            '"$SWARM_BACKEND_BIN" pipeline-v1 run-land --project P --run-id run_one '
            "--request q1 --message m")
        assert card is not None
        lines = card.splitlines()
        if cannot:      # right after the title, before the trees and the REPORT line
            assert lines[1].startswith(
                "CANNOT LAND: landing request q1 was prepared before"), card
            assert f"repo: code {'1' * 12} → delivery {'2' * 12}" in lines, card
        else:
            assert not any(line.startswith("CANNOT LAND") for line in lines), card
            assert f"repo: code tree {'1' * 12} (lands as is)" in lines, card
