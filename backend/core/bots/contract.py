"""What the code of a Bot plugin fills in: ``PLUGIN`` of its ``plugin.py`` is a ``Plugin``
(docs/design/2026-12-30-all-bots-as-plugins.md §2.2). Read through ``core.bots.plugins``, which loads
each plugin by itself: one that fails here costs its own Bots only. What must hold also then
(whose something is, what may go out) is in its manifest (``core.bots.manifest``).

Every part may be left out. An input that is messages to answer needs none of ``work``: reading,
research, drafting and open loops are the runtime's own.

Public: ``Plugin``, ``Row``, ``STATUSES``, ``Measure``, ``About``, ``Work``, ``Taken``, ``Done``, ``Wake``, ``Definition``,
``Messages``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Iterable, Mapping, Optional, Protocol

if TYPE_CHECKING:
    from fastapi import APIRouter

    from core.bots.definition import BotDefinition
    from core.bots.executor import WakeContext
    from core.bots.inputs import BotView

STATUSES = ("online", "connecting", "offline", "paused")


@dataclass(frozen=True)
class Row:
    """One Bot on the Bots page, as its plugin says it stands."""
    id: str
    status: str                                     # one of STATUSES
    params: Mapping[str, Any] = field(default_factory=dict)
    #: what waits for the person there; None: it could not be read
    waiting: Optional[int] = 0
    #: the same by kind, for the words of its line
    waits: Mapping[str, int] = field(default_factory=dict)
    #: what is new and only to know
    fresh: int = 0
    last_wake_at: Optional[str] = None
    #: the message sources it stands for
    sources: "tuple[str, ...]" = ()


@dataclass(frozen=True)
class Measure:
    """A measure of a Bot (``core.bots.report``)."""
    unit: str                                       # share | seconds | count
    better: str                                     # up | down
    #: how the weekly message calls it, in English and in Chinese; None: by its id
    words: "Optional[tuple[str, str]]" = None


@dataclass(frozen=True)
class About:
    """What an input is, for whoever builds a Bot in a chat (``core.bots.inputs.about``, the skill
    ``s_bot-builder``): whole English sentences for a model, in the plugin's own words."""
    reads: str                                      # what a Bot sees of it
    work: str                                       # what a wake does with it
    #: each of its keys of ``bot.yaml`` (``Input.keys``): what it says and the values it takes
    keys: Mapping[str, str] = field(default_factory=dict)
    #: each action of its work (``manifest.Action``): what it does; of messages, the ones of every Bot's
    #: (``actions.EVERY_BOTS``) that can happen, when not all of them can
    actions: Mapping[str, str] = field(default_factory=dict)
    #: the ones of ``Plugin.measures`` it brings: what each says
    measures: Mapping[str, str] = field(default_factory=dict)


# ── work of its own (an input whose manifest names one) ──────────────────────

@dataclass(frozen=True)
class Taken:
    """What a wake takes up on an input."""
    todo: list = field(default_factory=list)
    #: written into the wake's record as it stands when the work ends (``Work.do`` may change it): what was
    #: left on purpose, so it is no longer outstanding
    notes: "dict[str, Any]" = field(default_factory=dict)
    #: a part of the input that could not be read; the rest is done, the wake counts as failed
    problem: str = ""


@dataclass(frozen=True)
class Done:
    """What came of it."""
    #: one row per thing, among the actions of the wake's record; ``kind`` is the work's name
    rows: "list[dict]" = field(default_factory=list)
    #: what was done, for the wake's reason
    reason: str = ""
    #: why the whole wake failed
    failed: str = ""
    #: the model could not be reached (``core.bots.model_gate``): what is left waits
    blocked: str = ""


@dataclass(frozen=True)
class Wake:
    """What a work may ask of the wake it runs in, to take up what came since."""
    #: ``()``: ``(state, view)`` as they are now; None once nothing more may be started: the Bot was paused,
    #: its definition, goal or acceptance is another than this wake's (the next one goes on), or it cannot be read
    now: "Callable[[], Awaitable[Optional[tuple[Any, BotView]]]]"
    #: ``(how many)``: so many more were taken up
    more: Callable[[int], None]


class Work(Protocol):
    """How the work an input brings is done. *state*: what the wake read (``runner.WakeState``);
    *view*: the Bot's ledger as its cursor is read from it. A class of this one has the rest as
    they stand here, which is nothing."""

    async def take_up(self, ctx: "WakeContext", adapter: Any, state: Any, view: "BotView") -> Taken:
        """What waits, without a model. Raises when the input cannot be read."""

    async def do(self, ctx: "WakeContext", adapter: Any, state: Any, view: "BotView", taken: Taken,
                 wake: Wake) -> Done:
        """Do what was *taken*, each thing with its own record."""

    def finished(self, records: "list[dict]", wake: str) -> int:
        """How many of a running wake are done, from the Bot's ledger."""
        return 0

    def lines(self, ctx: "WakeContext", told: "list[dict]") -> list:
        """The lines (``dm.DMItem``) for what it left in ``ctx.told_work``. Blocking."""
        return []

    def report(self, bot_id: str, records: "list[dict]", since: str) -> Mapping[str, Any]:
        """Its part of the weekly report. Blocking."""
        return {}

    async def look_after(self, definitions: "list[BotDefinition]", now: float) -> "list[str]":
        """Called at every tick of the runtime: start what is due in the background; the Bots started."""
        return []

    def stop_looking(self) -> None:
        """The backend stops."""


# ── its own keys of bot.yaml, and what an acceptance keeps of them ───────────

class Definition(Protocol):
    """How its keys of ``bot.yaml`` (``Input.keys``) are read and what is kept with the person's
    acceptance. Every method is blocking and may raise ``ValueError`` with the reason to refuse. A class
    of this one reads its keys and keeps nothing with an acceptance, until it says otherwise."""

    def read(self, doc: Mapping[str, Any], problems: "list[str]") -> Mapping[str, Any]:
        """``{key: value}`` of every key of its, the default for one left out; what is wrong goes into
        *problems*. Asked of every Bot's definition."""

    def unset(self, defn: "BotDefinition", accepted: dict) -> "Optional[tuple[str, str, dict]]":
        """``(code, reason, params)`` when the Bot cannot run on what the person accepted."""
        return None

    def accept(self, workspace: Path, defn: "BotDefinition", kinds: "list[str]", prior: dict, shown: Mapping[str, Any],
               now: str) -> Mapping[str, Any]:
        """Its parts of an acceptance of *kinds*; *shown*: what the page showed the person of them."""
        return {}

    def add(self, workspace: Path, defn: "BotDefinition", kind: str, record: dict, now: str) -> Mapping[str, Any]:
        """Its parts after the person added input *kind*."""
        return {}

    def confirm(self, defn: "BotDefinition", accepted: dict, trust: bool, now: str) -> dict:
        """*accepted* after the person confirmed the Bot's records as they are; *trust* False: the
        acceptance itself was changed around the page."""
        return accepted

    def asked_again(self, accepted: dict) -> "Iterable[str]":
        """When the person said "try again" in another way than by accepting or resuming (ISO times)."""
        return ()

    def draft(self, workspace: Path, defn: "BotDefinition", problems: "list[str]") -> Mapping[str, Any]:
        """What the enable form shows of them."""
        return {}

    def shown(self, defn: "BotDefinition") -> Mapping[str, Any]:
        """What Accept would accept of them now, beside the SOP."""
        return {}

    def view(self, defn: "BotDefinition", accepted: dict, summary: dict) -> Mapping[str, Any]:
        """Its fields of the Bot's page."""
        return {}


# ── the message layer ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Messages:
    """What it does while messages are collected (``core.messages.runner``)."""
    #: before the sources are read or listed: bring its source rows up to date; ``{source id: what its row says}``
    prepare: "Optional[Callable[[], Awaitable[Mapping[str, str]]]]" = None
    #: ``(source, messages, me)``: complete what was pulled before it is stored
    complete: "Optional[Callable[[Any, Any, Any], Awaitable[list]]]" = None
    #: ``()``: who a message is from, as it is shown to the person and to a model; ``.row(row)``, ``.message(m)``
    named: "Optional[Callable[[], Awaitable[Any]]]" = None
    #: ``(source row, me, own messages, others')``: a pull of any conversation source was stored. The only
    #: moment the person's own words are there. How many of them it took
    stored: "Optional[Callable[[dict, Any, list, list], Awaitable[int]]]" = None
    #: ``()``: items of its sources are new, or moved
    changed: "Optional[Callable[[], None]]" = None
    #: ``(source row, source, me, seconds left)``: a conversation source of its was pulled
    pulled: "Optional[Callable[[dict, Any, Any, float], Awaitable[None]]]" = None
    #: ``(lane, item ids)``: what its page says beside items of its, ``{item id: an AutoStateOut's fields}``
    beside: "Optional[Callable[[str, list[str]], Awaitable[Mapping[str, dict]]]]" = None
    #: ``()``: a round that pulled something ended; begins what it does in a task of its own
    round: "Optional[Callable[[], None]]" = None


@dataclass(frozen=True)
class Plugin:
    router: "Optional[APIRouter]" = None
    #: its rows on the page: its Bots that are set up
    rows: "Optional[Callable[[], Awaitable[list[Row]]]]" = None
    #: what runs by itself: on the event loop, on the one backend that acts for the person, before the Bots do
    start: Optional[Callable[[], None]] = None
    stop: Optional[Callable[[], Awaitable[None]]] = None
    #: by input kind: every one its manifest names
    about: Mapping[str, About] = field(default_factory=dict)
    #: by the name its manifest gives the work
    work: Mapping[str, Work] = field(default_factory=dict)
    definition: Optional[Definition] = None
    measures: Mapping[str, Measure] = field(default_factory=dict)
    #: ``{input kind: "" when it can be read here, else why not}``
    ready: "Optional[Callable[[], Awaitable[Mapping[str, str]]]]" = None
    #: ``(definitions)``: what waits for the person on the Bots it draws, ``{Bot id: keys (core.bots.cards)}``, None
    #: for one that cannot be read
    waiting: "Optional[Callable[[list], Awaitable[Mapping[str, Optional[frozenset]]]]]" = None
    messages: Messages = Messages()
    #: ``(Bot id, paused)``: the person paused or resumed a Bot; it is written already
    paused: "Optional[Callable[[str, bool], Awaitable[None]]]" = None
    #: ``(source kind)``: the person connected a message source of its
    connected: "Optional[Callable[[str], Awaitable[None]]]" = None
