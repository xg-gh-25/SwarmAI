"""How often a working conversation never searched the brain, per week.

Automatic recall only gives the agent a start; the lookup that counts is the agent's own
(``cognition find`` / ``cognition get``), above all when the person writes in another
language than the Brain (core.knowledge_language: the agent is then told to search, and
being told is no guarantee). This counts, per local week, the sessions with at least
``MIN_MESSAGES`` messages from the person and how many of them held no lookup by the agent.
Reads ``data.db`` only; no model call, nothing is written. A tool call is stored there
shortened, so a lookup late in a very long command is missed: compare weeks with each
other, not one week with zero.

Usage:
    "$SWARM_BACKEND_BIN" py -m scripts.brain_lookup_rate [--weeks 4]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone

MIN_MESSAGES = 4
_LOOKUP_RE = re.compile(r"\b(?:cognition|knowledge) (?:find|get)\b")


def _looked_up(content: str) -> bool:
    """Whether a tool call of this message is a lookup (naming the command in prose is not)."""
    if not _LOOKUP_RE.search(content or ""):
        return False
    try:
        blocks = json.loads(content)
    except ValueError:
        return False
    return any(isinstance(b, dict) and b.get("type") == "tool_use"
               and _LOOKUP_RE.search(json.dumps(b)) for b in blocks if isinstance(blocks, list))


def rates(data: sqlite3.Connection, now: datetime, n_weeks: int) -> list[dict]:
    """``[{week, sessions, never_searched}]``, oldest first."""
    from core.ingestion.cognition_level import _naive, messages_in, weeks
    out = []
    for label, start, end in weeks(now, n_weeks):
        working = {sid for sid, msgs in messages_in(data, start, end).items()
                   if len(msgs) >= MIN_MESSAGES}
        searched = {str(sid) for sid, content in data.execute(
            "SELECT session_id, content FROM messages WHERE role='assistant' AND created_at >= ? "
            "AND created_at < ? AND (content LIKE '%cognition %' OR content LIKE '%knowledge %')",
            (_naive(start), _naive(end))) if _looked_up(content)}
        out.append({"week": label, "sessions": len(working),
                    "never_searched": len(working - searched)})
    return out


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", type=int, default=4)
    args = parser.parse_args(argv)
    from config import get_app_data_dir
    path = get_app_data_dir() / "data.db"
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as data:
        for r in rates(data, datetime.now(timezone.utc), args.weeks):
            share = f" ({r['never_searched'] / r['sessions']:.0%})" if r["sessions"] else ""
            print(f"{r['week']}: {r['never_searched']} of {r['sessions']} working sessions "
                  f"never searched the brain{share}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
