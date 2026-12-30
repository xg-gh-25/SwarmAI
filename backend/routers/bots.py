"""Bots API (design docs/design/2026-11-27-bots.md §3, §9): the Bots page and its changes.

Reads (any caller): ``GET /api/bots`` (each Bot with its status), ``GET /api/bots/{id}``
(definition, goal, acceptance, status, what is open in its ledger, the watch list, the SOP
as it is now with its hash (``current``: what Accept accepts), and the proposals still
waiting (not accepted, not declined, and not one whose escalation the person closed)),
``GET /api/bots/{id}/wakes`` (its wakes by page, newest first) and ``GET
/api/bots/{id}/report`` (its weekly report, ``core.bots.report``, and each measure's line):
a page that shows the Bot's work never reads its history.

Each card's status is ``runner.bot_status``'s state. ``status_reason`` is the English
sentence; ``status_code`` and ``status_params`` are what the page translates. Each
card also says how many things wait for the person (``attention_count``),
``core.bots.cards``: from one ledger read of the Bot, and what the plugin that draws it says
waits there (``contract.Plugin.waiting``), read once for the whole list (design
2026-12-01-bots-entry-closeout §5.3). ``plugin`` names that plugin ("" for the page every Bot has).

A plugin's own routes stand beside these (``bot_plugins/<name>``). While a plugin a Bot needs did not
start, every change of that Bot but a pause is refused (``plugins.whole_bot``, 409 ``failed_to_load``).

Changes, one route each: ``PUT /{id}/goal``, ``PUT /{id}/watch`` (the
people and projects the person wants to hear about),
``POST /{id}/accept``
(the SOP whose hash the page showed, or a proposed SOP whose text hash the page showed; a
body without it is refused with 422, another text with 409), ``POST /{id}/escalations/{escalation}/close`` (the person answered what the Bot
asked), ``POST /{id}/loops/{item}/close`` (the person closed an open loop, design §8.2 C),
``POST /{id}/tracked/{item}/close`` (the person closed something the Bot keeps track of
that is not an open loop, ``executor.close_tracked``),
``POST /{id}/pause`` and ``/resume``, ``POST /{id}/inputs/{kind}`` (the person adds an
input the Bot does not read, again after taking it away or one ``bot.yaml`` names that was
never accepted: any input kind whose source is ready, the checks the seed makes, offered in
the page's ``offers``; the SOP stays as accepted), ``DELETE /{id}/inputs/{kind}`` (never one
the Bot cannot be without, ``manifest.Input.kept_by``), ``POST /{id}/proposals/{proposal}/decline`` (the person declines
an SOP the Bot proposed: it is marked declined and its escalation closed). Each one is the person's decision
(``core.caller_identity.require_person`` on the request's caller, 403 for anyone else): no
agent CLI, job or script SwarmAI started can change a Bot, and a route that records who
decided passes the caller's label (``person``) to the executor. What they write is the
protected store (``core.bots.store``), which no session can write either. A Bot has no other permission setting (core.bots.actions): there
is no route for any.

One route is a chat session's, not the person's: ``POST /{id}/draft`` (the skill
``s_bot-builder`` asks for the draft of the Bot it wrote in the workspace,
``core.bots.drafts.make_chat_draft``). Only an owner chat session's caller key; it writes
``Bots/<id>/draft.json`` and nothing protected, and the Bot is not started until the
person enables it here (``POST /{id}/enable``).

Every file read and write runs on the ``nav`` pool: never on the event loop, never on a
pool the chat path waits on.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from core import caller_identity
from core.bots import plugins

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"], dependencies=[Depends(plugins.whole_bot)])


class GoalIn(BaseModel):
    said: str = Field(..., min_length=1, max_length=4000)


class _Shown(BaseModel):
    """A body that says what the page showed: beside its own fields ``<key>_sha``, the sha256 of the text of
    each part a plugin keeps with the acceptance (``current``, ``drafts.draft_view``); a part left out was not
    shown, and is never accepted unseen."""
    model_config = ConfigDict(extra="allow")

    def shown(self) -> dict[str, str]:
        said = self.model_extra or {}
        names = [f"{key}_sha" for i in plugins.inputs().values() for key in i.keys]
        return {n: said[n] for n in names if isinstance(said.get(n), str)}


class AcceptIn(_Shown):
    proposal_id: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the proposal text the page showed: only that text is accepted
    proposal_sha: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the SOP text the page showed (the page's ``current``), needed when no
    #: proposal is accepted
    sop_sha: Optional[str] = Field(None, max_length=64)


class WatchIn(BaseModel):
    people: list[str] = Field(default_factory=list, max_length=50)
    projects: list[str] = Field(default_factory=list, max_length=50)


class CloseIn(BaseModel):
    why: Literal["answered", "dismissed"] = "answered"


class LoopCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class TrackedCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


async def _nav(fn, *args):
    from core import executors
    return await executors.run_in("nav", fn, *args)


def _the_person(request: Request, what: str) -> str:
    """Only the person may change a Bot (module docstring): 403 for any other caller.
    Returns the decider label the ledger records (``person``)."""
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, what)
    return "person"


def _bot_or_404(bot_id: str) -> str:
    from core.bots.definition import list_bots, valid_bot_id
    if not valid_bot_id(bot_id) or bot_id not in list_bots(_workspace()):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such Bot"})
    return bot_id


def _changed_fact(bot_id: str, status) -> Optional[bool]:
    """Whether the Bot's protected records were changed outside the page, from its status
    (a status decided before that check, as definition problems, checks it here); None
    when they cannot be checked."""
    from core.bots import record_hashes
    if status.code == "records_unchecked":
        return None
    if status.code == "changed":
        return True
    if status.code != "definition_problems":
        return False
    try:
        return bool(record_hashes.changed(bot_id))
    except record_hashes.RecordsUnchecked:
        return None


def _definitions(only: Optional[str] = None) -> list:
    """The definition of every Bot, or of Bot *only*. Blocking."""
    from core.bots.definition import list_bots, load_bot
    ws = _workspace()
    return [load_bot(ws, b) for b in ([only] if only is not None else list_bots(ws))]


def _drawn_by(defn, draft: bool, accepted: dict) -> str:
    """The plugin that draws the Bot (``plugins.drawn_by``): by the inputs it reads, a draft's by the ones it
    would read."""
    from core.bots.inputs import accepted_inputs
    have = accepted_inputs(accepted)
    return plugins.drawn_by(defn.id, [k for k in defn.inputs if draft or k in have])


async def _waiting(definitions: list) -> dict[str, Optional[frozenset]]:
    """What waits for the person on each Bot beside what every Bot has, as attention keys (``cards``), by the
    plugin that draws it; None for one that cannot be read, nothing for one no plugin says anything of."""
    out: dict[str, Optional[frozenset]] = {}
    for name, waiting in plugins.having("waiting"):
        mine = [d for d in definitions if plugins.drawn_by(d.id, d.inputs) == name]
        try:
            out.update(await waiting(mine) if mine else {})
        except Exception as exc:  # noqa: BLE001 — unreadable: the count is unknown, not smaller
            logger.info("bots: what waits on the Bots of %s cannot be read (%s)", name, type(exc).__name__)
            out.update({d.id: None for d in mine})
    return out


def _card(defn, waiting: dict[str, Optional[frozenset]]) -> dict:
    """One Bot's card. *waiting*: ``_waiting``'s answer.
    One read of the ledger gives the status and the count. Blocking."""
    from core.bots import cards, drafts, ledger, store
    from core.bots.runner import bot_status
    ws, bot_id = _workspace(), defn.id

    since = store.resumed_at(bot_id)

    def facts_of(records: list) -> dict:
        # what the card reads of the ledger, computed once per ledger state and kept while
        # it does not change (ledger.derived): a list of many Bots parses no ledger that
        # did not change
        summary_ = ledger.summary(bot_id, records, since=since)
        # the newest wake too: a status names the reason of a failed one (runner.failure_params)
        return {"summary": {**{k: summary_[k] for k in ("failure_streak", "open_escalations", "last_wake_at")},
                            "last_wakes": summary_["last_wakes"][:1]},
                "asked": _asked(records)}
    got = ledger.derived(bot_id, {("card", since): facts_of})[("card", since)]
    summary = got["summary"]
    status = bot_status(ws, bot_id, defn, summary)
    draft = drafts.is_draft(ws, bot_id)
    try:
        proposals: Optional[list] = [p.get("id") for p in _waiting_from(
            bot_id, got["asked"], summary["open_escalations"])]
    except Exception as exc:  # noqa: BLE001 — unreadable: the count is unknown, not smaller
        logger.info("bots: the proposals of %s cannot be read (%s)", bot_id, type(exc).__name__)
        proposals = None
    # one whose plugin failed can be answered nothing: the page says why, and nothing on it counts
    facts = {"attention_count": 0, "waits": {}} if status.code == plugins.FAILED else cards.card_facts(
        bot_id, open_escalations=summary["open_escalations"], waiting=waiting.get(bot_id, frozenset()),
        proposals=proposals, draft=draft, changed=None if draft else _changed_fact(bot_id, status))
    return {"id": bot_id, "name": defn.name or bot_id, "keeps": defn.keeps,
            "plugin": _drawn_by(defn, draft, store.get_accepted(bot_id)),
            "status": status.state,
            "status_reason": status.reason, "status_code": status.code,
            "status_params": dict(status.params),
            "last_wake_at": summary["last_wake_at"],
            # what they are about, counted once (ledger.escalation_subject), as attention_count
            "open_escalations": len({ledger.escalation_subject(e) for e in summary["open_escalations"]}),
            # made from a template or in chat, not enabled yet (core/bots/drafts)
            "draft": draft,
            # what waits for the person (core/bots/cards)
            **facts}


async def _cards() -> list[dict]:
    """Every Bot's card."""
    definitions = await _nav(_definitions)
    waiting = await _waiting(definitions)
    return await _nav(lambda: [_card(d, waiting) for d in definitions])


async def _ready() -> dict[str, str]:
    """``{input kind: "" when it can be read on this machine now, else why not}``, as each plugin says;
    a kind nobody says anything of cannot."""
    out: dict[str, str] = {}
    for name, ready in plugins.having("ready"):
        try:
            out.update(await ready())
        except Exception as exc:  # noqa: BLE001 — unreadable: nothing of it is offered now
            logger.info("bots: the inputs of %s cannot be checked (%s)", name, type(exc).__name__)
    return out


def _read_sop(path: Path) -> Optional[str]:
    """``SOP.md`` as ``store.accept`` reads it (so its hash is the one accept compares), or
    None for a link or a file that cannot be read."""
    try:
        if path.is_symlink():
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _current(ws: Path, defn) -> dict:
    """The SOP as it is on disk now, with the sha256 of its text ``store.accept`` records, and what the
    plugins' parts would be (``contract.Definition.shown``): what Accept accepts."""
    import hashlib
    from core.bots.definition import SOP_FILE, bot_dir
    sop = _read_sop(bot_dir(ws, defn.id) / SOP_FILE)
    out = {"sop": {"text": sop,
                   "sha": hashlib.sha256(sop.encode("utf-8")).hexdigest() if sop is not None else None}}
    for _name, own in plugins.having("definition"):
        out.update(own.shown(defn))
    return out


def _waiting_proposals(bot_id: str, records: Optional[list[dict]] = None,
                       summary: Optional[dict] = None) -> list[dict]:
    """The SOP proposals still waiting for the person, oldest first: not accepted, not
    declined, and not one whose every escalation asking for it was closed (the person
    answered it with Done before proposals could be declined: it is decided). *summary*:
    the ledger summary of the same *records*, when the caller has it."""
    from core.bots import ledger
    records = ledger.read_ledger(bot_id) if records is None else records
    summary = ledger.summary(bot_id, records) if summary is None else summary
    return _waiting_from(bot_id, _asked(records), summary["open_escalations"])


def _asked(records: list[dict]) -> dict[str, frozenset]:
    """Each SOP proposal and the escalations that asked for it."""
    asked: dict[str, set] = {}
    for r in records:
        if r.get("kind") == "escalation" and isinstance(r.get("proposal"), str):
            asked.setdefault(r["proposal"], set()).add(r.get("escalation"))
    return {k: frozenset(v) for k, v in asked.items()}


def _waiting_from(bot_id: str, asked: dict, open_escalations: list[dict]) -> list[dict]:
    """``_waiting_proposals`` from *asked* (``_asked``) and the open escalations: of the
    proposals about one thread (``ledger.escalation_subject`` ``sop:<thread>``, an older
    version's rewordings) only the newest waits, as Accept or Decline of it closes them all
    (``executor.close_escalations_for_proposal``)."""
    from core.bots import ledger, store
    still_open = {e.get("escalation") for e in open_escalations}
    thread_of = {}
    for e in open_escalations:
        subject = ledger.escalation_subject(e)
        if e.get("proposal") and subject.startswith("sop:") and not subject.startswith("sop::"):
            thread_of[e["proposal"]] = subject
    out: list[dict] = []
    for p in store.list_proposals(bot_id):      # oldest first
        if p.get("declined_at"):
            continue
        escalations = asked.get(p.get("id"))
        if escalations and not escalations & still_open:
            continue
        subject = thread_of.get(p.get("id"))
        if subject:
            out = [q for q in out if thread_of.get(q.get("id")) != subject]
        out.append(p)
    return out


def _definition_text(ws: Path, bot_id: str) -> Optional[str]:
    """``bot.yaml`` as it is on disk, or None for a link or a file that cannot be read."""
    from core.bots.definition import DEFINITION_FILE, bot_dir
    path = bot_dir(ws, bot_id) / DEFINITION_FILE
    try:
        return None if path.is_symlink() else path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _detail(defn, ready: dict[str, str], waiting: dict[str, Optional[frozenset]]) -> dict:
    """One Bot's page. *ready*: ``_ready``'s answer; *waiting*: ``_waiting``'s. Blocking."""
    from core.bots import ledger, loops, store
    ws, bot_id = _workspace(), defn.id
    summary = ledger.summary_for(bot_id)
    accepted = store.get_accepted(bot_id)
    from core.bots.inputs import accepted_inputs
    have = accepted_inputs(accepted) & set(defn.inputs)
    from core.bots import record_hashes
    try:
        changed = record_hashes.changed(bot_id)
    except record_hashes.RecordsUnchecked:
        changed = []
    return {
        **_card(defn, waiting),
        # the inputs the page can add with one click: every kind whose source is connected
        # and that a wake does not read (taken away earlier, or named in bot.yaml but never
        # accepted); "add" calls POST /{id}/inputs/{kind}
        "offers": [k for k, i in plugins.inputs().items() if i.add and ready.get(k) == "" and k not in have],
        # the inputs it cannot be without
        "kept_inputs": [k for k, i in plugins.inputs().items() if i.kept_by == bot_id],
        "definition": {"inputs": defn.inputs,
                       "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers],
                       "measures": defn.measures, "report": defn.report,
                       "problems": defn.problems},
        "goal": store.get_goal(bot_id),
        # what it works to while the person has set no goal: its definition's keeps line
        # (research.goal_line; never written as the person's)
        "goal_default": defn.keeps,
        "accepted": {"sop_sha": (accepted.get("sop") or {}).get("sha"),
                     "at": accepted.get("at"),
                     "inputs": [k for k in defn.inputs if k in have]},
        # what the plugins say of it (contract.Definition.view)
        **{k: v for _name, own in plugins.having("definition") for k, v in own.view(defn, accepted, summary).items()},
        # which protected records were changed outside this page (record_hashes), and
        # the accepted SOP whole when the acceptance is one of them: the person reads
        # what a confirm would keep
        "records_changed": changed,
        "accepted_sop": (accepted.get("sop") or {}).get("text") if "accepted" in changed else None,
        # bot.yaml whole when it is what changed: the person reads what a confirm keeps
        "definition_text": _definition_text(ws, bot_id) if "definition" in changed else None,
        "paused": store.is_paused(bot_id),
        # the SOP as it is now, with the hash Accept sends back
        "current": _current(ws, defn),
        "watch": store.get_watch(bot_id),
        # the wakes are ``/wakes``, the measures ``/report``: with them a
        # Bot that woke eight times a day for a year answered 480 KB on every read of its page
        "summary": {**{k: summary[k] for k in ("failure_streak", "open_items")},
                    # one row per thing asked (ledger.escalation_subject), as the card
                    # counts: Done on it closes every open one of its subject
                    "open_escalations": ledger.one_per_subject(summary["open_escalations"])},
        # what the person promised and what they wait for (core.bots.loops), oldest first
        "open_loops": loops.open_loops(bot_id),
        # shown whole: the person reads what the Bot proposes before accepting it; only
        # those still waiting (a decided one never brings the page back to it)
        "proposals": [{k: p.get(k) for k in ("id", "kind", "at", "text", "sha")}
                      for p in _waiting_proposals(bot_id)],
    }


@router.get("")
async def list_bots_route() -> list[dict]:
    return await _cards()


async def _roster(counted: bool = False) -> tuple[list[dict], bool]:
    from core.bots import roster
    mine = [roster.card(c) for c in await _cards()]
    own, readable = await roster.rows((b["id"] for b in mine), counted=counted)
    return [*mine, *own], readable


@router.get("/roster")
async def bots_roster() -> dict:
    """What the Bots page lists (``core.bots.roster``): ``{"bots": [...], "channels_readable"}``,
    the person's Bots (their cards, ``kind: bot``) and then the plugins' own, each with its
    ``group``. ``channels_readable`` false: the message sources could not be read, so
    some of those are missing, not absent. ``former``: the ids Bots had before, each with the one it has
    now, so that an old link opens it."""
    from core.bots import plugins
    bots, readable = await _roster()
    return {"bots": bots, "channels_readable": readable, "former": plugins.former()}


@router.get("/attention-count")
async def bots_attention_count() -> dict:
    """What the Bots nav card counts: each Bot's ``attention_count`` (core/bots/cards.py:
    replies, escalations, SOP proposals, records changed, a draft to enable) and whether
    it is a draft, ``{"bots": [{id, attention_count, draft}]}``. The list's own cards: the nav polls
    this while the app is open. A Bot's decisions are counted here and decided on
    the Bots page, never in Needs You (AGENT.md § Escalation, Needs You admission)."""
    bots, _readable = await _roster(counted=True)
    return {"bots": [{"id": r.get("id"), "attention_count": r.get("attention_count"),
                      "draft": bool(r.get("draft"))} for r in bots]}


@router.get("/inputs")
async def list_inputs_route() -> dict:
    """What a Bot can be put together from, which the s_bot-builder skill asks before it proposes one:
    ``{"inputs": [...]}``, every input there is (``core.bots.inputs.about``). ``connected``: the kinds
    with no ``why_not``, which is all an older copy of that skill reads."""
    from core.bots.inputs import about
    said = await _nav(about, await _ready())
    return {"inputs": said, "connected": sorted(i["kind"] for i in said if not i["why_not"])}


@router.get("/templates")
async def list_templates_route() -> list[dict]:
    """The templates a Bot can be added from (``core.bots.drafts.list_templates``)."""
    from core.bots.drafts import list_templates
    return await _nav(list_templates, _workspace())


@router.post("/templates/{template_id}")
async def add_from_template_route(template_id: str, request: Request) -> dict:
    """The person adds a Bot from a template: its files are copied and it is a draft
    (``drafts.add_from_template``); nothing protected is written, nothing runs."""
    _the_person(request, "adding a Bot")
    from core.bots import drafts
    try:
        bot_id = await _nav(drafts.add_from_template, _workspace(), template_id)
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_added", "message": str(exc)})
    return {"id": bot_id}


@router.get("/{bot_id}")
async def get_bot(bot_id: str) -> dict:
    await _nav(_bot_or_404, bot_id)
    definitions = await _nav(_definitions, bot_id)
    ready, waiting = await _ready(), await _waiting(definitions)
    return await _nav(_detail, definitions[0], ready, waiting)


#: a page of wakes, and the readings of a measure's line (it is drawn 96 px wide)
WAKES_PAGE = 20
LINE_POINTS = 96


@router.get("/{bot_id}/wakes")
async def bot_wakes(bot_id: str, before: Optional[str] = Query(None, max_length=200),
                    limit: int = Query(WAKES_PAGE, ge=1, le=100)) -> dict:
    """A page of the Bot's wakes, newest first: ``{"wakes": [...], "more"}``. ``before``: the
    wake the last page ended with (one the ledger no longer holds: nothing earlier is left)."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import ledger
    wakes = (await _nav(lambda: ledger.read_ledger(bot_id, kinds=("wake",))))[::-1]
    start = next((i + 1 for i, w in enumerate(wakes) if w.get("wake") == before), len(wakes)) if before else 0
    return {"wakes": wakes[start:start + limit], "more": len(wakes) > start + limit}


def _report(bot_id: str) -> dict:
    from core.bots import ledger
    from core.bots.definition import load_bot
    from core.bots.report import weekly_report
    series = ledger.summary_for(bot_id)["measures"]
    lines = {}
    for name, points in series.items():
        values = [p["value"] for p in points]
        step = max(1.0, (len(values) - 1) / (LINE_POINTS - 1))
        lines[name] = [values[round(i * step)] for i in range(min(len(values), LINE_POINTS))]
    return {"report": weekly_report(bot_id, definition_measures=tuple(load_bot(_workspace(), bot_id).measures)),
            "lines": lines}


@router.get("/{bot_id}/report")
async def bot_report(bot_id: str) -> dict:
    """The Bot's weekly report (``core.bots.report``) and the line of each measure: its
    readings, oldest first, at most ``LINE_POINTS`` evenly spaced ones, the first and the
    last among them."""
    await _nav(_bot_or_404, bot_id)
    return await _nav(_report, bot_id)


@router.put("/{bot_id}/goal")
async def put_goal(bot_id: str, body: GoalIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's goal")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        goal = await _nav(lambda: store.set_goal(bot_id, body.said))
    except store.GoalError as exc:
        # logged: a goal is what every wake waits for, and a save refused must be findable
        logger.info("bots: the goal of %s was not set (%s)", bot_id, exc)
        raise HTTPException(status_code=422, detail={"code": "goal_not_verified", "message": str(exc)})
    logger.info("bots: the goal of %s was set (%s)", bot_id, goal.get("source"))
    return {"goal": goal}


@router.put("/{bot_id}/watch")
async def put_watch(bot_id: str, body: WatchIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's watch list")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        watch = await _nav(store.set_watch, bot_id, body.model_dump())
    except store.WatchError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_watch", "message": str(exc)})
    return {"watch": watch}


class _NotShown(Exception):
    """The files are not what the page showed (accept: 409)."""


#: how store.accept says the files changed between its read and its write
_CHANGED_WORDS = "changed after you opened it"


def _accept(bot_id: str, body: AcceptIn) -> dict:
    """``store.accept`` of what the page showed (``AcceptIn``): the SOP (or the proposal's
    text) is compared with its hash here first, and store.accept compares it again right
    before it records. Raises _NotShown, LookupError (no such waiting proposal) or
    AcceptError."""
    from core.bots import store
    ws = _workspace()
    if body.proposal_id is not None:
        waiting = {p.get("id"): p for p in _waiting_proposals(bot_id)}
        if body.proposal_id not in waiting:
            raise LookupError("no such proposal waiting")
        if body.proposal_sha != waiting[body.proposal_id].get("sha"):
            raise _NotShown("this is not the proposal you were shown: open the page again")
    elif body.sop_sha != _current(ws, _definitions(bot_id)[0])["sop"]["sha"]:
        raise _NotShown("the SOP changed after you opened the page: open it again")
    return store.accept(ws, bot_id, body.proposal_id, body.proposal_sha,
                        expect=body.sop_sha if body.proposal_id is None else body.proposal_sha,
                        **body.shown())


@router.post("/{bot_id}/accept")
async def accept(bot_id: str, body: AcceptIn, request: Request) -> dict:
    """The person accepts what the page showed: the SOP with the hash in ``current``
    (``sop_sha``), or a proposal with the hash of its text. Anything else on disk now is refused (409), nothing recorded;
    so is an acceptance while a protected record changed outside the Bots page (409
    ``records_changed``, ``kinds``: the person confirms them first)."""
    _the_person(request, "accepting a Bot's SOP")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor, store
    if body.proposal_id is None and not body.sop_sha:
        raise HTTPException(status_code=422, detail={
            "code": "not_shown", "message": "open the Bot page again: Accept sends what it showed"})
    try:
        record = await _nav(_accept, bot_id, body)
    except _NotShown as exc:
        raise HTTPException(status_code=409, detail={"code": "changed", "message": str(exc)})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    except store.RecordsChanged as exc:
        # records written outside the Bots page: the person confirms them first
        raise HTTPException(status_code=409, detail={"code": "records_changed", "message": str(exc),
                                                     "kinds": exc.kinds})
    except store.AcceptError as exc:
        if _CHANGED_WORDS in str(exc):
            raise HTTPException(status_code=409, detail={"code": "changed", "message": str(exc)})
        raise HTTPException(status_code=422, detail={"code": "not_accepted", "message": str(exc)})
    if body.proposal_id:
        # the escalation that asked for this SOP is answered (Needs You drops it)
        await _nav(executor.close_escalations_for_proposal, bot_id, body.proposal_id)
    return {"sop_sha": record["sop"]["sha"], "at": record["at"]}


def _add_input(bot_id: str, kind: str, ready: dict[str, str]) -> dict:
    from core.bots import store
    given = plugins.inputs().get(kind)
    if given is None:
        raise store.AcceptError(f"unknown input {kind!r}")
    why = ready.get(kind, "nothing") if given.add else "nothing"
    if why:
        raise store.AcceptError(why if why != "nothing" else f"{kind} has no source connected")
    return store.add_input(_workspace(), bot_id, kind)


@router.post("/{bot_id}/inputs/{kind}")
async def add_input_route(bot_id: str, kind: str, request: Request) -> dict:
    """The person adds an input to their Bot (``store.add_input``): any input kind whose
    source is connected (``_ready``), also one taken away before (its ledger cursor
    stayed, so it reads on) or one ``bot.yaml`` names that was never accepted."""
    _the_person(request, "adding an input to a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        record = await _nav(_add_input, bot_id, kind, await _ready())
    except store.AcceptError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_added", "message": str(exc)})
    return {"inputs": record.get("inputs") or []}


@router.get("/{bot_id}/draft")
async def get_draft(bot_id: str) -> dict:
    """What a draft's enable form shows, all of it (``drafts.draft_view``). Read only."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    return await _nav(drafts.draft_view, _workspace(), bot_id)


class ChatDraftIn(BaseModel):
    goal_said: str = Field(..., max_length=4000)


@router.post("/{bot_id}/draft")
async def make_chat_draft(bot_id: str, body: ChatDraftIn, request: Request) -> dict:
    """The chat skill ``s_bot-builder`` asks for the draft of the Bot it wrote
    (``drafts.make_chat_draft``). Only a chat session's own caller key (an owner's, not a
    channel peer's): the draft's ``owner_session`` is that session, never one the body
    names. Writes ``draft.json`` only; nothing protected."""
    caller = caller_identity.of_request(request)
    if caller.kind != "agent" or not caller.id or caller.restricted:
        raise HTTPException(status_code=403, detail={
            "code": "not_a_chat", "message": "a draft is made from your own chat session"})
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    try:
        draft = await _nav(drafts.make_chat_draft, _workspace(), bot_id, caller.id,
                           body.goal_said)
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_a_draft", "message": str(exc)})
    return {"draft": bot_id, "goal_event": draft["goal_event"]}


class EnableIn(_Shown):
    goal: str
    sop_sha: str
    goal_from: Literal["chat", "typed"] = "typed"
    #: the hash of the bot.yaml the form showed (``drafts.draft_view``)
    definition_sha: str


@router.post("/{bot_id}/enable")
async def enable_route(bot_id: str, body: EnableIn, request: Request) -> dict:
    """The person enables a draft (``drafts.enable``): goal and acceptance in one go, each
    recorded with its hash; any step failing leaves it a draft."""
    _the_person(request, "enabling a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    try:
        ws = _workspace()
        return await _nav(lambda: drafts.enable(
            ws, bot_id, body.goal, body.sop_sha, body.goal_from,
            definition_sha=body.definition_sha, **body.shown()))
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_enabled", "message": str(exc)})


@router.post("/{bot_id}/records/confirm")
async def confirm_records(bot_id: str, request: Request) -> dict:
    """The person looked at a Bot whose records were changed outside this page and keeps
    them as they are (``core.bots.record_hashes.confirm``): the Bot wakes again."""
    _the_person(request, "confirming a Bot's records")
    await _nav(_bot_or_404, bot_id)
    from core.bots import record_hashes
    try:
        kinds = await _nav(record_hashes.confirm, bot_id)
    except record_hashes.RecordsUnchecked:
        raise HTTPException(status_code=503, detail={"code": "unchecked",
                                                     "message": "the records cannot be checked right now"})
    return {"confirmed": kinds}


@router.delete("/{bot_id}/inputs/{kind}")
async def remove_input_route(bot_id: str, kind: str, request: Request) -> dict:
    """The person takes an input away from their Bot (``store.remove_input``: its triggers
    go with it, its ledger cursor stays; never the last input, and never one the Bot cannot be
    without, ``manifest.Input.kept_by``)."""
    _the_person(request, "taking an input away from a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    given = plugins.inputs().get(kind)
    if given is not None and given.kept_by == bot_id:
        raise HTTPException(status_code=422, detail={
            "code": "not_removed", "message": f"this Bot always reads its {kind}: pause it instead"})
    try:
        record = await _nav(store.remove_input, _workspace(), bot_id, kind)
    except store.AcceptError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_removed", "message": str(exc)})
    return {"inputs": record.get("inputs") or []}


@router.post("/{bot_id}/escalations/{escalation}/close")
async def close_escalation(bot_id: str, escalation: str, body: CloseIn, request: Request) -> dict:
    """The person answered or dismissed what the Bot asked (its one Needs You REVIEW)."""
    _the_person(request, "answering a Bot's escalation")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(executor.close_escalation, bot_id, escalation, body.why):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open escalation"})
    return {"closed": escalation}


def _decline(bot_id: str, proposal_id: str) -> Optional[int]:
    """Decline a waiting proposal and close every open escalation that asks for it: how
    many were closed, or None when no such proposal waits."""
    from core.bots import executor, store
    if proposal_id not in {p.get("id") for p in _waiting_proposals(bot_id)}:
        return None
    if not store.decline_proposal(bot_id, proposal_id):
        return None
    # the escalations that asked for this proposal, as on accept (not every one of the same
    # subject: another pending proposal of the same text keeps its own)
    return executor.close_escalations_for_proposal(bot_id, proposal_id, why="declined")


@router.post("/{bot_id}/proposals/{proposal_id}/decline")
async def decline_proposal(bot_id: str, proposal_id: str, request: Request) -> dict:
    """The person declines an SOP the Bot proposed: the proposal is marked declined
    (``store.decline_proposal``), ``SOP.md`` stays, and the escalation that asked for it is
    closed (Needs You drops it)."""
    _the_person(request, "declining a Bot's SOP proposal")
    await _nav(_bot_or_404, bot_id)
    closed = await _nav(_decline, bot_id, proposal_id)
    if closed is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such proposal waiting"})
    return {"declined": proposal_id, "closed": closed}


@router.post("/{bot_id}/loops/{item}/close")
async def close_loop(bot_id: str, item: str, body: LoopCloseIn, request: Request) -> dict:
    """The person closed an open loop (you promised / you wait for) on the Bot page."""
    by = _the_person(request, "closing a Bot's open loop")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    why = f"closed on the Bot page: {body.why}"
    if not await _nav(lambda: executor.close_loop(bot_id, item, why, by=by)):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open loop"})
    return {"closed": item}


@router.post("/{bot_id}/tracked/{item}/close")
async def close_tracked(bot_id: str, item: str, body: TrackedCloseIn, request: Request) -> dict:
    """The person closed something the Bot keeps track of (an open item that is not an open
    loop, ``executor.close_tracked``); an open loop is closed by its own route."""
    by = _the_person(request, "closing what a Bot keeps track of")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    why = f"closed on the Bot page: {body.why}"
    if not await _nav(lambda: executor.close_tracked(bot_id, item, why, by=by)):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such tracked item open"})
    return {"closed": item}


async def _set_paused(bot_id: str, paused: bool, request: Request) -> dict:
    _the_person(request, "pausing or resuming a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    await _nav(store.set_paused, bot_id, paused)
    if not paused:
        await _catch_up(bot_id)
    for name, told in plugins.having("paused"):
        try:
            await told(bot_id, paused)
        except Exception:  # noqa: BLE001 — it is written, and each reads it before it acts
            logger.warning("bots: the plugin %s could not be told that %s was paused or resumed", name, bot_id,
                           exc_info=True)
    definitions = await _nav(_definitions, bot_id)
    waiting = await _waiting(definitions)
    return await _nav(_card, definitions[0], waiting)      # the list's card


async def _catch_up(bot_id: str) -> None:
    """Ask the Bot runtime to check a resumed Bot now (``triggers.check_now``): what came
    in while it was paused is past its cursor, so it is outstanding and wakes it; nothing
    outstanding wakes nothing. A hint only: the runtime's next check finds the same work.
    Never raises: the resume stands."""
    from core.bots import triggers
    try:
        triggers.check_now(bot_id=bot_id)
    except Exception:  # noqa: BLE001 — the next check wakes it; it was resumed
        logger.warning("bots: %s resumed, not checked now", bot_id, exc_info=True)


@router.post("/{bot_id}/pause")
async def pause(bot_id: str, request: Request) -> dict:
    return await _set_paused(bot_id, True, request)


@router.post("/{bot_id}/resume")
async def resume(bot_id: str, request: Request) -> dict:
    return await _set_paused(bot_id, False, request)
