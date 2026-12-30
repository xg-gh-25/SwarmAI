"""What an input gives a Bot (design §4, §9; docs/design/2026-12-14-bots-restart-reconcile.md R1): the
contract an input adapter fulfils.

The runner, reader, research and executor never know which channel a thread came
from. An input kind is declared by the manifest of the plugin that brings it (``INPUT_KINDS``, so a
definition can be checked before any adapter is loaded) and
its adapter is registered by the code that owns the channel
(its plugin, when it starts). With no adapter registered an
input has nothing pending, so a Bot on it stays quiet.

**One runtime for every Bot** (``core.bots.triggers``): it brings each input online,
asks it how much work is outstanding for each Bot, and wakes a Bot that has some. A new
kind of input implements only the contract below and gets online-first, restart resume,
the status model and the default goal without code of its own:

- ``connect()``: start its server or client and read who it is signed in as (one read):
  the runtime calls it at every backend start and again before it calls an unhealthy
  input healthy. It raises when the input cannot be read
  (``core.messages.sources.base.SourceAuthError`` with its ``fix`` for a sign-in the person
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
optional ``cursor_of(view)`` builds from the same records (one per thing of the input's, for
work of its own). The runner and the runtime both read it there, so
what a wake takes up and what wakes the Bot are one answer.

How often the runtime asks: ``POLL_EVERY_S`` of the adapter when it has one, else
``CHECK_EVERY_S``, and sooner when its optional ``next_look(bot_id)`` says in how many seconds something
it saw is ready; the code that stores an input's new items may ask for a check at once
(``triggers.check_now``), a hint that is never the record.

An adapter also answers:

- ``personal_facts(thread, kinds)`` -> ``[PersonalFact]``: the person's own facts about a
  thread, of the *kinds* asked (``PERSONAL_KINDS``: ``org-chart``, ``counterpart-history``;
  the Inbox gives the second); each one the executor puts into the research context is
  recorded in the ledger;
- ``draft_reply(thread, notes)`` -> a short result line: prepare a reply in the app
  (the Inbox: ``core.messages.drafting.prepare_draft`` with the research notes); it never sends;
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

**The work an input brings.** An input may bring work of its own (``manifest.Input.work``, ``contract.Work``),
else it brings messages to answer, everything above. Its adapter then has what that work asks of it.

**Health** (§3.7): ``report_health(kind, source, ok, fix)`` records whether a source could
be read (the runtime, ``core.bots.triggers``, calls it on every ``connect`` and
``outstanding``; a source whose login expired raises
``core.messages.sources.base.SourceAuthError`` there). ``unhealthy()`` lists the sources
that could not, each with its fix: Needs You shows one item per source
(``attention_authority._collect_bots``). In memory: a new backend has none until its
inputs came online (``input_health``: ``connecting`` until then).

Public: ``INPUT_KINDS``, ``LEGACY_ACCEPTED_INPUTS``, ``accepted_inputs``,
``Participant``, ``BotMessage``, ``BotThread``, ``PersonalFact``, ``DigestItem``,
``digest_rank``, ``InputAdapter``, ``BotView``, ``cursor_for``, ``check_every``,
``CHECK_EVERY_S``, ``register``, ``adapter_for``, ``adapters``, ``is_structured``,
``readable_kinds``, ``PERSONAL_KINDS``, ``report_health``, ``forget_health``, ``forget_kind``, ``unhealthy``, ``health``,
``health_sources``, ``input_health``, ``source_configured``, ``configured_of``,
``is_configured``, ``is_registered``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Protocol

from core.bots import plugins

logger = logging.getLogger(__name__)

#: the input kinds a Bot definition may name
INPUT_KINDS = frozenset(plugins.inputs())
#: what an acceptance recorded before acceptances listed their inputs accepted
LEGACY_ACCEPTED_INPUTS = frozenset(k for k, i in plugins.inputs().items() if i.legacy)


def accepted_inputs(accepted: dict) -> frozenset[str]:
    """The inputs the person accepted (module docstring)."""
    listed = accepted.get("inputs") if isinstance(accepted, dict) else None
    if isinstance(listed, list):
        return frozenset(str(k) for k in listed)
    return LEGACY_ACCEPTED_INPUTS


def about(ready: Mapping[str, str]) -> list[dict]:
    """Every input there is, for whoever builds a Bot in a chat: ``kind``, ``why_not`` ("" when a Bot can read
    it here now) and, in its plugin's words (``contract.About``), what it ``reads``, its ``work``, its ``keys`` of
    ``bot.yaml``, the ``actions`` there and its ``measures``. *ready*: what each plugin says of its
    inputs; one whose plugin failed has only the reason."""
    from core.bots import actions, report
    says, out = {k: a for _name, of in plugins.having("about") for k, a in of.items()}, []
    for kind, brought in plugins.inputs().items():
        it, failed = says.get(kind), plugins.failure_of("", [kind])
        if it is None or failed is not None:
            out.append({"kind": kind, "why_not": failed.reason if failed else "SwarmAI knows nothing of it"})
            continue
        measures = {m: report.measure_of(m) for m in it.measures}
        out.append({"kind": kind, "why_not": ready.get(kind, "SwarmAI could not check it now"),
                    "reads": it.reads, "work": it.work, "keys": dict(it.keys),
                    "actions": actions.said(it.actions or actions.EVERY_BOTS),
                    "measures": [{"id": k, "says": it.measures[k], "unit": m.unit, "better": m.better}
                                 for k, m in measures.items() if m]})
    return out


#: the person's own facts an input may give research about a thread (``personal_facts``)
PERSONAL_KINDS = ("org-chart", "counterpart-history")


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


# ── health ───────────────────────────────────────────────────────────────────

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
    connected or asked what waits (``core.bots.triggers``), nor for its pending threads."""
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


def forget_kind(kind: str) -> None:
    """``forget_health`` for every source of input *kind*."""
    for key in [k for k in _HEALTH if k[0] == str(kind)]:
        _HEALTH.pop(key, None)


def is_registered(kind: str, source: str, adapter: Any) -> bool:
    """Whether *adapter* still serves *kind* (and, for one with sources of its own, *source*: its
    ``source_of``): a read that ends after its adapter was replaced reports
    nothing, so an old set-up's failure never comes back over the new one's health."""
    serving = _ADAPTERS.get(kind)
    if source:
        fn = getattr(serving, "source_of", None)
        return callable(fn) and fn(source) is adapter
    return serving is adapter


def unhealthy() -> list[dict]:
    """The sources whose last report says they could not be read."""
    return [h for h in health() if not h["ok"]]


#: ``input_health`` answers
CONNECTING = "connecting"
HEALTHY = "ok"
UNHEALTHY = "unhealthy"


def health_sources(kind: str) -> list[str]:
    """The sources whose health makes input *kind*'s: those an adapter that reports its own
    sources' health lists (``REPORTS_HEALTH`` and ``health_sources()``), else the kind itself (source ``""``)."""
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
