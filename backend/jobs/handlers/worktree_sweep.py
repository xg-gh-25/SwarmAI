"""worktree_sweep — hourly (and daemon-start) sweep of pipeline-run worktrees
(docs/design/pipeline-run-worktree.md §8.3).

Runs in the daemon process, so it can see SessionRouter: a run is released only when
its owner session is not STREAMING / WAITING_INPUT (an unknown liveness keeps the run).
Unregistered directories under WT_ROOT are moved to ``.quarantine/``, deleted from there
after 30 days; an unintegrated worktree is deleted only after a verified ledger snapshot.
Then, holding no run lock, the session worktrees (scripts/session_worktree) are swept
(core/session_worktree_sweep, design docs/design/2026-12-14-session-worktree-sweep.md):
a worktree whose owner the router does not hold is removed behind a preserved ref once it
is idle and landed, or idle long enough. Then, outside every lock, the build workspaces of
runs and session worktrees that are gone are removed through the toolkit's provider
(core/build_workspace.reconcile). Last, every round (also when the run sweep failed: a full
disk is one way it fails), the providers that declare ``reclaim`` free their build tools'
disk up to ``RECLAIM_TARGET_GB`` (core/build_workspace.start_reclaim; design
docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.1), on a worker of
its own: the sweep does not wait for it (a reclaim may take RECLAIM_TIMEOUT_S, and this is a
short job: the scheduler runs those one after another); a failure is logged only.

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


#: the reclaim the last round started (``_reclaim``): its future, for a reader that waits
_RECLAIM_FUTURE = None


def _reclaim() -> bool:
    """Start the providers' ``reclaim`` with ``RECLAIM_TARGET_GB`` (core/build_workspace
    ``start_reclaim``), after ``reconcile`` and holding no lock of ours, without waiting for
    it; whether it was started. A failure is logged, never raised."""
    global _RECLAIM_FUTURE
    try:
        from core.build_workspace import RECLAIM_TARGET_GB, start_reclaim
        _RECLAIM_FUTURE = start_reclaim(RECLAIM_TARGET_GB)
    except Exception:  # noqa: BLE001 — logged, never raised
        logger.exception("build workspace reclaim not started")
        return False
    return True


def _session_worktrees() -> dict:
    """The session worktree round (core/session_worktree_sweep), after the run sweep and
    holding no run lock; a failure is reported, never raised."""
    try:
        from core.session_worktree_sweep import sweep
        rep = sweep()
    except Exception as exc:  # noqa: BLE001 — reported, never raised
        logger.exception("session worktree sweep failed")
        return {"errors": [f"{type(exc).__name__}: {exc}"]}
    if rep.get("removed") or rep.get("quarantined") or rep.get("errors") \
            or rep.get("refs_purged") or rep.get("quarantine_purged"):
        logger.warning("session worktree sweep: %s", rep)
    return rep


def _session_counts(ses: dict) -> dict:
    return {"session_removed": len(ses.get("removed") or []),
            "session_quarantined": len(ses.get("quarantined") or []),
            "session_refs_purged": len(ses.get("refs_purged") or []),
            "session_quarantine_purged": len(ses.get("quarantine_purged") or []),
            "session_errors": (ses.get("errors") or [])[:5]}


def run_worktree_sweep() -> dict:
    try:
        from core.run_worktree import sweep, wt_root
        from core.security_hooks import _pipeline_runs_root
        workspace = _pipeline_runs_root()
        if not wt_root().is_dir():
            ses = _session_worktrees()
            built = _build_workspaces(workspace)
            started = _reclaim()
            return {"status": "error" if ses.get("errors") else "success",
                    "released": 0, "quarantined": 0, "skipped": "no worktrees",
                    "build_workspaces_removed": len(built.get("removed") or []),
                    "reclaim_started": started,
                    **_session_counts(ses)}
        rep = sweep(workspace, owner_active=owner_active, release_orphans=True)
    except Exception as exc:  # noqa: BLE001 — a sweep failure is reported, never raised
        logger.exception("worktree sweep failed")
        # the session worktrees are judged on their own: a failing run sweep never
        # leaves them to pile up
        ses = _session_worktrees()
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                "reclaim_started": _reclaim(), **_session_counts(ses)}
    if rep["released"] or rep["quarantined"] or rep["errors"]:
        logger.warning("worktree sweep: %s", rep)
    elif rep["kept"]:
        logger.info("worktree sweep kept: %s", rep["kept"])
    ses = _session_worktrees()
    built = _build_workspaces(workspace)
    started = _reclaim()
    return {"status": "error" if rep["errors"] or ses.get("errors") else "success",
            "released": len(rep["released"]), "quarantined": len(rep["quarantined"]),
            "branches": len(rep["branches"]), "errors": rep["errors"][:5],
            "quarantine_purged": len(rep.get("quarantine_purged") or []),
            "build_workspaces_removed": len(built.get("removed") or []),
            "reclaim_started": started,
            **_session_counts(ses)}
