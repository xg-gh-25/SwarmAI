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
A row's ``title``, ``author`` and ``created_at`` are the record's, else the live read's.

**A finding** carries its ``kind``: ``summary`` (the Bot's review-level comment: the
record's ``top_ref``; for a record without one, a ref not in ``blocking_refs`` whose comment
the source places at the top of the change, location ``TOP``, and when it was not read, the
record's first ref, as the drafts start with it), ``blocking`` (a blocking comment) or
``comment`` (any other); a summary is never blocking. A row has one summary per revision
the Bot reviewed and wrote on (each review starts with its own). Its ``replies``
(``[{"author", "text"}]``, oldest first) are the source's, ``null`` when not read, ``[]``
for a comment not written on the change. When the record kept no text for it (a record
written before ``comments`` was kept), its ``title`` / ``body`` / ``file`` / ``line`` /
``end_line`` come from the source's comment (``_from_source``: the first line of its text,
without ``**`` and a leading ``[blocking] `` or ``Blocking: ``, as the title, the rest as
the body; its location ``[v<n>:]<package>:<path>::<line>::<end>:`` as the file and lines).

**Live** (``read_live``, ``core.bots.review_live``): the change's state now (the source's
``change_state``: open, merged, abandoned or unknown, who approved it, its current
revision, and its title, author and creation time) and each of the Bot's comments there (``comment_details``: fixed
or not, its text, place and replies, asked once per revision the comments were written on,
as a source may list one revision's comments), read through ``inputs.REVIEW_SOURCES``, so
only each source's own allowed read calls are made. It is never read when the page opens:
the Bot runtime keeps it fresh in the background and stores it per Bot
(``review_live``), and ``rows`` answers from the records plus that store only, with no
network call. Only a row that can still change or whose comments need the source is kept
live (``needs_live``): its change is not merged by its records (one given up on can be
opened again), or it has a
comment written on the change (a ref). Any other row (merged, no comment of
the Bot there) is final as recorded: ``live: true``, never stale. A live row says when its
change's state was read (``live_at``); one never read, or read longer ago than
``stale_s``, is ``stale`` (``live: false``), and its status is the one recorded (a later
``follow`` stop of the change, merged, abandoned or approved, wins over the review's own),
or a merged, abandoned or unknown one the store read earlier (a change the store holds as
merged with every comment fixed, ``settled_entry``, is never stale: nothing of it can
change; an abandoned one is read seldom and goes stale that much later,
``GIVEN_UP_EVERY_S``); ``read_late``: its last read is older than ``late_s``, so the page says when it was;
``live_error`` says why (the last read failed,
or it was not read yet). Comments read are shown even when the change's state could not
be (its two reads are apart); a comment with no stored state is ``unknown``.

**A status is never guessed**: a word a source does not know, or no word at all, is
``unknown``: never open, never offered for approval, never waiting.

**A newer revision** (``newer_revision``: the change's current one when it is above the one
this row's review is about) takes the offer to approve away: the review does not speak of
it. The Bot reviews it by its own rule (``core.bots.review``), and that review is the row
then.

**Approval is offered** (``can_approve``) only for a row whose advice is ``approve``, whose
change is open and not approved, with no newer revision, and whose state is fresh: a stale
row is never offered.

**After the merge** (``core.bots.review_after_merge``): a blocking comment still open on a
merged change carries the Bot's last ``check`` of the code as it is now (``{verdict, at,
looked_at, why, by}``, None before one). It counts as fixed (``fixed_since``) when the check
says ``gone`` (``bot``) or the person said so (``person``); their ``not_fixed`` puts it back
until a later check says gone again. Nothing is resolved on the review site.

**What a row is** (``_classify``) is decided here and nowhere else: the page, the overview,
the number beside the Bot and the nav count only read it. ``group`` of a row: ``approve``
(offered for approval), ``unfixed`` (merged with a comment that waits), ``reviewing`` (open or
unknown, with ``why`` it is not offered: ``unknown``, ``newer``, ``wait``, ``dont_approve``,
``approved`` or ``stale``), ``cancelled`` (abandoned) or ``done``. ``group`` of a finding:
``unfixed`` (a blocking comment on a merged change, not fixed, no choice made: it waits),
``fixed``, ``for_you`` (kept for the person, no choice made; none on a cancelled change) or
None. ``silent``: the review had nothing to say (never of a cancelled change). ``waiting`` is the rows ``approve`` and the
findings ``unfixed``.

**What changed** (``changes``, oldest first, by when it was seen): what the stored reads saw
change since the review (``review_live``: ``merged``, ``cancelled``, ``approved``,
``revision``) and the problems found ``fixed`` after the merge (``title``: which), each
``{what, at, seen, by, revision}``: ``at`` when it happened, ``seen`` when the store held it.

**The person's choices** (``review_choice`` ledger records, ``executor.record_review_choice``):
every comment and every item kept for the person has an ``item`` id, assigned from what
the records hold, never from its text (a written comment: ``<key>#<ref>``; a comment
kept with no ref: ``<key>@<revision>#c<n>``, its place among the kept ones of the review of that revision; a
for-you item: ``<key>@<revision>#y<n>``, its place in the record's ``for_you``, which a
ledger line never changes), and ``choice``: the newest choice recorded for it
(``CHOICES``: ``no_follow``, ``todo``, ``handed`` (a chat was started to follow it up),
``ignore``, ``sent``, ``fixed`` and ``not_fixed`` (After the merge)) or None.

**A comment's state**: ``fixed`` (the source says so), ``open`` (the source says not
fixed: published, or a draft the person has still to publish; the record's own published
flag is not read again, as the person may publish later), ``kept`` (not written on the
change: the policy kept it for the person, or it was not written) or ``unknown`` (no live
state for it: the read failed, or the source keeps none, as for a GitHub comment moved
into the review's body).

**The advice** (``advice``), by rule from the row's facts, never by a model, first match:

1. a blocking comment not ``fixed`` and the change merged: ``fix_after_merge``;
2. the change abandoned, or its status unknown: ``none``;
3. a blocking comment not ``fixed`` (the change open): ``wait``;
4. ``direction.fit`` ``conflict`` or ``duplicate``: ``dont_approve``;
5. the change open: ``approve``;
6. otherwise (merged, nothing open that blocks): ``none``.

A blocking comment counts as open in every state but ``fixed`` (on a merged change also when
it is fixed since): the advice never says
approve while a blocking finding may still stand. ``NEED_YOU`` are the advices of rows that
need the person (the page's first group).

**Counts** (``counts``): ``reviewed`` (rows), ``need_you`` (rows by advice), ``approve`` /
``reviewing`` / ``cancelled`` / ``done`` (rows by group), ``unfixed`` (findings that wait),
``blocking`` (blocking findings over all rows), ``blocking_open`` (the rows' own: not
``fixed``, nor fixed since), ``for_you`` (for-you items over all rows), ``summaries`` (summary findings) and
``silent`` (rows with no finding and nothing for the person), ``fixed`` (findings of that
group) and ``wakes`` (the Bot's wakes in the window).

Public: ``rows``, ``items``, ``advice``, ``latest``, ``read_live``, ``needs_live``, ``settled_entry``,
``ADVICES``, ``NEED_YOU``, ``STATES``, ``KINDS``, ``CHOICES``, ``DAYS``, ``MAX_DAYS``.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple, Optional

logger = logging.getLogger(__name__)

ADVICES = ("fix_after_merge", "wait", "dont_approve", "approve", "none")
NEED_YOU = frozenset({"fix_after_merge", "wait", "dont_approve"})
STATES = ("open", "fixed", "kept", "unknown")
KINDS = ("summary", "blocking", "comment")
STATUSES = ("open", "merged", "abandoned", "unknown")
#: an abandoned change is read this seldom, to see whether it was opened again
GIVEN_UP_EVERY_S = 3600.0
DAYS = 7
MAX_DAYS = 30
#: what the person chose about a comment or a kept item (module docstring, choices)
CHOICES = ("no_follow", "todo", "handed", "ignore", "sent", "fixed", "not_fixed")
#: what the record keeps of a finding the person only heard of
_FOR_YOU_KEYS = ("severity", "confidence", "title", "file", "line", "end_line", "body")
_COMMENT_KEYS = ("severity", "title", "file", "line", "end_line", "body", "blocking", "ref")

#: what a row gives of a check of the code after the merge (``core.bots.review_after_merge``)
_CHECK_KEYS = ("verdict", "at", "looked_at", "told_at", "why", "by")

#: the change's facts a live read may give a row that lacks them
_FACT_KEYS = ("title", "author", "created_at")
#: a source's comment location: ``[v<n>:]<package>:<path>::<line>::<end>:``
_LOCATION = re.compile(r"^(?:v\d+:)?(?P<file>[^:]+:.+?)::(?P<line>\d+)(?:::(?P<end>\d+))?:?$")
_TITLE_MARK = re.compile(r"^(?:\[blocking\]\s*|blocking:\s*)", re.I)


def advice(status: str, blocking_open: int, fit: Optional[str]) -> str:
    """The advice of a row (module docstring): *status* the change's (``STATUSES``),
    *blocking_open* how many of the Bot's blocking comments are not fixed,
    *fit* the review's ``direction.fit`` (None when it gave none)."""
    if blocking_open > 0 and status == "merged":
        return "fix_after_merge"
    if status in ("abandoned", "unknown"):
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
        listed = [{**{k: c.get(k) for k in _COMMENT_KEYS}, "top": False}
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
    """The Bot's comments on *record*'s change (module docstring, Rows): every ref a
    finished review of it wrote, newest revision first, but the ``settled`` ones, then the
    comments every finished review of it kept for the person (not written on the change),
    newest revision first; each with its ``revision``, the ``ref_of``
    (the thread ref of the review that wrote it, for its live read) and its ``item`` id
    (module docstring, choices)."""
    from core.bots.review import record_ref
    key = record.get("key")
    by_ref: dict[str, dict] = {}
    settled: set[str] = set()
    kept_by_rev: dict[Any, list[dict]] = {}
    for r in records:
        if r.get("kind") != "review" or r.get("key") != key:
            continue
        settled.update(str(x) for x in r.get("settled") or ())
        if r.get("stage") != "done" or r.get("outcome") != "done" or _pos(r.get("follow")):
            continue
        rev = r.get("revision")
        kept_here = []
        for c in _comments(r):
            if c.get("ref"):
                by_ref[str(c["ref"])] = {**c, "revision": rev, "ref_of": record_ref(r),
                                         "item": f"{key}#{c['ref']}"}
            else:
                kept_here.append(c)
        # one finished review per revision: a later line of the same revision replaces it
        kept_by_rev[rev] = [{**c, "revision": rev, "ref_of": None, "item": f"{key}@{rev}#c{n}"}
                            for n, c in enumerate(kept_here)]
    written = sorted((c for ref, c in by_ref.items() if ref not in settled),
                     key=lambda c: -_pos(c.get("revision")))
    kept = [c for rev in sorted(kept_by_rev, key=lambda v: -_pos(v)) for c in kept_by_rev[rev]]
    return written + kept


def _state(comment: dict, states: Optional[dict]) -> str:
    """A comment's state (module docstring); *states*: ``{ref: fixed}`` from the source,
    None when it could not be read."""
    ref = comment.get("ref")
    if not ref:
        return "kept"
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
    from core.bots.inputs import REPLY_MAX
    got = detail.get("replies")
    return [{"author": str(r.get("author") or ""), "text": str(r.get("text") or "")[:REPLY_MAX]}
            for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def _recorded(record: dict, records: list[dict]) -> tuple[str, bool]:
    """The change's status and approval as the records last saw them: a ``follow`` stop at
    or after the reviewed revision, else the review's own status."""
    status = record.get("status") if record.get("status") in STATUSES else "unknown"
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


async def read_live(record: dict, groups: list[tuple[dict, list[str]]]) -> dict:
    """``{"state": {status, approved, approved_by, revision, changed_at} | None, "facts": {title, author, created_at},
    "details": {ref: the source's comment} | None, "whole": every comment group read,
    "error"}`` from the record's source (module docstring, Live); never raises but for a
    cancellation. A source that is not registered, or says it is not set up here, is not
    called."""
    from core.bots.inputs import REVIEW_SOURCES, BotThread, is_configured, review_sources, unknown_status
    from core.bots.review import record_ref
    from core.inbox.sources.base import SourceAuthError
    thread = BotThread(id=str(record.get("thread") or ""), input="code_review", ref=record_ref(record))
    out: dict = {"state": None, "facts": {}, "details": None, "whole": False, "error": ""}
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
                out["state"]["approved"] = got["approved"] is True
            if isinstance(got.get("approved_by"), list) and got["approved_by"]:
                out["state"]["approved_by"] = [str(a) for a in got["approved_by"]]
            if _pos(got.get("revision")):
                out["state"]["revision"] = got["revision"]
            if _when(got.get("changed_at")):
                out["state"]["changed_at"] = got["changed_at"]
            out["facts"] = {k: got[k] for k in _FACT_KEYS if isinstance(got.get(k), str) and got[k]}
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


def _shown(entry: dict) -> bool:
    return any(entry.get(k) for k in ("ref", "title", "body"))


def _classify(row: dict) -> None:
    """Set the groups of *row*, its findings and its for-you items (module docstring, What
    a row is)."""
    merged, gone = row["status"] == "merged", row["status"] == "abandoned"
    for f in row["findings"]:
        f["group"] = None
        if f["kind"] == "summary" or not _shown(f):
            continue
        undecided = f["choice"] in (None, "not_fixed")
        if f["state"] == "fixed" or f["fixed_since"]:
            f["group"] = "fixed"
        elif f["state"] == "kept":
            f["group"] = "for_you" if undecided and not gone else None
        elif merged and f["kind"] == "blocking" and undecided:
            f["group"] = "unfixed"
    for f in row["for_you"]:
        f["group"] = None if f["choice"] or gone else "for_you"
    row["silent"] = not gone and not row["for_you"] and not any(_shown(f) for f in row["findings"])
    row["why"] = None
    if row["can_approve"]:
        row["group"] = "approve"
    elif gone:
        row["group"] = "cancelled"
    elif merged:
        row["group"] = "unfixed" if any(f["group"] == "unfixed" for f in row["findings"]) else "done"
    else:
        row["group"] = "reviewing"
        row["why"] = "unknown" if row["status"] == "unknown" else "newer" if row["newer_revision"] \
            else row["advice"] if row["advice"] in ("wait", "dont_approve") \
            else "approved" if row["approved"] else "stale"


def _changes(entry: Optional[dict], findings: list[dict], revision: int) -> list[dict]:
    """What changed on the row (module docstring, What changed) whose review is of
    *revision*: a newer one that was reviewed since is no news."""
    keys = ("what", "at", "seen", "by", "revision")
    out = [{k: e.get(k) for k in keys} for e in (entry or {}).get("changes") or []
           if isinstance(e, dict) and (e.get("what") != "revision" or _pos(e.get("revision")) > revision)]
    for f in findings:
        if f["fixed_since"] == "bot":
            check = f["check"]
            out.append({"what": "fixed", "at": check["at"], "seen": check["told_at"] or check["at"], "revision": None,
                        "by": [c["change"] for c in check["by"] or []], "title": f["title"]})
    return sorted(out, key=lambda e: str(e["seen"] or ""))


def settled_entry(entry: Optional[dict], refs: list[str]) -> bool:
    """The stored live state holds the change as merged and every comment of
    *refs* as fixed: nothing of it can change any more, so it is never stale and is not
    read again (``review_live``)."""
    if not entry or not isinstance(entry.get("state"), dict):
        return False
    details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
    return entry["state"].get("status") == "merged" and all(
        isinstance(details.get(r), dict) and details[r].get("fixed") is True for r in refs)


def given_up(entry: Optional[dict]) -> bool:
    """The stored live state holds the change as abandoned."""
    return bool(entry) and isinstance(entry.get("state"), dict) and entry["state"].get("status") == "abandoned"


def _fresh(entry: Optional[dict], now: datetime, stale_s: float) -> bool:
    """Whether the stored state of the change was read within *stale_s* of *now* (*stale_s*
    later still for an abandoned one, ``GIVEN_UP_EVERY_S``)."""
    if not entry or not isinstance(entry.get("state"), dict):
        return False
    at = _when(entry.get("state_at"))
    return at is not None and (now - at).total_seconds() <= stale_s + (GIVEN_UP_EVERY_S if given_up(entry) else 0)


def _row(record: dict, records: list[dict], entry: Optional[dict], *, live: bool,
         now: datetime, stale_s: float, late_s: Optional[float] = None,
         comments: Optional[list[dict]] = None, choices: Optional[dict] = None) -> dict:
    """One row (module docstring): *entry* the stored live state of its change
    (``review_live``), None when it has none; *live*: the row is kept live
    (``needs_live``), else it is final as recorded."""
    from core.bots.review import fixed_states
    comments = _change_comments(record, records) if comments is None else comments
    choices = _choices(records) if choices is None else choices
    entry = entry if live and isinstance(entry, dict) else None
    details = entry.get("details") if entry and isinstance(entry.get("details"), dict) else None
    checks = entry.get("checks") if entry and isinstance(entry.get("checks"), dict) else {}
    states = fixed_states(details, list(details)) if details is not None else None
    findings = []
    for c in comments:
        ref = c.get("ref")
        detail = details.get(str(ref)) if ref and details is not None else None
        f = {k: c.get(k) for k in (*_COMMENT_KEYS, "revision", "item")}
        if detail is not None and not (f.get("title") or f.get("body")):
            # the record kept no text for it: the source's
            f.update(_from_source(detail))
        kind = _kind(c, detail)
        if kind == "summary":
            f["blocking"] = False
        choice = choices.get(str(c.get("item") or ""), Choice())
        check = checks.get(str(ref)) if ref and kind == "blocking" else None
        check = check if isinstance(check, dict) and check.get("verdict") else None
        findings.append({**f, "state": _state(c, states), "kind": kind,
                         "replies": _replies(detail) if ref else [], "choice": choice.choice,
                         "check": {k: check.get(k) for k in _CHECK_KEYS} if check else None,
                         "fixed_since": _fixed_since(check, choice) if kind == "blocking" else None})
    status, approved = _recorded(record, records)
    facts = (entry or {}).get("facts") or {}
    settled = settled_entry(entry, [str(c["ref"]) for c in comments if c.get("ref")])
    fresh = settled or _fresh(entry, now, stale_s)
    stale = live and not fresh
    late = live and not settled and not _fresh(entry, now, stale_s if late_s is None else late_s)
    error, newer = "", None
    state = (entry or {}).get("state") if isinstance((entry or {}).get("state"), dict) else {}
    if live:
        # a change does not leave merged
        if status != "merged" and state.get("status") in STATUSES:
            if fresh:
                status, approved = state["status"], state.get("approved") is True
            elif state["status"] != "open":
                # an old read is no proof of open, but still says what it saw
                status = state["status"]
        if status in ("open", "unknown") and _pos(state.get("revision")) > _pos(record.get("revision")):
            newer = state["revision"]
        error = str((entry or {}).get("error") or "")
        if not error and stale:
            error = "the state of this change was not read yet" if not state \
                else "the state of this change was not read lately"
    if status != "merged":
        # only the code after the merge can show it: on an open change the review site says
        for f in findings:
            f["fixed_since"] = None
    blocking_open = sum(1 for f in findings if f.get("blocking") and f["state"] != "fixed" and not f["fixed_since"])
    direction = record.get("direction") if isinstance(record.get("direction"), dict) else None
    decisions = record.get("decisions") if isinstance(record.get("decisions"), list) else []
    key, rev = record.get("key"), record.get("revision")
    for_you = []
    for n, f in enumerate(record.get("for_you") or []):
        if isinstance(f, dict):
            item = f"{key}@{rev}#y{n}"
            for_you.append({**{k: f.get(k) for k in _FOR_YOU_KEYS}, "item": item,
                            "choice": choices.get(item, Choice()).choice})
    row_advice = advice(status, blocking_open, (direction or {}).get("fit"))
    row = {
        "key": key, "change": record.get("change"), "source": record.get("source"), "url": record.get("url"),
        "revision": rev,
        "created_at": record.get("created_at") or facts.get("created_at"),
        "reviewed_at": record.get("at"), "title": record.get("title") or facts.get("title") or "",
        "packages": [str(p) for p in record.get("packages") or []],
        "author": record.get("author") or facts.get("author") or "", "what": record.get("what") or "",
        "decisions": [str(d) for d in decisions], "direction": direction,
        "summary": record.get("summary") or "", "view": record.get("view"),
        "findings": findings, "for_you": for_you,
        "blocking_open": blocking_open, "status": status, "approved": approved,
        "approved_by": list(state.get("approved_by") or []) if approved else [],
        "newer_revision": newer, "read_late": late, "changes": _changes(entry, findings, _pos(rev)),
        "live": not stale, "stale": stale, "live_error": error,
        "live_at": (entry or {}).get("state_at") if live else None,
        "advice": row_advice,
        "can_approve": row_advice == "approve" and status == "open" and not approved and not stale
        and newer is None,
    }
    _classify(row)
    return row


def needs_live(record: dict, records: list[dict], comments: Optional[list[dict]] = None) -> bool:
    """The row is kept live (module docstring, Live): its change can still change by its
    records, or it has a comment written on the change."""
    comments = _change_comments(record, records) if comments is None else comments
    return _recorded(record, records)[0] != "merged" or any(c.get("ref") for c in comments)


def items(records: list[dict], kept: Optional[dict] = None, *,
          now: Optional[datetime] = None) -> dict[str, dict]:
    """``{item: {"kind", "key"}}`` of every comment and kept item the table shows over its
    widest window (``MAX_DAYS``), classified exactly as the table classifies it with the
    stored live state *kept* (``review_live.load``): ``blocking``, ``summary`` or
    ``comment`` for a comment written on the change, ``kept`` for one not written there,
    ``for_you`` for an item kept for the person; ``key`` its change's ledger key (never
    parsed back from the id: a change key may hold ``#`` or ``@``, as GitHub's
    ``owner/repo#12``). A choice is recorded only for an item listed here."""
    out: dict[str, dict] = {}
    for row in rows(records, kept, days=MAX_DAYS, now=now)["rows"]:
        key = row["key"]
        for f in row["findings"]:
            if f.get("item"):
                out[str(f["item"])] = {"kind": f["kind"] if f.get("ref") else "kept", "key": key}
        for f in row["for_you"]:
            out[str(f["item"])] = {"kind": "for_you", "key": key}
    return out


def waiting(table: list[dict]) -> list[str]:
    """What waits for the person among the rows of ``rows``, one key each: a change they can
    approve now, and each blocking comment that stands on a merged change (module
    docstring, What a row is). A finding only shown to them is not something to do, so it
    has none."""
    return [f"approve:{r['key']}" for r in table if r["group"] == "approve"] \
        + [f"unfixed:{f['item']}" for r in table for f in r["findings"] if f["group"] == "unfixed"]


def rows(records: list[dict], kept: Optional[dict] = None, *, days: int = DAYS,
         now: Optional[datetime] = None, stale_s: float = 900.0, late_s: Optional[float] = None) -> dict:
    """The table (module docstring) from a Bot's ledger *records* and the stored live
    state of its changes *kept* (``review_live.load``: ``{key: entry}``), with no read of
    any source: ``{"days", "rows", "counts", "read_at"}`` (module docstring, Counts;
    ``read_at`` the newest state read of a shown row, None when none was). *stale_s*: how
    old a read may be and still be fresh (``review_live.stale_after_s``); *late_s*: and not
    be said to be old (``read_late``; ``review_live.late_after_s``; *stale_s* without one)."""
    now = now or datetime.now(timezone.utc)
    days = max(1, min(MAX_DAYS, int(days)))
    kept = kept or {}
    chosen = latest(records, now, days)
    choices = _choices(records)
    out = []
    for record in chosen:
        comments = _change_comments(record, records)
        out.append(_row(record, records, kept.get(str(record.get("key"))),
                        live=needs_live(record, records, comments), now=now, stale_s=stale_s,
                        late_s=late_s, comments=comments, choices=choices))
    findings = [f for r in out for f in r["findings"]]
    since = now - timedelta(days=days)
    wakes = sum(1 for r in records if r.get("kind") == "wake" and (_when(r.get("at")) or since) > since)
    counts = {"reviewed": len(out), "need_you": sum(1 for r in out if r["advice"] in NEED_YOU),
              **{g: sum(1 for r in out if r["group"] == g) for g in ("approve", "reviewing", "cancelled", "done")},
              "unfixed": sum(1 for f in findings if f["group"] == "unfixed"),
              "blocking": sum(1 for f in findings if f["kind"] == "blocking"),
              "blocking_open": sum(r["blocking_open"] for r in out),
              "for_you": sum(len(r["for_you"]) for r in out),
              "summaries": sum(1 for f in findings if f["kind"] == "summary"),
              "silent": sum(1 for r in out if r["silent"]),
              "fixed": sum(1 for f in findings if f["group"] == "fixed"),
              "wakes": wakes}
    read = [r["live_at"] for r in out if r["live_at"]]
    return {"days": days, "rows": out, "counts": counts,
            "read_at": max(read, key=lambda a: _when(a) or since) if read else None}
