"""task_upstream: bring a dispatched task's commits onto its upstream's newest commit
(core/task_upstream), before they go back to the machine that sent the task.

    "$SWARM_BACKEND_BIN" py -m scripts.task_upstream <work_id> [--landed <commit>]

Exit 0: nothing is left to do (the commits sit on the newest upstream commit, or cannot and
it says why); 1: something is (a conflict to resolve, uncommitted changes): do it, then run
it again. ``--landed``: the commit up to which this run's work is on the upstream already
(the correction of a landed run names it)."""
from __future__ import annotations

import argparse
import re
import sys


def main(argv: "list[str] | None" = None) -> int:
    from core import hive_workspace, task_upstream
    from core.project_registry import get_swarmws
    p = argparse.ArgumentParser(prog="task_upstream", description=__doc__.split("\n\n")[0])
    p.add_argument("work_id")
    p.add_argument("--landed", default=None, help="the commit up to which the work is on the upstream already")
    args = p.parse_args(argv)
    if args.landed is not None and not re.fullmatch(r"[0-9a-f]{40,64}", args.landed):
        print("task_upstream: --landed takes a full commit id")
        return 2
    order = hive_workspace.load(get_swarmws(), args.work_id) if hive_workspace.WORK_ID_RE.fullmatch(args.work_id) \
        else None
    if order is None:
        print(f"task_upstream: no work order {args.work_id!r} on this machine")
        return 2
    ok, lines = task_upstream.bring(get_swarmws(), order, args.landed)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
