"""What an input gives a Bot (design §4, §9): the contract an input adapter fulfils.

The runner, reader, research and executor never know which channel a thread came
from. An input kind is declared here (``INPUT_KINDS``, so a definition can be checked
before any adapter is loaded) and its adapter is registered by the code that owns the
channel (``core.inbox.bot_input.install`` registers the Inbox's). With no adapter registered an input has nothing
pending, so a Bot on it stays quiet.

An adapter answers four things:

- ``pending(bot_id, cursor)`` -> ``(threads, cursor)``: the threads with something new
  since *cursor* (the value it returned last time, kept in the Bot's ledger, None the
  first time). The runner saves the new cursor unless the wake failed in its reader or
  research step (then the next wake sees the same threads again); a wake that failed only
  because another input could not be read still saves it;
- ``personal_facts(thread, kinds)`` -> ``[PersonalFact]``: the person's own facts about a
  thread (``org-chart``, ``counterpart-history``), only of the kinds the policy lists;
  each one the executor puts into the research context is recorded in the ledger;
- ``draft_reply(thread, notes)`` -> a short result line: prepare a reply in the app
  (the Inbox: ``core.inbox.drafting.prepare_draft`` with the research notes); it never sends;
- ``close_item(thread)`` -> a short result line: mark the thread's item done in the app.

Two more an adapter may have (the runner looks them up with ``getattr``):

- ``measures(bot_id)`` -> ``{name: number | None}``: the input's own measures, computed by
  product code from the input's own records (the Inbox's: design §8.5). The runner
  records them with the Bot's accepted measure scripts on every wake;
- ``must_handle(limit)`` -> ``[DigestItem]``: what needs the person today on this input,
  ranked, at most *limit*: the Bot's digest (design §8.2 A). The runner merges every
  input's items by ``DigestItem.rank`` before it keeps the digest's first few.

**A structured input** (an adapter with ``STRUCTURED = True``, the calendar's): its
threads are facts only (no messages, nothing anyone wrote but a title kept in
``BotThread.title``). The runner records them and never gives them to the reader,
research or the executor: such an input feeds the digest (``must_handle``) only.

**Accepted inputs**: a wake uses an input only when the person's acceptance lists it
(``accepted_inputs``; ``store.accept`` records the definition's inputs, the Bot page's
"add calendar" adds one). An acceptance recorded before inputs were recorded accepted
``LEGACY_ACCEPTED_INPUTS``. ``bot.yaml`` is a workspace file a session can write, so the
acceptance is what keeps an input the person never accepted out of a wake.

Optional too: ``configured()`` -> whether its sources are set up on this machine (a
machine with the adapter but no sign-in reads nothing: ``readable_kinds``).

A thread carries the input's own facts about it (``BotThread.facts``: who, the thread,
when, the lane, ``needs_reply``), read from the input's records, not from a model. The
runner keeps them next to the reader's facts, and the reader can never turn an input's
``needs_reply`` off. They never travel with a delegated research (core/bots/delegate
sends only the reader's ``FACT_KEYS``).

**The work an input brings** (design docs/design/2026-12-08-bots-review.md §3.1, §8): an
adapter may set ``WORK = "review"`` (absent: ``"reply"``, everything above). ``work_of``
says which. A review input's thread is one revision of one change
(``id = "<source>:<change>@<revision>"``, ``ref = {source, change, revision, packages,
url}``, ``facts = {author, status, files, source, created_at}``, ``created_at`` the change's
creation time as an ISO time when the source gives it, and ``title`` the change's title) and its adapter has, besides
``pending``: ``fetch(thread, into)``, ``post_drafts(thread, comments)`` (a list of
``ReviewComment``), ``publish_drafts(thread, refs)``, ``poll()`` with ``POLL_EVERY_S`` and
optionally ``comment_details(thread, refs, text=True)`` -> ``{ref: {"fixed": bool | None,
"content": str, "location": str | None, "replies": [{"author", "text"}]}}`` (each of the
Bot's comments the source lists: resolved or not, None when the source keeps no state for
it; its text; where it sits, ``TOP`` for the change's top, None when not known; the replies
under it, oldest first, each text at most ``REPLY_MAX`` characters; with ``text=False``
only ``fixed`` is needed, and a source may skip the reads the rest takes),
``change_state(thread)`` -> ``{"status": "open" | "merged" | "abandoned",
"approved": bool}`` and, when the source gives them, ``title``, ``author`` and
``created_at`` (the change now, for the Bots page's table, ``core.bots.review_table``),
``own_drafts(thread)`` (the refs of the
person's unpublished comments there, checked against the Bot's before it publishes),
``package_links(thread)`` (links a comment may keep), ``resolve_comments(thread, refs)`` ->
``{ref: "resolved" | "not done: <why>" | "unknown: <why>"}`` (resolve the Bot's own
comments; the executor gives only refs its ledger says the Bot wrote on that change) and
``followups(bot_id, follow)`` -> ``(threads, stops)`` (for the changes the Bot follows,
``core.bots.review.following``: a follow-up thread per change someone replied on, and
``{key: {"why": "merged" | "abandoned" | "approved", "revision": the revision it was seen
at}}`` for the ones no longer to follow). ``pending``
and ``poll`` may take ``stable_after_s`` (a Bot's review bar: seconds a new revision stays
unchanged before it is pending), passed only when it is not the default. The runner owns a review input's cursor
(``{"<source>:<change>": last reviewed revision}``, kept per change in the ledger's
``review`` records) and never takes the one ``pending`` returns. The ``code_review`` input
is served by one adapter of this module, ``ReviewSources``: each source adapter (the
internal review system's, GitHub's) registers with ``register_review_source(source,
adapter)`` and ``ReviewSources`` fans each call out by ``ref["source"]``.

**Health** (§3.7): ``report_health(kind, source, ok, fix)`` records whether a source could
be read (the poll loop, ``core.bots.triggers``, calls it on every poll; a source whose
login expired raises ``core.inbox.sources.base.SourceAuthError`` there). ``unhealthy()``
lists the sources that could not, each with its fix: Needs You shows one item per source
(``attention_authority._collect_bots``). In memory: a new backend reads each source again
at its first poll.

Public: ``INPUT_KINDS``, ``LEGACY_ACCEPTED_INPUTS``, ``accepted_inputs``, ``Participant``,
``BotMessage``, ``BotThread``, ``PersonalFact``, ``DigestItem``, ``digest_rank``,
``InputAdapter``, ``register``, ``adapter_for``, ``is_structured``, ``readable_kinds``,
``READS_AS_OWNER``, ``INPUT_WORDS``, ``WORK``, ``REPLY``, ``REVIEW``, ``work_of``,
``ReviewComment``, ``ReviewSources``, ``register_review_source``, ``review_sources``,
``pollers``, ``report_health``, ``unhealthy``, ``health``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

#: the input kinds a Bot definition may name
INPUT_KINDS = frozenset({"inbox", "calendar", "code_review"})
#: what an acceptance recorded before acceptances listed their inputs accepted
LEGACY_ACCEPTED_INPUTS = frozenset({"inbox"})


def accepted_inputs(accepted: dict) -> frozenset[str]:
    """The inputs the person accepted (module docstring)."""
    listed = accepted.get("inputs") if isinstance(accepted, dict) else None
    if isinstance(listed, list):
        return frozenset(str(k) for k in listed)
    return LEGACY_ACCEPTED_INPUTS


#: the input kinds read with the person's own identity (their sign-ins, keys on their
#: machine): a Bot on one needs a place that reads it as the person (``personal_channels``,
#: core/bots/runtime). Every kind there is today is one (the calendar is read through the
#: person's Outlook sign-in, a code review with their own login).
READS_AS_OWNER = frozenset({"inbox", "calendar", "code_review"})
#: how the Bot page names an input in a missing need ("Elastic Workers cannot read ...")
INPUT_WORDS = {"inbox": "your Inbox (your Slack and mail, read as you)",
               "calendar": "your calendar (read through your Outlook sign-in)",
               "code_review": "your code reviews (read as you)"}

#: the work an input brings (module docstring)
REPLY = "reply"
REVIEW = "review"
WORK = (REPLY, REVIEW)


def work_of(adapter: Any) -> str:
    """``review`` when *adapter* says so (``WORK = "review"``), else ``reply``."""
    return REVIEW if getattr(adapter, "WORK", REPLY) == REVIEW else REPLY


@dataclass(frozen=True)
class Participant:
    id: str
    name: str = ""
    external: bool = False      # outside the person's organisation
    is_owner: bool = False      # the person themself


@dataclass(frozen=True)
class BotMessage:
    author_id: str
    text: str
    at: datetime
    author_name: str = ""


@dataclass(frozen=True)
class BotThread:
    """One thread an input has something new on. ``public``: anyone can read it (a
    public channel, a public repository): research scope then follows an external
    recipient (design §4). ``audience_external``: the input found someone outside the
    organisation among who the thread's messages went to (a mail's To, Cc or Reply-To),
    or could not tell who they went to; set by the adapter from its own records."""
    id: str
    input: str
    title: str = ""
    messages: tuple[BotMessage, ...] = ()
    participants: tuple[Participant, ...] = ()
    public: bool = False
    ref: dict = field(default_factory=dict)     # the adapter's own handle, opaque here
    facts: dict = field(default_factory=dict)   # the input's own facts (module docstring)
    audience_external: bool = False

    @property
    def external(self) -> bool:
        """Whether research must treat the recipient as external: a public thread, a
        participant outside the organisation, or an outside or unknown recipient
        (``audience_external``)."""
        return self.public or self.audience_external or \
            any(p.external and not p.is_owner for p in self.participants)

    def people(self) -> list[str]:
        return [p.id for p in self.participants if p.id]


@dataclass(frozen=True)
class PersonalFact:
    kind: str       # one of policy.PERSONAL_KINDS
    ref: str        # what it is about, for the ledger (an id, never the text)
    text: str


@dataclass(frozen=True)
class DigestItem:
    """One thing that needs the person today (``must_handle``): the thread id (the same
    id ``pending`` gives it), who, the reason in one line, a due date or '' and the action
    (``reply`` / ``look``). ``must_handle`` returns them in rank order. ``reply_item``:
    the input's item a prepared reply would answer ('' for none), never shown.

    ``rank`` orders items across inputs: ``(priority 0 highest .. 3, 0 dated / 1 not, the
    date or local start as ISO text 'YYYY-MM-DD[THH:MM]', then the input's own
    tie-breakers)``; only the first three are compared between inputs (``digest_rank``).
    An item with ``title`` (an event) is shown as its local time ``at`` and its title
    only: no who, reason, due date or action."""
    thread: str
    who: str
    reason: str
    due: str = ""
    action: str = "reply"
    reply_item: str = ""
    rank: tuple = ()
    at: str = ""
    title: str = ""


#: the rank of an item that has none: after every ranked item
_UNRANKED = (4, 1, "9999-12-31")


def digest_rank(item: DigestItem) -> tuple:
    """The part of *item*'s rank compared across inputs (``DigestItem``)."""
    rank = tuple(item.rank[:3]) if len(item.rank) >= 3 else _UNRANKED
    try:
        return (int(rank[0]), int(rank[1]), str(rank[2]))
    except (TypeError, ValueError):
        return _UNRANKED


class InputAdapter(Protocol):
    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]: ...

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]: ...

    async def draft_reply(self, thread: BotThread, notes: list) -> str: ...

    async def close_item(self, thread: BotThread) -> str: ...


_ADAPTERS: dict[str, InputAdapter] = {}


def register(kind: str, adapter: Optional[InputAdapter]) -> None:
    """Register (or with None, remove) the adapter of an input kind."""
    if kind not in INPUT_KINDS:
        raise ValueError(f"unknown input kind {kind!r}")
    if adapter is None:
        _ADAPTERS.pop(kind, None)
    else:
        _ADAPTERS[kind] = adapter


def adapter_for(kind: str) -> Optional[InputAdapter]:
    return _ADAPTERS.get(kind)


def readable_kinds() -> list[str]:
    """The input kinds this machine reads with its own sign-ins: an adapter is registered
    and, when it says (an optional ``configured()``), it has its sources set up here. What
    a Hive reports in ``admission-state`` (``bot_inputs``) for a Bot's placement. In
    memory only: never a store read, never a network call."""
    out = []
    for kind in sorted(_ADAPTERS):
        configured = getattr(_ADAPTERS[kind], "configured", None)
        try:
            ok = bool(configured()) if callable(configured) else True
        except Exception as exc:  # noqa: BLE001 — an adapter that cannot say reads nothing here
            logger.warning("bots inputs: %s cannot say whether it is set up (%s)", kind, type(exc).__name__)
            ok = False
        if ok:
            out.append(kind)
    return out


def is_structured(adapter: Any) -> bool:
    """Whether *adapter*'s threads are facts only (module docstring)."""
    return getattr(adapter, "STRUCTURED", False) is True


# ── review inputs (design 2026-12-08-bots-review §8) ─────────────────────────

@dataclass(frozen=True)
class ReviewComment:
    """One comment a review writes on a change: on ``file`` (``<package>:<path>``) from
    ``line`` to ``end_line``, or on the whole change when ``file`` is ``""``."""
    body: str
    file: str = ""
    line: int = 0
    end_line: int = 0
    blocking: bool = False


#: the input kind every review source serves
CODE_REVIEW = "code_review"
#: the most characters of one reply a source's ``comment_details`` gives
REPLY_MAX = 600

_REVIEW_SOURCES: dict[str, Any] = {}


def _stop(value: Any) -> dict:
    """A source's stop as ``{"why", "revision"}``: it may say only why (a word) or both."""
    if isinstance(value, dict):
        rev = value.get("revision")
        return {"why": str(value.get("why") or ""),
                "revision": rev if isinstance(rev, int) and not isinstance(rev, bool) and rev > 0 else None}
    return {"why": str(value), "revision": None}


class ReviewSources:
    """The ``code_review`` adapter: every registered review source behind one input
    (module docstring). A call about a thread goes to the source its ``ref["source"]``
    names; a thread of a source that is not registered is refused."""

    WORK = REVIEW

    def _source(self, thread: BotThread) -> Any:
        source = str((thread.ref or {}).get("source") or "")
        adapter = _REVIEW_SOURCES.get(source)
        if adapter is None:
            raise LookupError(f"no review source {source!r} is registered")
        return adapter

    async def pending(self, bot_id: str, cursor: Any, *,
                      stable_after_s: Optional[int] = None) -> tuple[list[BotThread], Any]:
        """Every source's stable revisions newer than *cursor* (the runner's per-change
        dict, given to each source whole: its keys carry the source); *stable_after_s*,
        when given, goes to each source (module docstring). A source whose login
        expired is reported (``report_health``) and skipped, so the Bot does not fail on
        it; any other error is the input's (the wake records it). A source not set up on
        this machine (``source_configured``) is not asked at all, so one source the person
        never set up neither fails the wake nor hides another's changes."""
        from core.inbox.sources.base import SourceAuthError
        threads: list[BotThread] = []
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            if not source_configured(adapter):
                forget_health(CODE_REVIEW, source)
                continue
            try:
                if stable_after_s is None:
                    found, _unchanged = await adapter.pending(bot_id, cursor)
                else:
                    found, _unchanged = await adapter.pending(bot_id, cursor, stable_after_s=stable_after_s)
            except SourceAuthError as exc:
                report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "",
                              why=str(exc))
                continue
            report_health(CODE_REVIEW, source, True)
            threads.extend(t for t in found if str((t.ref or {}).get("source") or "") == source)
        return threads, cursor

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]:
        return []       # a review never takes the person's own facts (§3.3)

    async def draft_reply(self, thread: BotThread, notes: list) -> str:
        return "not done: a review input has no reply"

    async def close_item(self, thread: BotThread) -> str:
        return "not done: a review input has no item to close"

    async def fetch(self, thread: BotThread, into: Any) -> list[str]:
        return list(await self._source(thread).fetch(thread, into))

    async def post_drafts(self, thread: BotThread, comments: list[ReviewComment]) -> list[str]:
        return [str(r) for r in await self._source(thread).post_drafts(thread, comments)]

    async def publish_drafts(self, thread: BotThread, refs: list[str]) -> str:
        return str(await self._source(thread).publish_drafts(thread, refs))

    async def own_drafts(self, thread: BotThread) -> Optional[list[str]]:
        """The person's unpublished comments on the thread's revision, when its source
        lists them (an optional ``own_drafts(thread)``); None when it does not."""
        fn = getattr(self._source(thread), "own_drafts", None)
        return None if not callable(fn) else await fn(thread)

    def can_resolve(self, thread: BotThread) -> bool:
        """Whether the thread's source can resolve comments (a ``resolve_comments``)."""
        return callable(getattr(_REVIEW_SOURCES.get(str((thread.ref or {}).get("source") or "")),
                                "resolve_comments", None))

    async def resolve_comments(self, thread: BotThread, refs: list[str]) -> dict[str, str]:
        """``{ref: result}`` from the thread's source; "not supported" for every ref when the
        source cannot resolve comments."""
        fn = getattr(self._source(thread), "resolve_comments", None)
        if not callable(fn):
            return {str(r): "not supported: this review source cannot resolve comments" for r in refs}
        got = await fn(thread, list(refs))
        return {str(k): str(v) for k, v in dict(got or {}).items()}

    async def followups(self, bot_id: str, follow: dict) -> tuple[list[BotThread], dict[str, dict]]:
        """Each source's follow-up threads and stops for the changes in *follow* (keys
        ``<source>:<change>``, ``core.bots.review.following``) that are its own; a source
        without ``followups`` follows nothing. A source whose login expired is reported and
        skipped, as in ``pending``. Each stop is ``{"why", "revision"}`` (the revision the
        source saw it at, or None)."""
        from core.inbox.sources.base import SourceAuthError
        threads: list[BotThread] = []
        stops: dict[str, dict] = {}
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            mine = {k: v for k, v in (follow or {}).items()
                    if isinstance(v, dict) and v.get("source") == source}
            fn = getattr(adapter, "followups", None)
            if not mine or not callable(fn) or not source_configured(adapter):
                continue
            try:
                found, stopped = await fn(bot_id, mine)
            except SourceAuthError as exc:
                report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            threads.extend(t for t in found if str((t.ref or {}).get("source") or "") == source)
            for key, why in (stopped or {}).items():
                if key in mine:
                    stops[key] = _stop(why)
        return threads, stops

    async def comment_details(self, thread: BotThread, refs: list[str], *, text: bool = True) -> dict:
        """The thread's source's ``comment_details`` (module docstring) for *refs*; ``{}``
        when the source has none. *text* False: only ``fixed`` is read."""
        fn = getattr(self._source(thread), "comment_details", None)
        if not callable(fn):
            return {}
        return dict(await fn(thread, refs, text=text))

    async def change_state(self, thread: BotThread) -> Optional[dict]:
        """The change's state now from the thread's source (an optional
        ``change_state(thread)``); None when the source cannot say."""
        fn = getattr(self._source(thread), "change_state", None)
        return None if not callable(fn) else dict(await fn(thread))

    def package_links(self, thread: BotThread) -> list[str]:
        """The links of the change's own packages a comment may keep (an optional
        ``package_links(thread)`` of its source; none when it has none)."""
        fn = getattr(_REVIEW_SOURCES.get(str((thread.ref or {}).get("source") or "")),
                     "package_links", None)
        try:
            return [str(u) for u in fn(thread)] if callable(fn) else []
        except Exception:  # noqa: BLE001 — no package link is kept then
            logger.warning("bots inputs: package links of %s unreadable", thread.id, exc_info=True)
            return []

    def configured(self) -> bool:
        for source, adapter in _REVIEW_SOURCES.items():
            fn = getattr(adapter, "configured", None)
            try:
                if not callable(fn) or fn():
                    return True
            except Exception:  # noqa: BLE001 — that source reads nothing here
                logger.warning("bots inputs: review source %s cannot say whether it is set up", source)
        return False

    async def measures(self, bot_id: str) -> dict:
        """The review measures (design §3.8, ``core.bots.review.measures``)."""
        from core.bots import review
        return await review.input_measures(bot_id)


#: the one ``code_review`` adapter (module docstring)
REVIEW_SOURCES = ReviewSources()


def register_review_source(source: str, adapter: Any) -> None:
    """Register (or with None, remove) the review source *source* (``crux``,
    ``github``, ...): ``code_review`` is served by ``ReviewSources`` while any is."""
    if not isinstance(source, str) or not source or ":" in source or "@" in source:
        raise ValueError(f"not a review source name: {source!r}")
    if adapter is None:
        _REVIEW_SOURCES.pop(source, None)
    else:
        _REVIEW_SOURCES[source] = adapter
    register(CODE_REVIEW, REVIEW_SOURCES if _REVIEW_SOURCES else None)


def review_sources() -> dict[str, Any]:
    return dict(_REVIEW_SOURCES)


def pollers() -> list[tuple[str, str, Any]]:
    """``(kind, source, adapter)`` for every adapter that polls (``POLL_EVERY_S``): each
    review source on its own, and any other input's adapter (source ``""``)."""
    out = []
    for kind in sorted(_ADAPTERS):
        adapter = _ADAPTERS[kind]
        if adapter is REVIEW_SOURCES:
            out += [(kind, s, a) for s, a in sorted(_REVIEW_SOURCES.items())
                    if getattr(a, "POLL_EVERY_S", None)]
        elif getattr(adapter, "POLL_EVERY_S", None):
            out.append((kind, "", adapter))
    return out


_HEALTH: dict[tuple[str, str], dict] = {}


def report_health(kind: str, source: str, ok: bool, fix: str = "", *, why: str = "") -> None:
    """Whether *source* of input *kind* could be read just now, and when it could not,
    what the person does about it (*fix*, e.g. ``run mwinit -f``) and why (*why*)."""
    from datetime import timezone
    entry = {"kind": str(kind), "source": str(source), "ok": bool(ok),
             "fix": " ".join(str(fix or "").split())[:200],
             "why": " ".join(str(why or "").split())[:200],
             "at": datetime.now(timezone.utc).isoformat()}
    _HEALTH[(str(kind), str(source))] = entry


def forget_health(kind: str, source: str) -> None:
    """Drop *source*'s health report: it is no longer read (no Bot reads its input, or it
    is not set up here), so an old failure must not stay as a Needs You item."""
    _HEALTH.pop((str(kind), str(source)), None)


def source_configured(adapter: Any) -> bool:
    """Whether *adapter* says it is set up on this machine (an optional ``configured()``,
    in memory only); one without ``configured()`` counts as set up, one whose
    ``configured()`` raises as not set up. A source not set up is never read: not polled
    (``core.bots.triggers.poll_inputs``) and not asked for its pending threads
    (``ReviewSources.pending``)."""
    configured = getattr(adapter, "configured", None)
    if not callable(configured):
        return True
    try:
        return bool(configured())
    except Exception as exc:  # noqa: BLE001 — an adapter that cannot say reads nothing here
        logger.warning("bots inputs: %s cannot say whether it is set up (%s)",
                       type(adapter).__name__, type(exc).__name__)
        return False


def health() -> list[dict]:
    """Every source's last health report, by kind and source. Read from one copy of the
    reports: a page reads them from a pool thread while the loop adds and drops them."""
    reports = dict(_HEALTH)
    return [dict(reports[k]) for k in sorted(reports)]


def is_registered(kind: str, source: str, adapter: Any) -> bool:
    """Whether *adapter* still serves *kind* (and, for a review source, *source*): a poll
    that ends after its adapter was replaced (``crux.set_alias`` re-registers it) reports
    nothing, so an old alias's failure never comes back over the new one's health."""
    if source:
        return _REVIEW_SOURCES.get(source) is adapter
    return _ADAPTERS.get(kind) is adapter


def unhealthy() -> list[dict]:
    """The sources whose last report says they could not be read."""
    return [h for h in health() if not h["ok"]]
