"""task_files — the files of the person's workspace a task names go to the Hive with it. The
person's own machine has the workspace's documents already (*mirrored*: core/workspace_mirror), so
only what is no document goes there.

A Hive gets the Brain's documents (core/brain_sync's allowlist) and the repositories. A mockup
under ``deliverables/``, a report under ``Knowledge/`` or another Brain's document is neither,
so a task that named one looked for it there in vain: 39 of 340 tasks did, and one page was
built twice. What a task names is its input, and the Hive is the person's own machine, so it is
sent with the task: read from the text, packed, and kept in the task's own directory there
(``Hive/work/<work_id>/files/<path in the workspace>``), which ends with the task. It is no part
of the Brain on the Hive: its version, digest and other tasks see nothing of it.

Read at each message to a task's session: the task, and every correction after it.

Host: ``select(text, ws, root, general)`` (which files, what stays and why), ``left_note``,
``send(client, work_id, text, brain)`` (the paragraph to put after the text).
Hive: ``install(ws, work_id, data, digest)`` (``PUT /api/hive/work/{work_id}/files``).

What stays, said with its reason: a file that is hidden or may hold credentials (its name, or
its text: core/credential_patterns), what the ``.hive-ignore`` of the Brain it belongs to keeps
home, an internal toolchain skill (brain_sync ``stays_home``: only its Brain's own sync decides
where it goes), and an item that would take the package past ``MAX_BYTES`` or ``MAX_FILES``. A
path is one of this workspace, written from the workspace, the Brain or in full; any other (a
repository's, one that is not here) is not judged, and neither is one that starts with a dot.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

from core import brain_sync

logger = logging.getLogger(__name__)

#: under the package limit (brain_sync.MAX_PACKAGE_BYTES), as pictures do not compress
MAX_BYTES = 19 * 1024 * 1024
MAX_FILES = 1000
SEND_TIMEOUT_S = 300
FILES_DIR = "files"

#: how a text writes a path (at least one ``/``): between quotes or backticks, spaces included;
#: a run of letters of any script; the same in ASCII only, for one that stands in a Chinese
#: sentence with no space around it. What is no path here names nothing.
_NAMED = (re.compile(r"[`\"'“「『(（]([^`\"'“”「」『』()（）\n]*/[^`\"'“”「」『』()（）\n]*)[`\"'”」』)）]"),
          re.compile(r"(?<![\w:/.~-])((?:~/|/)?[\w.@+-]+(?:/[\w.@+-]+)+/?)"),
          re.compile(r"(?<![A-Za-z0-9_:/.~-])((?:~/|/)?[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)+/?)"))
#: the axes of a web font's address (``Inter:wght@400``), which reads as ``user:password@host``
_FONT_AXES = re.compile(r":(?:(?:ital|opsz|slnt|wdth|wght),?)+@(?=\d)")
#: paths named in one sentence to the agent or the sender
_SHOWN = 10


def files_rel(work_id: str) -> str:
    from core import hive_workspace
    return "/".join((*hive_workspace.WORK_ROOT, work_id, FILES_DIR))


def accepted(rel: str) -> bool:
    """Whether a file at *rel* of the workspace may travel: a plain relative path, no hidden
    part, no name that may hold credentials, no internal toolchain skill. Checked on both sides."""
    from core.brain_bootstrap.repo_read import is_secret_path
    if not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
        return False
    parts = rel.split("/")
    return not any(p in ("", "..") or p.startswith(".") for p in parts) \
        and not brain_sync._skipped(parts) and not is_secret_path(rel) \
        and not (parts[0] == "Projects" and brain_sync.stays_home("/".join(parts[2:])))


class _Owners:
    """The Brain a file of the workspace belongs to, and what its ``.hive-ignore`` keeps home."""

    def __init__(self, ws: Path):
        self.ws, self._ignored = ws, {}

    def keeps_home(self, rel: str) -> bool:
        parts = rel.split("/")
        if len(parts) < 3 or parts[0] != "Projects" and parts[:2] != ["Knowledge", "Library"]:
            return False
        brain = "/".join(parts[:2])
        if brain not in self._ignored:
            # one that cannot be read raises SyncError: nothing is sent past a rule nobody read
            self._ignored[brain] = brain_sync.hive_ignore_patterns(self.ws / brain)
        return brain_sync.is_ignored("/".join(parts[2:]), self._ignored[brain])


def _spelled_so(p: Path, below: Path) -> bool:
    """True when each part of *p* under *below* has this very case on disk: where the disk
    ignores case, a repository's ``knowledge/README.md`` would else be ``Knowledge/``'s."""
    at = below
    for part in p.relative_to(below).parts:
        if part not in os.listdir(at):
            return False
        at = at / part
    return True


def _place(named: str, ws: Path, root: Path) -> Optional[Path]:
    """The file or folder of *ws* that *named* means, or None. Never through a link out of it."""
    for base in (ws, root):
        try:
            p = (base / Path(named).expanduser()).resolve()
            if p.exists() and p.is_relative_to(ws) and p != ws and _spelled_so(p, ws):
                return p
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _names(text: str) -> list[str]:
    found = (re.sub(r"^(?:\./)+", "", m.strip()).rstrip("./") for rx in _NAMED for m in rx.findall(text))
    return [m for m in dict.fromkeys(found) if m and not m.startswith(".")]


def select(text: str, ws: Path, root: Path, general: bool = False,
           also: Optional[list[str]] = None, synced: bool = True,
           mirrored: bool = False) -> tuple[list[str], list[tuple[str, str]]]:
    """(the files *text* names that do not come with the Brain at *root*, as paths of *ws*; what
    it names that stays here, with the reason). A folder named is every file in it. *also*:
    paths of *ws* named before (a new machine for the same task). *synced*: the Brain is synced
    before this message; when it is not (a correction), a document of it the text names goes
    too, as the Hive's copy may be older. *mirrored*: the Hive has the workspace's documents."""
    from core.workspace_mirror import carries
    ws, root = Path(ws).resolve(), Path(root).resolve()
    owners = _Owners(ws)
    files: dict[str, None] = {}
    left: list[tuple[str, str]] = []
    total = 0
    seen: set[Path] = set()
    for named in [*(also or []), *_names(text)]:
        p = _place(named, ws, root)
        if p is None and also and named in also:
            left.append((named, "it is no longer here"))
        # a folder that holds the whole Brain names no input
        if p is None or p in seen or root.is_relative_to(p):
            continue
        seen.add(p)
        found, why, size = [], "", 0
        for q in sorted(x for x in p.rglob("*") if not x.is_symlink()) if p.is_dir() else [p]:
            if not q.is_file():
                continue
            rel = q.relative_to(ws).as_posix()
            if mirrored and carries(rel):
                continue
            if owners.keeps_home(rel):
                why = why or "the .hive-ignore of its Brain keeps it here"
                continue
            if synced and q.is_relative_to(root) \
                    and brain_sync.allowlisted(q.relative_to(root).as_posix(), general, internal=False):
                continue                                 # the Brain brings it
            if not accepted(rel):
                why = why or "it is hidden, may hold credentials or is an internal toolchain skill"
                continue
            if rel not in files:
                found.append(rel)
                size += q.stat().st_size
                if total + size > MAX_BYTES or len(files) + len(found) > MAX_FILES:
                    break
        if total + size > MAX_BYTES or len(files) + len(found) > MAX_FILES:
            left.append((named, f"more than {MAX_BYTES >> 20} MB or {MAX_FILES} files with the rest"))
            continue
        if not found and why:
            left.append((named, why))
        total += size
        files.update(dict.fromkeys(found))
    return list(files), left


def _said(items: list[str]) -> str:
    return ", ".join(items[:_SHOWN]) + (f" and {len(items) - _SHOWN} more" if len(items) > _SHOWN else "")


def left_note(left: list[tuple[str, str]]) -> str:
    """For whoever is about to send the task: what it names that will not be there."""
    return ("Not on the Hive, unless it is the person's own machine, which has every document: " + _said([f"{n} ({why})" for n, why in left])
            + ". What else the task names in this workspace goes with it. If the task has to read one of "
              "these, name a smaller part of it or say in the task what it says.")


def _place_of(brain: Optional[str]) -> tuple[Path, Path, bool]:
    from core.project_agent import GENERAL_BRAIN
    from core.project_agent_session import brain_dir
    from core.project_registry import get_swarmws
    ws = get_swarmws()
    name = brain or GENERAL_BRAIN
    return ws, brain_dir(ws, name), name == GENERAL_BRAIN


def select_for(text: str, brain: Optional[str], also: Optional[list[str]] = None,
               synced: bool = True, mirrored: bool = False) -> tuple[Path, list[str], list[tuple[str, str]]]:
    """``select`` in this machine's workspace for a task of *brain*: (the workspace, files, left)."""
    ws, root, general = _place_of(brain)
    return (ws, *select(text, ws, root, general, also, synced, mirrored))


def _holds_credentials(data: bytes) -> bool:
    from core.credential_patterns import redact_credentials
    if b"\x00" in data[:8192]:
        return False                                     # a picture, not text
    text = _FONT_AXES.sub(":", data.decode("utf-8", "replace"))
    return redact_credentials(text) != text


def _pack(text: str, brain: Optional[str], also: Optional[list[str]], synced: bool,
          mirrored: bool = False) -> tuple[bytes, str, list[str], list[tuple[str, str]]]:
    ws, rels, left = select_for(text, brain, also, synced, mirrored)
    files: dict[str, bytes] = {}
    for rel in rels:
        try:
            data = brain_sync._read_plain(Path(ws).resolve() / rel, MAX_BYTES)
        except brain_sync.SyncError as e:                # gone or changed since it was selected
            left.append((rel, str(e)))
            continue
        if _holds_credentials(data):
            left.append((rel, "its text holds what looks like a password or a key"))
        else:
            files[rel] = data
    return brain_sync.pack(files) if files else b"", brain_sync.content_digest(files), list(files), left


class SendError(RuntimeError):
    """The Hive did not keep the files; the message is safe to show."""


async def send(client: Any, work_id: str, text: str, brain: Optional[str],
               also: Optional[list[str]] = None, synced: bool = True,
               mirrored: bool = False) -> tuple[str, dict[str, Any]]:
    """Send what *text* names (and *also*, *synced*, *mirrored*: ``select``) to the Hive's work order *work_id*: (the
    paragraph the session's message ends with, ``{"sent": [paths], "left": [names]}`` for the
    run's row), the first "" when it names nothing to send.
    Raises SendError when the Hive took none of it though it can: the task would run without
    its input. A Hive of an older version is told, not refused."""
    import asyncio

    import httpx
    try:
        data, digest, names, left = await asyncio.to_thread(_pack, text, brain, also, synced, mirrored)
    except (OSError, ValueError) as e:                   # the Brain or a folder cannot be read
        logger.warning("task files of %s not read: %s", work_id, e)
        return ("\n\n---\nThe files this text names could not be read on the person's computer, so none came "
                "with it. If the task depends on one, say so in your reply."), {"sent": [], "left": []}
    if names:
        try:
            r = await client.put(f"/api/hive/work/{work_id}/files", content=data,
                                 headers={"X-Files-Digest": digest, "Content-Type": "application/gzip"},
                                 timeout=httpx.Timeout(SEND_TIMEOUT_S))
        except httpx.HTTPError as e:
            raise SendError(f"the Hive did not take the files the task names ({type(e).__name__})") from None
        if r.status_code in (404, 405):
            left += [(n, "this Hive's version cannot take it") for n in names]
            names = []
        elif r.status_code == 410:
            left += [(n, "this task's folder is gone from the Hive") for n in names]
            names = []
        elif r.status_code != 200:
            raise SendError(f"the Hive did not keep the files the task names (HTTP {r.status_code})")
    said = []
    if names:
        said.append(f"Files this text names, copied from the person's computer: they are under "
                    f"{files_rel(work_id)}/ at the same path as in the person's workspace: {_said(names)}. "
                    "Read them there; a change to them stays there, so return a changed one under your outputs.")
    if left:
        said.append("Named but not here: " + _said([f"{n} ({why})" for n, why in left])
                    + ". If the task depends on one, say so in your reply.")
    if not said:
        return "", {"sent": [], "left": []}
    return "\n\n---\n" + "\n".join(said), {"sent": names, "left": [n for n, _ in left]}


def install(workspace: Path, work_id: str, data: bytes, digest: str) -> int:
    """Hive: keep the files of a package in the task's own directory; how many. SyncError for a
    package that is not acceptable, an order that is not here (410, which no missing route is)."""
    from core import hive_workspace
    files = brain_sync.unpack(data, True, digest, accept=accepted)
    d = hive_workspace.order_dir(workspace, work_id)
    if d is None or not d.is_dir() or hive_workspace.load(workspace, work_id) is None:
        raise brain_sync.SyncError("no such task on this Hive", 410)
    fd = os.open(str(d), brain_sync._DIR_FLAGS)
    try:
        for rel, body in files.items():
            brain_sync._write(fd, f"{FILES_DIR}/{rel}", body)
    finally:
        os.close(fd)
    return len(files)
