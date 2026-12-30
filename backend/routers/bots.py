"""Bots API (design docs/design/2026-11-27-bots.md §3, §9): the Bots page and its changes.

Reads (any caller): ``GET /api/bots`` (each Bot with its status), ``GET /api/bots/{id}``
(definition, goal, acceptance, status, what is open in its ledger, the watch list, the SOP
as it is now with its hash (``current``: what Accept accepts), and the proposals still
waiting (not accepted, not declined, and not one whose escalation the person closed)),
``GET /api/bots/{id}/wakes`` (its wakes by page, newest first) and ``GET
/api/bots/{id}/report`` (its weekly report, ``core.bots.report``, and each measure's line):
a page that shows the Bot's work never reads its history,
``GET /api/bots/review-sources`` (each code-review source, whether
it is set up here and its last health report, never an option or a secret). One read is
the person's only: ``GET /api/bots/{id}/reviews?days=7`` (a review Bot's reviewed changes
with their state as the Bot runtime keeps it fresh in the background with the person's own
logins, ``core.bots.review_live``, never read from the source when the page opens; the
advice and the person's choices, ``core.bots.review_table``; 403 for anyone else).

Each card's status is ``runner.bot_status``'s state. ``status_reason`` is the English
sentence; ``status_code`` and ``status_params`` are what the page translates. Each
card also says how many things wait for the person (``attention_count``),
``core.bots.cards``: from one ledger read of the Bot, and for the Inbox Bot the Inbox's
reply threads, read once for the whole list (design 2026-12-01-bots-entry-closeout §5.3).

Changes, one route each: ``PUT /{id}/goal``, ``PUT /{id}/watch`` (the
people and projects the person wants to hear about), ``PUT /{id}/publish`` (whether a review
Bot publishes its comments once a review is done or leaves them as drafts,
``core.bots.store.publishes``; 409 for a draft or a Bot that reviews nothing),
``POST /{id}/accept``
(the SOP whose hash the page showed, or a proposed SOP whose text hash the page showed; a
body without it is refused with 422, another text with 409), ``POST /{id}/escalations/{escalation}/close`` (the person answered what the Bot
asked), ``POST /{id}/loops/{item}/close`` (the person closed an open loop, design §8.2 C),
``POST /{id}/tracked/{item}/close`` (the person closed something the Bot keeps track of
that is not an open loop, ``executor.close_tracked``),
``POST /{id}/reviews/refresh`` (read the reviewed changes' state now, in the background:
it returns at once), ``POST /{id}/reviews/choice`` (the person's choice about one comment
or kept item of the Work page, recorded in the ledger),
``POST /{id}/pause`` and ``/resume``, ``POST /{id}/inputs/{kind}`` (the person adds an
input the Bot does not read, again after taking it away or one ``bot.yaml`` names that was
never accepted: any input kind whose source is ready, the checks the seed makes, offered in
the page's ``offers``; the SOP stays as accepted), ``DELETE /{id}/inputs/{kind}`` (never the
Inbox Bot's ``inbox``), ``POST /{id}/proposals/{proposal}/decline`` (the person declines
an SOP the Bot proposed: it is marked declined and its escalation closed),
``PUT /review-sources/crux`` (the internal review system's alias and host,
and whether the person's own changes are read too (``own_changes``),
saved by ``crux.set_alias`` only after one queue read with them works; a refused value or a
failed read is 422 with the reason; its two small option-file accesses are crux's own, on
the event loop). Each one is the person's decision
(``core.caller_identity.require_person`` on the request's caller, 403 for anyone else): no
agent CLI, job or script SwarmAI started can change a Bot, and a route that records who
decided passes the caller's label (``person``) to the executor. What they write is the
protected store (``core.bots.store``), which no session can write either. Each save of the
crux options is logged, and so is its refusal, so a save that never arrived can be told
from one that was refused. A Bot has no other permission setting (core.bots.actions): there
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

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, StrictBool

from core import caller_identity

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"])


class GoalIn(BaseModel):
    said: str = Field(..., min_length=1, max_length=4000)


class AcceptIn(BaseModel):
    proposal_id: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the proposal text the page showed: only that text is accepted
    proposal_sha: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the SOP text the page showed (the page's ``current``), needed when no
    #: proposal is accepted
    sop_sha: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the review method's text the page showed (``current.method``): only
    #: that text is accepted; absent, the copy accepted before stays (none: refused)
    method_sha: Optional[str] = Field(None, max_length=64)


class WatchIn(BaseModel):
    people: list[str] = Field(default_factory=list, max_length=50)
    projects: list[str] = Field(default_factory=list, max_length=50)


class PublishIn(BaseModel):
    publish: StrictBool


class CloseIn(BaseModel):
    why: Literal["answered", "dismissed"] = "answered"


class LoopCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class TrackedCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class ReviewChoiceIn(BaseModel):
    #: the item id the table gave (``core.bots.review_table``, choices)
    item: str = Field(..., min_length=1, max_length=400)
    choice: Literal["no_follow", "todo", "handed", "ignore", "sent", "fixed", "not_fixed"]


class CruxSourceIn(BaseModel):
    #: checked by ``crux.set_alias`` (its own shapes); the bounds only keep a body small
    alias: str = Field(..., max_length=200)
    host: str = Field(..., max_length=300)
    #: also read the person's own queue page (``crux`` module docstring, Queue); off
    #: until the person turns it on, and a body without it keeps the saved choice
    own_changes: Optional[bool] = None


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


#: the replies-waiting keys of a Bot that is not the Inbox Bot: none apply (cards.waiting_keys)
_NO_REPLIES: frozenset = frozenset()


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


def _review_keys(bot_id: str, defn) -> Optional[frozenset]:
    """What waits for the person on a review Bot's page (``review_table.waiting``), as
    attention keys; none for any other Bot, None when its table cannot be computed."""
    if "code_review" not in defn.inputs:
        return _NO_REPLIES
    from core.bots import review_table
    try:
        return frozenset(review_table.waiting(_review_table(bot_id, review_table.DAYS)["rows"]))
    except Exception as exc:  # noqa: BLE001 — unknown, never a smaller count
        logger.info("bots: the reviewed changes of %s cannot be read (%s)", bot_id, type(exc).__name__)
        return None


def _card(bot_id: str, reply_keys: Optional[frozenset] = _NO_REPLIES) -> dict:
    """One Bot's card. *reply_keys*: the Inbox's reply-waiting keys for the Inbox Bot (None:
    the Inbox could not be read).
    One read of the ledger gives the status and the count. Blocking."""
    from core.bots import cards, drafts, ledger, store
    from core.bots.definition import load_bot
    from core.bots.runner import bot_status
    from core.bots.templates import INBOX_BOT
    ws = _workspace()
    defn = load_bot(ws, bot_id)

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
    facts = cards.card_facts(
        bot_id, open_escalations=summary["open_escalations"],
        inbox_reply_keys=reply_keys if bot_id == INBOX_BOT else _review_keys(bot_id, defn),
        proposals=proposals, draft=draft, changed=None if draft else _changed_fact(bot_id, status))
    return {"id": bot_id, "name": defn.name or bot_id, "keeps": defn.keeps,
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


def _list(reply_threads: Optional[frozenset] = None) -> list[dict]:
    """Every Bot's card; *reply_threads*: the Inbox's reply-waiting threads, read once for
    the list (None: they could not be read)."""
    from core.bots.definition import list_bots
    return [_card(b, reply_threads) for b in list_bots(_workspace())]


async def _reply_threads() -> Optional[frozenset]:
    """The attention keys of what waits for the person in the Inbox (cards.waiting_keys): a
    thread that waits on their reply, and what they must do within the week
    (``core.inbox.agenda``: notices that are one thing to do count once). None when they
    cannot be read."""
    from core.inbox.agenda import week_keys
    from core.inbox.bot_input import thread_id
    from core.inbox.owners import INBOX
    from database import db
    try:
        threads = await db.inbox_reply_threads(INBOX)
        due = week_keys(await db.inbox_list_items("aware", owner=INBOX))     # the page's own rows
    except Exception as exc:  # noqa: BLE001 — unreadable: the Inbox Bot's count is unknown
        logger.info("bots: what waits in the Inbox cannot be read (%s)", type(exc).__name__)
        return None
    return frozenset(f"reply:{thread_id(s, k)}" for s, k in threads) | due


#: the input kinds in the order the page offers them
_INPUT_ORDER = ("inbox", "calendar")
#: why an input whose source is not connected cannot be added
_NOT_READY = {"inbox": "the Inbox needs a work channel (Slack or mail) connected",
              "calendar": "the calendar needs an Outlook mail source in the Inbox"}


async def _ready_kinds() -> frozenset:
    """The input kinds whose source is connected here, by the checks the Inbox Bot's seed
    makes: ``inbox`` when a conversation source is connected (``connect.seed_if_connected``),
    ``calendar`` when an Outlook mail source is (``calendar.has_outlook_source``)."""
    from core.inbox.models import SourceCategory
    from core.inbox.owners import INBOX, owner_of
    from core.inbox.sources.calendar import has_outlook_source
    from database import db
    ready = set()
    try:
        rows = [r for r in await db.inbox_list_sources() if owner_of(r.get("kind")) == INBOX]
    except Exception as exc:  # noqa: BLE001 — unreadable: nothing is offered now
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        rows = []
    if any(r.get("category") == SourceCategory.CONVERSATION.value for r in rows):
        ready.add("inbox")
    if await _nav(has_outlook_source):
        ready.add("calendar")
    return frozenset(ready)


def _input_order() -> list[str]:
    from core.bots.inputs import INPUT_KINDS
    return [*[k for k in _INPUT_ORDER if k in INPUT_KINDS], *sorted(INPUT_KINDS - set(_INPUT_ORDER))]


def _read_sop(path: Path) -> Optional[str]:
    """``SOP.md`` as ``store.accept`` reads it (so its hash is the one accept compares), or
    None for a link or a file that cannot be read."""
    try:
        if path.is_symlink():
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _current(ws: Path, bot_id: str) -> dict:
    """The SOP as it is on disk now, with the sha256 of its text ``store.accept`` records:
    what Accept accepts."""
    import hashlib
    from core.bots.definition import SOP_FILE, bot_dir
    sop = _read_sop(bot_dir(ws, bot_id) / SOP_FILE)
    from core.bots import method as review_method
    from core.bots.definition import load_bot
    name = load_bot(ws, bot_id).method
    current_method = None
    if name:
        # the review method as its skill holds it now: what Accept copies (``method_sha``)
        try:
            current_method = review_method.read_method(name)
        except review_method.MethodError as exc:
            current_method = {"name": name, "text": None, "sha": None, "why": str(exc)}
    out = {"sop": {"text": sop,
                   "sha": hashlib.sha256(sop.encode("utf-8")).hexdigest() if sop is not None else None}}
    if name:
        out["method"] = current_method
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


def _method_view(defn, accepted: dict) -> Optional[dict]:
    """``{name, text, sha, newer, upstream_sha, why}`` of the accepted method copy, None for
    a Bot without a method (``core.bots.method.drift``)."""
    from core.bots import method as review_method
    if not defn.method:
        return None
    copy = accepted.get("method") if isinstance(accepted.get("method"), dict) else {}
    copy = copy if copy.get("name") == defn.method else {}
    drift = review_method.drift(accepted, defn.method) or {}
    return {"name": defn.method, "text": copy.get("text"), "sha": copy.get("sha"),
            "newer": drift.get("newer", False), "upstream_sha": drift.get("upstream_sha"),
            "why": drift.get("why", "")}


def _review_view(defn, accepted: dict) -> dict:
    """``method``, ``review_scope``, ``review`` (its bar, bot.yaml ``review``) and
    ``every_change`` (``{source: since when}`` of the sources of which it reviews every change
    now, ``method.every_change_since``) of a Bot that reviews (it names a method or reads
    ``code_review``), and for an enabled one that
    reads ``code_review`` ``publish`` (the person's choice, ``store.publishes``); nothing for
    any other Bot."""
    from core.bots import drafts, store
    from core.bots.inputs import CODE_REVIEW
    from core.bots.method import every_change_since
    if not defn.method and CODE_REVIEW not in defn.inputs:
        return {}
    return {"method": _method_view(defn, accepted),
            "review_scope": list(accepted.get("review_scope") or []),
            "review": defn.review.to_dict(),
            "every_change": every_change_since(accepted, defn.review.every_change_from),
            **({"publish": store.publishes(defn.id)}
               if CODE_REVIEW in defn.inputs and not drafts.is_draft(_workspace(), defn.id) else {})}


def _detail(bot_id: str, ready: frozenset = frozenset(),
            reply_threads: Optional[list] = None) -> dict:
    """One Bot's page. *ready*: the input kinds whose source is connected (``_ready_kinds``); *reply_threads*: the Inbox's
    reply-waiting threads for the Inbox Bot's count (None: unread), as the list has them.
    Blocking."""
    from core.bots import ledger, loops, store
    from core.bots.definition import load_bot
    ws = _workspace()
    defn = load_bot(ws, bot_id)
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
        **_card(bot_id, reply_threads),
        # the inputs the page can add with one click: every kind whose source is connected
        # and that a wake does not read (taken away earlier, or named in bot.yaml but never
        # accepted); "add" calls POST /{id}/inputs/{kind}
        "offers": [k for k in _input_order() if k in ready and k not in have],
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
        # a review Bot's accepted method (the copy that runs) and whether its skill holds a
        # newer one (shown, never a change of the Bot: core.bots.method), and the packages
        # or repositories it reviews (design 2026-12-08-bots-review §3.6, §8); a Bot that
        # does not review has neither key, its page as before
        **_review_view(defn, accepted),
        # which protected records were changed outside this page (record_hashes), and
        # the accepted SOP whole when the acceptance is one of them: the person reads
        # what a confirm would keep
        "records_changed": changed,
        "accepted_sop": (accepted.get("sop") or {}).get("text") if "accepted" in changed else None,
        # bot.yaml whole when it is what changed: the person reads what a confirm keeps
        "definition_text": _definition_text(ws, bot_id) if "definition" in changed else None,
        "paused": store.is_paused(bot_id),
        # the SOP as it is now, with the hash Accept sends back
        "current": _current(ws, bot_id),
        "watch": store.get_watch(bot_id),
        # a wake of late reviewed a change: what it published stays listed once the review
        # input is taken away. The wakes are ``/wakes``, the measures ``/report``: with them a
        # Bot that woke eight times a day for a year answered 480 KB on every read of its page
        "reviewed": any(isinstance(a, dict) and a.get("kind") == "review"
                        for w in summary["last_wakes"] for a in w.get("actions") or []),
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
    from core.bots.definition import list_bots
    from core.bots.templates import INBOX_BOT
    bots = await _nav(list_bots, _workspace())
    # the Inbox's reply threads: once for the list, only when there is an Inbox Bot
    replies = await _reply_threads() if INBOX_BOT in bots else frozenset()
    return await _nav(_list, replies)


async def _inbox_alone(bots: set[str]) -> list[dict]:
    """The Inbox's own row when its Bot is not among *bots* (``core.bots.roster.inbox_alone``)."""
    from core.bots import roster
    from core.bots.templates import INBOX_BOT
    row = None if INBOX_BOT in bots else await roster.inbox_alone(await _reply_threads())
    return [row] if row else []


@router.get("/roster")
async def bots_roster() -> dict:
    """What the Bots page lists (``core.bots.roster``): ``{"bots": [...], "channels_readable"}``,
    the person's Bots (their cards, ``kind: bot``) and then the channel Bots, each with its
    ``group``. ``channels_readable`` false: the Inbox's store could not be read, so the
    channel Bots are missing, not absent. The publishing Bots do not come from it."""
    from core.bots import roster
    mine = [{**card, "kind": "bot", "group": roster.WORK, "waiting": card.get("attention_count"),
             "fresh": 0} for card in await list_bots_route()]
    try:
        channels, readable = [*await _inbox_alone({b["id"] for b in mine}), *await roster.channel_bots()], True
    except Exception as exc:  # noqa: BLE001 — the person's own Bots still list
        logger.warning("bots: the channel Bots cannot be read (%s)", type(exc).__name__)
        channels, readable = [], False
    try:
        publishing = await _nav(roster.publishing_bots)
    except Exception as exc:  # noqa: BLE001 — the other Bots still list
        logger.warning("bots: the publishing Bots cannot be read (%s)", type(exc).__name__)
        publishing = []
    return {"bots": [*mine, *roster.with_publishing(channels, publishing)], "channels_readable": readable}


@router.get("/attention-count")
async def bots_attention_count() -> dict:
    """What the Bots nav card counts: each Bot's ``attention_count`` (core/bots/cards.py:
    replies, escalations, SOP proposals, records changed, a draft to enable) and whether
    it is a draft, ``{"bots": [{id, attention_count, draft}]}``. The list's own cards: the nav polls
    this while the app is open. A Bot's decisions are counted here and decided on
    the Bots page, never in Needs You (AGENT.md § Escalation, Needs You admission)."""
    from core.bots.definition import list_bots
    from core.bots.templates import INBOX_BOT
    bots = await _nav(list_bots, _workspace())
    replies = await _reply_threads() if INBOX_BOT in bots else frozenset()
    rows = await _nav(_list, replies)
    try:
        rows = [*rows, *await _inbox_alone(set(bots))]
    except Exception as exc:  # noqa: BLE001 — the other Bots still count
        logger.warning("bots: the Inbox cannot be read (%s)", type(exc).__name__)
    return {"bots": [{"id": r.get("id"), "attention_count": r.get("attention_count"),
                      "draft": bool(r.get("draft"))} for r in rows]}


@router.get("/inputs")
async def list_inputs_route() -> dict:
    """``{"connected": [kinds]}``: the inputs a Bot could read on this machine now (the
    s_bot-builder skill asks before it proposes one)."""
    kinds = set(await _ready_kinds())
    if any(s["configured"] for s in await list_review_sources_route()):
        kinds.add("code_review")
    return {"connected": sorted(kinds)}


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


def _review_sources() -> list[dict]:
    """Each registered review source, whether it is set up here and its last health
    report (``inputs.health``: whether it could be read, the fix and why), and for the
    crux source whether it reads the person's own changes too (``own_changes``, so the
    page's checkbox starts as saved). No other option, no alias, no host, no secret.
    Blocking (a source's ``configured`` may look at the disk)."""
    from core.bots import inputs
    from core.bots.review_sources.crux import CruxReviewSource
    reports = {h["source"]: h for h in inputs.health() if h["kind"] == inputs.CODE_REVIEW}
    out = []
    for source, adapter in sorted(inputs.review_sources().items()):
        report = reports.get(source)
        row = {"source": source, "configured": inputs.source_configured(adapter),
               "health": {k: report[k] for k in ("ok", "fix", "why", "at")} if report else None}
        if isinstance(adapter, CruxReviewSource):
            row["own_changes"] = adapter.own_changes
        out.append(row)
    return out


@router.get("/review-sources")
async def list_review_sources_route() -> list[dict]:
    """The code-review sources for a review Bot's settings and the Add page (design 2026-12-08-bots-review §4)."""
    return await _nav(_review_sources)


@router.put("/review-sources/crux")
async def put_crux_review_source(body: CruxSourceIn, request: Request) -> dict:
    """The person sets the internal review system's alias and host, and whether their own
    changes are read too (design 2026-12-08-bots-review §4): ``crux.set_alias`` saves them
    only after one read of the queue with them succeeds (both pages when ``own_changes``
    is on), and the live source takes them at once. A refused value or a read
    that fails is 422 with the reason; nothing is saved then."""
    _the_person(request, "setting up the code-review source")
    from core.bots import settings
    try:
        options = await settings.set_crux_source(body.alias, body.host, body.own_changes)
    except Exception as exc:  # noqa: BLE001 — any failure is a refusal the page says, never a 500
        logger.info("bots: the crux set-up was refused (%s: %s)", type(exc).__name__, exc,
                    exc_info=not isinstance(exc, (ValueError, PermissionError, RuntimeError)))
        raise HTTPException(status_code=422, detail={"code": "not_saved",
                                                     "message": settings.crux_refusal(exc)})
    logger.info("bots: the crux source was saved on the page (own_changes %s)",
                options.get("own_changes") is True)
    return {"alias": options["alias"], "host": options["host"],
            "own_changes": options.get("own_changes") is True, "configured": True}


@router.get("/{bot_id}")
async def get_bot(bot_id: str) -> dict:
    await _nav(_bot_or_404, bot_id)
    from core.bots.templates import INBOX_BOT
    # the Inbox Bot's count reads the Inbox's reply threads, as the list does
    replies = await _reply_threads() if bot_id == INBOX_BOT else frozenset()
    return await _nav(_detail, bot_id, await _ready_kinds(), replies)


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


@router.get("/{bot_id}/published-comments")
async def published_comments(bot_id: str) -> dict:
    """Every comment the Bot published in the last 30 days, newest first, each with its
    change, link, revision and ref (``core.bots.review.published_comments``). Read only."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import ledger, review
    records = await _nav(ledger.read_ledger, bot_id)
    return {"comments": review.published_comments(records)}


@router.get("/{bot_id}/kept-comments")
async def kept_comments(bot_id: str) -> dict:
    """The checked comments a review kept for the person instead of drafting them (an
    older version's, set to leave drafting to them) in the last 30 days, newest review
    first (``core.bots.review.kept_comments``). Read only."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import ledger, review
    records = await _nav(ledger.read_ledger, bot_id)
    return {"comments": review.kept_comments(records)}


def _review_table(bot_id: str, days: int) -> dict:
    from core.bots import ledger, review_live, review_table
    return review_table.rows(ledger.read_ledger(bot_id), review_live.load(bot_id), days=days,
                             stale_s=review_live.stale_after_s(), late_s=review_live.late_after_s())


@router.get("/{bot_id}/reviews")
async def reviewed_changes(bot_id: str, request: Request, days: int = 7) -> dict:
    """The table on a review Bot's Work page (``core.bots.review_table``): one row per
    change it reviewed in the last *days* days (1-30), newest first, with the change's state
    as the Bot runtime last read it (``core.bots.review_live``: kept fresh in the
    background; this read never calls the review source), when it was read and whether
    that is stale, the advice computed by rule and the person's choices. ``refreshing``:
    a refresh of the stored state runs now. Only the person: the state was read with the
    person's own review-system logins (module docstring)."""
    _the_person(request, "reading a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from core.bots import review_live
    table = await _nav(_review_table, bot_id, days)
    table["refreshing"] = review_live.refreshing(bot_id)
    return table


@router.post("/{bot_id}/reviews/refresh")
async def refresh_reviewed_changes(bot_id: str, request: Request) -> dict:
    """The person asks for the state of the reviewed changes now: one refresh round of the
    store starts (or the one running is it) and this returns at once; the page reads the
    table again while ``refreshing`` says so (``core.bots.review_live.start``)."""
    _the_person(request, "refreshing a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from core.bots import review_live
    review_live.start(bot_id, asked=True)
    return {"refreshing": True}


@router.post("/{bot_id}/reviews/choice")
async def review_choice(bot_id: str, body: ReviewChoiceIn, request: Request) -> dict:
    """The person's choice about one comment or kept item on the Work page (不跟进, a ToDo
    made or a chat started to follow it up, 忽略, 发到 CR, fixed or not fixed since), recorded in the Bot's ledger
    (``executor.record_review_choice``); the page leaves the item out of its group from
    then on. 404 for an item the table does not show, or a choice that does not fit it."""
    by = _the_person(request, "recording a choice on a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    rec = await _nav(lambda: executor.record_review_choice(bot_id, body.item, body.choice, by=by))
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such item for that choice"})
    return {"item": body.item, "choice": body.choice}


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


def _set_publish(bot_id: str, publish: bool) -> Optional[bool]:
    """Record the choice; None for a Bot it means nothing for (a draft, or one that reviews
    nothing). Blocking."""
    from core.bots import drafts, store
    from core.bots.definition import load_bot
    from core.bots.inputs import CODE_REVIEW
    ws = _workspace()
    if drafts.is_draft(ws, bot_id) or CODE_REVIEW not in load_bot(ws, bot_id).inputs:
        return None
    return store.set_publish(bot_id, publish)


@router.put("/{bot_id}/publish")
async def put_publish(bot_id: str, body: PublishIn, request: Request) -> dict:
    _the_person(request, "choosing whether a Bot publishes its review comments")
    await _nav(_bot_or_404, bot_id)
    chosen = await _nav(_set_publish, bot_id, body.publish)
    if chosen is None:
        raise HTTPException(status_code=409, detail={"code": "not_a_review_bot",
                                                     "message": "this Bot reviews no changes"})
    logger.info("bots: %s %s its review comments from now on", bot_id, "publishes" if chosen else "drafts")
    return {"publish": chosen}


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
    elif body.sop_sha != _current(ws, bot_id)["sop"]["sha"]:
        raise _NotShown("the SOP changed after you opened the page: open it again")
    return store.accept(ws, bot_id, body.proposal_id, body.proposal_sha,
                        expect=body.sop_sha if body.proposal_id is None else body.proposal_sha,
                        method_sha=body.method_sha)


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


def _add_input(bot_id: str, kind: str, ready: frozenset) -> dict:
    from core.bots import store
    from core.bots.inputs import INPUT_KINDS
    if kind not in INPUT_KINDS:
        raise store.AcceptError(f"unknown input {kind!r}")
    if kind not in ready:
        raise store.AcceptError(_NOT_READY.get(kind, f"{kind} has no source connected"))
    return store.add_input(_workspace(), bot_id, kind)


@router.post("/{bot_id}/inputs/{kind}")
async def add_input_route(bot_id: str, kind: str, request: Request) -> dict:
    """The person adds an input to their Bot (``store.add_input``): any input kind whose
    source is connected (``_ready_kinds``), also one taken away before (its ledger cursor
    stayed, so it reads on) or one ``bot.yaml`` names that was never accepted."""
    _the_person(request, "adding an input to a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        record = await _nav(_add_input, bot_id, kind, await _ready_kinds())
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


class EnableIn(BaseModel):
    goal: str
    sop_sha: str
    goal_from: Literal["chat", "typed"] = "typed"
    #: the hash of the bot.yaml the form showed (``drafts.draft_view``)
    definition_sha: str
    #: the hash of the review method's text the form showed (``drafts.draft_view``'s
    #: ``method.sha``): required for a draft that names a method
    method_sha: Optional[str] = Field(None, max_length=64)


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
            definition_sha=body.definition_sha, method_sha=body.method_sha))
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
    go with it, its ledger cursor stays; never the last input, and never the Inbox Bot's
    Inbox: that Bot is the Inbox)."""
    _the_person(request, "taking an input away from a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    from core.bots.templates import INBOX_BOT
    if bot_id == INBOX_BOT and kind == "inbox":
        raise HTTPException(status_code=422, detail={
            "code": "not_removed", "message": "the Inbox Bot always reads the Inbox: pause it instead"})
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
    from core.bots.templates import INBOX_BOT
    await _nav(store.set_paused, bot_id, paused)
    if not paused:
        await _catch_up(bot_id)
    if bot_id == INBOX_BOT:
        # after the pause is written: a send that has not begun finds it, one that waits is stopped
        from core.inbox.auto_reply import engine as auto_reply
        if paused:
            await auto_reply.stop_all("paused")
        else:
            auto_reply.wake()
    # the card answered is the list's card: the Inbox Bot's count reads the Inbox's replies
    replies = await _reply_threads() if bot_id == INBOX_BOT else frozenset()
    return await _nav(_card, bot_id, replies)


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
