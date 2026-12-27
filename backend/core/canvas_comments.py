"""canvas_comments — a session's review comments on its outputs, from draft to outcome.

Design docs/design/2026-12-27-canvas-review-in-place.md §6. A comment is ``pending`` until
the message that carries it really left; ``sent`` then names that message (``client_id``,
the chat message's own id) and the version of the file it is about
(core/output_versions). At the end of the turn that READ the message
(core/canvas_turn) it settles: ``settled_at`` is set, and a text file's comment becomes
``changed`` or ``unchanged``. Any other (HTML, a region, a cell, a file with no version)
stays ``sent`` with ``settled_at``: the app decides from the two versions.

**Changed here?** (``changed_lines``, ``_outcome``) The sent version and the file now are compared at the
comment's lines, through git's diff between the two: a hunk that touches the lines, or adds
one between them, means changed; lines added or removed elsewhere only move them. Never
"the same line number", and a new line-ending style is no change.

Store: ``<app data>/state/canvas_sessions/<session_id>.comments.json``, next to the
session's outputs record and deleted with the session (``forget``). Writes hold a lock and
replace the file; one that cannot be read is set aside, never overwritten (it may hold what
the person has not sent yet). At most ``MAX_COMMENTS`` a session.

Everything here blocks; callers run it on the single-worker ``canvas_session`` pool.

Public: ``CommentRefused``, ``read``, ``put``, ``remove``, ``sendable``, ``mark_sent``,
``take_back``, ``waiting``, ``counts``, ``to_compare``, ``changed_lines``, ``settle``, ``clear``, ``forget``, ``MAX_COMMENTS``, ``MAX_TEXT``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from core.saved_copies import locked

logger = logging.getLogger(__name__)

MAX_COMMENTS = 500
MAX_TEXT = 4000            # characters of a comment's text, and of its quote
_HTML = (".html", ".htm", ".xhtml")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+", re.MULTILINE)


class CommentRefused(Exception):
    """The change cannot be made. ``status``: the HTTP answer (404 unknown, 409 not now)."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── store ────────────────────────────────────────────────────────────────────

def _path(session_id: str) -> Optional[Path]:
    from core import session_outputs
    record = session_outputs._path(session_id)
    return record.with_name(f"{session_id}.comments.json") if record else None


def _load(p: Path) -> list:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not (isinstance(data, dict) and isinstance(data.get("comments"), list)):
            raise ValueError("not a comments file")
        return data["comments"]
    except FileNotFoundError:
        return []
    except ValueError as exc:
        aside = p.with_name(f"{p.name}.corrupt-{int(time.time())}")
        logger.error("canvas_comments: %s cannot be read (%s); kept as %s", p, exc, aside.name)
        os.replace(p, aside)
        return []


class _Edit:
    """``with _Edit(sid) as comments``: the session's comments, written back on a clean exit
    when they changed."""

    def __init__(self, session_id: str) -> None:
        self.path = _path(session_id)
        if self.path is None:
            raise CommentRefused(404, "unknown session")

    def __enter__(self) -> list:
        self._lock = locked(self.path.with_name(f".{self.path.name}.lock"))
        self._lock.__enter__()
        try:
            self.comments = _load(self.path)
            self._was = json.dumps(self.comments)
        except BaseException:
            self._lock.__exit__(None, None, None)
            raise
        return self.comments

    def __exit__(self, kind, exc, tb) -> None:
        try:
            if kind is None and json.dumps(self.comments) != self._was:
                from core.run_lock import atomic_write_json
                atomic_write_json(self.path, {"version": 1, "comments": self.comments})
        finally:
            self._lock.__exit__(None, None, None)


def read(session_id: str) -> list:
    """The session's comments, oldest first."""
    p = _path(session_id)
    return _load(p) if p else []


def forget(session_id: str) -> None:
    """The session was deleted. Never raises."""
    p = _path(session_id)
    aside = p.parent.glob(f"{p.name}.corrupt-*") if p else ()      # the person's words too
    for q in (p, p.with_name(f".{p.name}.lock"), *aside) if p else ():
        try:
            q.unlink(missing_ok=True)
        except OSError:
            logger.warning("canvas_comments: could not remove %s", q, exc_info=True)


# ── the person's side ────────────────────────────────────────────────────────

def put(session_id: str, path: str, text: str, anchor: dict, comment_id: Optional[str] = None) -> dict:
    """Create a comment, or change the pending one *comment_id* names (an id nobody has yet
    is taken for the new one, so a repeated request makes one comment)."""
    with _Edit(session_id) as comments:
        old = next((c for c in comments if c["id"] == comment_id), None) if comment_id else None
        if old is not None:
            if old["state"] != "pending":
                raise CommentRefused(409, "This comment was sent already")
            old.update(path=path, text=text, anchor=anchor)
            return dict(old)
        if len(comments) >= MAX_COMMENTS:       # the oldest that is done makes room
            done = next((c for c in comments if c.get("settled_at")), None)
            if done is not None:
                comments.remove(done)
        if len(comments) >= MAX_COMMENTS:
            raise CommentRefused(409, f"A session holds at most {MAX_COMMENTS} comments")
        new = {"id": comment_id or secrets.token_hex(8), "path": path, "text": text,
               "state": "pending", "created_at": _now(), "anchor": anchor}
        comments.append(new)
        return dict(new)


def remove(session_id: str, comment_id: str) -> None:
    with _Edit(session_id) as comments:
        left = [c for c in comments if c["id"] != comment_id]
        if len(left) == len(comments):
            raise CommentRefused(404, "Comment not found")
        comments[:] = left


def _chosen(comments: list, ids: Iterable[str], client_id: str) -> list:
    by_id = {c["id"]: c for c in comments}
    out = []
    for i in dict.fromkeys(ids):
        c = by_id.get(i)
        if c is None:
            raise CommentRefused(404, "Comment not found")
        if c["state"] != "pending" and (c.get("batch") or {}).get("client_id") != client_id:
            raise CommentRefused(409, "This comment was sent with another message")
        out.append(c)
    return out


def sendable(session_id: str, ids: Iterable[str], client_id: str) -> list:
    """The pending ones of *ids*, all of which may go with the message *client_id* (those
    that went with it already are left out: the request was repeated)."""
    return [c for c in _chosen(read(session_id), ids, client_id) if c["state"] == "pending"]


def mark_sent(session_id: str, ids: Iterable[str], client_id: str, versions: dict) -> list:
    """*ids* left with the message *client_id*; *versions*: path -> version id (or None).
    All or none; the comments as they are now."""
    ids = list(ids)
    with _Edit(session_id) as comments:
        at = _now()
        chosen = _chosen(comments, ids, client_id)
        for c in chosen:
            if c["state"] == "pending":
                c.update(state="sent", batch={"client_id": client_id, "sent_at": at,
                                              "version_id": versions.get(c["path"])})
        return [dict(c) for c in chosen]


def take_back(session_id: str, client_id: str) -> None:
    """The message *client_id* never entered the conversation after all (cancelled in the
    queue, or handed back to the app): its comments are pending again."""
    p = _path(session_id)
    if p is None or not p.exists():
        return
    with _Edit(session_id) as comments:
        for c in _open(comments):
            if c["batch"]["client_id"] == client_id:
                c["state"] = "pending"
                del c["batch"]


def clear(session_id: str) -> list:
    """Drop the settled comments; those left."""
    with _Edit(session_id) as comments:
        comments[:] = [c for c in comments if not c.get("settled_at")]
        return list(comments)


# ── settling ─────────────────────────────────────────────────────────────────

def _open(comments: list) -> list:
    return [c for c in comments if c["state"] == "sent" and not c.get("settled_at")]


def waiting(session_id: str, until: str) -> list:
    """The client ids of the batches sent by *until* (UTC ISO time) and not settled."""
    return sorted({c["batch"]["client_id"] for c in _open(read(session_id))
                   if c["batch"]["sent_at"] <= until})


def counts(session_id: str, read_ids: Iterable[str]) -> dict:
    """{real path: how many comments on it} of the batches *read_ids*, for the files whose
    sent version is known."""
    from core import output_versions
    ids, out = set(read_ids), Counter()
    for c in _open(read(session_id)):
        if c["batch"]["client_id"] in ids:
            v = output_versions.find(c["batch"].get("version_id") or "")
            if v is not None:
                out[v.path] += 1
    return dict(out)


def to_compare(session_id: str, read_ids: Iterable[str]) -> list:
    """The version ids ``settle`` needs the ``changed_lines`` of, for the batches *read_ids*."""
    ids = set(read_ids)
    return sorted({c["batch"]["version_id"] for c in _open(read(session_id))
                   if c["batch"]["client_id"] in ids and _comparable(c)})


def settle(session_id: str, read_ids: Iterable[str], hunks: dict) -> None:
    """The turn that read the messages *read_ids* ended: their comments get an outcome.
    *hunks*: ``changed_lines`` by version id, made before (one job each: a slow git never
    holds the pool or this lock)."""
    ids = set(read_ids)
    p = _path(session_id)
    if not ids or p is None or not p.exists():      # a deleted session gets no file back
        return
    with _Edit(session_id) as comments:
        at = _now()
        for c in _open(comments):
            if c["batch"]["client_id"] not in ids:
                continue
            outcome = _outcome(c, hunks)
            c["settled_at"] = at
            if outcome:
                c["state"] = outcome


def _comparable(comment: dict) -> bool:
    """A comment on text, at lines or on the whole file, whose sent version is known."""
    anchor = comment["anchor"]
    return bool(comment["batch"].get("version_id")) and (
        anchor["kind"] == "file" or anchor["kind"] in ("text", "block") and "line_start" in anchor)


def _outcome(comment: dict, hunks: dict) -> Optional[str]:
    """``changed`` / ``unchanged``, or None when the backend cannot compare."""
    found = hunks.get(comment["batch"].get("version_id")) if _comparable(comment) else None
    if found is None:
        return None
    if comment["anchor"]["kind"] == "file":
        return "changed" if found else "unchanged"
    first = comment["anchor"]["line_start"]
    last = comment["anchor"].get("line_end") or first
    for start, count in found:
        # count 0: lines added after line *start*
        if (first <= start < last) if count == 0 else (start <= last and first < start + count):
            return "changed"
    return "unchanged"


def _is_text(path: "str | Path") -> bool:
    data = Path(path).read_bytes()
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\x00" not in data


def changed_lines(version_id: str) -> Optional[list]:
    """``(first line, how many)`` of each part of the version that its file changed since; a
    pure addition is ``(the line before it, 0)``. None when they cannot be compared: HTML
    (the app compares it), not text, a version pruned meanwhile, git failing."""
    from core import output_versions
    v = output_versions.find(version_id)
    if v is None or v.path.lower().endswith(_HTML):
        return None
    try:
        return _diff(v.content, v.path)
    except Exception:  # noqa: BLE001 — not comparable is an answer; unsettled is not
        logger.warning("canvas_comments: comparing %s failed", version_id, exc_info=True)
        return None


def _diff(sent: Path, path: str) -> Optional[list]:
    from core.output_versions import MAX_FILE_BYTES
    from core.run_worktree import git
    if not _is_text(sent):
        return None
    if not os.path.isfile(path):
        return [(1, 1 << 40)]                      # the file is gone: everything changed
    if os.path.getsize(path) > MAX_FILE_BYTES or not _is_text(path):
        return None
    r = git(sent.parent, "diff", "--no-index", "--no-ext-diff", "--no-textconv", "--no-color",
            "--text", "--ignore-cr-at-eol", "--unified=0", "--", str(sent), path, timeout=20)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"git diff: {r.stderr.strip()[:200]}")
    return [(int(m.group(1)), int(m.group(2) or 1)) for m in _HUNK.finditer(r.stdout)]
