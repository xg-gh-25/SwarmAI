"""What changed in a run after the last tree a review round saw.

A run has at most two review rounds (design 2026-10-31-pipeline-review-close-and-landing-
route, note of 2026-12-28), so a change made after them lands without a review. It is
never hidden: this module names it, file by file, for LG-1's detail, the run's audit and
REPORT, and the result a dispatching agent reads.

- ``changed_rows(root, then_base, then_tree, now_base, now_tree, paths)``: one row per
  path, ``{path, doc, lines, added, deleted, dropped}``. ``lines`` are the new file's
  ranges (``"3-5"``, ``"9"``); empty when the difference only takes lines away or git shows
  none (a binary file). When main moved in between (the bases differ) only the hunks of the
  run's own patch the reviewed patch did not have are counted, never main's commits, and
  ``dropped`` counts the reviewed hunks the change no longer has as they were.
- ``record(store, rows, at, landing, reason)``: the landing's one
  metric(``UNREVIEWED_METRIC``) event. The rows go into a blob: a list can pass the event
  line limit, and the REPORT is rendered again once the worktree is gone.
- ``shown(row)``: a row in words.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Mapping, Sequence

from core.doc_paths import is_doc_path
from core.run_protocol import git_tree

#: metric(landed_unreviewed): how many files changed after the last reviewed tree
UNREVIEWED_METRIC = "landed_unreviewed"
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _hunks(root: str, old: str, new: str, path: str) -> list[tuple[str, list[str]]]:
    """[(the hunk's range in the new file, its +/- lines)] of *path*, without context."""
    out: list[tuple[str, list[str]]] = []
    text = git_tree.diff_text(root, old, new, path)
    for line in text.split("\n"):
        match = _HUNK.match(line)
        if match:
            start, count = int(match.group(1)), int(match.group(2) or 1)
            out.append(("" if not count else str(start) if count == 1
                        else f"{start}-{start + count - 1}", []))
        elif out and line[:1] in ("+", "-"):
            out[-1][1].append(line)
    return out


def changed_rows(root: str, then_base: str | None, then_tree: str, now_base: str | None,
                 now_tree: str, paths: Sequence[str]) -> list[dict[str, Any]]:
    moved = bool(then_base and now_base and then_base != now_base)
    rows = []
    for path in paths:
        dropped = 0
        if moved:
            seen = Counter("\n".join(body) for _range, body
                           in _hunks(root, str(then_base), then_tree, path))
            hunks = []
            for where, body in _hunks(root, str(now_base), now_tree, path):
                text = "\n".join(body)
                if seen[text]:
                    seen[text] -= 1
                else:
                    hunks.append((where, body))
            dropped = sum(seen.values())
        else:
            hunks = _hunks(root, then_tree, now_tree, path)
        lines = [line for _range, body in hunks for line in body]
        rows.append({"path": path, "doc": is_doc_path(path),
                     "lines": [where for where, _body in hunks if where],
                     "added": sum(line[0] == "+" for line in lines),
                     "deleted": sum(line[0] == "-" for line in lines), "dropped": dropped})
    return rows


def shown(row: Mapping[str, Any]) -> str:
    lines = [str(part) for part in row.get("lines") or ()]
    where = (f" lines {', '.join(lines[:12])}"
             + (f" and {len(lines) - 12} more ranges" if len(lines) > 12 else "")) if lines else ""
    added, deleted = int(row.get("added") or 0), int(row.get("deleted") or 0)
    dropped = int(row.get("dropped") or 0)
    what = f"(+{added} -{deleted})"
    if dropped:
        what += f", {dropped} reviewed hunk(s) replaced or gone"
    elif not added and not deleted:
        what = "(no line of the run's own change differs: main's lines around it, or a binary file)"
    return f"{row.get('repo')}:{row.get('path')}{where} {what}"


def record(store: Any, rows: Sequence[Mapping[str, Any]], *, at: str, landing: str,
           reason: str | None = None) -> None:
    """Log the landing's list (``landing``: as ``landing.record_untracked``'s). *reason*:
    why the list could not be made; it is said instead of the list, never left out."""
    attempt = 1 + sum(event.get("kind") == "metric"
                      and event.get("payload", {}).get("name") == UNREVIEWED_METRIC
                      for event in store.read_events())
    blob = store.put_blob(json.dumps({"rows": [dict(row) for row in rows]}, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8"))
    payload: dict[str, Any] = {"name": UNREVIEWED_METRIC, "value": len(rows),
                               "files_blob": blob, "landing": landing}
    if reason:
        payload["reason"] = reason[:500]
    store.append_new(writer=store.authority.writer("cli"), kind="metric", at=at,
                     stage="deliver", attempt=attempt, payload=payload)
