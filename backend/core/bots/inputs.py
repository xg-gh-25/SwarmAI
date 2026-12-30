"""What an input gives a Bot (design §4, §9; docs/design/2026-12-14-bots-restart-reconcile.md R1): the
contract an input adapter fulfils.

The runner, reader, research and executor never know which channel a thread came
from. An input kind is declared here (``INPUT_KINDS``, so a definition can be checked
before any adapter is loaded) and
its adapter is registered by the code that owns the channel
(``core.inbox.bot_input.install`` registers the Inbox's). With no adapter registered an
input has nothing pending, so a Bot on it stays quiet.

**One runtime for every Bot** (``core.bots.triggers``): it brings each input online,
asks it how much work is outstanding for each Bot, and wakes a Bot that has some. A new
kind of input implements only the contract below and gets online-first, restart resume,
the status model and the default goal without code of its own:

- ``connect()``: start its server or client and read who it is signed in as (one read):
  the runtime calls it at every backend start and again before it calls an unhealthy
  input healthy. It raises when the input cannot be read
  (``core.inbox.sources.base.SourceAuthError`` with its ``fix`` for a sign-in the person
  must renew); returning is healthy;
- ``outstanding(bot_id, cursor)`` -> int: how many items are past this Bot's *cursor*, read
  from the source's own list only (ids and versions: no content, no model call, cheap).
  It is the wake decision: any input with ``outstanding > 0`` wakes the Bot;
- ``pending(bot_id, cursor)`` -> ``(threads, cursor)``: those items with their content, the
  wake's own work: the threads with something new since *cursor* (the value it returned
  last time, kept in the Bot's ledger, None the first time). The runner saves the new
  cursor unless the wake failed in its reader or research step (then the next wake sees
  the same threads again); a wake that failed only because another input could not be
  read still saves it.

**The cursor is the Bot's**, kept in its ledger and moved only after an item was handled:
no adapter keeps its own record of what it already woke a Bot for, so a wake that failed,
was skipped or was killed leaves its work outstanding and the next check wakes the Bot
again. ``cursor_for(kind, adapter, view)`` reads it from a ``BotView`` (the Bot's ledger
records and summary): the newest saved cursor of that input, or what an adapter's
optional ``cursor_of(view)`` builds from the same records (a review input's per-change
cursor, ``ReviewSources.cursor_of``). The runner and the runtime both read it there, so
what a wake takes up and what wakes the Bot are one answer.

How often the runtime asks: ``POLL_EVERY_S`` of the adapter when it has one, else
``CHECK_EVERY_S``; the code that stores an input's new items may ask for a check at once
(``triggers.check_now``), a hint that is never the record.

An adapter also answers:

- ``personal_facts(thread, kinds)`` -> ``[PersonalFact]``: the person's own facts about a
  thread, of the *kinds* asked (``PERSONAL_KINDS``: ``org-chart``, ``counterpart-history``;
  the Inbox gives the second); each one the executor puts into the research context is
  recorded in the ledger;
- ``draft_reply(thread, notes)`` -> a short result line: prepare a reply in the app
  (the Inbox: ``core.inbox.drafting.prepare_draft`` with the research notes); it never sends;
- ``close_item(thread)`` -> a short result line: mark the thread's item done in the app.

Two more an adapter may have (the runner looks them up with ``getattr``):

- ``measures(bot_id)`` -> ``{name: number | None}``: the input's own measures, computed by
  product code from the input's own records (the Inbox's: design §8.5). The runner
  records them on every wake;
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
machine with the adapter but no sign-in reads nothing: ``readable_kinds``); it may look at
the disk, never the network.

A thread carries the input's own facts about it (``BotThread.facts``: who, the thread,
when, the lane, ``needs_reply``), read from the input's records, not from a model. The
runner keeps them next to the reader's facts, and the reader can never turn an input's
``needs_reply`` off.

**The work an input brings** (design docs/design/2026-12-08-bots-review.md §3.1, §8): an
adapter may set ``WORK = "review"`` (absent: ``"reply"``, everything above). ``work_of``
says which. A review input's thread is one revision of one change
(``id = "<source>:<change>@<revision>"``, ``ref = {source, change, revision, packages,
url}``, ``facts = {author, status, files, source, created_at}``, ``created_at`` the change's
creation time as an ISO time when the source gives it, and ``title`` the change's title) and its adapter has, besides
``pending``: ``fetch(thread, into)``, ``post_drafts(thread, comments)`` (a list of
``ReviewComment``: unpublished drafts only the person sees), ``publish_drafts(thread,
refs)`` -> ``"published"``, ``"not done: <why>"`` or ``"unknown: <why>"`` (publishes only when
the person's own unpublished comments on that revision are exactly *refs*; called only by
the executor and only when the person chose it, ``core.bots.review``), ``POLL_EVERY_S`` and
optionally ``comment_details(thread, refs, text=True)`` -> ``{ref: {"fixed": bool | None,
"published": bool | None, "content": str, "location": str | None,
"replies": [{"author", "text"}]}}`` (each of the
Bot's comments the source lists: resolved or not, None when the source keeps no state for
it; published, or a draft still waiting for the person (False), None when not told; its
text; where it sits, ``TOP`` for the change's top, None when not known; the replies
under it, oldest first, each text at most ``REPLY_MAX`` characters; with ``text=False``
only ``fixed`` and ``published`` are needed, and a source may skip the reads the rest takes),
``change_state(thread)`` -> ``{"status": "open" | "merged" | "abandoned" | "unknown",
"approved": bool | None}`` (None: it could not be read this time) and, when the source gives
them, ``title``, ``author``,
``created_at``, ``revision`` (the change's current revision, above the thread's when a
newer one is out), ``approved_by`` (names) and ``changed_at`` (when it was merged or given
up on, ISO) (the change now, for the Bots page's table, ``core.bots.review_table``; a
status word the source does not know is ``unknown``, never ``open``: ``unknown_status``
logs it once), and besides ``you`` (the person's name there), ``packages``, ``updated_at``
and ``gates`` (``{"met": the approval rules are met, "checks": the required checks that have
not passed, each {"name", "kind", "status"}}``, None or absent when it cannot tell; a source that
can sets ``TELLS_CHECKS``);
``made_at`` (when its current revision was made, when known);
for the same table three optional reads: ``queue(bot_id, days)`` (with ``every=True`` for a source
of which the Bot reviews every change, ``every_since``) -> the changes in the
person's review queue, reviewed or not (``{"change", "revision", "status", "title",
"author", "approved_by", "updated_at", "url", "you"}``, None for what the list does not say),
``approvers_at(thread, revision)`` -> who approved an older revision, and
``own_comments(thread)`` -> the comments in the person's name (``comment_details``' shape with
``ref`` and ``blocking``) on the thread's revision when the source sets
``COMMENTS_BY_REVISION``, else on all of them; ``file_now(thread, file)`` -> the text of ``<package>:<path>`` on the branch
the change goes to, or None when it cannot be told, and ``changes_named(thread, file,
text)`` -> ``[{"change", "url", "at"}]``, the merged changes a reply names (both for
``core.bots.review_after_merge``) and
``followups(bot_id, follow)`` -> ``(threads, stops)`` (for the changes the Bot follows,
``core.bots.review.following``: a follow-up thread per change someone replied on, and
``{key: {"why": "merged" | "abandoned" | "approved", "revision": the revision it was seen
at}}`` for the ones no longer to follow). A review source's ``outstanding(bot_id, done, *,
follow, stable_after_s)`` counts the stable revisions newer than *done* and the follow-up
threads of *follow*, and an optional ``next_look(bot_id)`` says in how many seconds the first
revision it left out as too new is stable. ``pending``
and ``outstanding`` may take ``stable_after_s`` (a Bot's review bar: seconds from when a revision
was made until it is pending, whatever touches its change meanwhile), passed only when it is not
the default, and ``every_since``
(an ISO time, ``core.bots.method.every_change_since``), passed only to a source of which the
person wants every change reviewed: the source then gives its whole queue, whatever the
packages. Whenever it was made, a revision is given that the page may ask the person about: its
change open, in their queue, not their own, not approved by them, moved within
``review_table.DAYS``; of the rest only revisions made after that time. A source reads its queue
through its ``pace`` (``core.bots.review_sources.pace``): one read a minute for all, none for a
while after a rate limit (``RateLimited``: what waits still waits, and the source is not ill). The runner owns a review input's cursor
(``{"<source>:<change>": last revision handled}``, kept per change in the ledger's
``review`` records and the revisions a wake left on purpose: ``core.bots.review.handled``)
and never takes the one ``pending`` returns. The ``code_review`` input
is served by one adapter of this module, ``ReviewSources``: each source adapter (the
internal review system's, GitHub's) registers with ``register_review_source(source,
adapter)`` and ``ReviewSources`` fans each call out by ``ref["source"]``.

**Health** (§3.7): ``report_health(kind, source, ok, fix)`` records whether a source could
be read (the runtime, ``core.bots.triggers``, calls it on every ``connect`` and
``outstanding``; a source whose login expired raises
``core.inbox.sources.base.SourceAuthError`` there). ``unhealthy()`` lists the sources
that could not, each with its fix: Needs You shows one item per source
(``attention_authority._collect_bots``). In memory: a new backend has none until its
inputs came online (``input_health``: ``connecting`` until then).

Public: ``INPUT_KINDS``, ``LEGACY_ACCEPTED_INPUTS``, ``accepted_inputs``,
``Participant``, ``BotMessage``, ``BotThread``, ``PersonalFact``, ``DigestItem``,
``digest_rank``, ``InputAdapter``, ``BotView``, ``cursor_for``, ``check_every``,
``CHECK_EVERY_S``, ``register``, ``adapter_for``, ``adapters``, ``is_structured``,
``readable_kinds``, ``PERSONAL_KINDS``, ``WORK``, ``REPLY``, ``REVIEW``,
``work_of``, ``ReviewComment``, ``ReviewSources``, ``unknown_status``, ``register_review_source``,
``review_sources``, ``report_health``, ``forget_health``, ``unhealthy``, ``health``,
``health_sources``, ``input_health``, ``source_configured``, ``configured_of``,
``is_configured``, ``is_registered``.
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


#: the person's own facts an input may give research about a thread (``personal_facts``)
PERSONAL_KINDS = ("org-chart", "counterpart-history")


#: the work an input brings (module docstring)
REPLY = "reply"
REVIEW = "review"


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
    kind: str       # one of PERSONAL_KINDS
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
    """The contract every input fulfils (module docstring)."""

    async def connect(self) -> None: ...

    async def outstanding(self, bot_id: str, cursor: Any) -> int: ...

    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]: ...

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]: ...

    async def draft_reply(self, thread: BotThread, notes: list) -> str: ...

    async def close_item(self, thread: BotThread) -> str: ...


#: how often the runtime asks an input without its own ``POLL_EVERY_S`` (seconds)
CHECK_EVERY_S = 300


def check_every(adapter: Any) -> float:
    """Seconds between two checks of *adapter*'s outstanding work: its ``POLL_EVERY_S``,
    else ``CHECK_EVERY_S``."""
    try:
        every = float(getattr(adapter, "POLL_EVERY_S", None) or CHECK_EVERY_S)
    except (TypeError, ValueError):
        every = float(CHECK_EVERY_S)
    return every if every > 0 else float(CHECK_EVERY_S)


@dataclass(frozen=True)
class BotView:
    """What an input reads a Bot's cursor from: its ledger records and their summary (the
    streak counted from *since*, the person's last resume or acceptance), and its
    definition."""
    bot_id: str
    definition: Any
    records: list
    summary: dict
    since: Optional[str] = None
    #: the person's acceptance (``store.get_accepted``)
    accepted: Optional[dict] = None


def cursor_for(kind: str, adapter: Any, view: BotView) -> Any:
    """The Bot's cursor on input *kind* (module docstring): what the adapter's optional
    ``cursor_of(view)`` builds from the Bot's ledger, else the newest cursor its wakes
    saved for *kind* (None the first time)."""
    fn = getattr(adapter, "cursor_of", None)
    if callable(fn):
        return fn(view)
    return (view.summary.get("cursors") or {}).get(kind)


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


def adapters() -> dict[str, InputAdapter]:
    """Every registered adapter by kind (a copy)."""
    return dict(_ADAPTERS)


def readable_kinds() -> list[str]:
    """The input kinds this machine reads with its own sign-ins: an adapter is registered
    and, when it says (an optional ``configured()``), it has its sources set up here.
    Never a store read, never a network call; a source may look its command up on PATH."""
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


#: a file a source's ``fetch`` writes beside ``tickets/`` (module docstring): ``{ticket id:
#: {"people": [who the ticket names as assignee, requester or creator], "text": its own text,
#: nothing of a ticket it links to}}``; ``core.bots.review`` reads and deletes it before a session
TICKET_PEOPLE = "ticket-people.json"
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


#: the status words already logged as not known (``unknown_status``)
_UNKNOWN_WORDS: set[tuple[str, str]] = set()


def unknown_status(source: str, word: str) -> str:
    """``"unknown"``, for a status *word* the review source *source* does not know: logged
    once per word in this process, so a word the review system added is found."""
    if (source, word) not in _UNKNOWN_WORDS:
        _UNKNOWN_WORDS.add((source, word))
        logger.warning("bots inputs: %s gives a change the status %r, which it does not know; its state "
                       "is shown as not known", source, word[:60])
    return "unknown"


class ReviewSources:
    """The ``code_review`` adapter: every registered review source behind one input
    (module docstring). A call about a thread goes to the source its ``ref["source"]``
    names; a thread of a source that is not registered is refused."""

    WORK = REVIEW
    #: each source's health is reported here, per source (``connect``, ``outstanding``)
    REPORTS_HEALTH = True

    def health_sources(self) -> list[str]:
        """The review sources set up on this machine."""
        return [src for src, a in sorted(_REVIEW_SOURCES.items()) if source_configured(a)]

    @property
    def POLL_EVERY_S(self) -> float:  # noqa: N802 — the adapter attribute the runtime reads
        """The shortest ``POLL_EVERY_S`` of the registered sources (300 without one)."""
        every = [float(getattr(a, "POLL_EVERY_S", 0) or 0) for a in _REVIEW_SOURCES.values()]
        every = [e for e in every if e > 0]
        return min(every) if every else 300.0

    def cursor_of(self, view: BotView) -> dict:
        """A review Bot's cursor, from its ledger (``core.bots.review``): ``done`` (each
        change's last revision handled, ``review.handled``), ``follow`` (the changes it
        follows whose next follow-up a wake would still take, ``review.handled_follow``)
        its ``stable_after_s`` when not the default and ``every_since`` (the sources of which it
        reviews every change, ``method.every_change_since``)."""
        from core.bots import method, review
        bar = getattr(view.definition, "review", None)
        stable = getattr(bar, "stable_after_s", review.STABLE_S)
        return {"done": review.handled(view.records, view.since) or {},
                "follow": review.handled_follow(view.records, view.since),
                "stable_after_s": None if stable == review.STABLE_S else stable,
                "every_since": method.every_change_since(view.accepted, getattr(bar, "every_change_from", ()))}

    async def connect(self) -> None:
        """Bring every set-up source online (its own ``connect()``), each reported on its
        own (``report_health``); raises only when none of them could be read. One that limits
        its reads now is neither read nor ill: its last report stands (so in every read here)."""
        from core.inbox.sources.base import SourceAuthError
        from core.inbox.sources.common import RateLimited
        tried = ok = 0
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            fn = getattr(adapter, "connect", None)
            if not await is_configured(adapter):
                forget_health(CODE_REVIEW, source)
                continue
            tried += 1
            try:
                if callable(fn):
                    await fn()
            except RateLimited:
                tried -= 1
                continue
            except SourceAuthError as exc:
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 — that source is offline; the others go on
                logger.warning("bots inputs: review source %s did not connect", source, exc_info=True)
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, why=f"it could not be read ({type(exc).__name__})")
                continue
            if is_registered(CODE_REVIEW, source, adapter):
                report_health(CODE_REVIEW, source, True)
            ok += 1
        if tried and not ok:
            raise ConnectionError("no review source could be read")

    async def outstanding(self, bot_id: str, cursor: Any) -> int:
        """The revisions and follow-ups waiting for this Bot on every healthy set-up
        source (each source's ``outstanding``), from *cursor* (``cursor_of``). A source
        that cannot be read is reported unhealthy and counts none; another's count stands."""
        from core.inbox.sources.base import SourceAuthError
        from core.inbox.sources.common import RateLimited
        cur = cursor if isinstance(cursor, dict) else {}
        done = cur.get("done") if isinstance(cur.get("done"), dict) else {}
        follow = cur.get("follow") if isinstance(cur.get("follow"), dict) else {}
        stable = cur.get("stable_after_s")
        every = cur.get("every_since") or {}
        total = 0
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            fn = getattr(adapter, "outstanding", None)
            if not callable(fn) or not await is_configured(adapter):
                continue
            mine = {k: v for k, v in follow.items() if isinstance(v, dict) and v.get("source") == source}
            extra = {**({} if stable is None else {"stable_after_s": stable}),
                     **({"every_since": every[source]} if source in every else {})}
            try:
                n = int(await fn(bot_id, done or None, follow=mine, **extra))
            except RateLimited:
                continue
            except SourceAuthError as exc:
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 — that source is offline; the others go on
                logger.warning("bots inputs: review source %s could not say what waits", source, exc_info=True)
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, why=f"it could not be read ({type(exc).__name__})")
                continue
            if is_registered(CODE_REVIEW, source, adapter):
                report_health(CODE_REVIEW, source, True)
            total += max(0, n)
        return total

    def next_look(self, bot_id: str) -> Optional[float]:
        """Seconds from the Bot's last ``outstanding`` until a revision found too new is stable
        (each source's optional ``next_look``): the runtime asks again then."""
        soon = [fn(bot_id) for fn in (getattr(a, "next_look", None) for a in list(_REVIEW_SOURCES.values())) if callable(fn)]
        return min((s for s in soon if s is not None), default=None)

    def _source(self, thread: BotThread) -> Any:
        source = str((thread.ref or {}).get("source") or "")
        adapter = _REVIEW_SOURCES.get(source)
        if adapter is None:
            raise LookupError(f"no review source {source!r} is registered")
        return adapter

    async def pending(self, bot_id: str, cursor: Any, *,
                      stable_after_s: Optional[int] = None,
                      every_since: Optional[dict] = None) -> tuple[list[BotThread], Any]:
        """Every source's stable revisions newer than *cursor* (the runner's per-change
        dict, given to each source whole: its keys carry the source); *stable_after_s*,
        when given, goes to each source, and *every_since* (``{source: ISO time}``) to the
        source it names (module docstring). A source whose login
        expired is reported (``report_health``) and skipped, so the Bot does not fail on
        it; any other error is the input's (the wake records it). A source not set up on
        this machine (``source_configured``) is not asked at all, so one source the person
        never set up neither fails the wake nor hides another's changes."""
        from core.inbox.sources.base import SourceAuthError
        from core.inbox.sources.common import RateLimited
        threads: list[BotThread] = []
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            if not await is_configured(adapter):
                forget_health(CODE_REVIEW, source)
                continue
            try:
                extra = {**({} if stable_after_s is None else {"stable_after_s": stable_after_s}),
                         **({"every_since": every_since[source]} if source in (every_since or {}) else {})}
                found, _unchanged = await adapter.pending(bot_id, cursor, **extra)
            except RateLimited:
                continue        # what waits there still waits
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

    async def followups(self, bot_id: str, follow: dict) -> tuple[list[BotThread], dict[str, dict]]:
        """Each source's follow-up threads and stops for the changes in *follow* (keys
        ``<source>:<change>``, ``core.bots.review.following``) that are its own; a source
        without ``followups`` follows nothing. A source whose login expired is reported and
        skipped, as in ``pending``. Each stop is ``{"why", "revision"}`` (the revision the
        source saw it at, or None)."""
        from core.inbox.sources.base import SourceAuthError
        from core.inbox.sources.common import RateLimited
        threads: list[BotThread] = []
        stops: dict[str, dict] = {}
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            mine = {k: v for k, v in (follow or {}).items()
                    if isinstance(v, dict) and v.get("source") == source}
            fn = getattr(adapter, "followups", None)
            if not mine or not callable(fn) or not await is_configured(adapter):
                continue
            try:
                found, stopped = await fn(bot_id, mine)
            except RateLimited:
                continue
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
        when the source has none. *text* False: only ``fixed`` and ``published`` are read."""
        fn = getattr(self._source(thread), "comment_details", None)
        if not callable(fn):
            return {}
        return dict(await fn(thread, refs, text=text))

    async def change_state(self, thread: BotThread) -> Optional[dict]:
        """The change's state now from the thread's source (an optional
        ``change_state(thread)``); None when the source cannot say."""
        fn = getattr(self._source(thread), "change_state", None)
        return None if not callable(fn) else dict(await fn(thread))

    async def approvers_at(self, thread: BotThread, revision: int) -> Optional[list[str]]:
        """Who approved the older *revision* of the change (an optional ``approvers_at``);
        None when it could not be read or the source cannot say."""
        fn = getattr(self._source(thread), "approvers_at", None)
        return None if not callable(fn) else await fn(thread, revision)

    async def own_comments(self, thread: BotThread) -> list[dict]:
        """The comments in the person's name on the thread's revision (an optional
        ``own_comments``); none when the source cannot say."""
        fn = getattr(self._source(thread), "own_comments", None)
        return [] if not callable(fn) else list(await fn(thread))

    async def file_now(self, thread: BotThread, file: str) -> Optional[str]:
        """*file*'s text on the branch the change goes to, from the thread's source (an
        optional ``file_now``); None when it, or the source, cannot tell."""
        fn = getattr(self._source(thread), "file_now", None)
        return None if not callable(fn) else await fn(thread, file)

    async def changes_named(self, thread: BotThread, file: str, text: str) -> list[dict]:
        """The merged changes *text* names, from the thread's source (an optional
        ``changes_named``); none when it cannot say."""
        fn = getattr(self._source(thread), "changes_named", None)
        return [] if not callable(fn) else list(await fn(thread, file, text))

    def configured(self) -> bool:
        for source, adapter in list(_REVIEW_SOURCES.items()):     # read in a pool thread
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
    """Whether *adapter* says it is set up on this machine (an optional ``configured()``);
    one without ``configured()`` counts as set up, one whose ``configured()`` raises as not
    set up. ``configured()`` may look at the disk: an async caller asks ``configured_of``. A source not set up is never read: not
    connected or asked what waits (``core.bots.triggers``, ``ReviewSources.connect`` and
    ``outstanding``) and not asked for its pending threads (``ReviewSources.pending``)."""
    configured = getattr(adapter, "configured", None)
    if not callable(configured):
        return True
    try:
        return bool(configured())
    except Exception as exc:  # noqa: BLE001 — an adapter that cannot say reads nothing here
        logger.warning("bots inputs: %s cannot say whether it is set up (%s)",
                       type(adapter).__name__, type(exc).__name__)
        return False


async def configured_of(adapters: list) -> list[bool]:
    """``source_configured`` of each of *adapters*, asked off the event loop in one hop: a
    source may look at the disk to say it (GitHub's searches PATH for its command)."""
    from core import executors
    if not adapters:
        return []
    return await executors.run_in("io", lambda: [source_configured(a) for a in adapters])


async def is_configured(adapter: Any) -> bool:
    """``configured_of`` for one adapter: ask it right before the adapter is read, not for
    several ahead of slow reads."""
    return (await configured_of([adapter]))[0]


def health() -> list[dict]:
    """Every source's last health report, by kind and source. Read from one copy of the
    reports: a page reads them from a pool thread while the loop adds and drops them."""
    reports = dict(_HEALTH)
    return [dict(reports[k]) for k in sorted(reports)]


def is_registered(kind: str, source: str, adapter: Any) -> bool:
    """Whether *adapter* still serves *kind* (and, for a review source, *source*): a read
    that ends after its adapter was replaced (``crux.set_alias`` re-registers it) reports
    nothing, so an old alias's failure never comes back over the new one's health."""
    if source:
        return _REVIEW_SOURCES.get(source) is adapter
    return _ADAPTERS.get(kind) is adapter


def unhealthy() -> list[dict]:
    """The sources whose last report says they could not be read."""
    return [h for h in health() if not h["ok"]]


#: ``input_health`` answers
CONNECTING = "connecting"
HEALTHY = "ok"
UNHEALTHY = "unhealthy"


def health_sources(kind: str) -> list[str]:
    """The sources whose health makes input *kind*'s: those an adapter that reports its own
    sources' health lists (``REPORTS_HEALTH`` and ``health_sources()``: ``ReviewSources``,
    each review source set up here), else the kind itself (source ``""``)."""
    adapter = _ADAPTERS.get(kind)
    fn = getattr(adapter, "health_sources", None)
    if getattr(adapter, "REPORTS_HEALTH", False) and callable(fn):
        return [str(x) for x in fn()]
    return [""]


def input_health(kind: str) -> tuple[str, list[dict]]:
    """``(state, reports)`` of input *kind* on this backend: ``connecting`` while one of its
    sources (``health_sources``) has no report yet since the backend started,
    ``unhealthy`` with the reports that say it cannot be read, else ``ok``. Blocking
    (``health_sources`` asks each source whether it is set up)."""
    reports = dict(_HEALTH)
    keys = [(kind, src) for src in health_sources(kind)]
    bad = [dict(reports[k]) for k in keys if k in reports and not reports[k]["ok"]]
    if bad:
        return UNHEALTHY, bad
    if any(k not in reports for k in keys):
        return CONNECTING, []
    return HEALTHY, []
