"""build_workspace — make the build workspace of a run's or a session's worktree through
the person's toolkit provider (core/build_workspace; design
docs/design/2026-12-14-build-workspace-provider.md §4.3):

    "$SWARM_BACKEND_BIN" py -m scripts.build_workspace ensure --run <R> --project <P>
    "$SWARM_BACKEND_BIN" py -m scripts.build_workspace ensure --session-worktree <path>

Calls the provider's ``prepare`` for every repository of the owner whose code host profile
declares a ``workspace`` provider; idempotent; holds no run lock. A repository no provider
matches gets nothing (no file is written). ``next`` calls it on its own before it takes the
run's lock, and ``session_worktree create`` after it makes the worktree; call it again
any time. Prints one JSON object: ``{"ok", "owner", "repos": {name: {"worktree",
"build_dir"} | {"worktree", "reason"}}, "roots", "file"}``; exit 0, 1 on a refusal, 2 on
bad use.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _ensure_run(run_id: str, project: str) -> dict:
    from config import get_app_data_dir, get_swarmws
    from core import build_workspace
    from core.run_protocol.engine import RunEngine
    engine = RunEngine.load(data_dir=get_app_data_dir(), workspace=get_swarmws(),
                            project=project, run_id=run_id)
    return build_workspace.ensure_engine(engine)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="build_workspace", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure")
    e.add_argument("--run")
    e.add_argument("--project")
    e.add_argument("--session-worktree")
    a = ap.parse_args(argv)
    if bool(a.session_worktree) == bool(a.run) or bool(a.run) != bool(a.project):
        ap.error("ensure takes --run <R> --project <P>, or --session-worktree <path>")
    try:
        if a.run:
            out = _ensure_run(a.run, a.project)
        else:
            from core import build_workspace
            out = build_workspace.ensure_session(a.session_worktree)
    except Exception as exc:  # noqa: BLE001 — a refusal is said, never a traceback
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]}))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
