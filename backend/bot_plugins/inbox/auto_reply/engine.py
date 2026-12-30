"""Which messages are decided, the two minutes before a send, the send, and a restart.

Two tasks beside the Inbox runner, on the same installs (``core.messages.runner.should_run``), so
that a slow decision never holds up a due reply:

- the **decider** wakes after every pull and when the setting changes. It takes the open Slack
  items that wait on a reply and arrived after the person turned the mode on, at most
  ``FRESH`` ago, once each (``lines.decide``), oldest first;
- the **sender** wakes at the next due time. It sends through ``core.messages.send.send_item``,
  which reads the conversation, calls ``lines.still`` and only then reserves the send.

One row of ``inbox_auto_replies`` is one decision::

    held | would_send (Trial) | waiting -> sending -> done
                                waiting -> stopped | held | again

``waiting -> sending`` is one statement at the end of the last look, so of Stop, Off, a pause
and the send exactly one wins. How a send ended is its ``inbox_sends`` row's to say
(``send_id``), an unclear one included: it is settled by the pulls and never sent again.

**Nothing goes out late.** A reply still waiting when the backend starts, or whose time passed
more than ``LATE`` ago (the machine slept), is closed as ``again``: its message is decided from
the beginning, with a new wait. A row left ``sending`` is done when its send was reserved, else
nothing went out and it is decided again.

The mode is read again after a decision, before it is stored, and in the last look; so is whether
the item still waits on a reply and its channel is still on.

Public: ``start``, ``stop_tasks``, ``wake``, ``decide_new``, ``send_due``, ``recover``, ``stop``,
``send_now``, ``mark``, ``correct_writer``, ``taking_back``, ``take_back``, ``stop_all``,
``untold``, ``told``, ``Refused``, ``WAIT``, ``LATE``, ``FRESH``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from typing import Any, Optional

from bot_plugins.inbox.auto_reply import lines, settings as person
from bot_plugins.inbox.auto_reply.lines import Decision, Held
from core.messages import send, store
from core.messages.sources.common import operation_budget

logger = logging.getLogger(__name__)

WAIT = timedelta(minutes=2)
LATE = timedelta(seconds=45)
FRESH = timedelta(hours=24)
#: the reads of one decision, and of the last look; past it the reply stays a draft
READS_S = 180.0
LAST_LOOK_S = 60.0
IDLE_S = 900.0
TAKE_BACK_FOR = timedelta(minutes=4)    # a preview's token is good for five

_tasks: list[asyncio.Task] = []
_events: dict = {}
#: reply id -> (when, token) of a deletion the person was shown (this process)
_offered: dict[str, tuple[Any, str]] = {}


class Refused(Exception):
    """What the person asked cannot be done (any more): ``code``."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code, self.message = code, message or code


async def _mode() -> tuple[str, person.Settings]:
    s = await store.run_blocking(person.load)
    return await store.run_blocking(person.mode_now, s), s


def _stamp() -> str:
    return store.ts(store.now())


# ── deciding ─────────────────────────────────────────────────────────────────

async def decide_new() -> int:
    """Decide the items that have no decision yet. Returns how many."""
    from database import db
    mode, s = await _mode()
    if mode == "off" or not s.since:
        return 0
    done = 0
    while mode != "off":
        since = max(s.since, store.ts(store.now() - FRESH))
        items = await db.inbox_auto_todo(since, 1)
        if not items or not await _decide(items[0]):
            break
        done += 1
        mode, s = await _mode()
    return done


async def _decide(item: dict) -> bool:
    """One item; False when no decision was stored (the mode went off meanwhile)."""
    from database import db
    found, held = Decision(), None
    _, s = await _mode()
    try:
        await _through(item, s, found)
    except Held as h:
        held = h
    except Exception as exc:  # noqa: BLE001 — what cannot be read or asked is not certain
        logger.info("inbox: an automatic reply could not be decided (%s)", type(exc).__name__)
        held = Held("3", "cannot_read")
    mode, now = await _mode()
    if mode == "off":
        return False
    if held is None and now != s:
        return True             # decided under another setting: it is taken up again at once
    stamp = store.now()
    state = "held" if held else "waiting" if mode == "on" else "would_send"
    if held:
        found.facts["params"] = held.params
    row = {"id": store.new_id("ar"), "item_id": item["id"], "source_id": item["source_id"], "mode": mode,
           "state": state, "line": held.line if held else "", "reason": held.reason if held else "",
           "facts": json.dumps(found.facts, ensure_ascii=False), "text": found.text,
           "sources": json.dumps([f.out() for f in found.sources], ensure_ascii=False),
           "due_at": store.ts(stamp + WAIT) if state == "waiting" else None,
           "created_at": store.ts(stamp), "updated_at": store.ts(stamp)}
    if await db.inbox_get_source(item["source_id"]) is not None:
        await db.inbox_auto_insert(row)
        logger.info("inbox: automatic reply %s: %s%s", row["id"], state, f" (line {held.line}, {held.reason})" if held else "")
    _wake_sender()
    return True


async def _through(item: dict, s: person.Settings, found: Decision) -> None:
    from database import db
    row = await db.inbox_get_source(item["source_id"])
    if row is None:
        raise Held("1", "not_slack")
    source = await store.open_source(row)
    try:
        with operation_budget(READS_S):
            me = await source.whoami()
            await lines.decide(item, source, me, s, found)
    finally:
        await source.close()


# ── sending ──────────────────────────────────────────────────────────────────

async def send_due() -> int:
    """Send what is due now. Returns how many were handed to the source."""
    from database import db
    sent = 0
    for row in reversed(await db.inbox_auto_rows(("waiting",))):
        due = store.parse_ts(row["due_at"]) or store.now()
        if store.now() - due > LATE:
            await _again(row, "waiting")
        elif due <= store.now():
            sent += await _send(row)
    return sent


async def _again(row: dict, expect: str) -> None:
    from database import db
    await db.inbox_auto_move(row["id"], _stamp(), expect=expect, state="again", reason="late")
    wake()


async def _send(row: dict) -> int:
    from database import db
    item = await db.inbox_get_item(row["item_id"])
    send_id = store.new_id("snd")

    async def hold(expect: str, line: str, reason: str, **params: Any) -> int:
        await db.inbox_auto_move(row["id"], _stamp(), expect=expect, state="held", line=line, reason=reason,
                                 facts={"params": params})
        logger.info("inbox: automatic reply %s not sent (line %s, %s)", row["id"], line, reason)
        return 0

    async def last_look(source: Any, _thread: Any) -> None:
        with operation_budget(LAST_LOOK_S):
            await lines.still(item, row, source, await source.whoami(), (await _mode())[1])
        if (await _mode())[0] != "on":
            raise Held("", "turned_off")
        await _still_asked(row["item_id"])
        if not await db.inbox_auto_move(row["id"], _stamp(), expect="waiting", state="sending", send_id=send_id):
            raise Held("", "stopped")       # the person was first: the row says so already

    try:
        await _still_asked(row["item_id"])
        out = await send.send_item(item["id"], row["text"], json.loads(row["facts"])["target_sha"],
                                   origin=send.automatic("inbox-reply"), send_id=send_id, last_look=last_look)
    except Held as h:
        return await hold("waiting", h.line, h.reason, **h.params)
    except send.SendRefused as exc:
        for expect in ("waiting", "sending"):
            await hold(expect, "" if exc.code == "not_chosen" else "3",
                       {"not_open": "you_answered", "not_chosen": "turned_off"}.get(exc.code, "cannot_send"))
        return 0
    except asyncio.CancelledError:
        raise                               # the row stays as it is: recover() reads what became of it
    except Exception as exc:  # noqa: BLE001 — before the claim nothing was sent; after it, its send row says
        logger.warning("inbox: automatic reply %s failed (%s)", row["id"], type(exc).__name__)
        await hold("waiting", "3", "cannot_read")
        await _settle(row["id"])
        return 0
    if out["id"] != send_id:
        return await hold("sending", "3", "you_answered")      # their own send holds the item
    await db.inbox_auto_move(row["id"], _stamp(), expect="sending", state="done")
    return 1


async def _still_asked(item_id: str) -> None:
    """The item still waits on the person's reply, in a channel that is on. Raises ``Held``."""
    from database import db
    item = await db.inbox_get_item(item_id)
    if item is None or item["state"] != "open":
        raise Held("3", "you_answered")
    if item["lane"] != "reply":
        raise Held("3", "needs_none")
    source = await db.inbox_get_source(item["source_id"])
    if source is None or not source["enabled"]:
        raise Held("1", "source_off")


async def recover() -> None:
    """At the start: what a stopped backend left waiting is decided again; what it left sending
    is done when its send was reserved, else decided again."""
    from database import db
    for row in await db.inbox_auto_rows(("waiting",), limit=1_000):
        await _again(row, "waiting")
    for row in await db.inbox_auto_rows(("sending",), limit=1_000):
        await _settle(row["id"])


async def _settle(auto_id: str) -> None:
    from database import db
    row = await db.inbox_auto_get(auto_id)
    if row is None or row["state"] != "sending":
        return
    if row["send_id"] and await db.inbox_get_send(row["send_id"]):
        await db.inbox_auto_move(auto_id, _stamp(), expect="sending", state="done")
    else:
        await _again(row, "sending")


# ── what the person does ─────────────────────────────────────────────────────

async def _row(auto_id: str) -> dict:
    from database import db
    row = await db.inbox_auto_get(auto_id)
    if row is None:
        raise Refused("not_found")
    return row


async def stop(auto_id: str) -> None:
    from database import db
    await _row(auto_id)
    if not await db.inbox_auto_move(auto_id, _stamp(), expect="waiting", state="stopped", reason="you_stopped"):
        raise Refused("not_waiting")


async def send_now(auto_id: str) -> None:
    """The rest of the wait is over; every check of the last look is made all the same."""
    from database import db
    await _row(auto_id)
    if not await db.inbox_auto_move(auto_id, _stamp(), expect="waiting", due_at=_stamp()):
        raise Refused("not_waiting")
    _wake_sender()


async def stop_all(reason: str) -> int:
    from database import db
    return await db.inbox_auto_stop_waiting(_stamp(), reason)


async def mark(auto_id: str, value: Optional[str]) -> bool:
    """Right or wrong (None takes it back). One marked wrong while On sets the mode back to
    Trial and stops what waits; True when it did."""
    row = await _row(auto_id)
    if row["state"] not in ("would_send", "sending", "done"):
        raise Refused("nothing_to_mark")
    back = False
    if value == "wrong" and (await store.run_blocking(person.load)).mode == "on":
        # first: nothing more goes out, whatever becomes of the mark
        await store.run_blocking(lambda: person.save(mode="trial"))
        await stop_all("marked_wrong")
        back = True
    await _write(auto_id, mark=value)
    return back


async def _write(auto_id: str, **fields: Any) -> dict:
    """Write *fields* whatever becomes of the row's state meanwhile. Returns the row before."""
    from database import db
    for _ in range(10):         # a row changes its state only a few times in its life
        row = await _row(auto_id)
        if await db.inbox_auto_move(auto_id, _stamp(), expect=row["state"], **fields):
            return row
    raise Refused("busy")


async def correct_writer(auto_id: str, who: str) -> bool:
    """The person says who wrote the message. A reply that went to the wrong one is wrong."""
    from database import db
    row = await _row(auto_id)
    taken_for = json.loads(row["facts"] or "{}").get("writer")
    if not isinstance(taken_for, dict):
        raise Refused("no_assistant")
    await _write(auto_id, facts={"writer": {"corrected": who}})
    if who == "colleague" and taken_for["who"] == "assistant":
        if await db.inbox_auto_move(auto_id, _stamp(), expect="waiting", state="stopped", reason="you_stopped"):
            return False
        if (await _row(auto_id))["state"] in ("would_send", "sending", "done"):
            return await mark(auto_id, "wrong")
    return False


async def _sent(auto_id: str) -> tuple[dict, dict]:
    from database import db
    row = await _row(auto_id)
    sent = await db.inbox_get_send(row["send_id"]) if row["send_id"] else None
    if sent is None or sent["status"] != "sent" or not sent["external_msg_id"] or row["taken_back_at"]:
        raise Refused("not_sent")
    return row, sent


async def _on_source(source_id: str, act: Any) -> Any:
    from database import db
    row = await db.inbox_get_source(source_id)
    if row is None:
        raise Refused("cannot_take_back")
    try:
        source = await store.open_source(row)
        try:
            with operation_budget(LAST_LOOK_S):
                return await act(source)
        finally:
            await source.close()
    except Exception as exc:  # noqa: BLE001 — the message is as it was
        logger.info("inbox: an automatic reply was not taken back (%s)", type(exc).__name__)
        raise Refused("cannot_take_back", "Slack did not delete it") from None


async def taking_back(auto_id: str) -> dict:
    """First press: what will be deleted, as the source says it."""
    _, sent = await _sent(auto_id)
    preview, token = await _on_source(sent["source_id"], lambda s: s.taking_back(sent["external_msg_id"]))
    _offered[auto_id] = (store.now(), token)
    return {"text": sent["text"], "to": str(json.loads(sent["target"] or "{}").get("label") or ""), "preview": preview}


async def take_back(auto_id: str) -> None:
    """Second press: delete what the first showed. The item waits on the person again."""
    from database import db
    row, sent = await _sent(auto_id)
    at, token = _offered.pop(auto_id, (None, ""))
    if at is None or store.now() - at > TAKE_BACK_FOR:
        raise Refused("look_first")
    item = await db.inbox_get_item(row["item_id"])
    if item is None:
        raise Refused("cannot_take_back")

    async def delete(source: Any) -> None:
        me = await source.whoami()
        await source.take_back(sent["external_msg_id"], token)
        left = await source.again(store.ref_from_json(item["thread_ref"]), sent["external_msg_id"])
        if left is not None and me.is_me(left.author_id):
            raise RuntimeError("it is still there")
    await _on_source(sent["source_id"], delete)
    await _write(auto_id, taken_back_at=_stamp())
    if item["state"] == "replied":
        await db.inbox_update_item(item["id"], _stamp(), expect_state="replied", state="open",
                                   meta=store.woken_meta(item, store.now()))


# ── once a day (core.bots.executor's message to the person) ──────────────────

async def untold() -> list[str]:
    """The replies that went out and were not told of yet; none when some were told of today."""
    from database import db
    rows = await db.inbox_auto_rows(("done",), since=store.ts(store.now() - timedelta(days=7)), limit=1_000)
    today = store.now().astimezone().date()
    if any(r["told_at"] and store.parse_ts(r["told_at"]).astimezone().date() == today for r in rows):
        return []
    out = []
    for r in rows:
        sent = await db.inbox_get_send(r["send_id"]) if not r["told_at"] and r["send_id"] else None
        if sent is not None and sent["status"] == "sent":
            out.append(r["id"])
    return out


async def told(ids: list[str]) -> None:
    from database import db
    for auto_id in ids:
        await db.inbox_auto_move(auto_id, _stamp(), expect="done", told_at=_stamp())


# ── the two tasks ────────────────────────────────────────────────────────────

def _event(name: str) -> asyncio.Event:
    loop = asyncio.get_running_loop()
    if _events.get("loop") is not loop:
        _events.clear()
        _events.update(loop=loop, decide=asyncio.Event(), send=asyncio.Event())
    return _events[name]


def wake() -> None:
    """There may be something to decide (a pull ended, the setting changed)."""
    if _tasks:
        _event("decide").set()


def _wake_sender() -> None:
    if _tasks:
        _event("send").set()


async def _forever(name: str, once: Any, delay: Any) -> None:
    while True:
        try:
            await once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one bad round never ends the task
            logger.exception("inbox: automatic replies: %s failed", name)
        try:
            await asyncio.wait_for(_event(name).wait(), timeout=await delay())
        except asyncio.TimeoutError:
            pass
        _event(name).clear()


async def _until_due() -> float:
    from database import db
    try:
        dues = [store.parse_ts(r["due_at"]) for r in await db.inbox_auto_rows(("waiting",))]
    except Exception:  # noqa: BLE001 — looked at again soon
        logger.warning("inbox: automatic replies: the next due time is unreadable", exc_info=True)
        return 30.0
    return min([IDLE_S, *(max(0.1, (d - store.now()).total_seconds()) for d in dues if d)])


async def _idle() -> float:
    return IDLE_S


def start() -> None:
    if _tasks:
        return
    loop = asyncio.get_running_loop()

    async def run() -> None:
        try:
            await recover()
        except Exception:  # noqa: BLE001 — a row left waiting is late by now, and send_due closes it
            logger.exception("inbox: automatic replies: recovering failed")
        await asyncio.gather(_forever("decide", decide_new, _idle), _forever("send", send_due, _until_due))
    _tasks.append(loop.create_task(run(), name="inbox-auto-reply"))


async def stop_tasks() -> None:
    while _tasks:
        task = _tasks.pop()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
