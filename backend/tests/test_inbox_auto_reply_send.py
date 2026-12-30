"""From a reply that passed every line to one message in Slack, or none
(bot_plugins/inbox/auto_reply/engine.py, core/messages/send.py).

- It waits two minutes; Stop, Off, Trial, a pause and a reply marked wrong each keep it back, also
  when they come while it is being checked.
- Just before it goes, lines 1, 2, 3, 5 and 7 are checked on what is there then.
- A restart or a sleeping machine never sends late: the message is decided again. Whatever the
  order of events, at most one automatic message exists for a question.
- Slack not answering leaves the send unclear: never repeated, settled by the next pull.
- Trial sends nothing. The person's marks, correction, "take back" and the daily line.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import timedelta

import pytest

from core.messages import runner, send, store
from bot_plugins.inbox.auto_reply import engine, settings as person, views
from tests import inbox_auto_world as w
from tests.inbox_slack_world import ME
from tests.inbox_source_fakes import mcp_timeout


@pytest.fixture
async def co(monkeypatch, tmp_path):
    yield await w.open_company(monkeypatch, tmp_path)
    await engine.stop_tasks()


async def row_of(row: dict) -> dict:
    from database import db
    return await db.inbox_auto_get(row["id"])


async def sends() -> list[dict]:
    from database import db
    return await db.inbox_sends(("reserved", "sent", "failed", "unknown"))


def sql(statement: str, *params) -> None:
    from database import db
    with sqlite3.connect(str(db.db_path), timeout=10) as conn:
        conn.execute(statement, params)


async def test_it_goes_out_once_after_the_wait_with_its_own_origin(co):
    from database import db
    row = await co.waiting()
    left = store.parse_ts(row["due_at"]) - store.now()
    assert timedelta(seconds=100) < left <= engine.WAIT == timedelta(minutes=2)
    assert await engine.send_due() == 0 and co.world.posted == [], "not before its time"
    asked = co.asked_directory()
    row = await co.time_is_up(row)
    assert row["state"] == "done" and co.asked_directory() == asked + 1, "the directory is asked again right before"
    assert [(p["channel"], p["text"]) for p in co.world.posted] == [(w.DM, w.REPLY)]
    (sent,) = await sends()
    assert (sent["id"], sent["origin"], sent["status"]) == (row["send_id"], send.automatic("inbox-reply"), "sent")
    assert (await db.inbox_get_item(row["item_id"]))["state"] == "replied"
    await engine.send_due()
    assert await engine.decide_new() == 0 and len(co.world.posted) == 1


# ── the last look ────────────────────────────────────────────────────────────

def edited(co, ts: str, text: str) -> None:
    next(m for m in co.world.messages if m["ts"] == ts)["text"] = text


@pytest.mark.parametrize("change, line, reason", [
    (lambda c, q: c.world.places.update({w.DM: {"isExtShared": True}}), "1", "external"),
    (lambda c, q: c.people["ana"].update(level=9), "2", "level"),
    (lambda c, q: c.people["me"].update(chain=["ana"]), "2", "chain"),
    (lambda c, q: setattr(c, "people", "broken"), "2", "directory_silent"),
    (lambda c, q: person.save(ask_for=["ana"]), "2", "on_your_list"),
    (lambda c, q: person.save(assistants=[{"account": "ana", "name": "Nova"}]), "2", "settings_changed"),
    (lambda c, q: c.world.say(w.DM, ME, "Dublin"), "3", "you_answered"),
    (lambda c, q: c.world.say(w.DM, w.ANA, "never mind"), "3", "somebody_wrote"),
    (lambda c, q: edited(c, q, "Which region does production run in?"), "3", "question_changed"),
    (lambda c, q: edited(c, c.world.said, "The staging cluster runs in us-east-1."), "5", "source_changed"),
    (lambda c, q: setattr(c.world, "down", RuntimeError("no network")), "3", "cannot_send"),
])
async def test_each_condition_is_checked_again_right_before(co, change, line, reason):
    row = await co.waiting()
    from database import db
    question = (await db.inbox_get_item(row["item_id"]))["external_id"].partition(":")[2]
    change(co, question)
    co.answer(co.people)
    row = await co.time_is_up(row)
    assert (row["state"], row["line"], row["reason"]) == ("held", line, reason)
    assert co.world.posted == [] and await sends() == []


async def _act(action: str, item_id: str) -> None:
    from routers.inbox import item_action
    from schemas.inbox import ItemActionRequest
    await item_action(item_id, ItemActionRequest(action=action))


async def _switch_off(_: str) -> None:
    from core.messages import connect
    await connect.update("s1", enabled=False)


NO_LONGER = [(lambda i: _act("to_aware", i), "needs_none"), (lambda i: _act("mute_sender", i), "needs_none"),
             (_switch_off, "source_off")]


@pytest.mark.parametrize("act, reason", NO_LONGER)
async def test_what_no_longer_waits_on_a_reply_gets_none(co, act, reason):
    row = await co.waiting()
    await act(row["item_id"])
    row = await co.time_is_up(row)
    assert (row["state"], row["reason"]) == ("held", reason) and co.world.posted == [] and await sends() == []


@pytest.mark.parametrize("act, reason", NO_LONGER)
async def test_nor_when_that_happens_during_the_last_look(co, act, reason, monkeypatch):
    row = await co.waiting()
    still = engine.lines.still

    async def and_then(*a):
        await still(*a)
        await act(row["item_id"])
    monkeypatch.setattr(engine.lines, "still", and_then)
    row = await co.time_is_up(row)
    assert (row["state"], row["reason"]) == ("held", reason) and co.world.posted == [] and await sends() == []


async def test_nothing_is_decided_in_a_channel_that_is_off(co):
    await co.ask()
    await _switch_off("")
    assert await engine.decide_new() == 0


async def test_a_send_is_reserved_only_for_what_waits_on_a_reply(co):
    from database import db
    row = await co.waiting()
    await _act("to_aware", row["item_id"])
    stamp = store.ts(store.now())
    new = {"id": "snd_y", "item_id": row["item_id"], "source_id": "s1", "draft_id": None, "origin": send.automatic("inbox-reply"),
           "target": "{}", "target_sha": "", "text": "x", "status": "reserved", "external_msg_id": None, "url": "",
           "error": "", "created_at": stamp, "sent_at": None, "updated_at": stamp}
    assert await db.inbox_insert_send(new, only="first") is False and await db.inbox_insert_send(new, only="open") is True


@pytest.mark.parametrize("change", ["its words", "what stands beside it", "gone", "closed"])
@pytest.mark.parametrize("kind", ["file", "brain"])
async def test_a_file_or_a_brain_is_opened_again_too(co, kind, change, tmp_path, monkeypatch):
    from core import project_agent_ddd
    co.world.messages.clear()
    note = tmp_path / "ws" / "infra.md"
    note.write_text(f"# Infra\n\n{w.FACT}\n")
    entries = [w.FACT]
    monkeypatch.setattr(project_agent_ddd, "policies", lambda d: [{"text": e, "path": "p.md", "line": 1} for e in entries])
    opened = {"files": ["infra.md"]} if kind == "file" else {"brains": ["Alpha"]}
    await w.turn("on", **opened)
    row = await co.waiting()
    if change == "closed":
        person.save(**{k: [] for k in opened})
    elif change == "gone":
        note.unlink()
        entries.clear()
    else:
        note.write_text("# Infra\n\nThe staging cluster is gone.\n" if change == "its words" else f"# Infra\n\nAs of last year.\n\n{w.FACT}\n")
        entries[0] = f"{w.FACT} Until May."
    row = await co.time_is_up(row)
    assert (row["state"], row["line"], row["reason"]) == ("held", "5", "source_changed") and co.world.posted == []


async def test_line_7_is_checked_again_right_before(co):
    from database import db
    row = await co.waiting()
    item = await db.inbox_get_item(row["item_id"])
    stamp = store.ts(store.now())
    sql("INSERT INTO inbox_sends (id, item_id, source_id, origin, target, text, status, created_at, updated_at) "
        "VALUES ('snd_x', 'other', 's1', 'auto:bot:inbox', ?, 'x', 'unknown', ?, ?)",
        json.dumps({"recipients": [w.DM]}), stamp, stamp)
    row = await co.time_is_up(row)
    assert (row["line"], row["reason"]) == ("7", "answered_already") and item and co.world.posted == []


# ── Stop, Off, Trial, pause, wrong ───────────────────────────────────────────

async def _pause() -> None:
    from core.bots import store as bots
    await store.run_blocking(bots.set_paused, "inbox", True)
    await engine.stop_all("paused")


async def _set(mode: str) -> None:
    await store.run_blocking(lambda: person.save(mode=mode))
    await engine.stop_all("turned_off")


KEPT_BACK = [("stop", lambda row: engine.stop(row["id"])), ("off", lambda row: _set("off")),
             ("trial", lambda row: _set("trial")), ("pause", lambda row: _pause())]


@pytest.mark.parametrize("name, act", KEPT_BACK)
async def test_what_the_person_stopped_does_not_go_out(co, name, act):
    row = await co.waiting()
    await act(row)
    assert (await row_of(row))["state"] == "stopped"
    await engine.send_due()
    await engine.decide_new()
    assert co.world.posted == [] and (await row_of(row))["state"] == "stopped"


@pytest.mark.parametrize("name, act", KEPT_BACK)
async def test_nor_when_it_comes_while_the_reply_is_being_checked(co, name, act, monkeypatch):
    row = await co.waiting()
    still = engine.lines.still

    async def and_then(*a):
        await still(*a)
        await act(row)          # every check has passed; the send is not reserved yet
    monkeypatch.setattr(engine.lines, "still", and_then)
    row = await co.time_is_up(row)
    assert row["state"] == "stopped" and co.world.posted == [] and await sends() == []


async def test_the_mode_alone_is_enough_when_nothing_was_stopped(co):
    """Off is written first, then what waits is stopped: a send between the two finds it off."""
    row = await co.waiting()
    await store.run_blocking(lambda: person.save(mode="off"))
    row = await co.time_is_up(row)
    assert row["state"] == "held" and row["reason"] == "turned_off" and co.world.posted == []


async def test_a_decision_made_while_it_was_turned_off_is_not_kept(co):
    from database import db
    item = await co.ask()
    co.mind.on["refuses"] = lambda: person.save(mode="off")
    assert await engine.decide_new() == 0
    assert await db.inbox_auto_of_items([item["id"]]) == {}


async def test_pausing_the_bot_on_its_page_stops_what_waits(co):
    from core.bots import store as bots
    from tests import caller_helpers
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from routers import bots as routes
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(routes.router)
    caller_helpers.with_caller(app)
    row = await co.waiting()
    path = next(r.path for r in routes.router.routes if r.path.endswith("/pause")).replace("{bot_id}", "inbox")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        assert (await http.post(path)).status_code == 200
    assert bots.is_paused("inbox") and (await row_of(row))["state"] == "stopped"
    assert (await row_of(row))["reason"] == "paused"


async def test_send_now_ends_the_wait_but_skips_no_check(co):
    row = await co.waiting()
    await engine.send_now(row["id"])
    await engine.send_due()
    assert len(co.world.posted) == 1
    row = await co.waiting(ago=-0.05)
    co.world.say(w.DM, ME, "already told her", ago=-0.1)
    await engine.send_now(row["id"])
    await engine.send_due()
    assert len(co.world.posted) == 1 and (await row_of(row))["reason"] == "you_answered"


# ── restart, sleep ───────────────────────────────────────────────────────────

async def test_a_restart_during_the_wait_decides_again_and_sends_once(co):
    from database import db
    row = await co.waiting()
    await db.inbox_auto_move(row["id"], store.ts(store.now()), expect="waiting", due_at=store.ts(store.now()))
    await engine.recover()
    assert await engine.send_due() == 0 and co.world.posted == [], "nothing goes out on the old decision"
    asked = co.mind.count("agrees")
    assert await engine.decide_new() == 1 and co.mind.count("agrees") == asked + 1
    again = (await db.inbox_auto_of_items([row["item_id"]]))[row["item_id"]]
    assert again["id"] != row["id"] and again["state"] == "waiting"
    assert store.parse_ts(again["due_at"]) - store.now() > timedelta(seconds=100), "a new wait"
    await co.time_is_up(again)
    await engine.send_due()
    assert len(co.world.posted) == 1


async def test_after_a_restart_an_answered_question_stays_unanswered_by_us(co):
    row = await co.waiting()
    co.world.say(w.DM, ME, "It is in Dublin")
    await engine.recover()
    await engine.decide_new()
    assert co.world.posted == [] and (await row_of(row))["state"] == "again"


async def test_a_machine_that_slept_past_the_time_sends_nothing_late(co):
    row = await co.time_is_up(await co.waiting(), seconds_ago=600)
    assert row["state"] == "again" and co.world.posted == []


@pytest.mark.parametrize("reserved, state", [(True, "done"), (False, "again")])
async def test_never_twice(co, reserved, state):
    """The backend stopped after the claim: with a reserved send it may have gone out."""
    from database import db
    row = await co.waiting()
    await db.inbox_auto_move(row["id"], store.ts(store.now()), expect="waiting", state="sending", send_id="snd_1")
    if reserved:
        stamp = store.ts(store.now())
        await db.inbox_insert_send({"id": "snd_1", "item_id": row["item_id"], "source_id": "s1", "origin": send.automatic("inbox-reply"),
                                    "target": json.dumps({"recipients": [w.DM]}), "target_sha": "x", "text": w.REPLY, "url": "",
                                    "status": "reserved", "error": "", "created_at": stamp, "updated_at": stamp})
    await send.recover_reserved()
    await engine.recover()
    assert (await row_of(row))["state"] == state
    await engine.send_due()
    await engine.decide_new()
    assert co.world.posted == []
    if reserved:
        assert (await sends())[0]["status"] == "unknown"


# ── Slack does not answer; the person at the same moment ─────────────────────

async def test_a_timeout_is_never_sent_again(co):
    from database import db
    co.world.post_error = mcp_timeout()
    row = await co.time_is_up(await co.waiting())
    assert row["state"] == "done" and (await views.reply_out(row))["state"] == "unknown"
    co.world.post_error = None
    for _ in range(3):
        await engine.send_due()
        await engine.decide_new()
    await engine.recover()
    await engine.decide_new()
    assert len(co.world.posted) == 1
    co.world.say(w.DM, ME, w.REPLY)     # it had gone out: the next pull finds it
    await runner.pull_source(await db.inbox_get_source("s1"))
    assert (await views.reply_out(await row_of(row)))["state"] == "sent" and len(co.world.posted) == 1


async def test_a_refusal_by_slack_is_not_tried_again(co):
    from tests.inbox_source_fakes import mcp_error
    co.world.post_error = mcp_error("channel_not_found")
    row = await co.time_is_up(await co.waiting())
    assert (await views.reply_out(row))["state"] == "failed"
    await engine.send_due()
    await engine.decide_new()
    assert len(co.world.posted) == 1


@pytest.mark.parametrize("status", ["reserved", "sent"])
async def test_the_persons_own_send_wins(co, status, monkeypatch):
    """Their click comes while the reply is being checked: theirs is reserved, or just went out."""
    row = await co.waiting()
    still, stamp = engine.lines.still, store.ts(store.now())

    async def and_then(*a):
        await still(*a)
        sql("INSERT INTO inbox_sends (id, item_id, source_id, origin, text, status, created_at, updated_at) "
            "VALUES ('snd_mine', ?, 's1', 'click', 'mine', ?, ?, ?)", row["item_id"], status, stamp, stamp)
    monkeypatch.setattr(engine.lines, "still", and_then)
    row = await co.time_is_up(row)
    assert (row["state"], row["reason"]) == ("held", "you_answered") and co.world.posted == []


async def test_a_click_on_an_item_that_was_just_answered_sends_nothing(co):
    """The same statement guards the person's click: the item must still be open."""
    from database import db
    row = await co.waiting()
    await db.inbox_update_item(row["item_id"], store.ts(store.now()), state="replied")
    stamp = store.ts(store.now())
    mine = {"id": "snd_1", "item_id": row["item_id"], "source_id": "s1", "origin": "click", "target": "{}", "target_sha": "",
            "text": "x", "status": "reserved", "url": "", "error": "", "created_at": stamp, "updated_at": stamp}
    assert not await db.inbox_insert_send(mine, only="open")
    row = await co.time_is_up(row)
    assert row["reason"] == "you_answered" and co.world.posted == []


async def test_the_two_tasks_do_it_by_themselves(co, monkeypatch):
    monkeypatch.setattr(engine, "WAIT", timedelta(seconds=0.3))
    engine.start()
    await co.ask()                      # the pull wakes the decider
    for _ in range(100):
        if co.world.posted:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.3)
    assert len(co.world.posted) == 1


# ── Trial, marks, corrections, taking back, the daily line ───────────────────

async def test_trial_sends_nothing_and_lists_what_it_would_have_sent(co):
    await w.turn("trial")
    row = await co.decided(await co.ask())
    assert row["state"] == "would_send" and row["due_at"] is None
    await engine.send_due()
    await engine.recover()
    await w.turn("on")                  # turning it on sends nothing of the trial's
    await engine.send_due()
    assert co.world.posted == [] and await sends() == []
    (shown,) = (await views.listing())["trial"]
    assert shown["text"] == w.REPLY and shown["message"] == w.ASK and shown["why"] and shown["sources"][0]["text"] == w.FACT


async def test_one_marked_wrong_while_on_goes_back_to_trial_and_stops_the_rest(co):
    from database import db
    first = await co.time_is_up(await co.waiting())
    second = await co.waiting(ago=-0.05)
    assert await engine.mark(first["id"], "right") is False and person.load().mode == "on"
    assert await engine.mark(first["id"], "wrong") is True
    assert person.load().mode == "trial" and (await row_of(second))["state"] == "stopped"
    assert await db.inbox_auto_marks() == {"right": 0, "wrong": 1}
    await engine.send_due()
    assert len(co.world.posted) == 1
    await engine.mark(first["id"], None)
    assert await db.inbox_auto_marks() == {"right": 0, "wrong": 0}


async def test_the_person_corrects_who_wrote(co):
    co.people["me"]["chain"] = ["ana", "lou"]
    await w.turn("trial", assistants=[{"account": "ana", "name": "Nova"}])
    for kind in ("agrees", "refuses"):
        co.mind.change(kind, writer="assistant")
    row = await co.decided(await co.ask(f"This is Nova. {w.ASK}"))
    await engine.correct_writer(row["id"], "colleague")
    row = await row_of(row)
    assert json.loads(row["facts"])["writer"]["corrected"] == "colleague" and row["mark"] == "wrong"
    await co.decided(await co.ask(ago=0.05))
    for kind in ("agrees", "refuses"):
        assert "written by the colleague" in co.mind.last(kind), "the next judgements know of it"


async def test_a_correction_while_it_goes_out_is_not_lost(co, monkeypatch):
    """The send took the reply a moment before the person said that it was the colleague."""
    from core.messages.sources.slack import SlackMcpSource
    co.people["me"]["chain"] = ["ana", "lou"]
    await w.turn("on", assistants=[{"account": "ana", "name": "Nova"}])
    for kind in ("agrees", "refuses"):
        co.mind.change(kind, writer="assistant")
    row = await co.waiting(text=f"This is Nova. {w.ASK}")
    reply, back = SlackMcpSource.reply, []

    async def meanwhile(self, *a, **kw):
        assert (await row_of(row))["state"] == "sending"
        back.append(await engine.correct_writer(row["id"], "colleague"))
        return await reply(self, *a, **kw)
    monkeypatch.setattr(SlackMcpSource, "reply", meanwhile)
    row = await co.time_is_up(row)
    assert back == [True] and person.load().mode == "trial"
    assert (row["state"], row["mark"], json.loads(row["facts"])["writer"]["corrected"]) == ("done", "wrong", "colleague")


async def test_a_correction_and_what_held_the_reply_are_both_kept(co):
    from database import db
    row = await co.waiting()
    await db.inbox_auto_move(row["id"], store.ts(store.now()), expect="waiting", facts={"writer": {"corrected": "colleague"}})
    co.people["ana"]["level"] = 9
    co.answer(co.people)
    row = await co.time_is_up(row)
    facts = json.loads(row["facts"])
    assert row["reason"] == "level" and facts["writer"] == {"corrected": "colleague"} and facts["asked"] and facts["target_sha"]


async def test_a_reply_that_slack_kept_is_not_called_deleted(co):
    from database import db
    row = await co.time_is_up(await co.waiting())
    co.world.keeps_messages = True
    await engine.taking_back(row["id"])
    with pytest.raises(engine.Refused, match="Slack did not delete it"):
        await engine.take_back(row["id"])
    assert (await row_of(row))["taken_back_at"] is None
    assert (await db.inbox_get_item(row["item_id"]))["state"] == "replied"


async def test_taking_back_needs_two_presses_and_puts_the_question_back(co):
    from database import db
    row = await co.time_is_up(await co.waiting())
    with pytest.raises(engine.Refused, match="look_first"):
        await engine.take_back(row["id"])
    shown = await engine.taking_back(row["id"])
    assert shown["text"] == w.REPLY and shown["preview"] == "Delete this message?" and co.world.deleted == []
    await engine.take_back(row["id"])
    assert len(co.world.deleted) == 1
    assert (await db.inbox_get_item(row["item_id"]))["state"] == "open"
    assert (await views.reply_out(await row_of(row)))["state"] == "taken_back"
    assert await engine.decide_new() == 0, "it is not answered by itself a second time"
    with pytest.raises(engine.Refused, match="not_sent"):
        await engine.taking_back(row["id"])


async def test_an_offer_to_delete_grows_old(co, monkeypatch):
    row = await co.time_is_up(await co.waiting())
    await engine.taking_back(row["id"])
    monkeypatch.setattr(engine, "TAKE_BACK_FOR", timedelta(seconds=-1))
    with pytest.raises(engine.Refused, match="look_first"):
        await engine.take_back(row["id"])
    assert co.world.deleted == []


async def test_the_day_has_one_line_on_what_was_answered(co, monkeypatch):
    from core.bots import dm, runner as bots
    from bot_plugins.inbox.template import INBOX_BOT
    from tests import inbox_bot_fixtures as ib
    from config import get_swarmws
    from pathlib import Path
    ib.install_inbox_input(monkeypatch)
    said: list[str] = []

    async def deliver(message):
        said.append(message.text)
        return "sent"
    monkeypatch.setattr(dm, "_delivery", deliver)
    monkeypatch.setattr(dm, "_owner_resolver", lambda: ME)
    await co.time_is_up(await co.waiting())
    await co.time_is_up(await co.waiting(ago=-0.02))
    for _ in range(2):
        await bots.wake(INBOX_BOT, {"kind": "timer", "value": "08:30"}, workspace=Path(get_swarmws()))
    assert len(said) == 1 and "2 replies went out by themselves" in said[0], said
    await co.time_is_up(await co.waiting(ago=-0.05))
    assert await engine.untold() == [], "told once a day"


async def test_removing_the_channel_removes_its_decisions(co):
    from database import db
    row = await co.waiting()
    await store.delete_source_rows("s1")
    assert await db.inbox_auto_get(row["id"]) is None
