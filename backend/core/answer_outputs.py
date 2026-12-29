"""answer_outputs — the files a turn's final answer hands over, in the chat's Canvas record.

A program writes a file no tool call names, and when its command names no folder while other
chats work, the watcher gives it to nobody (core/surface_injection). The answer that hands it
over says whose it is, when the facts allow it: naming a file is never enough by itself.
At a turn's end (core/turn_writer) each file the answer names is recorded for the chat when it

- is a file of the workspace, once its links are followed;
- is a finished file by the rule of every other row (``workspace_surface_watcher.file_events``:
  the review verdict and the product rule);
- was modified since the chat was created, and by the verdict on that change this chat made it
  or is the only one that can have (``surface_injection.owners``), and no other chat's record
  holds it (``session_outputs.listed_elsewhere``). What cannot be told is not listed: an
  answer that only mentions a file claims nothing.

What counts as named is what the chat shows as a link (desktop MarkdownRenderer): inline code
and link targets, never plain prose or a code block. Whether such a piece is a path is not
judged here: the disk says so, through the resolver that opens those links
(routers/workspace_api ``resolve_path_to_physical``). That one takes the first match; a record
must not guess, so a path several projects have names none, and a bare file name counts only
in a folder the same answer names.

The answer is untrusted text. A name is placed under the workspace by its text alone before the
disk is asked (a network path is never touched), nothing it names is opened, and at most
``MAX_LOOKUPS`` names, pairs of folder and bare name included, are looked at.

Public: ``record``, ``named_files``, ``MAX_LOOKUPS``, ``WAIT_S``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime
from itertools import islice
from pathlib import Path
from urllib.parse import unquote

from core import executors, session_outputs, surface_injection

logger = logging.getLogger(__name__)

MAX_LOOKUPS = 100
_MAX_NAMES = 1000        # an answer full of code names a file among many other words
#: how long the turn's result waits for this; past it the rows come with the next refresh
WAIT_S = 3.0
_MAX_TEXT = 200_000
_MAX_LEN = 1024          # as the resolve route takes
#: what makes a name a path, not a bare file name (a drive and a backslash on Windows too)
_PATH_MARK = re.compile(r"[/\\:]")
_RUNNING: set[asyncio.Task] = set()
_LINK_TARGET = re.compile(r"\[[^\[\]\n]{0,300}\]\(<?([^()<>\n]{1,2000})>?\)")


def _names(text: str) -> list[str]:
    """The pieces of *text* the chat may show as a link to a file, each once."""
    from core.session_utils import _mask_doc_contexts
    prose, code = _mask_doc_contexts(text[:_MAX_TEXT])
    found = [c.strip("`") for c in code if not c.startswith("```")] + _LINK_TARGET.findall(prose)
    names = (unquote(n.partition("#")[0]).strip() for n in found)
    good = (n for n in dict.fromkeys(names) if 0 < len(n) <= _MAX_LEN and "://" not in n and "\x00" not in n)
    return list(islice(good, _MAX_NAMES))


def _placed(name: str, roots: tuple[str, ...]) -> str | None:
    """*name* as an absolute path under the workspace (*roots*: as configured and with its
    links followed), by its text alone; None when it lies elsewhere."""
    path = os.path.normpath(os.path.join(roots[0], os.path.expanduser(name)))
    return path if any(path == r or path.startswith(r + os.sep) for r in roots) else None


def _file(name: str, path: str, root: Path) -> str | None:
    """The one workspace file *name* (placed at *path*) names, or None."""
    from routers.workspace_api import resolve_path_to_physical
    hit = resolve_path_to_physical(name, root)
    if hit is None:
        return None
    real = Path(hit["absolute"]).resolve()
    if not real.is_relative_to(root) or not real.is_file():
        return None
    if not os.path.isfile(path) and sum((p / name).is_file() for p in (root / "Projects").iterdir()) > 1:
        return None      # a path of a project, and several have it
    return str(real)


def named_files(text: str, root: Path) -> list[str]:
    """The real paths of the workspace files *text* hands over, each once. Blocking."""
    roots = (os.path.normpath(str(root)), str(Path(root).resolve()))
    real_root = Path(roots[1])
    names = _names(text)
    bare = [n for n in names if not _PATH_MARK.search(n)]
    out: list[str] = []
    looked = 0
    for name in names:
        path = _placed(name, roots) if _PATH_MARK.search(name) else None
        if path is None:
            continue
        inside = [os.path.join(path, b) for b in bare] if os.path.isdir(path) else []
        for ref, full in [(name, path)] if not inside else zip(inside, inside):
            looked += 1
            if looked > MAX_LOOKUPS:
                return out
            try:
                found = _file(ref, full, real_root)
            except (OSError, ValueError, RuntimeError):     # too long, unreadable, a link that loops
                continue
            if found and found not in out:
                out.append(found)
    return out


def _judge(session_id: str, text: str, root: Path, since: float, at: surface_injection.Arrival) -> list[dict]:
    """The events of the files *text* hands over that are this session's to list and that its
    record does not list yet. Blocking."""
    from core.workspace_surface_watcher import file_events
    changed = {f: os.path.getmtime(f) for f in named_files(text, root)}
    changed = {f: when for f, when in changed.items() if when >= since}
    events = [e for e in file_events(list(changed), root) if e["product"]] if changed else []
    if not events:
        return []
    listed = {r.get("absolutePath") for r in session_outputs.read(session_id)["rows"] if not r.get("deleted")}
    events = [e for e in events if e["absolutePath"] not in listed]
    paths = [e["absolutePath"] for e in events]
    theirs = session_outputs.listed_elsewhere(session_id, {p: changed[p] for p in paths})
    for p, owner in zip(paths, surface_injection.owners(paths, at, str(root.resolve()))):
        if session_id not in (owner.session, owner.hands_over):
            theirs.add(p)
    return [e for e in events if e["absolutePath"] not in theirs]


async def _record(session_id: str, text: str) -> list[dict]:
    from core.project_registry import get_swarmws
    from database import db
    at = surface_injection.arrival()
    row = await db.sessions.get(session_id)
    if not row or not row.get("created_at"):
        return []
    since = datetime.fromisoformat(str(row["created_at"])).timestamp()   # local time, as stored
    events = await executors.run_in("io", _judge, session_id, text, Path(get_swarmws()), since, at)
    if not events or not await db.sessions.get(session_id):         # deleted meanwhile
        return []
    session_outputs.submit(session_id, events, only_new=True)
    return events


async def record(session_id: str, text: str) -> list[dict]:
    """Record what the final answer *text* of a turn of *session_id* hands over; returns the
    ``file_changed`` events of the new rows, for the client to refresh its Canvas on, as for
    every other written file. Awaited before the turn's result goes out, for at most
    ``WAIT_S``: what takes longer is recorded without an event. Never raises."""
    if "`" not in text and "](" not in text:
        return []
    task = asyncio.create_task(_record(session_id, text))
    _RUNNING.add(task)           # the loop keeps no reference of its own
    task.add_done_callback(_done)
    await asyncio.wait({task}, timeout=WAIT_S)      # not cancelled: it records later
    return task.result() if task.done() and not task.cancelled() and task.exception() is None else []


def _done(task: asyncio.Task) -> None:
    _RUNNING.discard(task)
    if not task.cancelled() and task.exception() is not None:
        logger.warning("answer_outputs: the answer's files were not recorded", exc_info=task.exception())
