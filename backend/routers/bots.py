"""Bots API (design docs/design/2026-11-27-bots.md §3, §9): the Bots page and its changes.

Reads (any caller): ``GET /api/bots`` (each Bot with its status), ``GET /api/bots/{id}``
(definition, goal, policy, acceptance, status, the ledger summary, the watch list, the
weekly report (``core.bots.report``), the SOP and measure scripts as they are now with
their hashes (``current``: what Accept accepts), the proposals still waiting (not
accepted, not declined, and not one whose escalation the person closed), and the reply
classes with their evidence and the Bot's automatic replies, ``executor.reply_class_view``,
each last change with a reason code ``why_code``), ``GET /api/bots/brain-visibility``
(every Brain's mark), ``GET /api/bots/brain-harness`` (``shown`` / ``hidden`` for every
Brain under ``Projects/``: whether SwarmAI shows in its repositories,
``core.bots.store.brain_harness``),
``GET /api/bots/review-sources`` (each code-review source, whether
it is set up here and its last health report, never an option or a secret). One read is
the person's only: ``GET /api/bots/{id}/reviews?days=7`` (a review Bot's reviewed changes
with their state as the Bot runtime keeps it fresh in the background with the person's own
logins, ``core.bots.review_live``, never read from the source when the page opens; the
advice and the person's choices, ``core.bots.review_table``; 403 for anyone else). Each card says where the Bot runs (``home``: core/bots/runtime's
check, every unmet need in words) and what it delegates. A read never waits on a machine:
a Bot whose home is another place and whose last check is older than CHECK_FRESH_S gets
a check started in the background (never on the event loop's pools), and the card shows
the last known check with ``home_checking`` until it is done.

Each card's status is ``runner.bot_status``'s state, except ``cant_run`` for a Bot whose
home cannot run it only for now (code ``home_unavailable``: the machine is off or does not
answer; the runner keeps it ``not_started`` and never wakes it). ``status_reason`` is the
English sentence; ``status_code`` and ``status_params`` are what the page translates. Each
card also says how many things wait for the person (``attention_count``) and its headline
measure (``headline``), ``core.bots.cards``: from one ledger read of the Bot, and for the
Inbox Bot the Inbox's reply threads, read once for the whole list (design
2026-12-01-bots-entry-closeout §5.3).

Changes, one route each: ``PUT /{id}/policy``, ``PUT /{id}/goal``, ``PUT /{id}/watch`` (the
people and projects the person wants to hear about), ``POST /{id}/accept``
(the SOP and measure scripts whose hashes the page showed, or a proposed SOP whose text
hash the page showed, with the scripts' hashes; a body without them is refused with 422,
other files or text with 409), ``POST /{id}/escalations/{escalation}/close`` (the person answered what the Bot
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
``PUT /brain-visibility/{brain}`` (and ``POST /{id}/enable``'s ``brain_visibility``: the
Brains its policy reads that the person ticked on the form, set ``internal-ok`` before it
enables), ``PUT /brain-harness/{brain}`` (``shown`` or ``hidden``: whether SwarmAI shows
in the repositories the Brain binds, design 2026-12-15-brain-publication D2), ``PUT /review-sources/crux`` (the internal review system's alias and host,
and whether the person's own changes are read too (``own_changes``),
saved by ``crux.set_alias`` only after one queue read with them works; a refused value or a
failed read is 422 with the reason; its two small option-file accesses are crux's own, on
the event loop), and the permission
ladder's two (design §6.3, §20, B5): ``POST /{id}/reply-classes/approve`` (the person approves a
reply-class proposal: the only way a class becomes one the Bot sends itself) and
``POST /{id}/reply-classes/{class}/demote`` (the person recalled or edited an automatic
reply, or no longer wants the class: it stops at once). Each one is the person's decision
(``core.caller_identity.require_person`` on the request's caller, 403 for anyone else): no
agent CLI, job or script SwarmAI started can change what a Bot may do, and a route that
records who decided passes the caller's label (``person``) to the executor. What they
write is the protected store (``core.bots.store``), which no session can write either.
Each save of a Brain's visibility or harness, a policy or the crux options is logged, and so is its
refusal, so a save that never arrived can be told from one that was refused.

Three of them can also be changed from chat, still only as the person's decision:
``POST /chat-change`` (an agent session's caller) applies a Brain visibility, policy or
crux ``own_changes`` change only with the approval the person gave on the approval card in
that same session for exactly that change, through the same writers
(``core.bots.chat_change``, ``core.bot_change_gate``).

One route is a chat session's, not the person's: ``POST /{id}/draft`` (the skill
``s_bot-builder`` asks for the draft of the Bot it wrote in the workspace,
``core.bots.drafts.make_chat_draft``). Only an owner chat session's caller key; it writes
``Bots/<id>/draft.json`` and nothing protected, and the Bot is not started until the
person enables it here (``POST /{id}/enable``).

Every file read and write runs on the ``nav`` pool: never on the event loop, never on a
pool the chat path waits on (the reply-class evidence is the Inbox database's own async
reads).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import caller_identity

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"])


class PolicyIn(BaseModel):
    policy: dict[str, Any]


class GoalIn(BaseModel):
    said: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = Field(None, max_length=200)


class AcceptIn(BaseModel):
    proposal_id: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the proposal text the page showed: only that text is accepted
    proposal_sha: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the SOP text the page showed (the page's ``current``), needed when no
    #: proposal is accepted
    sop_sha: Optional[str] = Field(None, max_length=64)
    #: measure -> the sha256 of the script the page showed
    scripts: Optional[dict[str, str]] = None
    #: the sha256 of the review method's text the page showed (``current.method``): only
    #: that text is accepted; absent, the copy accepted before stays (none: refused)
    method_sha: Optional[str] = Field(None, max_length=64)


class WatchIn(BaseModel):
    people: list[str] = Field(default_factory=list, max_length=50)
    projects: list[str] = Field(default_factory=list, max_length=50)


class CloseIn(BaseModel):
    why: Literal["answered", "dismissed"] = "answered"


class LoopCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class TrackedCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class ApproveIn(BaseModel):
    #: the reply-class proposal (its escalation id) the page showed
    escalation: str = Field(..., min_length=1, max_length=64)


class DemoteIn(BaseModel):
    why: Literal["recalled", "edited", "not wanted"] = "not wanted"
    #: the automatic reply it is about, when the person demotes from one
    send: Optional[str] = Field(None, max_length=64)


_DEMOTE_WHY = {"recalled": "you recalled an automatic reply",
               "edited": "you edited an automatic reply after it went out",
               "not wanted": "you stopped it on the Bot page"}
#: a reply class's change, by its words (this table's and the executor's own), as the code
#: the page translates (``_reason_codes``); any other words have no code
_WHY_CODES = {_DEMOTE_WHY["recalled"]: "recalled", _DEMOTE_WHY["edited"]: "edited",
              _DEMOTE_WHY["not wanted"]: "not_wanted",
              "the counterpart answered your automatic reply with a correction": "correction",
              "you approved it on the Bot page": "approved"}
#: the card status of a Bot whose home cannot run it only for now (module docstring)
CANT_RUN = "cant_run"


class ReviewChoiceIn(BaseModel):
    #: the item id the table gave (``core.bots.review_table``, choices)
    item: str = Field(..., min_length=1, max_length=400)
    choice: Literal["no_follow", "todo", "ignore", "sent"]
    #: the ToDo made to follow it up (``todo`` only)
    todo: Optional[str] = Field(None, max_length=100)


class VisibilityIn(BaseModel):
    visibility: Literal["internal-ok", "owner-only"]


class HarnessIn(BaseModel):
    harness: Literal["shown", "hidden"]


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


#: the replies-waiting keys of a Bot that is not the Inbox Bot: none apply (cards.attention)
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


def _card(bot_id: str, checking: frozenset = frozenset(),
          reply_keys: Optional[frozenset] = _NO_REPLIES) -> dict:
    """One Bot's card. *checking*: the Bots whose home check is running now; *reply_keys*:
    the Inbox's reply-waiting keys for the Inbox Bot (None: the Inbox could not be read).
    One read of the ledger gives the status, the count and the headline. Blocking."""
    from core.bots import cards, drafts, ledger, runtime, store
    from core.bots.definition import load_bot
    from core.bots.runner import bot_status
    from core.bots.templates import INBOX_BOT
    from core.bots import report
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    measures = tuple(defn.measures)

    since = store.resumed_at(bot_id)

    def facts_of(records: list) -> dict:
        # what the card reads of the ledger, computed once per ledger state and kept while
        # it does not change (ledger.derived): a list of many Bots parses no ledger that
        # did not change, and a year of wakes' weekly table takes tens of ms
        summary_ = ledger.summary(bot_id, records, since=since)
        try:
            rows: Optional[list] = report.rows(records, measures)
        except Exception as exc:  # noqa: BLE001 — no headline then; the row still shows
            logger.warning("bots: the weekly table of %s could not be computed (%s)", bot_id, type(exc).__name__)
            rows = None
        # the newest wake too: a status names the reason of a failed one (runner.failure_params)
        return {"summary": {**{k: summary_[k] for k in ("failure_streak", "open_escalations", "last_wake_at")},
                            "last_wakes": summary_["last_wakes"][:1]},
                "rows": rows, "asked": _asked(records)}
    got = ledger.derived(bot_id, {("card", since, measures): facts_of})[("card", since, measures)]
    summary = got["summary"]
    status = bot_status(ws, bot_id, defn, summary)
    home = runtime.home_status(bot_id, defn, store.get_policy(bot_id)) if not defn.problems else None
    draft = drafts.is_draft(ws, bot_id)
    try:
        proposals: Optional[list] = [p.get("id") for p in _waiting_from(
            bot_id, got["asked"], {e.get("escalation") for e in summary["open_escalations"]})]
    except Exception as exc:  # noqa: BLE001 — unreadable: the count is unknown, not smaller
        logger.info("bots: the proposals of %s cannot be read (%s)", bot_id, type(exc).__name__)
        proposals = None
    facts = cards.card_facts(
        bot_id, defn, got["rows"], open_escalations=summary["open_escalations"],
        inbox_reply_keys=reply_keys if bot_id == INBOX_BOT else _NO_REPLIES,
        proposals=proposals, draft=draft, changed=None if draft else _changed_fact(bot_id, status))
    return {"id": bot_id, "name": defn.name or bot_id, "keeps": defn.keeps,
            "status": CANT_RUN if status.code == "home_unavailable" else status.state,
            "status_reason": status.reason, "status_code": status.code,
            "status_params": dict(status.params),
            # a check of its home is running: the card shows the last known one meanwhile
            "home_checking": bot_id in checking,
            "runtime": defn.runtime_home, "last_wake_at": summary["last_wake_at"],
            "open_escalations": len(summary["open_escalations"]),
            # where it runs and what its home cannot meet (core/bots/runtime); None while
            # another place has not been checked yet
            "home": home.to_dict() if home is not None else None,
            "delegate": {k: list(v) for k, v in defn.delegate.items()},
            # made from a template or in chat, not enabled yet (core/bots/drafts)
            "draft": draft,
            # what waits for the person and the headline measure (core/bots/cards)
            **facts}


def _to_check(bot_id: str) -> Optional[tuple]:
    """(definition, policy) of a Bot whose home is another place and whose last check is
    older than CHECK_FRESH_S, else None. Blocking."""
    import time
    from core.bots import runtime, store
    from core.bots.definition import load_bot
    defn = load_bot(_workspace(), bot_id)
    if defn.problems or defn.runtime_home == "local":
        return None
    policy = store.get_policy(bot_id)
    got = runtime.cached(bot_id)
    if got is not None and got.home == defn.runtime_home and got.needs == runtime.bot_needs(defn, policy) \
            and time.time() - got.at < CHECK_FRESH_S:
        return None
    return defn, policy


#: a page read checks a Bot's home again when its last check is older than this, or was
#: made for other needs
CHECK_FRESH_S = 30


#: the home check running for each Bot, with the home and needs it checks: a page read
#: while one runs for the same home and needs leaves it running instead of probing the
#: machines again
_CHECKING: dict = {}
#: a home check still running after this is ended (a lookup that hangs), so the next read
#: can check again
CHECK_DEADLINE_S = 90.0


def _check_done(bot_id: str, task) -> None:
    if (_CHECKING.get(bot_id) or (None,))[0] is task:
        _CHECKING.pop(bot_id, None)
    if not task.cancelled() and task.exception() is not None:
        logger.warning("bots: the home check of %s failed (%s)", bot_id, type(task.exception()).__name__)


async def _check_homes(bot_ids: list[str]) -> frozenset:
    """Start checking the homes of *bot_ids* in the background, all at once, and return
    the Bots whose check is running: a read never waits on a machine (one that is off
    answers only when its probe gives up). Machines are probed on the event loop, never on
    the pools the chat path waits on. A check already running for a Bot's same home and
    needs is left running, never started twice; one runs at most CHECK_DEADLINE_S. The
    card shows the last known check (or none yet) with ``home_checking`` until it is done."""
    import asyncio
    from core.bots import runtime
    loop = asyncio.get_running_loop()
    for bot_id in bot_ids:
        got = await _nav(_to_check, bot_id)
        if got is None:
            continue
        defn, policy = got
        key = (defn.runtime_home, runtime.bot_needs(defn, policy))
        task, running_key = _CHECKING.get(bot_id) or (None, None)
        if task is None or task.done() or task.get_loop() is not loop or running_key != key:
            if task is not None and not task.done() and task.get_loop() is loop:
                task.cancel()           # a check for the old home or needs: its answer would be stale
            task = loop.create_task(asyncio.wait_for(runtime.check_home(bot_id, defn, policy), CHECK_DEADLINE_S),
                                    name=f"bot-home-check:{bot_id}")
            _CHECKING[bot_id] = (task, key)
            task.add_done_callback(lambda t, b=bot_id: _check_done(b, t))
    return frozenset(b for b, (task, _key) in list(_CHECKING.items())
                     if not task.done() and task.get_loop() is loop)


def _reply_keys(reply_threads: Optional[list]) -> Optional[frozenset]:
    """The attention keys of the Inbox's reply-waiting threads (None: unread)."""
    if reply_threads is None:
        return None
    from core.inbox.bot_input import thread_id
    return frozenset(f"reply:{thread_id(s, k)}" for s, k in reply_threads)


def _list(checking: frozenset = frozenset(), reply_threads: Optional[list] = None) -> list[dict]:
    """Every Bot's card; *reply_threads*: the Inbox's reply-waiting threads, read once for
    the list (None: they could not be read)."""
    from core.bots.definition import list_bots
    keys = _reply_keys(reply_threads)
    return [_card(b, checking, keys) for b in list_bots(_workspace())]


async def _reply_threads() -> Optional[list]:
    """The Inbox's threads waiting on the person's reply, or None when they cannot be read."""
    from database import db
    try:
        return await db.inbox_reply_threads()
    except Exception as exc:  # noqa: BLE001 — unreadable: the Inbox Bot's count is unknown
        logger.info("bots: the Inbox's reply threads cannot be read (%s)", type(exc).__name__)
        return None


#: the input kinds in the order the page offers them (as the Sources page lists them)
_INPUT_ORDER = ("inbox", "calendar")
#: why an input whose source is not connected cannot be added
_NOT_READY = {"inbox": "the Inbox needs a conversation source (Slack, mail or GitHub) connected",
              "calendar": "the calendar needs an Outlook mail source in the Inbox"}


async def _ready_kinds() -> frozenset:
    """The input kinds whose source is connected here, by the checks the Inbox Bot's seed
    makes: ``inbox`` when a conversation source is connected (``connect.seed_if_connected``),
    ``calendar`` when an Outlook mail source is (``calendar.has_outlook_source``)."""
    from core.inbox.models import SourceCategory
    from core.inbox.sources.calendar import has_outlook_source
    from database import db
    ready = set()
    try:
        rows = await db.inbox_list_sources()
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


def _current(ws: Path, bot_id: str, measures: list[str]) -> dict:
    """The SOP and every measure script as they are on disk now, each with the sha256
    ``store.accept`` records (the SOP's text, a script's bytes): what Accept accepts."""
    import hashlib
    from core.bots.definition import SOP_FILE, bot_dir, script_path
    sop = _read_sop(bot_dir(ws, bot_id) / SOP_FILE)
    scripts = []
    for measure in measures:
        path = script_path(ws, bot_id, measure)
        try:
            data = None if path.is_symlink() else path.read_bytes()
        except OSError:
            data = None
        scripts.append({"measure": measure,
                        "code": data.decode("utf-8", errors="replace") if data is not None else None,
                        "sha": hashlib.sha256(data).hexdigest() if data is not None else None})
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
                   "sha": hashlib.sha256(sop.encode("utf-8")).hexdigest() if sop is not None else None},
           "scripts": scripts}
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
    return _waiting_from(bot_id, _asked(records), {e.get("escalation") for e in summary["open_escalations"]})


def _asked(records: list[dict]) -> dict[str, frozenset]:
    """Each SOP proposal and the escalations that asked for it."""
    asked: dict[str, set] = {}
    for r in records:
        if r.get("kind") == "escalation" and isinstance(r.get("proposal"), str):
            asked.setdefault(r["proposal"], set()).add(r.get("escalation"))
    return {k: frozenset(v) for k, v in asked.items()}


def _waiting_from(bot_id: str, asked: dict, still_open: set) -> list[dict]:
    """``_waiting_proposals`` from *asked* (``_asked``) and the open escalation ids."""
    from core.bots import store
    out = []
    for p in store.list_proposals(bot_id):
        if p.get("declined_at"):
            continue
        escalations = asked.get(p.get("id"))
        if escalations and not escalations & still_open:
            continue
        out.append(p)
    return out


def _reason_codes(detail: dict) -> None:
    """Each reply class's last change gets ``why_code`` (``_WHY_CODES``; None for words
    without one): the page says it in the person's language, ``why`` stays the fallback."""
    for view in detail.get("reply_classes") or []:
        change = view.get("last_change") if isinstance(view, dict) else None
        if isinstance(change, dict):
            change["why_code"] = _WHY_CODES.get(change.get("why"))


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
    """``method``, ``review_scope`` and ``review`` (its bar, bot.yaml ``review``) of a Bot
    that reviews (it names a method or reads ``code_review``); nothing for any other Bot."""
    from core.bots.inputs import CODE_REVIEW
    if not defn.method and CODE_REVIEW not in defn.inputs:
        return {}
    return {"method": _method_view(defn, accepted),
            "review_scope": list(accepted.get("review_scope") or []),
            "review": defn.review.to_dict()}


def _detail(bot_id: str, checking: frozenset = frozenset(), ready: frozenset = frozenset(),
            reply_threads: Optional[list] = None) -> dict:
    """One Bot's page. *checking*: the Bots whose home check runs now; *ready*: the input
    kinds whose source is connected (``_ready_kinds``); *reply_threads*: the Inbox's
    reply-waiting threads for the Inbox Bot's count (None: unread), as the list has them.
    Blocking."""
    from core.bots import ledger, loops, store
    from core.bots.report import weekly_report
    from core.bots.definition import load_bot
    from core.bots.policy import policy_to_dict
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    summary = ledger.summary_for(bot_id)
    policy = store.get_policy(bot_id)
    accepted = store.get_accepted(bot_id)
    from core.bots.inputs import accepted_inputs
    have = accepted_inputs(accepted) & set(defn.inputs)
    from core.bots import record_hashes
    from core.bots.executor import measure_sandbox
    try:
        changed = record_hashes.changed(bot_id)
    except record_hashes.RecordsUnchecked:
        changed = []
    return {
        **_card(bot_id, checking, _reply_keys(reply_threads)),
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
        "policy": policy_to_dict(policy) if policy else None,
        "accepted": {"sop_sha": (accepted.get("sop") or {}).get("sha"),
                     "at": accepted.get("at"), "scripts": accepted.get("scripts") or {},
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
        # whether the measure scripts below run in the product's sandbox here, or why not
        # (core.bots.sandbox): the accept form says so beside them
        "measure_sandbox": measure_sandbox(),
        "paused": store.is_paused(bot_id),
        # the SOP and scripts as they are now, with the hashes Accept sends back
        "current": _current(ws, bot_id, defn.measures),
        "watch": store.get_watch(bot_id),
        "report": weekly_report(bot_id, definition_measures=tuple(defn.measures)),
        "summary": {k: summary[k] for k in ("last_wakes", "measures", "last_measures",
                                            "failure_streak", "open_items",
                                            "open_escalations")},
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
    checking = await _check_homes(bots)
    # the Inbox's reply threads: once for the list, only when there is an Inbox Bot
    replies = await _reply_threads() if INBOX_BOT in bots else []
    return await _nav(_list, checking, replies)


def _inputs_in_use() -> dict[str, list[str]]:
    """Per Bot, the inputs a wake reads: those its definition names AND its acceptance lists
    (``runner.wake``); none for a Bot without an acceptance record."""
    from core.bots import store
    from core.bots.definition import list_bots, load_bot
    from core.bots.inputs import accepted_inputs
    ws = _workspace()
    out = {}
    for b in list_bots(ws):
        rec = store.get_accepted(b)
        out[b] = [k for k in load_bot(ws, b).inputs if k in accepted_inputs(rec)] if rec else []
    return out


@router.get("/inputs")
async def list_inputs_route() -> dict:
    """The Inputs view (``core.bots.input_sources``): each Inbox source, the input kinds it
    serves, and the Bots that accepted each kind. Read only; stores nothing."""
    from core.bots.input_sources import input_map
    from database import db
    rows = await db.inbox_list_sources()
    return await _nav(input_map, rows, await _nav(_inputs_in_use))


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


@router.get("/brain-visibility")
async def get_brain_visibility() -> dict:
    from core.bots import store
    from core.bots.research import brain_catalog

    def read() -> dict:
        rows = store.all_visibility()
        return {"brains": {b: rows.get(b, "owner-only") for b in brain_catalog(_workspace())}}
    return await _nav(read)


@router.put("/brain-visibility/{brain}")
async def put_brain_visibility(brain: str, body: VisibilityIn, request: Request) -> dict:
    _the_person(request, "changing a Brain's visibility to Bots")
    from core.bots import store
    try:
        value = await _nav(store.set_brain_visibility, _workspace(), brain, body.visibility)
    except ValueError as exc:
        logger.info("bots: a Brain visibility save was refused (%s)", exc)
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    logger.info("bots: Brain %s set %s on the page", brain, value)
    return {"brain": brain, "visibility": value}


@router.get("/brain-harness")
async def get_brain_harness() -> dict:
    from core.bots import store

    def read() -> dict:
        rows = store.all_harness()
        return {"brains": {b: store.harness_of(rows, b) for b in store.harness_brains(_workspace())}}
    return await _nav(read)


@router.put("/brain-harness/{brain}")
async def put_brain_harness(brain: str, body: HarnessIn, request: Request) -> dict:
    _the_person(request, "changing whether SwarmAI shows in a Brain's repositories")
    from core.bots import store
    try:
        value = await _nav(store.set_brain_harness, _workspace(), brain, body.harness)
    except ValueError as exc:
        logger.info("bots: a Brain harness save was refused (%s)", exc)
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    logger.info("bots: Brain %s harness set %s on the page", brain, value)
    return {"brain": brain, "harness": value}


class ChatChangeIn(BaseModel):
    #: the words after ``bots change`` (core.bots.chat_change.parse_args reads them)
    argv: list[str] = Field(..., max_length=64)


def _rebuild(spec):
    """The approved change as it is now: a value that moved is kept (the stale refusal)."""
    from core.bots import chat_change
    return chat_change.build_change(_workspace(), spec, allow_noop=True)


@router.post("/chat-change")
async def apply_chat_change(body: ChatChangeIn, request: Request) -> dict:
    """An agent session applies a Bot setting change its person approved on the card in
    that session (``core.bots.chat_change``, ``core.bot_change_gate``): only an agent
    session's caller (not a restricted one); the session is the credential's, never the
    body's. The change is built again from the settings as they are now and applied only
    with that session's unused, fresh approval of exactly it, through the page's writers;
    the decider is the person. A refusal is 409 (no, another, a used or an old approval;
    a value that changed since the card) or 422 (invalid now, the crux read failed) with
    the reason and what was applied before it (``applied``)."""
    caller = caller_identity.of_request(request)
    if caller.kind != "agent" or not caller.id or caller.restricted:
        raise caller_identity.CallerRefused(
            "a Bot setting change from chat is applied only for the chat session whose person "
            "approved it; the person changes it on the Bots page")
    from core.bots import chat_change
    session = caller.id
    try:
        spec = chat_change.parse_args(body.argv)
        change = await _nav(_rebuild, spec)
    except chat_change.ChangeError as exc:
        chat_change.log_apply(session, body.argv, "refused", str(exc))
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": str(exc),
                                                     "applied": []})
    sha = chat_change.change_sha(change)
    try:
        approved = chat_change.take_approval(session, spec, change)
        applied = await chat_change.apply_change(_workspace(), approved)
    except chat_change.ChangeRefused as exc:
        chat_change.log_apply(session, body.argv, "refused", str(exc), sha)
        logger.info("bots: a chat change was refused (%s): %s", exc.code, exc)
        raise HTTPException(status_code=exc.status, detail={
            "code": exc.code, "message": str(exc), "applied": exc.applied})
    chat_change.log_apply(session, body.argv, "applied", "; ".join(chat_change.describe(approved)), sha)
    logger.info("bots: a chat change the person approved was applied (%s)", sha[:12])
    return {"applied": applied, "decided_by": "person", "change": sha}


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
    """The code-review sources for the Sources view (design 2026-12-08-bots-review §4)."""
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


def _ladder_inputs(bot_id: str) -> tuple:
    from core.bots import ledger, store
    from core.bots.definition import load_bot
    records = ledger.read_ledger(bot_id)
    return (load_bot(_workspace(), bot_id), store.get_policy(bot_id), records,
            ledger.summary(bot_id, records)["open_escalations"])


@router.get("/{bot_id}")
async def get_bot(bot_id: str) -> dict:
    from core.bots import executor
    await _nav(_bot_or_404, bot_id)
    from core.bots.templates import INBOX_BOT
    checking = await _check_homes([bot_id])
    # the Inbox Bot's count reads the Inbox's reply threads, as the list does
    replies = await _reply_threads() if bot_id == INBOX_BOT else []
    detail = await _nav(_detail, bot_id, checking, await _ready_kinds(), replies)
    defn, policy, records, open_esc = await _nav(_ladder_inputs, bot_id)
    detail.update(await executor.reply_class_view(defn, bot_id, policy, records, open_esc))
    _reason_codes(detail)
    return detail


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
    """The checked comments a review kept for the person (its policy keeps drafting theirs)
    in the last 30 days, newest review first (``core.bots.review.kept_comments``). Read
    only."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import ledger, review
    records = await _nav(ledger.read_ledger, bot_id)
    return {"comments": review.kept_comments(records)}


def _review_table(bot_id: str, days: int) -> dict:
    from core.bots import ledger, review_live, review_table
    return review_table.rows(ledger.read_ledger(bot_id), review_live.load(bot_id), days=days,
                             stale_s=review_live.stale_after_s())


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
    review_live.start(bot_id)
    return {"refreshing": True}


@router.post("/{bot_id}/reviews/choice")
async def review_choice(bot_id: str, body: ReviewChoiceIn, request: Request) -> dict:
    """The person's choice about one comment or kept item on the Work page (不跟进, a ToDo
    made to follow it up, 忽略, 发到 CR), recorded in the Bot's ledger
    (``executor.record_review_choice``); the page leaves the item out of its group from
    then on. 404 for an item the table does not show, or a choice that does not fit it."""
    by = _the_person(request, "recording a choice on a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    rec = await _nav(lambda: executor.record_review_choice(bot_id, body.item, body.choice, by=by,
                                                           todo=body.todo))
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such item for that choice"})
    return {"item": body.item, "choice": body.choice}


@router.put("/{bot_id}/policy")
async def put_policy(bot_id: str, body: PolicyIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's policy")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    from core.bots.policy import PolicyError, policy_to_dict
    try:
        policy = await _nav(store.set_policy, bot_id, body.policy)
    except PolicyError as exc:
        logger.info("bots: a policy save of %s was refused (%s)", bot_id, exc)
        raise HTTPException(status_code=422, detail={"code": "invalid_policy", "message": str(exc)})
    logger.info("bots: the policy of %s was saved on the page", bot_id)
    return {"policy": policy_to_dict(policy)}


@router.put("/{bot_id}/goal")
async def put_goal(bot_id: str, body: GoalIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's goal")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        goal = await _nav(lambda: store.set_goal(bot_id, body.said, session_id=body.session_id))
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
    """``store.accept`` of what the page showed (``AcceptIn``, scripts always included):
    the SOP (or the proposal's text) and the scripts are compared with their hashes here
    first, so a refused acceptance writes nothing in the usual case, and store.accept
    compares them again right before it records. That second check comes after a
    proposal's text is written to SOP.md (store.accept's order), so a script changed in
    the moment between the two leaves SOP.md holding the proposal, unaccepted; the page
    then says the SOP differs from what was accepted. Raises _NotShown, LookupError (no
    such waiting proposal) or AcceptError."""
    from core.bots import store
    from core.bots.definition import load_bot
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    now = _current(ws, bot_id, defn.measures)
    scripts_now = {s["measure"]: s["sha"] for s in now["scripts"]}
    if dict(body.scripts or {}) != scripts_now:
        raise _NotShown("a measure script changed after you opened the page: open it again")
    if body.proposal_id is not None:
        waiting = {p.get("id"): p for p in _waiting_proposals(bot_id)}
        if body.proposal_id not in waiting:
            raise LookupError("no such proposal waiting")
        if body.proposal_sha != waiting[body.proposal_id].get("sha"):
            raise _NotShown("this is not the proposal you were shown: open the page again")
        expect = (body.proposal_sha, dict(body.scripts or {}))
    else:
        if body.sop_sha != now["sop"]["sha"]:
            raise _NotShown("the SOP changed after you opened the page: open it again")
        expect = (body.sop_sha, dict(body.scripts or {}))
    return store.accept(ws, bot_id, body.proposal_id, body.proposal_sha, expect=expect,
                        method_sha=body.method_sha)


@router.post("/{bot_id}/accept")
async def accept(bot_id: str, body: AcceptIn, request: Request) -> dict:
    """The person accepts what the page showed: the SOP and scripts with the hashes in
    ``current`` (``sop_sha``, ``scripts``), or a proposal with the hash of its text (and
    the scripts' hashes). Anything else on disk now is refused (409), nothing recorded;
    so is an acceptance while a protected record changed outside the Bots page (409
    ``records_changed``, ``kinds``: the person confirms them first)."""
    _the_person(request, "accepting a Bot's SOP")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor, store
    if body.scripts is None or (body.proposal_id is None and not body.sop_sha):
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
    return {"sop_sha": record["sop"]["sha"], "scripts": record["scripts"], "at": record["at"]}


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
    proposed_policy: dict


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
                           body.goal_said, body.proposed_policy)
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_a_draft", "message": str(exc)})
    return {"draft": bot_id, "goal_event": draft["goal_event"]}


class EnableIn(BaseModel):
    policy: dict
    goal: str
    sop_sha: str
    scripts: dict[str, str] = {}
    goal_from: Literal["chat", "typed"] = "typed"
    #: the hash of the bot.yaml the form showed (``drafts.draft_view``)
    definition_sha: str
    #: the hash of the review method's text the form showed (``drafts.draft_view``'s
    #: ``method.sha``): required for a draft that names a method
    method_sha: Optional[str] = Field(None, max_length=64)
    #: Brains the policy reads that the person lets the Bot use for people inside the
    #: organisation, ticked on the form (``drafts.enable``): set before it enables
    brain_visibility: dict[str, Literal["internal-ok"]] = Field(default_factory=dict, max_length=200)


@router.post("/{bot_id}/enable")
async def enable_route(bot_id: str, body: EnableIn, request: Request) -> dict:
    """The person enables a draft (``drafts.enable``): policy, goal and acceptance in one
    go, each recorded with its hash; any step failing leaves it a draft. The Brains the
    form ticked (``brain_visibility``) are marked ``internal-ok`` first, only Brains the
    policy reads (another is refused): apart from Brain Hub's ``PUT /brain-visibility``,
    the one route that sets a mark."""
    _the_person(request, "enabling a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    try:
        ws = _workspace()
        return await _nav(lambda: drafts.enable(
            ws, bot_id, body.policy, body.goal, body.sop_sha, body.scripts, body.goal_from,
            definition_sha=body.definition_sha, method_sha=body.method_sha,
            brain_visibility=dict(body.brain_visibility)))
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
    from core.bots import executor, ledger, store
    if proposal_id not in {p.get("id") for p in _waiting_proposals(bot_id)}:
        return None
    if not store.decline_proposal(bot_id, proposal_id):
        return None
    closed = 0
    for esc in ledger.summary(bot_id)["open_escalations"]:
        if esc.get("proposal") == proposal_id and executor.close_escalation(bot_id, esc["escalation"], "declined"):
            closed += 1
    return closed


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


@router.post("/{bot_id}/reply-classes/approve")
async def approve_reply_class(bot_id: str, body: ApproveIn, request: Request) -> dict:
    """The person approves a reply-class proposal: from now on the Bot sends that class's
    drafts itself and tells them after (design §6.3, B5). Only this route adds a class."""
    by = _the_person(request, "authorising a Bot's automatic reply")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    from core.bots.definition import load_bot
    from core.bots.policy import PolicyError
    defn = await _nav(load_bot, _workspace(), bot_id)
    held = await executor.proposal_holds(defn, bot_id, body.escalation)
    # go on only on an answer that allows it: the evidence holds, or there is no such
    # open class proposal (approve_class answers that: 404); anything else is refused
    if held == executor.UNREADABLE:
        raise HTTPException(status_code=503, detail={
            "code": "evidence_unavailable",
            "message": "the sends this proposal rests on cannot be read now: try again"})
    if held not in (executor.HOLDS, executor.NOT_A_PROPOSAL):
        raise HTTPException(status_code=409, detail={
            "code": "evidence_changed" if held == executor.BROKEN else "not_approved",
            "message": "the sends this proposal rests on changed since: it is no longer due"
            if held == executor.BROKEN else "the Bot has no policy to add the class to"})
    try:
        entry = await _nav(lambda: executor.approve_class(bot_id, body.escalation, by=by))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    except PolicyError as exc:
        raise HTTPException(status_code=409, detail={"code": "not_approved", "message": str(exc)})
    return {"approved": entry}


@router.post("/{bot_id}/reply-classes/{class_id}/demote")
async def demote_reply_class(bot_id: str, class_id: str, body: DemoteIn, request: Request) -> dict:
    """The class stops being one the Bot sends itself, at once; the next proposal needs
    fresh unedited sends."""
    by = _the_person(request, "authorising a Bot's automatic reply")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(lambda: executor.demote_class(bot_id, class_id, _DEMOTE_WHY[body.why],
                                                    by=by, send=body.send)):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such automatic reply class"})
    return {"demoted": class_id}


async def _set_paused(bot_id: str, paused: bool, request: Request) -> dict:
    _the_person(request, "pausing or resuming a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    await _nav(store.set_paused, bot_id, paused)
    if not paused:
        await _catch_up(bot_id)
    from core.bots.templates import INBOX_BOT
    checking = await _check_homes([bot_id])
    # the card answered is the list's card: the Inbox Bot's count reads the Inbox's replies
    replies = await _reply_threads() if bot_id == INBOX_BOT else []
    return await _nav(_card, bot_id, checking, _reply_keys(replies))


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
