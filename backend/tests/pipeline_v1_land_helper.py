"""Land a change through the real Pipeline v1 landing (``core/run_protocol/landing``),
the way a run's DELIVER does it, onto the branch checked out in *integration_root*.

Used by tests that need a commit a pipeline landing really made (a Hive's run, a Swarm
Run child) rather than a hand-made one: what the landing puts into the commit is the
property under test.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from core.run_protocol import checks, events as ev, git_tree, tree
from core.run_protocol.landing import approve_from_event, execute_request, prepare_request
from core.run_protocol.store import NEXT, AuditStore

AT = "2026-12-15T00:00:00Z"
SESSION = "session_land_helper"


def _git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


def land_with_pipeline(integration_root: Path, files: dict[str, str], *, run_id: str,
                       scratch: Path) -> dict:
    """Write *files* in a run worktree of *integration_root*'s HEAD and land them with
    prepare_request / approve_from_event / execute_request. Returns ``{commit, store,
    report_sha, code_tree}``: the landed commit, the run's audit store (its REPORT blob
    stays there) and the code tree the landing bound."""
    # a checkout copied by a fixture has stale index stat data: refresh it, as any git
    # command a person runs there would
    _git(integration_root, "status", "--porcelain")
    base = _git(integration_root, "rev-parse", "HEAD")
    worktree = scratch / f"wt-{run_id}"
    _git(integration_root, "worktree", "add", "-q", "-b", f"run/{run_id}", str(worktree), base)
    for name, text in files.items():
        (worktree / name).parent.mkdir(parents=True, exist_ok=True)
        (worktree / name).write_text(text)
        _git(worktree, "add", "-N", name)
    authority = ev.EventAuthority()
    store = AuditStore(scratch / f"audit-{run_id}", run_id, authority)
    code_tree = tree.build_code_trees({"repo": str(worktree)}, run_id, git_tree.write_tree,
                                      git_tree.list_reserved)["repo"]
    from core.run_protocol import validation_report as vr
    row = vr.parse({"reports": [{"repo": "repo", "rationale": "the change's test",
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
             "patch_ids": {"repo": "p" * 40}, "reviewed_patches": [{"repo": "p" * 40}]},
        expected_repos={"repo"})
    prepared = prepare_request(
        store, run_id=run_id, session_id=SESSION, action="land",
        repos={"repo": str(worktree)}, context=context, at=AT, request_id="q1",
        integration_roots={"repo": str(integration_root)},
        render_report=lambda request, results: f"# Report of {run_id}\n".encode())
    approve_from_event(store, "q1", now=0, at=AT, authorized_by="person")
    commits = execute_request(
        store, "q1", session_id=SESSION, repos={"repo": str(worktree)},
        integration_roots={"repo": str(integration_root)},
        message="feat: the change\n\nCo-Authored-By: Swarm <swarm@swarmai.dev>", at=AT, now=1)
    return {"commit": commits["repo"], "store": store, "code_tree": code_tree,
            "report_sha": prepared["report_sha"]}
