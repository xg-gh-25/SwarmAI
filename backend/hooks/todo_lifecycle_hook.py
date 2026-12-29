"""Post-session ToDo lifecycle hook.

Moves Radar ToDo items from what the session's OWN records say it did (design
docs/design/2026-10-25-landings-consumers.md D3), never from a git time window
(another session's commit in the same hour is not this session's work):

1. **Explicit binding** — the session's metadata holds a ``todo_id`` (a ToDo dragged
   into the chat; nothing binds one since 2026-12-28, sessions bound before still end). When the session ends, an ``in_discussion`` ToDo returns to
   ``pending``: the chat it was being discussed in is over (design
   2026-12-24-todo-admission-and-close-judge §7). With a recorded outcome (a landing, a
   file written) the session's work is a claim for the close judge
   (core/todo_close_judge.claim), its evidence the landed commits and the written files:
   a session's outcome is no completion fact, so an independent judge checks it against
   the ToDo's acceptance and Swarm closes it only on its verdict. Only an active ToDo with
   no review state is changed, each by ONE conditional write (``db.todos.update_if``), so a
   Confirm / Reject meanwhile wins.

A ToDo is ``in_discussion`` only while a session is bound to it: the implicit file
matching that used to move an unbound pending ToDo there (a basename overlap with the
session's changed files) is gone, since no session end could ever release it.

The outcome is three records, each on the pool that owns it:

- the turn cards' file rows (core/session_changes window, ``canvas_changes``);
- the session's outputs (core/session_outputs, ``canvas_session``: after the writes
  queued before it);
- the session's landings (core/session_landings, ``canvas_changes``).

A file is one entry per ``(gitRoot, path)`` for card rows and landing files (both
name the main checkout) and per real path for an output; the count is said as "N
recorded files", "at least N" when any part is capped, truncated or unreadable.

A session being deleted (``HookContext.deleting``) changes no ToDo: its records are
deleted while the hooks run.

Key public symbols:

- ``TodoLifecycleHook``  — Implements ``SessionLifecycleHook``.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime

from core.session_hooks import HookContext
from database import db

logger = logging.getLogger(__name__)

_LANDINGS_MAX = 20
_NOTE_LINES = 10


# ── the three records (blocking; each on its own pool) ─────────────────────────

def _card_part(session_id: str, db_path: str) -> dict:
    """The turn cards' file rows and the working repo (canvas_changes pool)."""
    from core import session_changes
    rows, scanned_all = session_changes._window(session_id, db_path)
    files, partial = [], not scanned_all
    for r in rows:
        for c in r["cards"]:
            files += c["files"]
            partial = partial or bool(c.get("omitted"))
    working = session_changes.working_repo(session_id, db_path)
    return {"rows": files, "working": working["path"] if working else None, "partial": partial}


def _output_part(session_id: str) -> dict:
    """The session's outputs, not deleted (canvas_session pool). The store drops its
    oldest rows past MAX_ROWS without a marker: a full store may hold more."""
    from core import session_outputs
    rows = session_outputs.read(session_id)["rows"]
    return {"rows": [r for r in rows if not r.get("deleted")],
            "partial": len(rows) >= session_outputs.MAX_ROWS}


def _landing_part(session_id: str) -> dict:
    """The session's landings (canvas_changes pool)."""
    from core import session_landings as sl
    res = sl.read_session(session_id, deadline=sl.Deadline(10), cap=sl.CANVAS_CAP,
                          limit=_LANDINGS_MAX)
    return {"landings": res["landed"],
            "partial": bool(res["truncated"] or res["unknown"] or res["unverified"])}


def _real(p) -> str:
    return os.path.realpath(p) if isinstance(p, str) and p else ""


async def _outcome(session_id: str) -> dict:
    """``{entries, landings, partial}``: what the session's records say it did."""
    from core import executors
    parts: dict = {}
    for name, pool, fn, args in (
            ("cards", "canvas_changes", _card_part, (session_id, str(db.db_path))),
            ("outputs", "canvas_session", _output_part, (session_id,)),
            ("landings", "canvas_changes", _landing_part, (session_id,))):
        try:
            parts[name] = await executors.run_in(pool, fn, *args)
        except Exception as exc:  # noqa: BLE001 — one unreadable record: said, not fatal
            logger.warning("TodoLifecycleHook: %s of %s unreadable: %s", name, session_id, exc)
            parts[name] = None
    cards = parts["cards"] or {"rows": [], "working": None}
    outputs = parts["outputs"] or {"rows": []}
    landings = (parts["landings"] or {"landings": []})["landings"]
    partial = any(p is None or p.get("partial") for p in parts.values())
    repo_rows = [*cards["rows"], *(f for land in landings for f in land.get("files") or [])]
    entries = {("repo", _real(f.get("gitRoot")), f.get("path")) for f in repo_rows}
    entries |= {("file", _real(o.get("absolutePath") or o.get("path"))) for o in outputs["rows"]}
    return {"entries": entries, "landings": landings, "partial": partial}


#: the most pieces of evidence one session's outcome gives the close judge
_EVIDENCE_MAX = 10


def evidence_of(out: dict) -> list[str]:
    """The close judge's evidence in a session's outcome (``_outcome``): each landed
    commit with its repository, then each file it wrote, at most ``_EVIDENCE_MAX``."""
    ev: list[str] = []
    for land in out.get("landings") or []:
        root = land.get("gitRoot") or ""
        for sub in land.get("subjects") or []:
            sha = str(sub.get("sha") or "").strip()
            if sha:
                ev.append(f"commit:{sha}@{root}" if root else f"commit:{sha}")
    ev += sorted(f"file:{e[1]}" for e in out.get("entries") or () if e and e[0] == "file" and e[1])
    return list(dict.fromkeys(ev))[:_EVIDENCE_MAX]


def _note(out: dict) -> str:
    n = len(out["entries"])
    count = f"{'at least ' if out['partial'] else ''}{n} recorded file{'' if n == 1 else 's'}"
    lines = [f"[{datetime.now().strftime('%Y-%m-%d %H:%M')}] Session outcome: {count}"]
    for land in out["landings"]:
        subjects = "; ".join(s.get("subject", "") for s in (land.get("subjects") or [])[:3])
        lines.append(f"  - {land.get('branch')} → {land.get('dest')}: {subjects}")
    return "\n".join(lines[:_NOTE_LINES + 1])


class TodoLifecycleHook:
    """Transitions Radar ToDo items from the session's own records (module docstring).

    Fires after session close.
    """

    @property
    def name(self) -> str:
        return "todo_lifecycle"

    async def execute(self, context: HookContext) -> None:
        """Run the hook. Errors are logged and never propagate."""
        try:
            await self._process(context)
        except Exception as exc:
            # Error-isolated: log and continue
            logger.warning("TodoLifecycleHook failed for session %s: %s", context.session_id, exc)

    async def _process(self, context: HookContext) -> None:
        if getattr(context, "deleting", False):
            return          # its records are being deleted under us: change nothing
        session_id = context.session_id
        session = await db.sessions.get(session_id)
        if not session:
            logger.debug("TodoLifecycleHook: session %s not found", session_id)
            return

        metadata = session.get("metadata") or "{}"
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except (json.JSONDecodeError, TypeError):
                metadata = {}
        bound_todo_id = metadata.get("todo_id") if isinstance(metadata, dict) else None

        if bound_todo_id:
            await self._handle_explicit_binding(bound_todo_id, await _outcome(session_id))

    async def _handle_explicit_binding(self, todo_id: str, out: dict) -> None:
        """A session bound to a ToDo ended: an in_discussion ToDo returns to pending, and
        what the session did, when it did anything, is a claim for the close judge."""
        if await db.todos.update_if(todo_id, {"status": "pending"}, status_in=("in_discussion",),
                                    review_state_null=True):
            logger.info("ToDo %s: in_discussion -> pending (its session ended)", todo_id[:8])
        evidence = evidence_of(out)
        if not evidence:
            return
        from core import todo_close_judge
        try:
            await todo_close_judge.claim(todo_id, evidence, _note(out), claimant="hook_explicit")
        except todo_close_judge.ClaimRefused as exc:
            logger.info("ToDo %s: the session's outcome was not judged (%s)", todo_id[:8], exc)
