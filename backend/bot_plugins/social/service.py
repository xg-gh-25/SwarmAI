"""The one place that joins the parts of the Social Bot (docs/design/2026-12-31-social-bot.md): the day's
timer, one run at a time, what a run leaves, the message to the person, topics, and what the page shows.
What is about one post is ``posts``.

It runs where ``start`` was called: one backend, never a Hive. Elsewhere only the reads answer: every change
is ``not_here``.

**The start.** What an older installation kept is moved first (``move``), then what the last backend left is
tidied; nothing else runs before. A move that failed leaves the Bot in the roster, making nothing, until the
person asks for another try (``move_again``) or the next start.

**The timer** looks every ``TICK_S``. At ``at`` (local time) it takes the day's one turn, also when the
backend started later that day; a time that had passed when it was set is not made up. Which channels take a
post today, and why none does, is ``making``'s to say. A model that cannot be reached is no turn and no
failure: the run is ``waiting`` and is made again the same day, once ``model_gate`` has the model back.

**One run at a time** (``_State.making``). A second one the person asks for meanwhile is refused (``busy``);
an answer waits for the running one to end and is then taken up (``_State.wishes``). What the person asked for
while the model could not be reached is never replaced by another wish: with one waiting, the next is refused
(``model_unreachable``), an answer waits behind it, and once the model is back each has its run.

Public: ``start``, ``stop``, ``here``, ``need_here``, ``move_again``, ``tick``, ``make_now``, ``set_up``,
``save_channel``, ``save_ahead``, ``overview``, ``channel_view``, ``standing``, ``topic_view``, ``add_topic``, ``patch_topic``,
``answer_topic``, ``edit_core``.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import quote

from bot_plugins.social import channels, codes, comments, move, posts
from bot_plugins.social.notes import ChannelStore, Invalid, NotFound, Refused, StoreError, _bad, _time, now
from bot_plugins.social.store import Ahead, Social, check_channel
from core import executors
from core.bots import dm, model_gate

logger = logging.getLogger(__name__)

BOT = "social"
TICK_S = 30.0
RETRY_S = 600.0             # a run the model gate did not explain is not repeated sooner
SHOWN_DAYS = 30             # how long a published post is among the page's posts
#: what a run can write; a film is added finished
WRITTEN = frozenset({"pages", "posts"})
REMARK_CHARS = 2000


@dataclass
class _State:
    """What this process knows of its one Bot."""
    timer: Optional[asyncio.Task] = None
    here: bool = False
    #: the run being made: its task, the id of the one before it, and what to show until ``run.json`` has it
    making: Optional[dict] = None
    #: what the person wants made after the run that goes on or waits, in their order: ``make_now``'s
    #: ``topic_id``, ``channels`` and ``remark``
    wishes: "list[dict]" = field(default_factory=list)
    moving: Optional[asyncio.Task] = None
    retry_at: float = 0.0
    expired: str = ""


_state = _State()
_background: "set[asyncio.Task]" = set()


async def _io(fn: "Callable[..., Any]", *args: Any) -> Any:
    return await executors.run_in("io", fn, *args)


def _spawn(work: "Awaitable[None]") -> None:
    task = asyncio.ensure_future(work)
    _background.add(task)
    task.add_done_callback(_background.discard)


def here() -> bool:
    return _state.here


def _starts() -> bool:
    """It runs here, and still moves or tidies."""
    return _state.timer is not None and not _state.here


def need_here() -> None:
    """``Refused`` where the Bot does not run: a second backend on the same files would write over what the
    first one does."""
    if _starts():
        raise Refused("busy", "the Social Bot is starting")
    if not _state.here:
        raise Refused("not_here", "the Social Bot does not run on this backend")


# ── start, stop, the move and the timer ──────────────────────────────────────

def start(social: Social) -> None:
    _state.timer = asyncio.create_task(_serve(social), name="social")


async def stop() -> None:
    _state.here = False         # first: nothing new begins
    while tasks := [t for t in (_state.timer, _state.moving, (_state.making or {}).get("task"), *_background) if t]:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        _state.timer = _state.moving = _state.making = None        # a task cancelled before it began clears nothing itself
        _background.difference_update(tasks)
    _state.wishes.clear()
    await posts.stop()


async def _begin(social: Social) -> None:
    """The move, then what the last backend left."""
    if await executors.run_in("nav_action", move.move, social.root) is None:     # minutes: never on the pool of short reads
        cut = await _io(social.tidy)
        if cut:
            _spawn(_tell(social, cut))


async def _serve(social: Social) -> None:
    while True:
        try:
            if not _state.here:
                await _begin(social)
                _state.here = True
            await tick(social)
        except Exception:  # noqa: BLE001: the next look tries again
            logger.exception("social: the timer")
        await asyncio.sleep(TICK_S)


async def move_again(social: Social) -> dict:
    """The person asks for another try; it goes on by itself, and ``moved`` says how it stands."""
    need_here()
    if _state.moving is None and await _io(social.moved) == "failed" and _state.moving is None:
        async def go() -> None:
            try:
                await _begin(social)
            except Exception:  # noqa: BLE001: the page still offers it
                logger.exception("social: what follows the move failed")
            finally:
                _state.moving = None
        move.again(social.root)
        _state.moving = asyncio.create_task(go(), name="social-move")
    return {"moved": await _io(social.moved)}


def _day(value: Any) -> Optional[str]:
    at = _time(value)
    return at.astimezone().date().isoformat() if at else None


def _waits_today(run: Optional[dict], day: str) -> bool:
    return bool(run) and run["result"] == "waiting" and _day(run["started_at"]) == day


def _out(social: Social, topic_id: Optional[str]) -> bool:
    return any(t["id"] == topic_id and t["out"] for t in social.topics())


def _wish(run: dict) -> dict:
    """What the person asked for in a run that waits, as ``make_now`` takes it."""
    return {"topic_id": run["topic_id"], "channels": None, "remark": None, **(run["asked"] or {})}


def _due(social: Social) -> Optional[dict]:
    """What the timer has to do now, as ``make_now`` takes it; None for nothing."""
    settings = social.settings()
    if not settings or social.moved():
        return None
    at = now()
    day = at.date().isoformat()
    if _state.expired != day:
        for store in social.every_channel():
            try:
                store.expire()
            except OSError:         # looked at again tomorrow; the others are done
                logger.warning("social: old pages of %s could not be removed", store.platform_id, exc_info=True)
        _state.expired = day
    run = social.run()
    if _waits_today(run, day) and run["by"] == "person" and not _out(social, run["topic_id"]):
        return {"by": "person", **_wish(run)}
    if settings["enabled"] and at.strftime("%H:%M") >= settings["at"] and social.timer_day() != day:
        return {"by": "timer"}
    return None


async def tick(social: Social) -> None:
    """One look at the clock (module docstring)."""
    if _state.making or _state.moving or time.monotonic() < _state.retry_at:
        return
    due = await _io(_due, social)
    if _state.making:       # the person was faster
        return
    waits = due is not None and due["by"] == "person"
    if _state.wishes and not waits:
        await _next_wish(social)
        return
    if due is None or model_gate.blocked() and _waits_today(await _io(social.run), now().date().isoformat()):
        return              # nothing, or said already
    try:
        await make_now(social, **due)
    except StoreError as exc:
        if not waits or exc.code in _LATER:
            raise
        # what waited cannot be made any more (its channel is off now, its post is out): it ends, or it would
        # stand before the day's turn at every look
        logger.info("social: what waited for the model is not made any more: %s", exc)
        await _io(lambda: social.set_run(result="nothing", reason={"code": "interrupted", "params": {}}))


# ── one run ──────────────────────────────────────────────────────────────────

def _begun(by: str, topic_id: Optional[str], picked: "Optional[list[str]]") -> dict:
    """A run before ``run.json`` has it."""
    return {"id": "", "by": by, "topic_id": topic_id, "timer_day": None, "step": "material", "channels": {
        c: {"step": "writing", "result": None, "reason": None, "note_id": None} for c in picked or ()},
        "started_at": now().isoformat(), "ended_at": None, "result": None, "reason": None, "installing": False, "asked": None}


def _shown_run(social: Social) -> Optional[dict]:
    """The run the page shows: the one just started until ``run.json`` has it."""
    run, making = social.run(), _state.making
    if making and (run is None or run["id"] == making["before"]):
        return making["shown"]
    return run


def _check_wish(social: Social, topic_id: Optional[str], picked: "Optional[list[str]]", remark: Optional[str]) -> None:
    """What the person asks for can be made: refused before any session."""
    if picked is not None:
        if not picked or not set(picked) <= set(social.on()):
            raise _bad("channels", "channels that are on")
        if any(not WRITTEN & set(channels.get(c).kinds) for c in picked):
            raise _bad("channels", "a film is made elsewhere and added")
    if remark is not None and (topic_id is None or picked is None or len(picked) != 1 or not 0 < len(remark) <= REMARK_CHARS):
        raise _bad("remark", f"a wish of at most {REMARK_CHARS} characters, for one topic and one channel")
    if topic_id is None:
        return
    if any(row["state"] == "writing" for row in social.topic(topic_id)["at"].values()):
        raise Refused("busy", "this topic is being written")
    for channel in picked or ():
        for note in social.notes(channel).notes():
            if note["topic_id"] == topic_id and (note["state"] in ("published", "uploading") or note.get("sent") and note["state"] == "ready"):
                code = "uploading" if note["state"] == "uploading" else "published"
                raise Refused(code, "its post is out, or on its way out", channel=channel)


async def make_now(social: Social, *, by: str, topic_id: Optional[str] = None, channels: "Optional[list[str]]" = None,
                   remark: Optional[str] = None) -> dict:
    """Start a run in a task of its own; the run as it stands. *channels* None: the ones due today."""
    need_here()
    if _state.making or _state.moving:
        raise Refused("busy", "a post is being written" if _state.making else "what the Bot kept before is being moved")
    picked = None if channels is None else list(dict.fromkeys(channels))
    # taken before the first await, so two clicks start one run
    mine = _state.making = {"task": None, "before": None, "shown": _begun(by, topic_id, picked)}
    wish = {"channels": picked, "remark": remark}

    def begin() -> bool:
        if social.moved():
            raise Refused("not_moved", "what the Bot kept before is not moved yet")
        if not social.is_set_up():
            raise Refused("not_set_up", "the Bot is not set up")
        _check_wish(social, topic_id, picked, remark)
        run = social.run()
        waiting = _wish(run) if _waits_today(run, now().date().isoformat()) and run["by"] == "person" \
            and not _out(social, run["topic_id"]) else None         # put away meanwhile: not wanted any more
        other = waiting is not None and waiting != {"topic_id": topic_id, **wish}
        if model_gate.blocked():
            if other:
                raise Refused("model_unreachable", "the model cannot be reached now, and what was asked before waits for it")
            social.set_run(by=by, topic_id=topic_id, result="waiting", asked=wish)
            return False
        if other and waiting not in _state.wishes:      # this one's run takes its place in the file
            _state.wishes.append(waiting)
        if by == "timer":
            social.set_timer_day(now().date().isoformat())
        mine["before"] = (social.run() or {}).get("id")
        return True

    try:
        going = await _io(begin)
        need_here()             # stopped meanwhile
    except BaseException:
        _state.making = None
        raise
    if not going:
        _state.making = None
        return await _io(social.run)
    mine["task"] = asyncio.create_task(_make(social, by, topic_id, wish), name="social-make")
    return mine["shown"]


async def _make(social: Social, by: str, topic_id: Optional[str], wish: dict) -> None:
    waits = False
    try:
        try:
            from bot_plugins.social import making       # one that cannot be loaded ends the run too
            run = await making.make(social, by=by, topic_id=topic_id, **wish)
        except Exception as exc:  # noqa: BLE001: whatever failed, the run ends and says so
            logger.exception("social: a run failed")
            run = await _io(_failed, social, by, topic_id, type(exc).__name__)
        waits = run["result"] == "waiting"
        if waits or by == "person" and run["result"] == "failed":       # tried again, it is what was asked for
            await _io(lambda: social.set_run(asked=wish))
        if waits:
            _state.retry_at = time.monotonic() + (0.0 if model_gate.blocked() else RETRY_S)
            if by == "timer":
                await _io(social.set_timer_day, None)       # its turn is still to come
        if run["topic_id"]:
            await _io(_settle, social, run)
        if not waits:
            _spawn(_tell(social, run))      # a slow Slack does not keep the Bot busy
    except Exception:  # noqa: BLE001
        logger.exception("social: what follows a run failed")
    finally:
        _state.making = None
    if _state.wishes and _state.here and not waits:     # else the timer goes on, after ``retry_at``
        await _next_wish(social)


def _failed(social: Social, by: str, topic_id: Optional[str], detail: str) -> dict:
    """End the run that raised, or, when it raised before it began, one in its place."""
    run = social.run()
    if run is None or run["ended_at"]:
        run = social.set_run(by=by, topic_id=topic_id)
    return social.end_run(run, {"code": "session_failed", "params": {"step": run["step"], "detail": detail}})


def _settle(social: Social, run: dict) -> None:
    try:
        social.settle(run["topic_id"], run["started_at"])
    except NotFound:
        pass


# ── the message to the person ────────────────────────────────────────────────

def _link(channel: str = "") -> str:
    return f"swarmai://bots/{BOT}?page=work" + (f"&channel={quote(channel, safe='')}" if channel else "")


def _message(social: Social, run: dict) -> Optional[dm.OwnerDM]:
    """One message for a run: what is ready where and what was not made, or the questions."""
    settings = social.settings()
    if not settings.get("notify"):
        return None
    language, reason = settings["language"], run.get("reason") or {}

    def why(of: Optional[dict]) -> str:
        return codes.say(language, str((of or {}).get("code") or ""), **((of or {}).get("params") or {}))

    def item(who: str, what: str, action: str = "look", channel: str = "") -> dm.DMItem:
        return dm.DMItem(who=who, what=what, due="", action=codes.say(language, action), link=_link(channel))
    items, bot = [], codes.say(language, "name")
    if run["result"] == "asked":
        items = [item(bot, codes.say(language, "question", text=q["text"]), "answer")
                 for t in social.topics() if t["waits"] and not t["out"] for q in t["questions"] if not q["answer"]]
    elif run["result"] == "made":
        for channel, row in run["channels"].items():
            names = channels.get(channel).names if channel in channels.CHANNELS else {"en": channel}
            name = names.get(language[:2], names["en"])
            if row["result"] == "ready":
                title = social.notes(channel).note(row["note_id"])["title"] if row["note_id"] else ""
                items.append(item(name, codes.say(language, "ready", title=title), channel=channel))
            elif row["result"] in ("rejected", "failed"):
                items.append(item(name, codes.say(language, "none_there", why=why(row["reason"])), channel=channel))
    elif reason.get("code") not in codes.QUIET:
        items = [item(bot, codes.say(language, "none", why=why(reason)))]
    return dm.build_owner_dm(items) if items else None


async def _tell(social: Social, run: dict) -> None:
    """One message to the person; that it could not be sent changes nothing else."""
    try:
        message = await _io(_message, social, run)
        if message is not None:
            logger.info("social: message to the person: %s", (await dm.deliver(message))[:200])
    except dm.DMUnavailable:
        logger.info("social: no message sent, no Slack is connected")
    except Exception as exc:  # noqa: BLE001
        logger.warning("social: the message was not sent (%s)", type(exc).__name__)


# ── what the page shows ──────────────────────────────────────────────────────

def _can_notify() -> bool:
    try:
        dm.build_owner_dm([])
        return True
    except dm.DMUnavailable:
        return False


def _each(social: Social, fn: "Callable[[ChannelStore], Any]") -> "dict[str, Any]":
    """*fn* of every channel that has a folder. One whose files cannot be read is left out, and stops no other."""
    out = {}
    for store in social.every_channel():
        try:
            out[store.channel.id] = fn(store)
        except OSError:
            logger.warning("social: the files of %s cannot be read", store.channel.id, exc_info=True)
    return out


def _asked_text(topic: dict, texts: "dict[str, str]") -> Optional[str]:
    return next((texts[i] for i in topic["comment_ids"] if i in texts), None)


def topic_view(social: Social, topic: dict) -> dict:
    """A topic with what the readers asked, for the page only: the brief never takes it from here."""
    texts = {c["id"]: c["text"] for rows in _each(social, ChannelStore.comments).values() for c in rows} if topic["comment_ids"] else {}
    return {**topic, "question": _asked_text(topic, texts)}


def _channel_row(social: Social, channel: channels.Channel, on: bool) -> dict:
    store = social.notes(channel.id)
    try:
        settings, way = social.channel_settings(channel.id), posts.way(store)
        window = posts.window_state(store) if on else None
    except OSError:         # not readable now: the others are shown
        logger.warning("social: the settings of %s cannot be read", channel.id, exc_info=True)
        settings, way, window = None, channel.way, None
    return {"id": channel.id, "names": channel.names, "kinds": channel.kinds, "ways": channel.ways, "way": way,
            "limits": channel.limits, "count": channel.count, "links": channel.links, "language": channel.language,
            "ai_label": channel.ai_label, "red_lines": channel.red_lines, "numbers": channel.numbers, "checked": channel.checked,
            "set_up": settings is not None, "settings": settings, "window_state": window}


def _sent_back(run: Optional[dict]) -> "set[str]":
    """The posts the review of the last run sent back: the person's to decide, until the next run."""
    return {r["note_id"] for r in (run or {}).get("channels", {}).values() if r["result"] == "rejected"}


def _takes_today(social: Social, channel_id: str) -> bool:
    try:
        from bot_plugins.social import making
        return making.due(social, channel_id) == ""
    except (ImportError, OSError):      # the page stands without it
        return False


def overview(social: Social) -> dict:
    """Everything the page shows first. Blocking."""
    settings, on = social.settings(), here()
    # what goes on by itself is read before what it leaves behind: of two moments the page then
    # shows at worst "still going", and looks again in seconds
    moved, run = social.moved(), _shown_run(social)
    rows = [_channel_row(social, c, on) for c in channels.CHANNELS.values()]
    for row in rows:        # as the run decides it: the page promises no post that will not come
        row["due"] = bool((row["settings"] or {}).get("on")) and _takes_today(social, row["id"])
    topics, since = social.topics(), now() - timedelta(days=SHOWN_DAYS)
    versions = posts.versions(topics)
    sent_back = _sent_back(run)

    def shown(note: dict) -> bool:
        return note["state"] in ("ready", "uploading") or note["state"] == "published" and (
            (at := _time(note["published_at"])) is not None and at >= since) or note["state"] == "rejected" and note["id"] in sent_back
    found = _each(social, lambda s: ([posts.row(s, n, versions) for n in s.notes() if shown(n)], {c["id"]: c["text"] for c in s.comments()}))
    out = sorted((n for notes, _ in found.values() for n in notes), key=lambda n: str(n["made_at"]), reverse=True)
    texts = {k: v for _, said in found.values() for k, v in said.items()}
    stale = {n["topic_id"] for n in out if n["stale"]}
    return {
        "set_up": bool(settings), "here": on or _starts(), "settings": settings or None, "moved": moved, "channels": rows,
        "run": run, "posts": out, "can_notify": _can_notify(), "set_aside": social.set_aside(),
        "topics": [{**t, "question": _asked_text(t, texts), "stale": t["id"] in stale} for t in topics],
        "questions_open": _questions_open(topics)}


def _questions_open(topics: "list[dict]") -> int:
    return sum(not q["answer"] for t in topics if t["waits"] and not t["out"] for q in t["questions"])


def channel_view(store: ChannelStore) -> dict:
    """One channel in full: all its posts, also those sent back or put away. Blocking."""
    on = here()
    learns, row = posts.learns(store), _channel_row(store.social, store.channel, on)
    notes, versions = store.notes(), posts.versions(store.topics())
    return {**row, "here": on or _starts(), "learning": learns, "notes": [posts.row(store, n, versions) for n in notes],
            "comments": [posts.comment_view(c) for c in store.comments() if c["state"] == "open"],
            "findings": store.findings(), "totals": posts.totals(store, notes),
            "set_aside": store.set_aside()}


def standing(social: Social) -> Optional[dict]:
    """How the Bot stands, for its row in the roster; None before it is set up. Blocking."""
    settings, moved = social.settings(), social.moved()
    if moved:       # enabled: False would say that the person paused it
        return {"enabled": True, "waiting": 1 if moved == "failed" else 0, "last_wake_at": None, "params": {"moved": moved}}
    if not settings:
        return None
    run, day, on = social.run(), now().date().isoformat(), social.on()
    notes = _each(social, ChannelStore.notes)
    asked = sum(sum(map(comments.worth_answering, rows)) for rows in _each(social, ChannelStore.comments).values())
    every = [n for rows in notes.values() for n in rows]
    ready, questions = sum(n["state"] == "ready" for n in every), _questions_open(social.topics())
    back = _sent_back(run)
    sent_back = sum(n["state"] == "rejected" and n["id"] in back for n in every)
    todays = [n for c in on for n in notes.get(c, ()) if n["state"] != "rejected" and day in (_day(n["made_at"]), _day(n["published_at"]))]
    if _state.making:
        today = "writing"
    elif any(n["state"] != "dropped" for n in todays):
        today = "done"
    else:       # also when the day's post was put away: nothing goes out
        ended = run and run["result"] not in (None, "waiting") and _day(run["ended_at"]) == day
        today = "none" if ended or todays else "open"
    return {"enabled": settings["enabled"], "waiting": ready + sent_back + asked + questions,
            "last_wake_at": (run["ended_at"] or run["started_at"]) if run else None,
            "params": {"ready": ready, "sent_back": sent_back, "uploading": sum(n["state"] == "uploading" for n in every), "comments": asked,
                       "questions": questions, "today": today, "moved": None}}


# ── the set-up, topics, answers and the core ─────────────────────────────────

def set_up(social: Social, body: Any) -> dict:
    """Blocking. The set-up: the shared settings, and with ``channels`` the first channels' own, all of it
    looked at before any of it is written."""
    if not isinstance(body, dict):
        raise _bad("settings", "the settings are an object")
    own = body.get("channels") or {}
    if not isinstance(own, dict) or not set(own) <= set(channels.CHANNELS):
        raise _bad("channels", "settings by the id of a channel")
    for channel, raw in own.items():
        try:
            check_channel(channel, raw, None)
        except Invalid as exc:
            raise _bad(f"channels.{channel}.{exc.params['field']}", str(exc)) from None
    saved = social.save_settings({k: v for k, v in body.items() if k != "channels"}, first=True)
    return {**saved, "channels": {channel: social.save_channel(channel, raw) for channel, raw in own.items()}}


def add_topic(social: Social, row: dict) -> dict:
    """Blocking. A topic from a person or their chat."""
    added = social.add_topics([{**row, "from": "person"}])
    if not added:
        raise Refused("claim_used", "this claim was made before")
    return topic_view(social, added[0])


def patch_topic(social: Social, topic_id: str, change: dict) -> dict:
    """Blocking. The person's change of a topic. ``at``: open again for a channel, or not for it; a topic
    being written there, or written, is not theirs to move."""
    at = change.pop("at", None) or {}
    if not set(at) <= set(channels.CHANNELS):
        raise _bad("at", "states by the id of a channel")
    topic = social.topic(topic_id)
    for channel in at:
        state = topic["at"].get(channel, {}).get("state")
        if state in ("writing", "written"):
            raise Refused("state", f"the topic is {state} there", state=state, channel=channel)
    if change:
        topic = social.update_topic(topic_id, **change)
    for channel, to in at.items():      # a run may have taken it up meanwhile: asked again where it is changed
        topic = social.stand(topic_id, channel, None if to == "open" else "dropped", unless=("writing", "written"))
    return topic_view(social, topic)


async def answer_topic(social: Social, topic_id: str, answers: dict, *, write: bool) -> dict:
    """Keep the answers at once. When that was the last one, or the person says "write with this", the topic
    is written for the channels due today: now, or after the run that goes on."""
    def keep() -> "tuple[dict, bool]":
        waited = any(not q["answer"] for q in social.topic(topic_id)["questions"])
        topic = social.answer(topic_id, answers) if answers else social.topic(topic_id)
        return topic, write or waited and all(q["answer"] for q in topic["questions"])
    topic, ready = await _io(keep)
    if ready:
        wish = {"topic_id": topic_id, "channels": None, "remark": None}
        if wish not in _state.wishes:
            _state.wishes.append(wish)
        await _next_wish(social)
    return await _io(lambda: topic_view(social, social.topic(topic_id)))


#: a refusal that is about now, not about what was asked for
_LATER = frozenset({"busy", "not_here", "model_unreachable"})


async def _next_wish(social: Social) -> None:
    """Take up what the person wanted first, unless a run goes on or waits: its end, or the next look at the
    clock, calls this again. One that cannot be made any more, or whose topic was put away, is left out."""
    while _state.wishes and not _state.making:
        wish = _state.wishes.pop(0)
        if await _io(_out, social, wish["topic_id"]):
            continue
        try:
            await make_now(social, by="person", **wish)
            return
        except StoreError as exc:
            if exc.code in _LATER:
                _state.wishes.insert(0, wish)
                return
            logger.info("social: what was asked for is not written now: %s", exc)


async def _window_goes(store: ChannelStore) -> bool:
    """Whether a window that is on may be turned off now: False when it is off already, ``Refused`` (``busy``) while
    numbers are read."""
    if not await _io(posts.window_on, store):
        return False
    # busy beside a filled form: the numbers are read in a tab of their own
    if (state := await _io(posts.window_state, store)) and state["busy"] and (state["for"] != "upload" or state["filled"]):
        raise Refused("busy", "the window is being used just now")
    return True


async def save_channel(store: ChannelStore, body: Any) -> dict:
    """A channel's settings. Turning its window off also takes the program out of one that is open: what is
    filled in stops, and its post is ``ready`` again. While numbers are read it is refused (``busy``)."""
    off = isinstance(body, dict) and body.get("window") is False and await _window_goes(store)
    saved = await _io(store.social.save_channel, store.channel.id, body)
    if off:
        await posts.let_go(store)
    return saved


async def save_ahead(social: Social, ahead: Ahead) -> bool:
    """Write a change of settings the person approved (``Social.look_ahead``), all of it or nothing; a window it
    turns off goes as in ``save_channel``. Any error means that nothing is written; False: it is, but a post that was
    being filled in could not be taken back."""
    need_here()
    off = [store for where, (old, new) in ahead.items() if where and old["window"] and not new["window"]
           for store in [social.notes(where)] if await _window_goes(store)]
    await _io(social.save_ahead, ahead)
    clean = True
    for store in off:
        try:
            await posts.let_go(store)
        except Exception:
            logger.exception("social: the open window of %s was not let go", store.channel.id)
            clean = False
    return clean


def edit_core(social: Social, topic_id: str, version: Optional[int], blocks: "list[dict]") -> dict:
    """Blocking. The person's change of the evidence: a block they typed or changed is theirs, whatever it
    said before of where it comes from."""
    core = social.topic(topic_id)["core"] or {"blocks": []}
    there = {b["id"]: b for b in core["blocks"]}

    def one(block: dict) -> dict:
        same = there.get(block["id"]) if isinstance(block.get("id"), str) else None
        if same and all(block.get(k, same[k]) == same[k] for k in ("kind", "text", "holds_when")):
            return same
        return {**{k: block.get(k) for k in ("id", "kind", "text", "holds_when")}, "from": "person"}
    return topic_view(social, social.set_core(topic_id, [one(b) for b in blocks], version=version or 0))
