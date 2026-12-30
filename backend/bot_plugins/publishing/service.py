"""The one place that joins the parts of the publishing Bot
(docs/design/2026-12-29-publishing-bot.md): what the routes do, the day's timer, the topic
and the message after a run, and what the platform's own pages told.

It runs where ``start`` was called (``main.py``, by the rule of ``core.messages.runner``): one
backend, never a Hive. Elsewhere only the reads answer: every change is ``not_here``.

**The timer** looks every ``TICK_S``. At ``at`` (local time) it takes the day's one turn, also
when the backend started later that day; a time that had passed when it was set is not made up.
On a day that has a note already, or while ``WAITING_NOTES`` finished ones wait, the turn writes
nothing and says why. A model that cannot be reached is no turn and no failure: the run is
``waiting`` and is made again the same day, once ``model_gate`` has the model back.

Every change of one note goes through its lock (``_note_lock``), so an edit that draws pages,
an upload and a click never cross. File work runs on the ``io`` pool.

Public: ``start``, ``stop``, ``here``, ``need_here``, ``media_key``, ``tick``, ``make_now``, ``after_run``, ``on_payloads``,
``overview``, ``standing``, ``note_view``, ``topic_view``, ``edit_note``,
``add_film``, ``set_note_state``, ``start_upload``, ``window``, ``read_pictures``,
``add_numbers``, ``add_topic``, ``patch_topic``, ``patch_comment``, ``comment_topic``,
``patch_finding``, ``CLOSED_WINDOW``.
"""
from __future__ import annotations

import asyncio
import hmac
import io
import logging
import secrets
import shutil
import time
import weakref
from datetime import timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core import executors
from core.bots import dm, model_gate
from bot_plugins.publishing import codes, comments as comment_rules, learning, topics as topic_rules
from bot_plugins.publishing.store import (METRICS, MAX_COVER, MAX_FILM, Invalid, NotFound, Refused, Store, _time, now, number)

logger = logging.getLogger(__name__)

TICK_S = 30.0
RETRY_S = 600.0             # a run the model gate did not explain is not repeated sooner
WAITING_NOTES = 3
TOTAL_DAYS = 30

CLOSED_WINDOW = {"open": False, "busy": False, "for": None, "note_id": None, "steps": [], "filled": False,
                 "last_read_at": None, "error": None}

_timers: dict[str, asyncio.Task] = {}
_here: set[str] = set()
#: the run being made, by platform: its task, and what to show until ``run.json`` has it
_making: dict[str, dict] = {}
_retry_at: dict[str, float] = {}
_expired: dict[str, str] = {}
_background: set[asyncio.Task] = set()
_note_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


async def _io(fn: Callable[..., Any], *args: Any) -> Any:
    return await executors.run_in("io", fn, *args)


def here(store: Store) -> bool:
    return store.platform.id in _here


def _starts(store: Store) -> bool:
    """It runs here, and still tidies what the last backend left."""
    return store.platform.id in _timers and not here(store)


def need_here(store: Store) -> None:
    """``Refused`` where the Bot does not run: a second backend on the same files would write
    over what the first one does."""
    if _starts(store):
        raise Refused("busy", "the publishing Bot is starting")
    if not here(store):
        raise Refused("not_here", "the publishing Bot does not run on this backend")


def _note_lock(store: Store, note_id: str) -> asyncio.Lock:
    key = f"{store.root}/{note_id}"
    lock = _note_locks.get(key)
    if lock is None:
        lock = _note_locks[key] = asyncio.Lock()
    return lock


def _learns(store: Store) -> bool:
    """Whether what just came in is still being read and judged (``_learn``)."""
    lock = _note_locks.get(f"{store.root}/learning")
    return lock is not None and lock.locked()


def _spawn(work: Awaitable[None]) -> None:
    task = asyncio.ensure_future(work)
    _background.add(task)
    task.add_done_callback(_background.discard)


# ── start, stop and the timer ────────────────────────────────────────────────

def start(store: Store) -> None:
    _timers[store.platform.id] = asyncio.create_task(_serve(store), name=f"social-{store.platform.id}")


async def stop() -> None:
    _here.clear()       # first: nothing new begins
    while tasks := [*_timers.values(), *(m["task"] for m in _making.values() if m["task"]), *_background]:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        _timers.clear()
        _making.clear()         # a task cancelled before it began clears nothing itself
        _background.difference_update(tasks)


async def _serve(store: Store) -> None:
    pid = store.platform.id
    while True:
        try:
            if pid not in _here:        # nothing runs before what the last backend left is tidied
                cut = await _io(store.tidy)
                _here.add(pid)
                if cut:
                    _spawn(_tell(store, cut))
            await tick(store)
        except Exception:  # noqa: BLE001: the next look tries again
            logger.exception("social: the timer of %s", pid)
        await asyncio.sleep(TICK_S)


def _day(value: Any) -> Optional[str]:
    at = _time(value)
    return at.astimezone().date().isoformat() if at else None


def _has_note(notes: list[dict], day: str) -> bool:
    """A note made or published on *day*. A rejected one is none: it left the day without."""
    return any(n["state"] != "rejected" and day in (_day(n["made_at"]), _day(n["published_at"])) for n in notes)


def _due(store: Store) -> Optional[dict]:
    """What the timer has to do now: ``{"by", "topic_id"}`` to make a note, with ``why`` for a
    turn that writes nothing, None for nothing."""
    settings = store.settings()
    if not settings:
        return None
    at = now()
    day = at.date().isoformat()
    if _expired.get(store.platform.id) != day:
        store.expire()
        _expired[store.platform.id] = day
    run = store.run()
    if run and _waits_today(run, day) and run["by"] == "person" and not _dropped(store, run["topic_id"]):
        return {"by": "person", "topic_id": run["topic_id"]}
    if not settings["enabled"] or at.strftime("%H:%M") < settings["at"] or store.timer_day() == day:
        return None
    notes = store.notes()
    why = ("has_note_today" if _has_note(notes, day) else
           "three_waiting" if sum(n["state"] == "ready" for n in notes) >= WAITING_NOTES else None)
    return {"by": "timer", "topic_id": None, "why": why}


def _dropped(store: Store, topic_id: Optional[str]) -> bool:
    return any(t["id"] == topic_id and t["state"] == topic_rules.DROPPED for t in store.topics())


def _waits_today(run: dict, day: str) -> bool:
    return run["result"] == "waiting" and _day(run["started_at"]) == day


async def tick(store: Store) -> None:
    """One look at the clock (module docstring)."""
    if store.platform.id in _making or time.monotonic() < _retry_at.get(store.platform.id, 0.0):
        return
    due = await _io(_due, store)
    if due is None:
        return
    if due.get("why"):
        await _pass(store, due["why"])
        return
    if store.platform.id in _making:    # the person was faster
        return
    if model_gate.blocked():
        run = await _io(store.run)
        if run and _waits_today(run, now().date().isoformat()):
            return                      # said already
    await make_now(store, by=due["by"], topic_id=due["topic_id"])


async def _pass(store: Store, why: str) -> None:
    """The day's turn that writes nothing."""
    def note_it() -> dict:
        store.set_timer_day(now().date().isoformat())
        return store.set_run(by="timer", step="done", result="nothing", reason={"code": why, "params": {}})
    pid = store.platform.id
    if pid in _making:
        return
    # the place of a run, so none the person starts now is taken for this one
    _making[pid] = {"task": None, "before": None, "shown": _begun("timer", None)}
    try:
        run = await _io(note_it)
    finally:
        _making.pop(pid, None)
    if why != "has_note_today":
        _spawn(_tell(store, run))


# ── making a note ────────────────────────────────────────────────────────────

def _begun(by: str, topic_id: Optional[str]) -> dict:
    """A run before ``run.json`` has it."""
    return {"id": "", "by": by, "topic_id": topic_id, "step": "material", "started_at": now().isoformat(),
            "ended_at": None, "result": None, "reason": None, "note_ids": [], "installing": False}


def _shown_run(store: Store) -> Optional[dict]:
    """The run the page shows: the one just started until ``run.json`` has it."""
    run, making = store.run(), _making.get(store.platform.id)
    if making and (run is None or run["id"] == making["before"]):
        return making["shown"]
    return run


async def make_now(store: Store, *, by: str, topic_id: Optional[str] = None) -> dict:
    """Start making a note in a task of its own; the run as it stands."""
    need_here(store)
    pid = store.platform.id
    if pid in _making:
        raise Refused("busy", "a note is being written")
    # taken before the first await, so two clicks start one run
    shown = _begun(by, topic_id)
    mine = _making[pid] = {"task": None, "before": None, "shown": shown}

    def begin() -> bool:
        if not store.is_set_up():
            raise Refused("not_set_up", "the Bot is not set up")
        if topic_id is not None and store.topic(topic_id)["state"] == topic_rules.WRITING:
            raise Refused("busy", "this topic is being written")
        if model_gate.blocked():
            store.set_run(by=by, topic_id=topic_id, result="waiting")
            return False
        if by == "timer":
            store.set_timer_day(now().date().isoformat())
        mine["before"] = (store.run() or {}).get("id")
        return True

    try:
        going = await _io(begin)
        need_here(store)       # stopped meanwhile
    except BaseException:
        _making.pop(pid, None)
        raise
    if not going:
        _making.pop(pid, None)
        return await _io(store.run)
    mine["task"] = asyncio.create_task(_make(store, by, topic_id), name=f"social-make-{pid}")
    return shown


async def _make(store: Store, by: str, topic_id: Optional[str]) -> None:
    from bot_plugins.publishing import making
    pid = store.platform.id
    try:
        try:
            run = await making.make(store, by=by, topic_id=topic_id)
        except Exception as exc:  # noqa: BLE001: whatever failed, the run ends and says so
            logger.exception("social: making a note failed")
            run = await _io(_failed, store, by, topic_id, type(exc).__name__)
        if run["result"] == "waiting":
            _retry_at[pid] = time.monotonic() + (0.0 if model_gate.blocked() else RETRY_S)
            if by == "timer":
                await _io(store.set_timer_day, None)        # its turn is still to come
        await after_run(store, run)
    except Exception:  # noqa: BLE001
        logger.exception("social: what follows a run failed")
    finally:
        _making.pop(pid, None)


def _failed(store: Store, by: str, topic_id: Optional[str], detail: str) -> dict:
    run = store.run()
    step = run["step"] if run and not run["ended_at"] else "material"
    fields = {"by": by} if topic_id is None else {"by": by, "topic_id": topic_id}
    return store.set_run(**fields, result="failed",
                         reason={"code": "session_failed", "params": {"step": step, "detail": detail}})


async def after_run(store: Store, run: dict) -> None:
    """The topic after its run, and the message to the person."""
    await _io(_settle_topic, store, run)
    if run["result"] != "waiting":
        _spawn(_tell(store, run))       # a slow Slack does not keep the Bot busy


def _settle_topic(store: Store, run: dict) -> None:
    if not run.get("topic_id"):
        return
    try:
        topic = store.topic(run["topic_id"])
    except NotFound:
        return
    reason = run.get("reason") or {}
    if run["result"] in ("ready", "rejected"):
        store.update_topic(topic["id"], state=topic_rules.WRITTEN)
    elif run["result"] == "nothing" and reason.get("code") == "sources_dont_carry":
        store.update_topic(topic["id"], state=topic_rules.DROPPED, reason=reason)
    elif topic["state"] == topic_rules.WRITING:
        store.update_topic(topic["id"], state=topic.get("was") or topic_rules.NEXT)


def _message(store: Store, run: dict) -> Optional[dm.OwnerDM]:
    settings = store.settings()
    if not settings.get("notify"):
        return None
    language, reason = settings["language"], run.get("reason") or {}
    if run["result"] == "ready":
        title = next((store.note(i)["title"] for i in run["note_ids"]), "")
        what = codes.say(language, "ready", title=title)
    else:
        why = codes.say(language, str(reason.get("code") or ""), **(reason.get("params") or {}))
        what = codes.say(language, "none", why=why)
    names = store.platform.names
    return dm.build_owner_dm([dm.DMItem(
        who=names.get(language[:2], names["en"]), what=what, due="", action=codes.say(language, "look"),
        link=f"swarmai://bots/{store.platform.id}?page=work")])


async def _tell(store: Store, run: dict) -> None:
    """One message to the person; that it could not be sent changes nothing else."""
    try:
        message = await _io(_message, store, run)
        if message is not None:
            logger.info("social: message to the person: %s", (await dm.deliver(message))[:200])
    except dm.DMUnavailable:
        logger.info("social: no message sent, no Slack is connected")
    except Exception as exc:  # noqa: BLE001
        logger.warning("social: the message was not sent (%s)", type(exc).__name__)


# ── what the page shows ──────────────────────────────────────────────────────

def _totals(notes: list[dict]) -> dict:
    """The newest known numbers of the notes of the last 30 days; a number nobody read is null."""
    since = now() - timedelta(days=TOTAL_DAYS)
    recent = [n for n in notes if n["state"] == "published" and (at := _time(n["published_at"])) and at >= since]
    out: dict[str, Any] = {"days": TOTAL_DAYS, "notes": len(recent)}
    for key in ("views", "likes", "collects", "comments", "follows"):
        known = [v for n in recent
                 if (v := next((r[key] for r in reversed(n["reads"]) if r.get(key) is not None), None)) is not None]
        out[key] = sum(known) if known else None
    return out


def _can_notify() -> bool:
    try:
        dm.build_owner_dm([])
        return True
    except dm.DMUnavailable:
        return False


_MEDIA = secrets.token_bytes(32)


def media_key(store: Store, note_id: str) -> str:
    """Opens the pictures and the film of one note until this backend ends. A picture on the page
    is loaded by the browser, which sends no caller key, so its address carries this one; only
    who may read the note is given it."""
    return hmac.new(_MEDIA, f"{store.platform.id}/{note_id}".encode(), "sha256").hexdigest()[:32]


def _short(store: Store, note: dict) -> dict:
    return {**{k: v for k, v in note.items() if k not in ("body", "cards", "reads")},
            "last_read": next(reversed(learning.by_day(note["reads"])), None), "media": media_key(store, note["id"])}


def _with_question(topic: dict, texts: dict[str, str]) -> dict:
    asked = next((texts[i] for i in topic.get("comment_ids") or [] if i in texts), None)
    return {**topic, "question": asked}


def topic_view(store: Store, topic: dict) -> dict:
    """A topic with what the readers asked, for the page only: the brief never takes it from here."""
    return _with_question(topic, {c["id"]: c["text"] for c in store.comments()} if topic["comment_ids"] else {})


def note_view(store: Store, note_id: str) -> dict:
    return {**store.note(note_id), "comments": [c for c in store.comments() if c["note_id"] == note_id],
            "media": media_key(store, note_id)}


def overview(store: Store) -> dict:
    """Everything the page shows. Blocking."""
    settings, on = store.settings(), here(store)
    # what goes on by itself is read before what it leaves behind: of two moments the page then
    # shows at worst "still going", and looks again in seconds
    window_state, run, learns = CLOSED_WINDOW, _shown_run(store), _learns(store)
    if settings and on:
        from bot_plugins.publishing import window as window_part
        window_state = window_part.of(store).state()
    notes, comments = store.notes(), store.comments()
    texts = {c["id"]: c["text"] for c in comments}
    return {
        "set_up": bool(settings), "here": on or _starts(store),
        "platform": {"id": store.platform.id, "limits": store.platform.limits()},
        "settings": settings or None, "can_notify": _can_notify(), "run": run,
        "learning": learns, "window": window_state, "notes": [_short(store, n) for n in notes],
        "topics": [_with_question(t, texts) for t in store.topics()],
        "comments": [c for c in comments if c["state"] == "open"],
        "findings": store.findings(), "totals": _totals(notes), "set_aside": store.set_aside()}


def standing(store: Store) -> Optional[dict]:
    """How the Bot stands, for its row in the roster; None before it is set up. Blocking."""
    settings = store.settings()
    if not settings:
        return None
    notes, run, day = store.notes(), store.run(), now().date().isoformat()
    ready = sum(n["state"] == "ready" for n in notes)
    asked = sum(map(comment_rules.worth_answering, store.comments()))
    if store.platform.id in _making:
        today = "writing"
    elif _has_note([n for n in notes if n["state"] != "dropped"], day):
        today = "done"
    else:       # also when the day's note was put away: nothing goes out
        ended = run and run["result"] not in (None, "waiting") and _day(run["ended_at"]) == day
        today = "none" if ended or _has_note(notes, day) else "open"
    return {"enabled": settings["enabled"], "waiting": ready + asked,
            "last_wake_at": (run["ended_at"] or run["started_at"]) if run else None,
            "params": {"ready": ready, "uploading": sum(n["state"] == "uploading" for n in notes),
                       "comments": asked, "today": today}}


# ── what the person and a chat change ────────────────────────────────────────

async def edit_note(store: Store, note_id: str, changes: dict, *, edited_at: Optional[str], by_person: bool) -> dict:
    """Change the words of a note; new ``cards`` are drawn and taken with their pages. What the
    checks say stays in ``problems``: it stops the upload, not the edit."""
    from bot_plugins.publishing import checks, making
    async with _note_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["edited_at"] != edited_at:
            raise Refused("edited", "the note was changed meanwhile", edited_at=note["edited_at"])
        if note["state"] in ("uploading", "published"):
            raise Refused("uploading" if note["state"] == "uploading" else "state",
                          f"the note is {note['state']}", state=note["state"])
        cards = changes.pop("cards", None)
        if cards is not None and note["kind"] == "film":
            raise Invalid("invalid", "a film has no cards", field="cards")
        if cards is not None and cards != note["cards"]:
            # while they are drawn a stop may leave the old cards or the new ones: what is wrong
            # with either stands until it is known which
            said = await _io(lambda: checks.problems(store, {**note, **changes, "cards": cards}, by_person=by_person))
            both = note["problems"] + [p for p in said if p not in note["problems"]]
            await _io(lambda: store.update_note(note_id, expect_state=note["state"], problems=both))
            try:
                await making.redraw(store, note_id, cards)
            except BaseException:
                if (await _io(store.note, note_id))["cards"] == note["cards"]:
                    await _io(lambda: store.update_note(note_id, problems=note["problems"]))
                raise

        def keep() -> dict:
            problems = checks.problems(store, {**store.note(note_id), **changes}, by_person=by_person)
            store.update_note(note_id, expect_state=note["state"], problems=problems,
                              edited_at=now().isoformat(), **changes)
            return note_view(store, note_id)
        return await _io(keep)


def _cover_png(path: Path) -> bytes:
    from PIL import Image
    try:
        if path.stat().st_size > MAX_COVER:
            raise ValueError("too large")
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
            if im.width * im.height > 50_000_000:
                raise ValueError("too large")
            out = io.BytesIO()
            im.convert("RGB").save(out, "PNG")
            return out.getvalue()
    except Exception:  # noqa: BLE001: a decoder raises anything on a broken file
        raise Invalid("invalid", "the cover is no picture that can be used", field="cover") from None


def _plain_file(value: str, field: str) -> Path:
    path = Path(value).expanduser()
    try:
        if path.is_absolute() and path.resolve(strict=True).is_file():
            return path.resolve()
    except (OSError, RuntimeError, ValueError):
        pass
    raise Invalid("invalid", f"{field} is the full path of a file", field=field)


async def add_film(store: Store, fields: dict, *, file: str, cover: str, by_person: bool) -> dict:
    """A finished film becomes a ``ready`` note; its files are copied."""
    from bot_plugins.publishing import checks

    def add() -> dict:
        lines = {x["id"] for x in store.settings().get("lines") or []}
        if fields["line"] not in lines:
            raise Invalid("invalid", "no such line", field="line")
        film = _plain_file(file, "file")
        if film.suffix.lower() != ".mp4" or film.stat().st_size > MAX_FILM:
            raise Invalid("invalid", "the film is an mp4 of at most 1 GB", field="file")
        picture = _cover_png(_plain_file(cover, "cover"))
        note = store.new_note({**fields, "kind": "film", "state": "ready",
                               "form": {"cover": "film", "title": None}}, film=film, cover=picture)
        try:
            store.update_note(note["id"], problems=checks.problems(store, note, by_person=by_person))
        except Exception:
            shutil.rmtree(store.note_dir(note["id"]), ignore_errors=True)   # never a ready note nobody checked
            raise
        return note_view(store, note["id"])
    return await executors.run_in("nav_action", add)        # up to 1 GB: never on the pool of short reads


def _problems_now(store: Store, note: dict) -> list[dict]:
    """What stops an upload now: the limits and words as the settings are today, and what the
    last check of a model's text left (``codes.PERSON_PROBLEMS`` are the ones asked again)."""
    from bot_plugins.publishing import checks
    left = [p for p in note["problems"] if p.get("code") not in codes.PERSON_PROBLEMS]
    return checks.problems(store, note, by_person=True) + left


async def set_note_state(store: Store, note_id: str, to: str, *, seen: Optional[str] = None) -> dict:
    """The person's click. Taking back a rejected note draws its pages first, and so does a
    dropped one whose pages went."""
    from bot_plugins.publishing import checks, making
    async with _note_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["state"] == to:
            return await _io(note_view, store, note_id)
        # a window that closed meanwhile made it ready again, which changes nothing of the wish
        if seen and note["state"] != seen and (seen, note["state"]) != ("uploading", "ready"):
            raise Refused("state", f"the note is {note['state']}", state=note["state"])
        changes: dict[str, Any] = {}
        if to == "ready" and note["state"] in ("rejected", "dropped"):
            missing = await _io(store.page, note_id, 1) is None
            if note["kind"] == "pages" and (note["state"] == "rejected" or missing):
                if not note["cards"]:
                    raise Refused("no_pages", "it has no pages to draw")
                await making.redraw(store, note_id, note["cards"])
            # "still publish" is the person's word on a rejected note; one they only took back
            # keeps what its last check said
            changes["problems"] = await _io(lambda: (
                checks.problems(store, store.note(note_id), by_person=True) if note["state"] == "rejected"
                else _problems_now(store, store.note(note_id))))
        # the window may close while the person decides
        uploading = note["state"] == "uploading"
        expect = ("uploading", "ready") if uploading or to == "published" else note["state"]

        def move() -> dict:
            store.update_note(note_id, expect_state=expect, state=to, **changes)
            return note_view(store, note_id)
        moved = await _io(move)
        if uploading and here(store):   # nothing more is filled into a page that is theirs again
            from bot_plugins.publishing import window as window_part
            await window_part.of(store).leave(note_id)
        return moved


async def window(store: Store, for_: str, note_id: Optional[str] = None) -> dict:
    """Open the window for the creator page (``home``), the numbers (``read``) or an upload;
    ``front`` brings the open one forward. The window's state."""
    from bot_plugins.publishing import window as window_part
    need_here(store)
    if not await _io(store.is_set_up):
        raise Refused("not_set_up", "the Bot is not set up")
    mine = window_part.of(store)
    if for_ == "front":
        await mine.front()
        return await _io(mine.state)
    return await mine.open(for_, note_id)


async def start_upload(store: Store, note_id: str) -> dict:
    need_here(store)
    async with _note_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["state"] != "ready":
            raise Refused("uploading" if note["state"] == "uploading" else "state",
                          f"the note is {note['state']}", state=note["state"])
        problems = await _io(_problems_now, store, note)
        if problems != note["problems"]:
            await _io(lambda: store.update_note(note_id, expect_state="ready", problems=problems))
        if problems:
            raise Refused("problems", "the note cannot be uploaded as it is", problems=problems)
        try:
            return await window(store, "upload", note_id)
        except FileNotFoundError:
            raise Refused("files_gone", "the note's pictures or film are not in its folder") from None


# ── numbers and comments ─────────────────────────────────────────────────────

async def _learn(store: Store, note_ids: list[str]) -> None:
    """What needs the model, after the numbers are shown; one at a time, so nothing is asked twice."""
    try:
        async with _note_lock(store, "learning"):
            for note_id in note_ids:
                await comment_rules.read_new(store, note_id)
            await _io(learning.refresh, store)
            for note_id in note_ids:
                await learning.judge(store, note_id)
    except Exception:  # noqa: BLE001: the next read does it
        logger.exception("social: learning from the numbers failed")


async def read_pictures(store: Store, note_id: str, pictures: list[bytes]) -> dict:
    """What the pictures say, for the person to confirm; nothing is stored."""
    from bot_plugins.publishing import screenshot
    note = await _io(store.note, note_id)
    if note["state"] != "published":
        raise Refused("state", "the note is not published", state=note["state"])
    if model_gate.blocked():
        raise Refused("model_unreachable", "the model cannot be reached now")
    try:
        got = await screenshot.from_pictures(store.platform, note, pictures)
    except screenshot.NotAPicture as exc:
        raise Invalid("invalid", str(exc), field="pictures") from None
    except Exception as exc:  # noqa: BLE001: whatever the call failed with, the person can type the numbers
        logger.warning("social: pictures could not be read (%s)", type(exc).__name__)
        raise Refused("model_unreachable" if model_gate.blocked() else "not_read",
                      "the pictures could not be read now") from None
    return {**got, "found": {k: _known(k, (got.get("found") or {}).get(k)) for k in METRICS}}


async def add_numbers(store: Store, note_id: str, numbers: dict, comments: list[str], how: str) -> dict:
    """The numbers the person confirmed, with the comments they saw."""
    def keep() -> dict:
        if comments and all(numbers.get(k) is None for k in METRICS):
            if store.note(note_id)["state"] != "published":
                raise Refused("state", "the note is not published")
        else:
            store.add_read(note_id, {**numbers, "how": how})
        store.add_comments(note_id, [{"text": c, "how": how} for c in comments])
        learning.refresh(store)
        return note_view(store, note_id)
    out = await _io(keep)
    _spawn(_learn(store, [note_id]))
    return out


def _known(name: str, value: Any) -> Any:
    """A number of a page nobody promised a shape for; what cannot be one is not known."""
    try:
        return number(name, value)
    except Invalid:
        logger.warning("social: a read gave %s as %.60r, which it cannot be", name, value)
        return None


async def on_payloads(store: Store, payloads: list[dict]) -> dict:
    """What the platform's page loaded for itself: the numbers and comments of the notes it
    names. ``{"notes": n}``, or ``{"error": "page_changed"}`` when nothing in it was known."""
    from bot_plugins.publishing import read

    def keep() -> tuple[int, list[str]]:
        published = [n for n in store.notes() if n["state"] == "published"]
        found = read.notes_from_payloads(store.platform, payloads)
        wrote = read.comments_from_payloads(store.platform, payloads)
        if not found and not wrote:
            return (-1 if published and not read.lists_nothing(payloads) else 0), []
        touched: list[str] = []
        for note_id, row in read.match(published, found) if found else []:
            numbers = {k: _known(k, row.get(k)) for k in METRICS}
            try:
                if row.get("platform_id"):
                    store.update_note(note_id, expect_state="published", platform_id=str(row["platform_id"])[:100])
                if any(v is not None for v in numbers.values()):
                    store.add_read(note_id, {**numbers, "how": "page"})
                    touched.append(note_id)
            except (NotFound, Refused):     # taken back meanwhile; the others go on
                continue
        count = len(touched)
        for note_id, rows in _by_note(store, wrote).items():
            if store.add_comments(note_id, rows) and note_id not in touched:
                touched.append(note_id)
        learning.refresh(store)
        return count, touched
    count, touched = await _io(keep)
    if count < 0:
        return {"error": "page_changed"}
    if touched:
        _spawn(_learn(store, touched))
    return {"notes": count}


def _by_note(store: Store, rows: list[dict]) -> dict[str, list[dict]]:
    """The comments by the published note they stand under: its platform id, else its title when
    only one note has it."""
    published = [n for n in store.notes() if n["state"] == "published"]
    out: dict[str, list[dict]] = {}
    for row in rows:
        key = "platform_id" if row.get("platform_id") else "title"
        under = [n["id"] for n in published if row.get(key) and n[key] == row[key]]
        if len(under) == 1:
            out.setdefault(under[0], []).append({"text": row.get("text"), "at": row.get("at"), "how": "page"})
    return out


# ── topics, comments, findings ───────────────────────────────────────────────

def add_topic(store: Store, row: dict) -> dict:
    """Blocking. A topic from a person or their chat."""
    added = store.add_topics([{**row, "from": "person"}])
    if not added:
        raise Refused("claim_used", "this claim was made before")
    return topic_view(store, added[0])


def patch_topic(store: Store, topic_id: str, change: dict) -> dict:
    return topic_view(store, store.order_topic(topic_id, state=change.get("state"), move="before" in change,
                                               before=change.get("before")))


def patch_comment(store: Store, comment_id: str, change: dict) -> dict:
    out = store.update_comment(comment_id, **change)
    learning.refresh(store)
    return out


def comment_topic(store: Store, comment_id: str) -> dict:
    topic = topic_rules.from_comment(store, comment_id)
    learning.refresh(store)
    return topic_view(store, topic)


#: what the person may make of a finding; what readers asked is never applied, since applied
#: findings reach the brief
_DECIDED = {("suggested", "applied"), ("suggested", "declined"), ("applied", "withdrawn"),
            ("withdrawn", "applied"), ("declined", "applied")}


def patch_finding(store: Store, finding_id: str, state: str) -> dict:
    def decide(rows: list[dict]) -> dict:
        row = next((r for r in rows if r["id"] == finding_id), None)
        if row is None:
            raise NotFound("not_found", "no such finding")
        if row["state"] != state:
            if (row["state"], state) not in _DECIDED or (row["about"] == "asked" and state == "applied"):
                raise Refused("state", f"a finding that is {row['state']} cannot become {state}")
            row.update(state=state, decided_at=now().isoformat())
        return dict(row)
    row = store.change("findings", decide)
    if state == "applied" and row["about"] != "note":       # a comparison taken back in has to hold today
        learning.refresh(store)
        row = next((r for r in store.findings() if r["id"] == finding_id), None)
        if row is None:
            raise Refused("state", "it no longer holds")
    return row
