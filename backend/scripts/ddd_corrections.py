"""ddd_corrections — correct or retire the DDD entries that merged commits made untrue, by hand.

The daily job (``ddd-corrections``) does this for the commits that came since it was
installed. This is the same run for one project from a start you choose: the one-time
cleanup of what earlier refreshes left standing.

Look first (asks the model, writes no knowledge and moves no progress), then carry out what
it stored, without paying for the answers again:

    "$SWARM_BACKEND_BIN" py -m scripts.ddd_corrections --project <P> --from earliest --dry-run
    "$SWARM_BACKEND_BIN" py -m scripts.ddd_corrections --project <P> --apply <run id>

``--from``: ``last`` (default: what no run is done with yet, since the job came to this
install), ``earliest`` (from the project's first commit the refresh read), or the id of a
commit the refresh read (from its time on). Commits an earlier run is done with are not
judged again. Without ``--dry-run`` the run judges and writes in one go.

The dry run writes ``<app data>/state/ddd_corrections/<run id>.json`` (``--out`` for a copy
elsewhere): ``changes``, each with the entry's place (``path``, ``line``) and ``id``, its text
``before`` and ``after`` (null and ``gone: true``: it is retired), ``because`` (the passages, word
for word) and ``commits`` (``sha``, ``committed_at``); and ``refused``, each with its ``reason``.

``--apply`` goes through every stored answer again against the entries, the stores and the
repositories as they are now: an entry changed since is skipped and listed with its reason.
``--skip`` leaves out changes of the list you do not want (their ``id``, comma-separated, or
``@<file>`` with one per line). Corrected entries are written by the CDF worker of the running SwarmAI backend; ``--wait``
is how many seconds to wait for it (default 900). What is not written by then is finished by
the backend, and running ``--apply`` again reports it.

A run that was stopped goes on where it was when the same command is run again.
Output: one JSON object on stdout (the report without its lists, and ``file``, where they
are); exit 0, 1 when the run failed or another one is going (``detail``), 2 on bad use,
3 when the refresh's own new knowledge is still being written (try again later).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ddd_corrections", description=__doc__.split("\n")[0],
                                 allow_abbrev=False)
    ap.add_argument("--project", required=True, help="the project (its folder under Projects/)")
    ap.add_argument("--from", dest="start", default="last", metavar="START",
                    help="last (default), earliest, or a commit id")
    ap.add_argument("--dry-run", action="store_true", help="judge and check only; write nothing")
    ap.add_argument("--apply", metavar="RUN", help="carry out this dry run from its stored answers")
    ap.add_argument("--skip", metavar="IDS", help="with --apply: changes to leave out, by id (a,b or @file)")
    ap.add_argument("--out", type=Path, help="also copy the report file here")
    ap.add_argument("--wait", type=float, default=900.0, help="seconds to wait for the worker (900)")
    a = ap.parse_args(argv)
    if a.apply and (a.dry_run or a.start != "last"):
        ap.error("--apply takes a dry run as it is: no --from, no --dry-run")

    if a.skip and not a.apply:
        ap.error("--skip goes with --apply")
    try:
        skip = (Path(a.skip[1:]).read_text(encoding="utf-8").split() if (a.skip or "").startswith("@")
                else [s for s in (a.skip or "").split(",") if s.strip()])
    except OSError as exc:
        ap.error(f"--skip: {exc}")

    from config import get_swarmws
    from core.ingestion import corrections
    workspace = Path(get_swarmws())
    if a.project not in corrections.projects(workspace):
        ap.error(f"{a.project} is no project that governs a repository of this machine")
    try:
        if a.apply:
            report = corrections.apply_run(a.apply, workspace=workspace, project=a.project, wait_s=a.wait,
                                          skip=[s.strip() for s in skip])
        else:
            report = corrections.run(a.project, workspace=workspace, start=a.start, dry_run=a.dry_run,
                                     wait_s=a.wait)
        if a.out and report.get("file"):
            shutil.copyfile(report["file"], a.out)
            report["file"] = str(a.out)
    except Exception as exc:  # noqa: BLE001 -- the command answers, it never ends in a traceback
        from core.upstream_start import without_credentials
        print(json.dumps({"ok": False, "detail": without_credentials(f"{type(exc).__name__}: {exc}")[:500]},
                         ensure_ascii=False))
        return 1
    shown = {k: v for k, v in report.items() if k not in ("changes", "refused")}
    print(json.dumps({"ok": report["status"] != "waiting", **shown}, ensure_ascii=False, indent=1))
    return 3 if report["status"] == "waiting" else 0


if __name__ == "__main__":
    sys.exit(main())
