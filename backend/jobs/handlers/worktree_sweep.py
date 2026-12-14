"""worktree_sweep — hourly (and daemon-start) sweep of pipeline-run worktrees
(docs/design/pipeline-run-worktree.md §8.3).

Runs in the daemon process, so it can see SessionRouter: a run is released only when
its owner session is not STREAMING / WAITING_INPUT (an unknown liveness keeps the run).
Unregistered directories under WT_ROOT are moved to ``.quarantine/``, never deleted;
an unintegrated worktree is deleted only after a verified ledger snapshot. Then, outside
every lock, the build workspaces of runs and session worktrees that are gone are removed
through the toolkit's provider (core/build_workspace.reconcile).

Public: ``run_worktree_sweep() -> dict`` (status success | error, plus counts).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def owner_active(session_id: "str | None") -> bool:
    """True while the owner may still be working (live or unknown)."""
    if not session_id:
        return False
    from core.run_owner_gate import _owner_live
    live = _owner_live(session_id)
    return True if live is None else live


def _build_workspaces(workspace) -> dict:
    """The build workspaces nobody needs any more, removed through their provider
    (core/build_workspace.reconcile), after the worktree sweep has let go of its lock: a
    provider's ``remove`` may take a while and holds no lock of ours."""
    try:
        from core.build_workspace import reconcile
        rep = reconcile(workspace)
    except Exception as exc:  # noqa: BLE001 — reported, never raised
        logger.exception("build workspace reconcile failed")
        return {"errors": [f"{type(exc).__name__}: {exc}"]}
    if rep["removed"] or rep["failed"] or rep["errors"]:
        logger.warning("build workspace reconcile: %s", rep)
    return rep


def run_worktree_sweep() -> dict:
    try:
        from core.run_worktree import sweep, wt_root
        from core.security_hooks import _pipeline_runs_root
        workspace = _pipeline_runs_root()
        if not wt_root().is_dir():
            built = _build_workspaces(workspace)
            return {"status": "success", "released": 0, "quarantined": 0, "skipped": "no worktrees",
                    "build_workspaces_removed": len(built.get("removed") or [])}
        rep = sweep(workspace, owner_active=owner_active, release_orphans=True)
    except Exception as exc:  # noqa: BLE001 — a sweep failure is reported, never raised
        logger.exception("worktree sweep failed")
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    if rep["released"] or rep["quarantined"] or rep["errors"]:
        logger.warning("worktree sweep: %s", rep)
    elif rep["kept"]:
        logger.info("worktree sweep kept: %s", rep["kept"])
    built = _build_workspaces(workspace)
    return {"status": "error" if rep["errors"] else "success",
            "released": len(rep["released"]), "quarantined": len(rep["quarantined"]),
            "branches": len(rep["branches"]), "errors": rep["errors"][:5],
            "build_workspaces_removed": len(built.get("removed") or [])}
