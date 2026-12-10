"""The table on a review Bot's Work page (design docs/design/2026-12-08-bots-review.md
§3.11): one row per change the Bot reviewed lately, with the change's state now and what
the person should do, computed by rule.

**Rows** (``rows``): of the Bot's ``review`` records (``core.bots.review``), for each change
(``key``) the newest finished one (``stage: done``, ``outcome: done``, not a follow-up) of
the last *days* days, newest first. A row carries what that record kept: the change's
``title``, ``author``, ``created_at`` and ``packages`` (from the source,
``review.source_facts``), ``what`` / ``decisions`` / ``direction`` / ``summary`` (from the
review), the Bot's ``view`` and the findings only the person heard of (``for_you``). Its
``findings`` are the Bot's comments on the change across every revision it reviewed
(``_change_comments``: a later revision's review does not repeat a comment still open, so
the newest record alone would hide it), each with the revision it was written on, but one
a later review saw fixed or gone (``settled``), and the comments the newest review kept for
the person. A record written before these fields were kept shows what it has: its
comments rebuilt from its refs (``blocking_refs``) or from what it kept for the person.

**Live** (``_live``): the change's state now (the source's ``change_state``: open, merged or
abandoned, and whether someone approved it) and the state of each of the Bot's comments
there (``comment_states``: fixed or not, asked once per revision the comments were written
on, as a source may list one revision's comments), read through ``inputs.REVIEW_SOURCES``,
so only each source's own allowed read calls are made. Bounded: at most ``MAX_LIVE`` rows are read,
``LIVE_AT_ONCE`` at a time, and the whole read waits at most ``LIVE_WAIT_S``; a read that
succeeded is kept ``CACHE_S`` (``_CACHE``, at most ``CACHE_MAX`` entries) so a page opened
again reads nothing. A row whose read failed, was too late or was over the bound shows its
recorded status (a later ``follow`` stop of the change, merged, abandoned or approved, wins
over the review's own) with ``live: false`` and why (``live_error``). Comment states read
are shown even when the change's state could not be (its two reads are apart); comments
whose read failed or did not come are ``unknown``.

**A comment's state**: ``fixed`` (the source says so), ``open`` (the source says not
fixed: published, or a draft the person has still to publish; the record's own published
flag is not read again, as the person may publish later), ``kept`` (not written on the
change: the policy kept it for the person, or it was not written) or ``unknown`` (no live
state for it: the read failed, or the source keeps none, as for a GitHub comment moved
into the review's body).

**The advice** (``advice``), by rule from the row's facts, never by a model, first match:

1. a blocking comment not ``fixed`` and the change merged: ``fix_after_merge``;
2. the change abandoned: ``none``;
3. a blocking comment not ``fixed`` (the change open): ``wait``;
4. ``direction.fit`` ``conflict`` or ``duplicate``: ``dont_approve``;
5. the change open: ``approve``;
6. otherwise (merged, nothing open that blocks): ``none``.

A blocking comment counts as open in every state but ``fixed``: the advice never says
approve while a blocking finding may still stand. ``NEED_YOU`` are the advices of rows that
need the person (the page's first group).

Public: ``rows``, ``advice``, ``latest``, ``ADVICES``, ``NEED_YOU``, ``STATES``,
``MAX_LIVE``, ``LIVE_WAIT_S``, ``CACHE_S``.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

ADVICES = ("fix_after_merge", "wait", "dont_approve", "approve", "none")
NEED_YOU = frozenset({"fix_after_merge", "wait", "dont_approve"})
STATES = ("open", "fixed", "kept", "unknown")
STATUSES = ("open", "merged", "abandoned")
DAYS = 7
MAX_DAYS = 30
MAX_LIVE = 60
LIVE_AT_ONCE = 4
LIVE_WAIT_S = 20.0
CACHE_S = 60.0
CACHE_MAX = 256
#: what the record keeps of a finding the person only heard of
_FOR_YOU_KEYS = ("severity", "title", "file", "line", "end_line", "body")
_COMMENT_KEYS = ("severity", "title", "file", "line", "end_line", "body", "blocking", "ref")

#: ``{(source, change, revision, refs): (time read, live answer)}`` (module docstring)
_CACHE: dict[tuple, tuple[float, dict]] = {}


def advice(status: str, blocking_open: int, fit: Optional[str]) -> str:
    """The advice of a row (module docstring): *status* the change's (open, merged,
    abandoned), *blocking_open* how many of the Bot's blocking comments are not fixed,
    *fit* the review's ``direction.fit`` (None when it gave none)."""
    if blocking_open > 0 and status == "merged":
        return "fix_after_merge"
    if status == "abandoned":
        return "none"
    if blocking_open > 0:
        return "wait"
    if fit in ("conflict", "duplicate"):
        return "dont_approve"
    if status != "merged":
        return "approve"
    return "none"


def _when(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _pos(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def latest(records: list[dict], now: datetime, days: int = DAYS) -> list[dict]:
    """Per change, its newest finished review of the last *days* days (module docstring),
    newest first."""
    since = now - timedelta(days=days)
    out: dict[str, dict] = {}
    for r in records:
        if r.get("kind") != "review" or r.get("stage") != "done" or r.get("outcome") != "done" \
                or _pos(r.get("follow")) or not isinstance(r.get("key"), str):
            continue
        at = _when(r.get("at"))
        if at is None or at < since:
            continue
        out.pop(r["key"], None)
        out[r["key"]] = r
    return sorted(out.values(), key=lambda r: _when(r.get("at")) or since, reverse=True)


def _comments(record: dict) -> list[dict]:
    """One record's checked comments (module docstring), each with its ref (None: not
    written on the change)."""
    kept = record.get("comments")
    if isinstance(kept, list):
        return [{k: c.get(k) for k in _COMMENT_KEYS} for c in kept if isinstance(c, dict)]
    # a record from before the comments were kept: its refs, after the review-level one
    refs = [str(x) for x in record.get("refs") or []]
    top = str(record.get("top_ref") or (refs[0] if refs else ""))
    says = isinstance(record.get("blocking_refs"), list)
    blocking = {str(x) for x in record.get("blocking_refs") or ()}
    out = [{"severity": None, "title": "", "file": "", "line": None, "end_line": None, "body": "",
            # not recorded: taken as blocking, as the Bot's own resolving does
            "blocking": (ref in blocking) if says else True, "ref": ref}
           for ref in refs if ref != top]
    for c in record.get("kept") or []:
        if isinstance(c, dict) and c.get("file"):
            out.append({"severity": "blocking" if c.get("blocking") else None, "title": "",
                        "file": c.get("file"), "line": c.get("line"), "end_line": c.get("end_line"),
                        "body": str(c.get("body") or ""), "blocking": bool(c.get("blocking")), "ref": None})
    return out


def _change_comments(record: dict, records: list[dict]) -> list[dict]:
    """The Bot's comments on *record*'s change (module docstring, Rows): every ref a
    finished review of it wrote, newest revision first, but the ``settled`` ones, then the
    comments *record* kept for the person; each with its ``revision`` and the ``ref_of``
    (the thread ref of the review that wrote it, for its live read)."""
    from core.bots.review import record_ref
    key = record.get("key")
    by_ref: dict[str, dict] = {}
    settled: set[str] = set()
    for r in records:
        if r.get("kind") != "review" or r.get("key") != key:
            continue
        settled.update(str(x) for x in r.get("settled") or ())
        if r.get("stage") != "done" or r.get("outcome") != "done" or _pos(r.get("follow")):
            continue
        for c in _comments(r):
            if c.get("ref"):
                by_ref[str(c["ref"])] = {**c, "revision": r.get("revision"), "ref_of": record_ref(r)}
    written = sorted((c for ref, c in by_ref.items() if ref not in settled),
                     key=lambda c: -_pos(c.get("revision")))
    kept = [{**c, "revision": record.get("revision"), "ref_of": None}
            for c in _comments(record) if not c.get("ref")]
    return written + kept


def _state(comment: dict, states: Optional[dict]) -> str:
    """A comment's state (module docstring); *states*: the source's ``{ref: fixed}``, None
    when it could not be read."""
    ref = comment.get("ref")
    if not ref:
        return "kept"
    if states is not None and ref in states:
        return "fixed" if states[ref] else "open"
    return "unknown"


def _recorded(record: dict, records: list[dict]) -> tuple[str, bool]:
    """The change's status and approval as the records last saw them: a ``follow`` stop at
    or after the reviewed revision, else the review's own status."""
    status = record.get("status") if record.get("status") in STATUSES else "open"
    approved = False
    rev = _pos(record.get("revision"))
    for r in records:
        if r.get("kind") == "follow" and r.get("stage") == "stopped" and r.get("key") == record.get("key") \
                and _pos(r.get("revision")) >= rev:
            why = r.get("why")
            if why in ("merged", "abandoned"):
                status = why
            elif why == "approved":
                approved = True
    return status, approved


def _groups(comments: list[dict]) -> list[tuple[dict, list[str]]]:
    """The refs to read, by the review (its thread ref) that wrote them."""
    out: dict[tuple, tuple[dict, list[str]]] = {}
    for c in comments:
        if c.get("ref") and isinstance(c.get("ref_of"), dict):
            ref_of = c["ref_of"]
            out.setdefault((ref_of.get("revision"), str(ref_of.get("sha") or "")), (ref_of, []))[1].append(str(c["ref"]))
    return list(out.values())


async def _read(record: dict, groups: list[tuple[dict, list[str]]]) -> dict:
    """``{"state": {status, approved} | None, "states": {ref: fixed} | None, "error"}`` from
    the record's source (module docstring, Live); never raises."""
    from core.bots.inputs import REVIEW_SOURCES, BotThread
    from core.bots.review import record_ref
    from core.inbox.sources.base import SourceAuthError
    thread = BotThread(id=str(record.get("thread") or ""), input="code_review", ref=record_ref(record))
    out: dict = {"state": None, "states": None, "error": ""}
    errors: list[str] = []
    try:
        got = await REVIEW_SOURCES.change_state(thread)
        if got is None:
            errors.append("the review source cannot say the change's state")
        elif got.get("status") in STATUSES:
            out["state"] = {"status": got["status"], "approved": got.get("approved") is True}
        else:
            errors.append("the review source answered in a shape not known")
    except asyncio.CancelledError:
        raise
    except LookupError:
        out["error"] = "the review source is not set up here"
        return out
    except SourceAuthError:
        errors.append("the review source's login expired")
    except Exception as exc:  # noqa: BLE001 — that row shows what was recorded
        logger.info("bots review table: state of %s unreadable (%s)", thread.id, type(exc).__name__)
        errors.append(f"the review source could not be read ({type(exc).__name__})")
    states: dict[str, bool] = {}
    read_all = True
    for ref_of, refs in groups:
        wrote = BotThread(id=thread.id, input="code_review", ref=ref_of)
        try:
            got = await REVIEW_SOURCES.comment_states(wrote, refs)
            states.update({str(k): bool(v) for k, v in dict(got or {}).items() if str(k) in refs})
        except asyncio.CancelledError:
            raise
        except SourceAuthError:
            read_all = False
            errors.append("the review source's login expired")
        except Exception as exc:  # noqa: BLE001 — those comments' states are unknown then
            read_all = False
            logger.info("bots review table: comments of %s unreadable (%s)", thread.id, type(exc).__name__)
            errors.append(f"the comments could not be read ({type(exc).__name__})")
    # the states that were read are shown; a ref whose read failed has none (unknown)
    out["states"] = states if (states or read_all) else None
    out["error"] = "; ".join(dict.fromkeys(errors))
    return out


async def _live(record: dict, groups: list[tuple[dict, list[str]]], gate: asyncio.Semaphore) -> dict:
    refs = sorted(r for _ref_of, refs in groups for r in refs)
    key = (record.get("source"), record.get("change"), record.get("revision"), tuple(refs))
    hit = _CACHE.get(key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]
    async with gate:
        got = await _read(record, groups)
    if not got["error"]:
        # only a whole answer is kept: a read that failed is tried again on the next open
        _CACHE[key] = (time.monotonic(), got)
        while len(_CACHE) > CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
    return got


def _row(record: dict, records: list[dict], live: Optional[dict], late: str,
         comments: Optional[list[dict]] = None) -> dict:
    comments = _change_comments(record, records) if comments is None else comments
    states = live["states"] if live else None
    findings = [{**{k: c.get(k) for k in (*_COMMENT_KEYS, "revision")}, "state": _state(c, states)}
                for c in comments]
    status, approved = _recorded(record, records)
    error = late
    if live:
        if live["state"] is not None:
            status, approved = live["state"]["status"], live["state"]["approved"]
        error = live["error"]
    blocking_open = sum(1 for f in findings if f.get("blocking") and f["state"] != "fixed")
    direction = record.get("direction") if isinstance(record.get("direction"), dict) else None
    decisions = record.get("decisions") if isinstance(record.get("decisions"), list) else []
    return {
        "change": record.get("change"), "source": record.get("source"), "url": record.get("url"),
        "revision": record.get("revision"), "created_at": record.get("created_at"),
        "reviewed_at": record.get("at"), "title": record.get("title") or "",
        "packages": [str(p) for p in record.get("packages") or []],
        "author": record.get("author") or "", "what": record.get("what") or "",
        "decisions": [str(d) for d in decisions], "direction": direction,
        "summary": record.get("summary") or "", "view": record.get("view"),
        "findings": findings,
        "for_you": [{k: f.get(k) for k in _FOR_YOU_KEYS} for f in record.get("for_you") or []
                    if isinstance(f, dict)],
        "blocking_open": blocking_open, "status": status, "approved": approved,
        "live": not error, "live_error": error,
        "advice": advice(status, blocking_open, (direction or {}).get("fit")),
    }


async def rows(records: list[dict], *, days: int = DAYS, now: Optional[datetime] = None) -> dict:
    """The table (module docstring) from a Bot's ledger *records*: ``{"days", "rows",
    "counts": {"reviewed", "need_you", "approve", "done"}}``."""
    now = now or datetime.now(timezone.utc)
    days = max(1, min(MAX_DAYS, int(days)))
    chosen = latest(records, now, days)
    comments = [_change_comments(r, records) for r in chosen]
    gate = asyncio.Semaphore(LIVE_AT_ONCE)
    tasks = [asyncio.ensure_future(_live(r, _groups(c), gate))
             for r, c in zip(chosen[:MAX_LIVE], comments[:MAX_LIVE])]
    try:
        if tasks:
            await asyncio.wait(tasks, timeout=LIVE_WAIT_S)
    finally:
        # on the timeout, and when the request itself is cancelled: no read goes on unwatched
        for task in tasks:
            if not task.done():
                task.cancel()
    out = []
    for i, record in enumerate(chosen):
        live, late = None, "not read live: more changes than one read takes"
        if i < len(tasks):
            task = tasks[i]
            if task.done() and not task.cancelled() and task.exception() is None:
                live, late = task.result(), ""
            else:
                late = "the review source did not answer in time"
        out.append(_row(record, records, live, late, comments[i]))
    counts = {"reviewed": len(out), "need_you": sum(1 for r in out if r["advice"] in NEED_YOU),
              "approve": sum(1 for r in out if r["advice"] == "approve"),
              "done": sum(1 for r in out if r["advice"] == "none")}
    return {"days": days, "rows": out, "counts": counts}
