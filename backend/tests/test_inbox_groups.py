"""A group is not a direct message (bot_plugins/inbox/groups.py, triage.rule_lane), through the real
runner, Slack source and triage; the faked model would put everything it is offered in REPLY.

- In a group DM, channel or room only an @mention of the person by name can wait for a reply;
  @here, @channel and a user group are none.
- Every other message joins its group's one entry: name, who spoke, how many, the lines, when, a
  link. It is in no lane, no count, gets no draft and wakes no Bot.
- The lines are made again only when something new was said, bounded per pull and per group.
- Seen, it is gone until something new is said, and counts from there.
- What an older version took for a direct message is sorted again at the next pull, nothing lost.
"""
from __future__ import annotations

import json

import pytest

from bot_plugins.inbox import groups
from core.messages import runner, store
from tests import inbox_fakes as fx
from tests.inbox_slack_world import ME, Models, SlackWorld, iso, rows


@pytest.fixture
async def env(monkeypatch):
    await fx.clear()
    world, models = SlackWorld(), Models(monkeypatch)
    await world.connect()
    yield world, models


async def pull() -> str:
    from database import db
    return await runner.pull_source(await db.inbox_get_source("s1"))


async def get(path: str):
    async with fx.client() as http:
        r = await http.get(f"/api/inbox{path}")
    assert r.status_code == 200, r.text
    return r.json()


async def seen(entry_id: str, as_of: str | None = None) -> int:
    async with fx.client() as http:
        r = await http.post("/api/inbox/items/actions", json={"ids": [entry_id], "action": "done", "as_of": as_of})
    return r.json()["handled"]


async def test_only_a_mention_by_name_can_wait_for_a_reply(env):
    world, models = env
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.channel("C0TEAM", "team")
    world.say("C0TRIO", "U0ANA", "who is in on Friday?", ago=50)
    world.say("C0TRIO", "U0BO", "can somebody look at the build?", ago=49)
    for n, call in enumerate(("<!here> review please", "<!channel> review please", "<!subteam^S01|@oncall> review please")):
        world.say("C0TEAM", "U0ANA", call, ago=40 - n)
    named = world.say("C0TRIO", "U0BO", f"<@{ME}> can you look?", ago=30)
    named_too = world.say("C0TEAM", "U0BO", f"<!here> and <@{ME}|me>: can you look?", ago=29)
    await pull()
    waiting = await rows("lane IN ('reply', 'proposed', 'aware')")
    assert [r["external_id"] for r in waiting] == [f"C0TRIO:{named}", f"C0TEAM:{named_too}"]
    assert all(json.loads(r["meta"])["is_direct"] is False for r in waiting)
    assert models.last("triage").count("\nchannel: slack\n") == 2, "a group's talk is never offered to triage"
    counts = await store.counts("inbox")
    assert (counts["reply"], counts["aware"]) == (2, 0)


async def test_the_person_answering_somebody_often_does_not_raise_a_group_message(env):
    from database import db
    world, _ = env
    world.dm("D0ANA", "U0ANA")
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.say("D0ANA", "U0ANA", "hi?", ago=100)
    world.say("D0ANA", ME, "hi", ago=90)
    await pull()
    assert await db.inbox_replied_authors("s1", ["U0ANA"], "") == {"u0ana"}
    world.say("C0TRIO", "U0ANA", "thoughts?", ago=10)
    await pull()
    assert await rows("lane = 'reply' AND state = 'open'") == []


async def test_a_one_to_one_dm_still_waits(env):
    world, _ = env
    world.dm("D0ANA", "U0ANA")
    asked = world.say("D0ANA", "U0ANA", "thoughts?", ago=10)
    await pull()
    (item,) = await rows("lane = 'reply'")
    assert item["external_id"] == f"D0ANA:{asked}" and json.loads(item["meta"])["is_direct"] is True


async def test_one_entry_a_group_says_what_was_said(env):
    from bot_plugins.inbox.bot_input import InboxAdapter
    world, models = env
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.channel("C0TEAM", "team")
    world.say("C0TRIO", "U0ANA", "Tuesday or Wednesday?", ago=50)
    last = world.say("C0TRIO", "U0BO", "Tuesday", ago=49)
    root = world.say("C0TEAM", ME, "release notes are up", ago=45)
    world.say("C0TEAM", "U0CAT", "nice", ago=40, thread=root)
    await pull()
    trio, team = sorted(await get("/groups?bot=inbox"), key=lambda g: g["name"], reverse=True)
    assert (trio["name"], trio["people"], trio["messages"]) == ("ana, bo", ["bo", "ana"], 2)
    assert trio["summary"] == "They agreed on Tuesday.\nBo brings the list."
    assert trio["received_at"] == iso(last) == trio["summary_until"] and trio["url"].endswith(last.replace(".", ""))
    assert (team["name"], team["people"], team["messages"]) == ("#team", ["cat"], 1)
    assert models.count("groups") == 1, "one question for all of them"
    # in no lane, no count, no wake of a Bot, no draft
    for lane in ("reply", "proposed", "aware", "trend"):
        assert await get(f"/items?lane={lane}&bot=inbox") == []
    counts = await store.counts("inbox")
    assert (counts["reply"], counts["aware"]) == (0, 0)
    assert await InboxAdapter().outstanding("inbox", {"at": "", "id": ""}) == 0
    assert models.count("draft") == 0


async def test_the_lines_are_made_again_only_for_something_new_and_not_at_every_pull(env, monkeypatch):
    world, models = env
    world.channel("C0TEAM", "team")
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.say("C0TRIO", "U0ANA", "Tuesday?", ago=50)
    await pull()
    await pull()
    assert models.count("groups") == 1
    world.say("C0TRIO", "U0BO", "Wednesday is better", ago=5)
    await pull()
    (entry,) = await get("/groups")
    assert models.count("groups") == 1 and entry["messages"] == 2, "the facts are current at once"
    assert entry["summary_until"] < entry["received_at"], "and it says how far its lines reach"
    monkeypatch.setattr(groups, "SUMMARY_EVERY", store.timedelta(0))
    await pull()
    (entry,) = await get("/groups")
    assert models.count("groups") == 2 and entry["summary_until"] == entry["received_at"]


async def test_a_pull_summarises_a_bounded_number_of_groups(env):
    world, models = env
    n = groups.SUMMARIES + 2
    for i in range(n):
        world.group_dm(f"C0G{i:02}", "ana", f"p{i}", "me")
        world.say(f"C0G{i:02}", "U0ANA", "hello", ago=10 + i)
    await pull()
    assert sum(bool(g["summary"]) for g in await get("/groups")) == groups.SUMMARIES
    await pull()
    assert all(g["summary"] for g in await get("/groups")) and models.count("groups") == 2


async def test_without_a_model_the_entry_is_there_without_lines(env):
    world, models = env

    def broken(ids, text):
        raise RuntimeError("no model")
    models.ask["groups"] = broken
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.say("C0TRIO", "U0ANA", "Tuesday?", ago=50)
    assert await pull() == "ok"
    (entry,) = await get("/groups")
    assert (entry["messages"], entry["summary"], entry["summary_until"]) == (1, "", None)


async def test_an_answer_nobody_can_use_waits_its_turn_and_leaves_the_others_theirs(env):
    world, models = env
    models.ask["groups"] = lambda ids, text: None if "poison" in text else [
        {"id": i, "summary": "fine"} for i in ids]
    for c, word in (("C0AAA", "poison"), ("C0BBB", "hello")):
        world.group_dm(c, "ana", c.lower(), "me")
        world.say(c, "U0ANA", word, ago=10)
    await pull()
    assert models.count("groups") == 3, "both at once, then each alone"
    assert sorted(g["summary"] for g in await get("/groups")) == ["", "fine"]
    await pull()
    assert models.count("groups") == 3


async def test_a_mention_the_search_finds_late_becomes_an_item(env):
    world, _ = env
    world.shows_names, world.search_late = True, True
    world.group_dm("C0TRIO", "ana", "bo", "me")
    named = world.say("C0TRIO", "U0ANA", f"<@{ME}> can you look?", ago=5)
    await pull()
    assert await rows("lane = 'reply'") == []
    world.search_late = False
    await pull()
    (item,) = await rows("lane = 'reply'")
    assert item["external_id"] == f"C0TRIO:{named}" and item["reason"].startswith("first sentence")
    await pull()
    assert len(await rows("origin = 'pull'")) == 1


async def test_a_message_that_comes_in_late_brings_a_seen_group_back(env):
    world, _ = env
    world.channel("C0TEAM", "team")
    root = world.say("C0TEAM", ME, "release notes are up", ago=60)
    world.say("C0TEAM", "U0CAT", "nice", ago=10, thread=root)
    await pull()
    (entry,) = await get("/groups")
    await seen(entry["id"])
    from core.messages import store as st
    from core.messages.models import Lane, Message, ThreadRef
    from database import db
    late = Message(external_id="C0TEAM:5.5", thread=ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": root}), author_id="U0BO",
                   author_name="bo", received_at=st.now() - st.timedelta(minutes=30), text="a typo in line two", is_group=True)
    await db.inbox_insert_items([st.message_to_item_row("s1", late, Lane.SKIP, Lane.SKIP, triaged=True)])
    await pull()
    (again,) = await get("/groups")
    assert (again["people"], again["messages"]) == (["bo"], 1)


async def test_a_channels_name_never_makes_its_replies_private(env):
    world, _ = env
    world.channel("C0OPEN", "mpdm-ana--bo-1")
    asked = world.say("C0OPEN", "U0ANA", f"<@{ME}> can you look?", ago=5)
    await pull()
    from database import db
    source = await store.open_source(await db.inbox_get_source("s1"))
    (item,) = await rows("lane = 'reply'")
    assert item["external_id"].endswith(asked)
    assert (await source.thread(store.ref_from_json(item["thread_ref"]))).target.public is True


async def test_seen_it_is_back_with_something_new_and_counts_from_there(env):
    world, models = env
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.say("C0TRIO", "U0ANA", "Tuesday?", ago=50)
    world.say("C0TRIO", "U0BO", "fine", ago=49)
    await pull()
    (entry,) = await get("/groups")
    assert await seen(entry["id"], "2020-01-01T00:00:00+00:00") == 0, "it changed after the press: not seen yet"
    assert await seen(entry["id"]) == 1
    await pull()
    assert await get("/groups") == []
    world.say("C0TRIO", "U0BO", "bring the list", ago=5)
    await pull()
    (again,) = await get("/groups")
    assert (again["messages"], again["people"]) == (1, ["bo"])
    assert "bring the list" in models.last("groups") and "Tuesday?" not in models.last("groups")


async def test_what_an_older_version_took_for_a_direct_message_is_sorted_again(env):
    from database import db
    world, _ = env
    world.group_dm("C0TRIO", "ana", "bo", "me")
    world.dm("D0ANA", "U0ANA")
    talk = world.say("C0TRIO", "U0BO", "can somebody look at the build?", ago=50)
    named = world.say("C0TRIO", "U0ANA", f"<@{ME}> can you look?", ago=49)
    direct = world.say("D0ANA", "U0ANA", "and this?", ago=48)
    await pull()
    # as the older version stored them: every one a direct message that waits
    for r in await rows("origin = 'pull'"):
        meta = {k: v for k, v in json.loads(r["meta"]).items() if k not in ("is_group", "group_name", "group_dm")}
        state = "snoozed" if r["external_id"].endswith(talk) else "open"
        await db.inbox_update_item(r["id"], store.ts(store.now()), lane="reply", state=state, triaged_at=None,
                                   meta=json.dumps({**meta, "is_direct": True, "due": "2099-01-01"}))
    (entry,) = await db.inbox_group_entries()
    await db.inbox_update_item(entry["id"], store.ts(store.now()), state="done")
    await pull()
    waiting = await rows("lane = 'reply' AND state = 'open'")
    assert [r["external_id"] for r in waiting] == [f"C0TRIO:{named}", f"D0ANA:{direct}"]
    assert [json.loads(r["meta"])["is_direct"] for r in waiting] == [False, True]
    (moved,) = await rows("external_id = ?", f"C0TRIO:{talk}")
    assert moved["lane"] == "skip" and moved["excerpt"] == "can somebody look at the build?"
    assert await db.inbox_unsorted_items("s1") == [], "once each"


async def test_an_older_versions_group_message_shows_in_its_groups_entry(env):
    from database import db
    world, _ = env
    world.group_dm("C0TRIO", "ana", "bo", "me")
    talk = world.say("C0TRIO", "U0BO", "can somebody look at the build?", ago=50)
    await pull()
    (r,) = await rows("external_id = ?", f"C0TRIO:{talk}")
    await db.inbox_update_item(r["id"], store.ts(store.now()), lane="aware", meta=json.dumps({"is_direct": True}))
    async with __import__("aiosqlite").connect(str(db.db_path)) as conn:
        await conn.execute("DELETE FROM inbox_items WHERE origin = 'group'")
        await conn.commit()
    await pull()
    (entry,) = await get("/groups")
    assert (entry["name"], entry["messages"]) == ("ana, bo", 1)
