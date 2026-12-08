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

Public: ``INPUT_KINDS``, ``LEGACY_ACCEPTED_INPUTS``, ``accepted_inputs``, ``Participant``,
``BotMessage``, ``BotThread``, ``PersonalFact``, ``DigestItem``, ``digest_rank``,
``InputAdapter``, ``register``, ``adapter_for``, ``is_structured``, ``readable_kinds``,
``READS_AS_OWNER``, ``INPUT_WORDS``, ``ReviewComment``, ``register_review_source``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

#: the input kinds a Bot definition may name
INPUT_KINDS = frozenset({"inbox", "calendar"})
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
#: person's Outlook sign-in).
READS_AS_OWNER = frozenset({"inbox", "calendar"})
#: how the Bot page names an input in a missing need ("Elastic Workers cannot read ...")
INPUT_WORDS = {"inbox": "your Inbox (your Slack and mail, read as you)",
               "calendar": "your calendar (read through your Outlook sign-in)"}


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


# -- code review (docs/design/2026-12-08-bots-review.md §8) ------------------------
# Only the names a review source adapter needs; the ``code_review`` input kind and its
# multiplexer over the registered sources are the core's.


@dataclass(frozen=True)
class ReviewComment:
    """One comment a review writes on a change (``post_drafts``). ``file == ""`` is a
    top-level (review-level) comment; otherwise ``file`` names a changed file as
    ``"<package>:<path>"`` and ``line`` .. ``end_line`` (0: just ``line``) its lines at
    the reviewed revision."""
    body: str
    file: str = ""
    line: int = 0
    end_line: int = 0
    blocking: bool = False


_REVIEW_SOURCES: dict[str, Any] = {}


def register_review_source(source: str, adapter: Any) -> None:
    """Register (or with None, remove) the review adapter of one code-review source
    (``github``, ``crux``): the ``code_review`` input fans out to it by ``ref["source"]``."""
    if adapter is None:
        _REVIEW_SOURCES.pop(source, None)
    else:
        _REVIEW_SOURCES[source] = adapter
