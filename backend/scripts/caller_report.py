"""Print which caller kinds reached which daemon routes (trust boundary step 1).

Reads ``<data dir>/state/caller_counts.json`` (``core/caller_log.py``; the daemon writes it
every minute and at shutdown) and prints, per route and method, how many requests each
caller kind made, then the routes that received state-changing calls (POST / PUT / PATCH /
DELETE) with no credential (``none``): the list the enforcement step must look at before it
refuses anything.

Usage::

    "$SWARM_BACKEND_BIN" py -m scripts.caller_report [--file PATH] [--json]

Read-only; holds and prints no key material (the file has none).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from core.caller_identity import KINDS  # noqa: E402
from core.caller_log import BAD_KEY, UNSAFE_METHODS, counts_path, read_counts  # noqa: E402


def summarize(data: dict) -> dict:
    """``{"totals": {kind: n}, "routes": [...], "unsafe_none": [...]}`` from a counts file."""
    totals: dict[str, int] = {}
    rows = []
    unsafe_none = []
    for key in sorted(data.get("routes", {})):
        kinds = data["routes"][key]
        if not isinstance(kinds, dict):
            continue
        method, _, route = key.partition(" ")
        counts = {k: int(v) for k, v in kinds.items() if isinstance(v, (int, float))}
        for k, v in counts.items():
            if k != BAD_KEY:
                totals[k] = totals.get(k, 0) + v
        rows.append({"method": method, "route": route, "counts": counts})
        if method in UNSAFE_METHODS and counts.get("none", 0) > 0:
            unsafe_none.append({"method": method, "route": route, "none": counts["none"],
                                BAD_KEY: counts.get(BAD_KEY, 0)})
    return {"since": data.get("since"), "updated": data.get("updated"), "totals": totals,
            "routes": rows, "unsafe_none": unsafe_none}


def render(summary: dict) -> str:
    order = [k for k in KINDS if k != "system"] + [BAD_KEY]
    lines = [f"Caller counts since {summary['since'] or '-'} (written {summary['updated'] or '-'})", ""]
    total = sum(summary["totals"].values())
    lines.append("Requests per caller kind: " + (", ".join(
        f"{k} {summary['totals'][k]}" for k in KINDS if summary["totals"].get(k)) or "none yet")
        + f" (total {total})")
    lines.append("")
    header = f"{'METHOD':<7} {'ROUTE':<60} " + " ".join(f"{k:>7}" for k in order)
    lines.append(header)
    for row in summary["routes"]:
        c = row["counts"]
        lines.append(f"{row['method']:<7} {row['route'][:60]:<60} "
                     + " ".join(f"{c.get(k, 0):>7}" for k in order))
    lines.append("")
    if summary["unsafe_none"]:
        lines.append("State-changing calls with no caller credential (none):")
        for row in summary["unsafe_none"]:
            extra = f", {row[BAD_KEY]} with an unknown key" if row[BAD_KEY] else ""
            lines.append(f"  {row['method']} {row['route']}: {row['none']}{extra}")
    else:
        lines.append("No state-changing call arrived without a caller credential.")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="caller_report", description=__doc__.split("\n\n")[0])
    parser.add_argument("--file", type=Path, default=None, help="the counts file (default: the daemon's)")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)
    path = args.file or counts_path()
    if not path.is_file():
        print(f"No caller counts yet ({path} does not exist): the daemon writes it a minute "
              "after its first request.", file=sys.stderr)
    summary = summarize(read_counts(path))
    print(json.dumps(summary, indent=1) if args.json else render(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
