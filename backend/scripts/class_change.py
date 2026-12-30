"""Record a change made for a correction class (design
docs/design/2026-12-02-correction-loop-gaps.md § 2.2 B).

A ``repeat_class`` item in Needs You asks Swarm to change the place in the work where a
class of mistakes is made (a skill step, a review expert's check item, a product
behaviour). Once the change is made, this records it in ``cdf_health.db``: the class, the
date, the commit or file, one line saying why, and one line saying how the changed text was
tested before and after (``scripts.rule_replay``'s ``line``) or why it was not. The item
closes; it opens again only when three new conversations add to the class after the change,
and the north star detail shows the class's new corrections before and after the change,
with the test line. A change without ``--tested`` is recorded and shown as not recorded.

The ref must exist: a commit of the repository ``--repo`` names (default: the current
directory), recorded by its full hash, or an existing file. ``--show`` prints an open
item's class entry and every one of its corrections whole, then the changes recorded for
the class with their test lines, and records nothing.

Usage (from backend/, or anywhere through the backend binary):
    "$SWARM_BACKEND_BIN" py -m scripts.class_change --show C12
    "$SWARM_BACKEND_BIN" py -m scripts.class_change --class C12 --ref <commit or file> --why "<one line>" --tested "<one line>"
    "$SWARM_BACKEND_BIN" py -m scripts.class_change --class C12 --ref <commit> --repo <dir> --why "..." --date 2026-12-01
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path


def _refuse(message: str) -> int:
    print(f"class_change: {message}", file=sys.stderr)
    return 2


def _resolve_ref(ref: str, repo: Path, workspace: Path) -> str | None:
    """*ref* as recorded: an existing file (absolute, or relative to the current directory
    or the workspace) as given, or a commit of *repo* by its full hash; None when it is
    neither."""
    for path in (Path(ref), Path.cwd() / ref, workspace / ref):
        try:
            if path.is_file():
                return ref
        except OSError:
            continue
    if ref.startswith("-"):
        return None
    try:
        found = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],  # lifetime: a short local git command; starts no long-lived children
                               capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    commit = found.stdout.strip()
    return commit if found.returncode == 0 and commit else None


def _show(class_id: str) -> int:
    from core.ingestion import health
    from config import get_swarmws
    from core.ingestion.repeat_classes import (changes, class_index, in_present_class, open_items,
                                               render_corrections, tested_line)
    conn = health._ro(health.health_db_path())
    items, made = [], []
    if conn is not None:
        with closing(conn):
            items = [i for i in open_items(conn) if i["class_id"] == class_id]
            made = in_present_class(changes(conn), class_index(Path(get_swarmws())))
            made = [c for c in made if c["class_id"] == class_id]
    if not items and not made:
        return _refuse(f"no repeat_class item is open for {class_id} and no change is recorded for it")
    if items:
        detail = items[0]["detail"]
        print(f"{class_id}: {detail.get('conversations', 0)} conversations since {str(detail.get('since'))[:10]}")
        print()
        print(detail.get("entry") or "(the class entry was withdrawn)")
        print()
        print(render_corrections(detail.get("corrections") or [], limit=None))
    else:
        print(f"{class_id}: no item is open")
    if made:
        print()
        print("Changes recorded for it, oldest first:")
        for c in made:
            print(f"- {c['on'].isoformat()}: {c['why']} ({c['ref']})")
            print(f"  {tested_line(c)}")
    return 0


def main(argv: "list[str] | None" = None, now: "datetime | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--show", metavar="CLASS", help="print an open item's class entry and corrections whole, and the class's recorded changes")
    parser.add_argument("--class", dest="class_id", help="the EVOLUTION class entry the change is for, e.g. C12")
    parser.add_argument("--ref", help="the commit or file that holds the change")
    parser.add_argument("--repo", help="the repository the commit is in (default: the current directory)")
    parser.add_argument("--why", help="one line: what was changed and why there")
    parser.add_argument("--tested", help="one line: the before-and-after test (rule_replay's line), or "
                                         "'not tested: <why>'")
    parser.add_argument("--date", help="the day the change was made (YYYY-MM-DD; default today)")
    args = parser.parse_args(argv)
    from core.ingestion.repeat_classes import CLASS_ID, class_index, open_items, record_change
    if args.show:
        return _show(args.show.strip().upper())
    if not (args.class_id and args.ref and args.why):
        return _refuse("--class, --ref and --why are required (or --show <class>)")
    now = now or datetime.now(timezone.utc)
    class_id = args.class_id.strip().upper()
    ref, why = args.ref.strip(), args.why.strip()
    tested = (args.tested or "").strip() or None
    if not CLASS_ID.match(class_id):
        return _refuse(f"{args.class_id!r} is not a class id (C<number>)")
    if not ref or not why or any(ch in ref + why + (tested or "") for ch in "\r\n"):
        return _refuse("--ref and --why are each one non-empty line, --tested is one line")
    today = now.astimezone().date()
    try:
        on = date.fromisoformat(args.date) if args.date else today
    except ValueError:
        return _refuse(f"{args.date!r} is not a date (YYYY-MM-DD)")
    if on > today:
        return _refuse(f"{on.isoformat()} is in the future")
    from config import get_swarmws
    from core.ingestion.health import connect_health
    workspace = Path(get_swarmws())
    resolved = _resolve_ref(ref, Path(args.repo or "."), workspace)
    if resolved is None:
        return _refuse(f"{ref!r} is neither an existing file nor a commit of {args.repo or 'this directory'}")
    index = class_index(workspace)
    import sqlite3
    try:
        with closing(connect_health()) as conn:
            if class_id not in index.classes and class_id not in {i["class_id"] for i in open_items(conn)}:
                return _refuse(f"EVOLUTION.md has no class {class_id} and no item is open for it")
            record_change(conn, class_id, on, resolved, why, tested=tested, now=now)
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            # a CDF health pass holds the store while it refreshes the items
            return _refuse(f"the health store is busy ({exc}); nothing was recorded, run it again in a minute")
        return _refuse(f"the health store could not be written ({exc}); nothing was recorded")
    print(f"Recorded a change for {class_id} on {on.isoformat()} ({resolved}); its repeat_class item is closed. "
          + (tested or "No before-and-after test was recorded."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
