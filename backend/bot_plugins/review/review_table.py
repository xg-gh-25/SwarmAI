"""A review Bot's page (design docs/design/2026-12-30-review-bot-page.md): one row per change
of the last days, what it says of it, and whether it waits for the person's approval, all by
rule. Nothing here reads a source: ``rows`` answers from the Bot's ledger and the store the
runtime keeps fresh (``bot_plugins.review.review_live``).

**Rows** (``rows``): the changes that moved on the review site in the last *days* days or
that the Bot reviewed in them: each with its newest finished review (``latest``: ``stage:
done``, ``outcome: done``, not a follow-up), and the ones of the person's review queue
(the store's ``queued``) the Bot never finished a review of, whose ``unread`` says why
(``_why``). Newest review first, then the unread ones by their last update.

**A finding** is a comment in the person's name. ``by`` says whose: ``bot`` (written by a
review of any revision, or kept for the person by an older version's: ``ref`` None; one a
later review saw fixed or gone, ``settled``, is fixed) or ``you`` (written by hand: the
store's ``own``, less every ref the Bot wrote, also in a write that failed half way). The review-level comment (``_kind``: the
record's ``top_ref``, for an older record what the source places at the ``TOP``) is a
summary, no finding. ``problem``: it blocks. Its text and place are the record's, else the
source's (``_from_source``). ``replies`` are the source's, None when not read.

- ``state``: ``fixed`` / ``open`` (the source says), ``kept`` (not on the change) or
  ``unknown`` (not read, or the source keeps none).
- ``seen``, whether the author can see it: ``sent``, ``draft`` or ``unknown``, never guessed:
  the source's last answer, else a record that says published.
- ``fix``, of a problem only (``_fix``): ``fixed``; ``left`` (the person does not follow it
  up); ``unsure``; ``open``. After the merge nobody resolves a comment, so there the last
  ``check`` of the code decides (``bot_plugins.review.review_after_merge``) and without one it is
  ``unsure``. ``fixed_since`` says who found it fixed: ``bot`` or ``person``, whose
  ``not_fixed`` holds until a later check.

**What a row is** is decided here and nowhere else; the page, the overview, the number
beside the Bot and the nav only read it:

- ``cr``: where the change is (``_cr``), first match: ``merged``, ``cancelled``, ``unknown`` (a
  status word the source does not know), ``unread`` (not read for *stale_s*: what it was is
  no proof), ``unchecked`` (open, its checks and rules not read or not told by the source),
  a required check ``failed`` or ``fault`` (it could not run), ``approved`` (the rules are met),
  a check ``running`` (or waiting for another) or ``check_unknown``, ``waiting``. ``check`` and
  ``kind`` name the check.
- ``approved_you``: the newest revision the person approved, ``older`` when it is not the
  current one. ``approved_by``: who approved the current one, None when not known.
- ``waits``: open, in the person's review queue, not their own, its current revision not
  approved by them, **and reviewed by the Bot**. A row whose state could not be read lately still
  waits, and says so. ``waiting`` gives them as the keys every count is made of.
- ``held``, of one that would wait had the Bot reviewed its current revision, else None: ``{"code",
  "why", "final"}``, why it did not (``_why``), first match: ``too_large`` (its last try at this
  revision found that it can never be read whole: the record's ``unreadable``), ``failed`` (its
  tries ran out, with the ``why`` of the last), ``scope`` (it touches no package the Bot was given,
  or a wake left it out for that; where the Bot reviews every change of the source the packages
  decide nothing): these are ``final``, no review comes. Then what stops the Bot itself
  (``stops_of``: ``paused``, ``confirm``: its records were changed and wait for the person's
  confirmation, ``sign_in``, ``offline``, ``no_model``, ``failed_to_load``: a plugin it reads through could
  not be started, ``not_started``), ``retry`` (the last try
  failed, with its ``why``), ``new`` (its wait is not over), ``next`` (its turn comes), and
  ``unknown`` once that is ``LONG_S`` ago and the Bot reviews nothing else. The same reasons are the
  ``unread`` of a change that is not open, with ``before`` (``_before``) and ``closed`` (it was
  abandoned) besides; a merged one is ``next`` for ``LONG_S`` only.
- ``advice`` of one that waits, first match: ``wait_fix`` (a problem in any state but
  fixed: never approve while one may stand), ``dont_approve`` (``direction.fit`` ``conflict`` or
  ``duplicate``), ``check_failed`` (a required check failed: ``cr`` names it; one still running
  holds nothing back), then what keeps it from being sure: ``look`` (its state could not be read
  lately), ``look_fault`` (a required check could not run), ``look_checks`` (its checks could
  not be read, on a source that tells them: one may have failed), ``look_version`` (the source did not tell lately which revision is the newest: one
  the Bot never saw may be out), ``look_comments`` (``comments.unread``), else ``approve``.
- ``comments``: ``count``, ``seen`` (the worst of them), ``drafts``, ``problems``, ``open``
  (problems not fixed), ``fix`` (the worst of the problems'; with none of them, ``fixed`` once the
  source says so of every comment, else None) and ``unread`` (what the person wrote
  by hand on an open change was not all read: the store's ``own_unread``).

**The person's choices** (``review_choice`` ledger records, ``bot_plugins.review.work.record_choice``)
are about a problem written on the change, by its ``item`` id, assigned from what the records
hold and never from its text (``<key>#<ref>``): ``CHOICES``; the newest holds.

**Reading the source** (``read_live``, for ``review_live``): the change's state
(``change_state``) and each comment of the Bot (``comment_details``, per revision they were
written on), through ``bot_plugins.review.sources.REVIEW_SOURCES``, so only a source's own allowed calls are
made. ``needs_live``: which reviewed changes are kept fresh.

Public: ``rows``, ``items``, ``waiting``, ``unfixed``, ``advice``, ``latest``, ``read_live``, ``needs_live``,
``settled_entry``, ``CHOICES``, ``DAYS``, ``MAX_DAYS``.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple, Optional

logger = logging.getLogger(__name__)

STATUSES = ("open", "merged", "abandoned", "unknown")
#: an abandoned change is read this seldom, to see whether it was opened again, when no
#: queue of its source says so
GIVEN_UP_EVERY_S = 3600.0
DAYS = 7
MAX_DAYS = 30
#: what the person may choose about a problem (module docstring, choices): not followed up,
#: handed to a chat, fixed or not fixed since. An older ledger holds others: no choice here
CHOICES = ("no_follow", "handed", "fixed", "not_fixed")
_COMMENT_KEYS = ("severity", "title", "file", "line", "end_line", "body", "blocking", "ref")

#: what a row gives of a check of the code after the merge (``bot_plugins.review.review_after_merge``)
_CHECK_KEYS = ("verdict", "at", "looked_at", "told_at", "why", "by")

#: the change's facts a live read may give a row that lacks them
_FACT_KEYS = ("title", "author", "packages")
#: a source's comment location: ``[v<n>:]<package>:<path>::<line>::<end>:``
_LOCATION = re.compile(r"^(?:v\d+:)?(?P<file>[^:]+:.+?)::(?P<line>\d+)(?:::(?P<end>\d+))?:?$")
_TITLE_MARK = re.compile(r"^(?:\[blocking\]\s*|blocking:\s*)", re.I)


def advice(row: dict) -> str:
    """The advice on a *row* that waits (module docstring)."""
    if row["comments"]["open"]:
        return "wait_fix"
    if (row["direction"] or {}).get("fit") in ("conflict", "duplicate"):
        return "dont_approve"
    if row["cr"]["code"] in ("failed", "fault", "unread"):
        return {"failed": "check_failed", "fault": "look_fault", "unread": "look"}[row["cr"]["code"]]
    if row["checks_unread"]:
        return "look_checks"
    if not row["version_known"]:
        return "look_version"
    return "look_comments" if row["comments"]["unread"] else "approve"


def _when(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _pos(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def latest(records: list[dict], now: datetime, days: Optional[int] = DAYS) -> list[dict]:
    """Per change, its newest finished review of the last *days* days (of all with None),
    newest first."""
    since = now - timedelta(days=days) if days is not None else None
    out: dict[str, tuple[datetime, dict]] = {}
    for r in records:
        if not _finished(r) or not isinstance(r.get("key"), str):
            continue
        at = _when(r.get("at"))
        if at is None or since is not None and at < since:
            continue
        out.pop(r["key"], None)
        out[r["key"]] = (at, r)
    return [r for _at, r in sorted(out.values(), key=lambda x: x[0], reverse=True)]


def _finished(r: dict) -> bool:
    return r.get("kind") == "review" and r.get("stage") == "done" and r.get("outcome") == "done" \
        and not _pos(r.get("follow"))


def _blank(ref: str, blocking: bool, top: Any) -> dict:
    return {"severity": None, "title": "", "file": "", "line": None, "end_line": None, "body": "",
            "blocking": blocking, "ref": ref, "top": top}


def _comments(record: dict) -> list[dict]:
    """One record's checked comments (module docstring), each with its ref (None: not
    written on the change) and ``top``: True for its review-level comment, False for
    another; for a record without ``top_ref``, ``"first"`` (its first ref, not declared
    blocking: the summary unless the source places it on a line) or ``"maybe"`` (another
    ref not declared blocking: the summary only if the source places it at the top)."""
    top_ref = str(record.get("top_ref") or "")
    refs = [str(x) for x in record.get("refs") or []]
    says = isinstance(record.get("blocking_refs"), list)
    blocking = {str(x) for x in record.get("blocking_refs") or ()}
    kept = record.get("comments")
    if isinstance(kept, list):
        listed = [{**{k: c.get(k) for k in _COMMENT_KEYS}, "published": c.get("published") is True, "top": False}
                  for c in kept if isinstance(c, dict) and (not top_ref or str(c.get("ref") or "") != top_ref)]
        own = {str(c["ref"]) for c in listed if c.get("ref")}
        if top_ref:
            return [_blank(top_ref, False, True), *listed]
        # no top_ref kept: the drafts start with the review-level comment, as the refs say
        if refs and refs[0] not in own and refs[0] not in blocking:
            return [_blank(refs[0], False, "first"), *listed]
        return listed
    # a record from before the comments were kept: its refs, the review-level one first
    out = []
    for i, ref in enumerate(refs):
        declared = says and ref in blocking
        if top_ref:
            top: Any = ref == top_ref
        else:
            top = False if declared else "first" if i == 0 else "maybe"
        # not recorded: taken as blocking, as the Bot's own resolving does
        out.append(_blank(ref, False if top is True else declared if says else True, top))
    for c in record.get("kept") or []:
        if isinstance(c, dict) and c.get("file"):
            out.append({"severity": "blocking" if c.get("blocking") else None, "title": "",
                        "file": c.get("file"), "line": c.get("line"), "end_line": c.get("end_line"),
                        "body": str(c.get("body") or ""), "blocking": bool(c.get("blocking")), "ref": None,
                        "top": False})
    return out


def _change_comments(record: dict, records: list[dict]) -> list[dict]:
    """The Bot's comments on *record*'s change (module docstring, A finding): every ref a
    finished review of it wrote, newest revision first, then what each kept for the person;
    each with its ``revision``, whether a record says it was ``published`` or a later review
    saw it ``settled``, the ``ref_of`` (the thread ref of the review that wrote it, for its
    live read) and its ``item`` id (one kept has none: nothing to choose)."""
    from bot_plugins.review.review import record_ref
    key = record.get("key")
    by_ref: dict[str, dict] = {}
    settled: set[str] = set()
    kept_by_rev: dict[Any, list[dict]] = {}
    for r in records:
        if r.get("kind") != "review" or r.get("key") != key:
            continue
        settled.update(str(x) for x in r.get("settled") or ())
        if not _finished(r):
            continue
        rev = r.get("revision")
        kept_here = []
        for c in _comments(r):
            c = {**c, "revision": rev, "settled": False, "ref_of": None, "item": None,
                 "published": bool(c.get("published") or r.get("published") is True)}
            if c.get("ref"):
                by_ref[str(c["ref"])] = {**c, "ref_of": record_ref(r), "item": f"{key}#{c['ref']}"}
            else:
                kept_here.append({**c, "published": False})
        # one finished review per revision: a later line of the same revision replaces it
        kept_by_rev[rev] = kept_here
    written = sorted(({**c, "settled": ref in settled} for ref, c in by_ref.items()),
                     key=lambda c: -_pos(c.get("revision")))
    kept = [c for rev in sorted(kept_by_rev, key=lambda v: -_pos(v)) for c in kept_by_rev[rev]]
    return written + kept


def _state(comment: dict, states: Optional[dict]) -> str:
    """A comment's state (module docstring); *states*: ``{ref: fixed}`` from the source,
    None when it could not be read."""
    ref = comment.get("ref")
    if not ref:
        return "kept"
    if comment.get("settled"):
        return "fixed"
    if states is not None and ref in states:
        return "fixed" if states[ref] else "open"
    return "unknown"


def _at_top(location: Any) -> bool:
    """The source places the comment at the top of the change (``TOP``); no location is
    not known to be the top (a source that could not say where an inline comment sits)."""
    return str(location or "").strip().upper() == "TOP"


def _kind(comment: dict, detail: Optional[dict]) -> str:
    """The finding's kind (module docstring, A finding); *detail* the source's comment,
    None when not read."""
    top = comment.get("top")
    if top is True:
        return "summary"
    if top in ("first", "maybe"):
        if detail is not None:
            if _at_top(detail.get("location")):
                return "summary"
        elif top == "first":
            return "summary"
    return "blocking" if comment.get("blocking") else "comment"


def _from_source(detail: dict) -> dict:
    """``title`` / ``body`` / ``file`` / ``line`` / ``end_line`` from the source's comment
    (module docstring, A finding); only the keys it gives."""
    out: dict = {}
    lines = str(detail.get("content") or "").strip().splitlines()
    if lines:
        out["title"] = _TITLE_MARK.sub("", lines[0].replace("**", "").strip()).strip()
        out["body"] = "\n".join(lines[1:]).strip()
    m = _LOCATION.match(str(detail.get("location") or "").strip())
    if m:
        line = int(m.group("line"))
        out.update(file=m.group("file"), line=line, end_line=int(m.group("end") or line))
    return out


def _replies(detail: Optional[dict]) -> Optional[list[dict]]:
    if detail is None:
        return None
    from bot_plugins.review.sources import REPLY_MAX
    got = detail.get("replies")
    return [{"author": str(r.get("author") or ""), "text": str(r.get("text") or "")[:REPLY_MAX]}
            for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def _recorded(record: dict, records: list[dict]) -> str:
    """The change's status as the records last saw it: a ``follow`` stop at or after the
    reviewed revision, else the review's own."""
    status = record.get("status") if record.get("status") in STATUSES else "unknown"
    for r in records:
        if r.get("kind") == "follow" and r.get("stage") == "stopped" and r.get("key") == record.get("key") \
                and _pos(r.get("revision")) >= _pos(record.get("revision")) and r.get("why") in ("merged", "abandoned"):
            status = r["why"]
    return status


def _groups(comments: list[dict]) -> list[tuple[dict, list[str]]]:
    """The refs to read (one a review saw settled changes no more), by the review (its thread ref) that wrote them."""
    out: dict[tuple, tuple[dict, list[str]]] = {}
    for c in comments:
        if c.get("ref") and not c.get("settled") and isinstance(c.get("ref_of"), dict):
            ref_of = c["ref_of"]
            out.setdefault((ref_of.get("revision"), str(ref_of.get("sha") or "")), (ref_of, []))[1].append(str(c["ref"]))
    return list(out.values())


async def read_live(record: dict, groups: list[tuple[dict, list[str]]], out: Optional[dict] = None) -> dict:
    """``{"state": {status, approved, approved_by, revision, changed_at, updated_at, made_at} | None, "facts": {title, author, packages},
    "you": the person's name there, "gates": ``change_state``'s,
    "details": {ref: the source's comment} | None, "whole": every comment group read,
    "error"}`` from the record's source (module docstring, Live); never raises but for a
    cancellation. A source that is not registered, or says it is not set up here, is not
    called. *out*: filled as it goes, so that a caller out of time has what was read."""
    from bot_plugins.review.sources import REVIEW_SOURCES, review_sources, unknown_status
    from core.bots.inputs import BotThread, is_configured
    from bot_plugins.review.review import record_ref
    from core.messages.sources.base import SourceAuthError
    thread = BotThread(id=str(record.get("thread") or ""), input="code_review", ref=record_ref(record))
    out = {} if out is None else out
    out.update(state=None, facts={}, you="", gates=None, details=None, whole=False, error="")
    adapter = review_sources().get(str(thread.ref.get("source") or ""))
    if adapter is None or not await is_configured(adapter):
        out["error"] = "the review source is not set up here"
        return out
    errors: list[str] = []
    try:
        got = await REVIEW_SOURCES.change_state(thread)
        if got is None:
            errors.append("the review source cannot say the change's state")
        else:
            word = got.get("status")
            out["state"] = {"status": word if word in STATUSES else unknown_status(str(thread.ref["source"]), str(word))}
            if got.get("approved") is not None:     # else it could not be read: as it was (review_live)
                by = got.get("approved_by")
                out["state"].update(approved=got["approved"] is True,
                                    approved_by=[str(a) for a in by] if isinstance(by, list) else [])
            if _pos(got.get("revision")):
                out["state"]["revision"] = got["revision"]
            for k in ("changed_at", "updated_at", "made_at"):
                if _when(got.get(k)):
                    out["state"][k] = got[k]
            out["facts"] = {k: got[k] for k in _FACT_KEYS if got.get(k)}
            out["you"] = str(got.get("you") or "")
            out["gates"] = got["gates"] if isinstance(got.get("gates"), dict) else None
    except asyncio.CancelledError:
        raise
    except LookupError:
        out["error"] = "the review source is not set up here"
        return out
    except SourceAuthError:
        errors.append("the review source's login expired")
    except Exception as exc:  # noqa: BLE001 — that row keeps what was read before
        logger.info("bots review table: state of %s unreadable (%s)", thread.id, type(exc).__name__)
        errors.append(f"the review source could not be read ({type(exc).__name__})")
    details: dict[str, dict] = {}
    read_all = True
    for ref_of, refs in groups:
        wrote = BotThread(id=thread.id, input="code_review", ref=ref_of)
        try:
            got = await REVIEW_SOURCES.comment_details(wrote, refs)
            details.update({str(k): v for k, v in dict(got or {}).items() if str(k) in refs and isinstance(v, dict)})
        except asyncio.CancelledError:
            raise
        except SourceAuthError:
            read_all = False
            errors.append("the review source's login expired")
        except Exception as exc:  # noqa: BLE001 — those comments keep what was read before
            read_all = False
            logger.info("bots review table: comments of %s unreadable (%s)", thread.id, type(exc).__name__)
            errors.append(f"the comments could not be read ({type(exc).__name__})")
    # the comments that were read are kept; a ref whose read failed keeps its old state
    out["details"] = details if (details or read_all) else None
    out["whole"] = read_all
    out["error"] = "; ".join(dict.fromkeys(errors))
    return out


class Choice(NamedTuple):
    """What the person chose about an item: the newest ``choice``, and ``not_fixed_at``: when
    they last said it is not fixed, whatever they chose after that but ``fixed``."""
    choice: Optional[str] = None
    not_fixed_at: Any = None


def _choices(records: list[dict]) -> dict[str, Choice]:
    """``{item: Choice}`` (module docstring, choices)."""
    out: dict[str, Choice] = {}
    for r in records:
        if r.get("kind") == "review_choice" and isinstance(r.get("item"), str) and r.get("choice") in CHOICES:
            said, item = r["choice"], r["item"]
            out[item] = Choice(said, r.get("at") if said == "not_fixed" else None if said == "fixed"
                               else out.get(item, Choice()).not_fixed_at)
    return out


def _fixed_since(check: Optional[dict], choice: Choice) -> Optional[str]:
    """Who says a comment on a merged change is fixed since (module docstring, After the
    merge): ``person``, ``bot`` or None."""
    if choice.choice == "fixed":
        return "person"
    if not check or check.get("verdict") != "gone":
        return None
    checked, when = _when(check.get("at")), _when(choice.not_fixed_at)
    return None if when and not (checked and checked > when) else "bot"


def _fix(f: dict, merged: bool) -> str:
    """How far a problem *f* is fixed (module docstring, A finding)."""
    if f["state"] == "fixed" or f["fixed_since"]:
        return "fixed"
    if f["choice"] == "no_follow":
        return "left"
    if merged:
        # looked at in the code, or the person says it is not: else nobody knows
        return "open" if f["choice"] == "not_fixed" or (f["check"] or {}).get("verdict") in ("there", "gone") else "unsure"
    return "open" if f["state"] == "open" else "unsure"


def unfixed(row: dict, f: dict) -> bool:
    """A problem the Bot wrote on a change merged since, not known to be fixed and not
    decided about: what ``bot_plugins.review.review_after_merge`` looks at in the code."""
    return row["status"] == "merged" and f["problem"] and f["by"] == "bot" and bool(f["ref"]) \
        and f["choice"] in (None, "not_fixed") and f["fix"] != "fixed"


#: the worst first
_SEEN = ("draft", "unknown", "sent")
_FIX = ("open", "unsure", "left", "fixed")


def _worst(values: list, order: tuple) -> Optional[str]:
    return next((v for v in order if v in values), None)


def _summed(findings: list[dict], unread: bool) -> dict:
    problems = [f for f in findings if f["problem"]]
    return {"count": len(findings), "seen": _worst([f["seen"] for f in findings], _SEEN),
            "drafts": sum(1 for f in findings if f["seen"] == "draft"), "problems": len(problems),
            "open": sum(1 for f in problems if f["fix"] != "fixed"),
            "fix": _worst([f["fix"] for f in problems], _FIX) if problems
            else "fixed" if findings and all(f["state"] == "fixed" for f in findings) else None,
            "unread": unread}


def _cr(status: str, stale: bool, gates: Optional[dict]) -> dict:
    """Where the change is (module docstring, ``cr``); *gates*: of its current revision."""
    def say(code: str, check: Optional[dict] = None) -> dict:
        return {"code": code, "check": (check or {}).get("name") or "", "kind": (check or {}).get("kind") or ""}
    if status in ("merged", "abandoned"):
        return say("merged" if status == "merged" else "cancelled")
    if stale or status == "unknown":
        return say("unread" if stale else "unknown")
    if gates is None:
        return say("unchecked")
    checks = [c for c in gates.get("checks") or [] if isinstance(c, dict)]

    def first(*words: str) -> Optional[dict]:
        return next((c for w in words for c in checks if c.get("status") == w), None)
    broken = first("failed", "fault")
    if broken:
        return say(broken["status"], broken)
    if gates.get("met") is True:
        return say("approved")
    going = first("running", "blocked")
    if going:
        return say("running", going)
    return say("check_unknown", checks[0]) if checks else say("waiting")


#: a change this long past its wait that the Bot, at work, did not take: no reason is known
LONG_S = 30 * 60
#: why a review never comes, whatever the Bot does (module docstring, ``held``)
FINAL = ("too_large", "failed", "scope")


def _before(source: Any, entry: dict, bot: dict) -> bool:
    """The Bot reviews every change of *source* and the current revision was made before the
    person confirmed that (*bot*'s ``every``, ``method.every_change_since``): one that is not
    open any more is not reviewed then, on purpose. When it was made is the source's word, else
    no later than its last update."""
    asked, state = _when((bot.get("every") or {}).get(source)), entry.get("state") or {}
    made = _when(state.get("made_at")) or _when(state.get("updated_at"))
    return asked is not None and made is not None and made < asked


def _why(key: str, records: list[dict], entry: dict, revision: int, now: datetime, bot: dict, waiting: bool) -> dict:
    """Why the Bot has no finished review of the change's current *revision* (module docstring,
    ``held``), from what is recorded: ``{"code", "why"}``. *waiting*: it would wait for the
    person. *bot*: ``rows``'."""
    from bot_plugins.review.method import in_scope
    from bot_plugins.review.review import LEFT, REVIEW_TRIES, failed_tries

    def say(code: str, why: Any = "") -> dict:
        return {"code": code, "why": str(why or "")}
    since = bot.get("since")
    tried = [r for r in records if r.get("kind") == "review" and r.get("key") == key and r.get("stage") == "done"
             and r.get("outcome") == "failed" and _pos(r.get("revision")) >= revision and not _pos(r.get("follow"))
             and not (since and str(r.get("at") or "") <= since)]
    if tried and tried[-1].get("unreadable") is True:
        return say("too_large")
    if tried and failed_tries(records, tried[-1].get("thread"), since) >= REVIEW_TRIES:
        return say("failed", tried[-1].get("reason"))
    source, status = key.partition(":")[0], (entry.get("state") or {}).get("status")
    if status == "abandoned":
        return say("closed")
    if not waiting and _before(source, entry, bot):
        return say("before")
    packages = (entry.get("facts") or {}).get("packages")
    if source not in (bot.get("every") or {}) and packages and bot.get("scope") is not None and not in_scope(packages, bot["scope"]) \
            or any(r.get("kind") == "wake" and _pos((r.get(LEFT) or {}).get(key)) >= max(1, revision)
                   for r in records if isinstance(r.get(LEFT), dict) and not (since and str(r.get("at") or "") <= since)):
        return say("scope")
    stops = bot.get("stops") or {}
    if stops.get("code") and source in stops.get("sources", (source,)):
        return say(stops["code"])
    if tried:
        return say("retry", tried[-1].get("reason"))
    state = entry.get("state") or {}
    made = _when(state.get("made_at")) or _when(state.get("updated_at"))
    past = (now - made).total_seconds() - float(bot.get("stable_after_s") or 0) if made else 0.0
    return say("new" if past < 0 else "next" if bot.get("working") and status != "merged" or past < LONG_S else "unknown")


def _same(a: Any, b: Any) -> bool:
    return bool(a) and str(a).casefold() == str(b or "").casefold()


def _approved_you(entry: dict, you: str) -> Optional[dict]:
    """The newest revision *you* approved (module docstring); ``revision`` None: the current
    one, whose number is not known."""
    state = entry.get("state") or {}
    if any(_same(you, a) for a in state.get("approved_by") or ()):
        return {"revision": _pos(state.get("revision")) or None, "older": False}
    older = [int(rev) for rev, by in (entry.get("approvals") or {}).items() if any(_same(you, a) for a in by or ())]
    return {"revision": max(older), "older": True} if older else None


def settled_entry(entry: Optional[dict], refs: list[str]) -> bool:
    """The stored live state holds the change as merged and every comment of
    *refs* as fixed: nothing of it can change any more, so it is not
    read again (``review_live``)."""
    if not entry or not isinstance(entry.get("state"), dict):
        return False
    details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
    return entry["state"].get("status") == "merged" and all(
        isinstance(details.get(r), dict) and details[r].get("fixed") is True for r in refs)


def given_up(entry: Optional[dict]) -> bool:
    """The stored live state holds the change as abandoned."""
    return bool(entry) and isinstance(entry.get("state"), dict) and entry["state"].get("status") == "abandoned"


def _fresh(entry: Optional[dict], now: datetime, within_s: float) -> bool:
    """Whether the stored state of the change was read within *within_s* of *now*."""
    if not entry or not isinstance(entry.get("state"), dict):
        return False
    at = _when(entry.get("state_at"))
    return at is not None and (now - at).total_seconds() <= within_s


def _finding(c: dict, detail: Optional[dict], *, by: str, kind: str, state: str, seen: str, merged: bool,
             choice: Choice = Choice(), check: Optional[dict] = None) -> dict:
    """One finding (module docstring); *detail*: the source's comment, None when not read."""
    f = {k: c.get(k) for k in (*_COMMENT_KEYS, "revision", "item")}
    if detail is not None and not (f.get("title") or f.get("body")):
        # the record kept no text for it: the source's
        f.update(_from_source(detail))
    problem = kind == "blocking"
    f = {**f, "by": by, "problem": problem, "state": state, "seen": seen,
         "replies": _replies(detail) if c.get("ref") else [], "choice": choice.choice,
         "check": {k: check.get(k) for k in _CHECK_KEYS} if problem and check else None,
         # only the code after the merge can show it: on an open change the review site says
         "fixed_since": _fixed_since(check, choice) if problem and merged else None}
    return {**f, "fix": _fix(f, merged) if problem else None}


def _findings(record: dict, records: list[dict], entry: dict, status: str, comments: list[dict],
              choices: dict[str, Choice]) -> list[dict]:
    from bot_plugins.review.review import fixed_states, written_refs
    details = entry.get("details") if isinstance(entry.get("details"), dict) else None
    checks = entry.get("checks") if isinstance(entry.get("checks"), dict) else {}
    published = entry.get("published") if isinstance(entry.get("published"), dict) else {}
    states = fixed_states(details, list(details)) if details is not None else None
    merged = status == "merged"

    def seen(ref: Any, recorded: bool) -> str:
        said = published.get(str(ref))
        return "draft" if not ref or said is False else "sent" if said or recorded else "unknown"
    out = []
    for c in comments:
        ref = str(c["ref"]) if c.get("ref") else ""
        detail = (details or {}).get(ref) if ref else None
        kind = _kind(c, detail)
        if kind == "summary":
            continue
        check = checks.get(ref)
        out.append(_finding(c, detail, by="bot", kind=kind, state=_state(c, states), seen=seen(ref, c["published"]),
                            merged=merged, choice=choices.get(str(c.get("item") or ""), Choice()),
                            check=check if isinstance(check, dict) and check.get("verdict") else None))
    known = {str(c["ref"]) for c in comments if c.get("ref")} | set(written_refs(records, str(record.get("key"))))
    known |= {str(x) for r in records if r.get("key") == record.get("key") for x in r.get("left_refs") or ()}
    for rev, read in sorted((entry.get("own") or {}).items(), key=lambda x: -int(x[0])):
        for d in read.get("comments") or ():
            if str(d.get("ref")) in known:
                continue
            known.add(str(d["ref"]))
            own = {"blocking": d.get("blocking") is True, "ref": d["ref"], "revision": int(rev) or None}
            told = d.get("published")
            out.append(_finding(own, d, by="you", kind="blocking" if own["blocking"] else "comment", merged=merged,
                                state="unknown" if d.get("fixed") is None else "fixed" if d["fixed"] else "open",
                                seen="unknown" if told is None else "sent" if told else "draft"))
    return [f for f in out if f["ref"] or f["title"] or f["body"]]


def _row(record: dict, records: list[dict], entry: Optional[dict], *, now: datetime, stale_s: float,
         late_s: Optional[float] = None, you: str = "", bot: Optional[dict] = None,
         comments: Optional[list[dict]] = None, choices: Optional[dict] = None) -> dict:
    """One row (module docstring): *record* the change's newest finished review, or what the
    queue says of one without (no ``outcome``); *entry* what the store holds of it; *you* the
    person's name in its source; *bot*: ``rows``'."""
    entry = entry if isinstance(entry, dict) else {}
    comments = _change_comments(record, records) if comments is None else comments
    choices = _choices(records) if choices is None else choices
    state = entry.get("state") if isinstance(entry.get("state"), dict) else {}
    facts = entry.get("facts") or {}
    status, read = _recorded(record, records), _fresh(entry, now, stale_s)
    # a change does not leave merged, and an old read is no proof of open
    if status != "merged" and state.get("status") in STATUSES and (read or state["status"] != "open"):
        status = state["status"]
    elif not read and status == "unknown" and state.get("status") == "open":
        status = "open"
    stale = status in ("open", "unknown") and not read
    done, newest = bool(record.get("outcome")), _pos(state.get("revision"))
    revision = _pos(record.get("revision")) if done else 0
    gates = entry.get("gates") if isinstance(entry.get("gates"), dict) and entry["gates"].get("revision") == newest \
        and (now - (_when(entry["gates"].get("at")) or now)).total_seconds() <= stale_s else None
    author = str(record.get("author") or facts.get("author") or "")
    own = _same(you, author)
    approved = _approved_you(entry, you)
    current = approved is not None and not approved["older"]
    if not you:
        # who the person is there is not known: as before, anyone's approval settles it
        current = bool(state.get("approved"))
    findings = _findings(record, records, entry, status, comments, choices)
    row = {
        "key": record.get("key"), "change": record.get("change"), "source": record.get("source"),
        "url": record.get("url"), "title": record.get("title") or facts.get("title") or "", "author": author,
        "own": own, "you": you, "revision": revision or None, "newest": max(newest, _pos(record.get("revision"))),
        "reviewed_at": record.get("at"), "updated_at": state.get("updated_at"),
        "what": record.get("what") or "", "summary": record.get("summary") or "",
        "direction": record.get("direction") if isinstance(record.get("direction"), dict) else None,
        "findings": findings, "comments": _summed(findings, status == "open" and entry.get("own_unread") is True), "status": status, "cr": _cr(status, stale, gates),
        "approved_by": state.get("approved_by"), "approved_you": approved,
        "live_at": entry.get("state_at"),
        "read_late": status in ("open", "unknown") and not _fresh(entry, now, stale_s if late_s is None else late_s),
    }
    # known open by a read, now or before; a source without a queue lists what it gave to review
    asks = status == "open" and state.get("status") == "open" and not own and not current \
        and entry.get("queued", True) is not None
    read_it = done and row["newest"] <= revision
    why = None if read_it else _why(str(record.get("key")), records, entry, newest, now, bot or {}, asks)
    row.update(waits=asks and read_it, held={**why, "final": why["code"] in FINAL} if asks and why else None,
               unread=None if done else why)
    known = _fresh({**entry, "state_at": entry.get("version_at", entry.get("state_at"))}, now, stale_s)
    row["advice"] = advice({**row, "version_known": known,
                              "checks_unread": gates is None and entry.get("tells_checks") is True}) if row["waits"] else None
    return row


def needs_live(record: dict, records: list[dict], comments: Optional[list[dict]] = None) -> bool:
    """The reviewed change is kept fresh: it can still change by its records, or it has a
    comment written on the change that no later review saw settled."""
    comments = _change_comments(record, records) if comments is None else comments
    return _recorded(record, records) != "merged" or any(c.get("ref") and not c["settled"] for c in comments)


def items(records: list[dict], kept: Optional[dict] = None, *, now: Optional[datetime] = None) -> dict[str, str]:
    """``{item: its change's ledger key}`` of every problem a choice may be about, over the
    table's widest window (the key is never parsed back from the id: a change key may hold
    ``#``, as GitHub's ``owner/repo#12``)."""
    return {f["item"]: row["key"] for row in rows(records, kept, days=MAX_DAYS, now=now)["rows"]
            for f in row["findings"] if f["problem"] and f["item"]}


def waiting(table: list[dict]) -> list[str]:
    """What waits for the person among the rows of ``rows``, one key each: the changes the Bot
    reviewed that are theirs to approve. A problem merged unfixed is told in the table and counted nowhere."""
    return [f"approve:{r['key']}" for r in table if r["waits"]]


def stops_of(status: Any) -> Optional[dict]:
    """What stops a Bot in *status* (``runner.Status``) from reviewing: ``{"code"}``, with the
    ``sources`` it is about when it is not all of them; None for one that can."""
    code = str(getattr(status, "code", "") or "")
    if code == "offline":
        ill = [s for s in status.params.get("sources") or () if isinstance(s, dict)]
        return {"code": "sign_in" if any(s.get("fix") for s in ill) else "offline",
                "sources": tuple(str(s.get("source") or "") for s in ill)}
    named = {"paused": "paused", "changed": "confirm", "no_model": "no_model", "failed_to_load": "failed_to_load"}
    # (records that cannot be checked right now are, at its next wake)
    return None if code in ("online", "working", "connecting", "records_unchecked") else {"code": named.get(code, "not_started")}


def _of_queue(key: str, entry: dict) -> dict:
    """What stands for the review of a change that has none: the queue's own words of it."""
    q = entry["queued"]
    source, _, change = key.partition(":")
    return {"key": key, "source": source, "change": change, "url": q.get("url"), "title": q.get("title"),
            "author": q.get("author")}


def rows(records: list[dict], kept: Optional[dict] = None, *, days: int = DAYS, now: Optional[datetime] = None,
         stale_s: float = 900.0, late_s: Optional[float] = None, bot: Optional[dict] = None,
         queues: Optional[dict[str, dict]] = None) -> dict:
    """The table (module docstring) from a Bot's ledger *records* and the store *kept*
    (``review_live.load``: ``{key: entry}``), with no read of any source: ``{"days", "rows",
    "read_at", "unread_queue"}``: ``read_at`` when the review site was last read (its queue, the
    source read longest ago; for one without a queue the newest state read of a shown row), None
    when it never was; ``unread_queue`` the ``source`` whose queue could not be read last time,
    so that changes may be missing here, else None (*queues*: ``review_live.queues``).
    *stale_s*: how old a read may be and still be fresh (``review_live.stale_after_s``);
    *late_s*: and not be said to be old (``read_late``; *stale_s* without one); *bot*, for why a
    change was not read (``_why``): ``{"scope": the packages it was given, "every": the sources of
    which it reviews every change and since when (``review_live.every_since``), "since": from when
    its tries count (``runner.tries_since_of``), "stable_after_s", "working", "stops": what stops
    the Bot itself (``stops_of``)}``."""
    now = now or datetime.now(timezone.utc)
    days = max(1, min(MAX_DAYS, int(days)))
    kept = kept or {}
    since = now - timedelta(days=days)
    choices = _choices(records)
    yours = {str(k).partition(":")[0]: e["you"] for k, e in kept.items() if e.get("you")}

    def moved(entry: Optional[dict]) -> Optional[datetime]:
        state = (entry or {}).get("state") or {}
        return _when(state.get("updated_at")) or _when(state.get("changed_at"))

    def lately(record: dict) -> bool:
        return any(at is not None and at >= since for at in (_when(record.get("at")), moved(kept.get(record.get("key")))))
    reviewed = latest(records, now, None)
    known = {r["key"] for r in reviewed}
    unread = [_of_queue(k, e) for k, e in kept.items() if k not in known and isinstance(e.get("queued"), dict)]
    unread.sort(key=lambda r: moved(kept[r["key"]]) or since, reverse=True)
    out = [_row(r, records, kept.get(str(r["key"])), now=now, stale_s=stale_s, late_s=late_s, choices=choices,
                you=yours.get(str(r.get("source")), ""), bot=bot) for r in [*reviewed, *unread] if lately(r)]
    read = [r["live_at"] for r in out if r["live_at"]]
    queues = queues or {}
    listed = [q.get("read_at") for q in queues.values()]
    return {"days": days, "rows": out,
            "read_at": min(listed, key=lambda a: _when(a) or since) if listed and all(listed)
            else max(read, key=lambda a: _when(a) or since) if read else None,
            "unread_queue": next((s for s, q in queues.items() if q.get("error")), None)}
