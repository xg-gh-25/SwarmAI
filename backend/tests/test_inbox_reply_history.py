"""The counterparty-history floor of Inbox triage (core/inbox/triage.history_floor, applied by
core/inbox/runner._triage), driven through the real runner and the real triage with only the
Bedrock call faked.

- A direct message (or mention) from an author the person replied to on the same source in
  the last 30 days (an item of theirs closed as replied, or a send to one) stays in REPLY
  when the model answers AWARE, and its meta says why (``floor_reason``).
- Without that history the 2026-11-25 rule holds: the model may lower it to AWARE.
- The window is 30 days, for replied items and sends alike.
- A bot / automated sender (ceiling) and a quiet sender are unaffected, history or not; so
  is mail, whose sender the source does not verify.
- The history is one store query per pull, made before the model call; a failing query
  leaves triage as it was.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from typing import Optional

import pytest

from core.inbox import runner, store, triage
from core.inbox.models import Lane
from tests import inbox_fakes as fx
from tests.inbox_model_fake import FakeBedrock, tool_reply


def _ids_in(tool_config) -> list[str]:
    """The candidate ids of a triage call: the answer schema's id enum."""
    found: list[str] = []

    def walk(node, key=""):
        if isinstance(node, dict):
            if key == "id" and isinstance(node.get("enum"), list):
                found.extend(node["enum"])
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)

    walk(tool_config)
    return found


def _answer_all(lane: str, waiting: Optional[bool] = None):
    """A model that puts every candidate in *lane*; *waiting*: its ``waiting_on_reply``
    (default: whether the lane is reply). The history floor tests answer a lowered lane with
    a reply still awaited, the case the floor exists for."""
    waiting = lane == "reply" if waiting is None else waiting

    def reply(kw):
        return tool_reply({"items": [{"id": i, "lane": lane, "waiting_on_reply": waiting,
                                      "priority": 1, "reason": "fyi"}
                                     for i in _ids_in(kw["tool_config"])]})
    return reply


@pytest.fixture
async def env(monkeypatch):
    await fx.clear()
    fake = fx.install(fx.FakeSource())
    await fx.add_source()
    monkeypatch.setattr(runner, "_user_profile", lambda: "")
    yield fake


async def _source():
    from database import db
    return await db.inbox_get_source("s1")


async def _set(item_id: str, **cols) -> None:
    """Write columns the store has no setter for (an old reply's updated_at)."""
    import aiosqlite
    from database import db
    from database.sqlite import close_all_pools
    await close_all_pools()
    async with aiosqlite.connect(str(db.db_path)) as conn:
        await conn.execute(f"UPDATE inbox_items SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                           (*cols.values(), item_id))
        await conn.commit()


async def _replied_item(author: str = "U_PRIYA", *, days_ago: float = 1.0, ext: str = "old") -> dict:
    """An earlier item of *author*, closed as replied *days_ago* days ago."""
    from database import db
    row = store.message_to_item_row("s1", fx.msg(ext, thread=9, author=author), Lane.REPLY, Lane.AWARE)
    item_id = (await db.inbox_insert_items([row]))[ext][0]
    await _set(item_id, state="replied", updated_at=store.ts(store.now() - timedelta(days=days_ago)))
    return await db.inbox_get_item(item_id)


async def _sent_to(author: str = "U_PRIYA", *, days_ago: float = 1.0) -> None:
    """A send that went out to an (open, AWARE) item of *author* *days_ago* days ago."""
    from database import db
    row = store.message_to_item_row("s1", fx.msg("asked", thread=8, author=author), Lane.AWARE, None)
    item_id = (await db.inbox_insert_items([row]))["asked"][0]
    when = store.ts(store.now() - timedelta(days=days_ago))
    assert await db.inbox_insert_send({
        "id": store.new_id("sd"), "item_id": item_id, "source_id": "s1", "draft_id": None,
        "origin": "click", "target": "{}", "target_sha": "", "text": "on it", "status": "sent",
        "external_msg_id": "m-1", "url": "", "error": "", "created_at": when, "sent_at": when,
        "updated_at": when})


async def _pull_dm(fake, ext: str = "dm", *, author: str = "U_PRIYA", **flags) -> dict:
    from database import db
    fake.messages = [replace(fx.msg(ext, thread=1, author=author), **flags)]
    await runner.pull_source(await _source())
    return await db.inbox_get_item_by_external("s1", ext)


async def test_direct_message_from_an_author_replied_to_stays_in_reply(env, monkeypatch):
    from database import db
    model = FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    queries: list[tuple] = []
    real = db.inbox_replied_authors

    async def counted(source_id, author_ids, since):
        queries.append((source_id, sorted(author_ids), len(model.calls)))
        return await real(source_id, author_ids, since)

    monkeypatch.setattr(db, "inbox_replied_authors", counted)
    await _replied_item()
    item = await _pull_dm(env)
    assert item["lane"] == "reply", "the model may not lower a DM from someone the person answers"
    assert json.loads(item["meta"])["floor_reason"] == triage.FLOOR_REPLIED_RECENTLY
    assert store.item_out(item)["floor_reason"] == "replied_recently"
    assert "floor: reply while someone waits on the person's answer" in model.user_turn, \
        "the model is told the floor, and when it holds"
    assert queries == [("s1", ["U_PRIYA"], 0)], "one store query, before the model call"


async def test_history_never_lifts_an_answer_nobody_waits_on_into_reply(env, monkeypatch):
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=False))
    await _replied_item()
    item = await _pull_dm(env)
    assert item["lane"] == "aware", "waiting_on_reply false never lands in the reply lane"
    assert "floor_reason" not in json.loads(item["meta"])


async def test_a_sent_reply_to_the_author_counts_as_history(env, monkeypatch):
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await _sent_to()
    item = await _pull_dm(env)
    assert item["lane"] == "reply"


async def test_a_mention_from_an_author_replied_to_stays_in_reply(env, monkeypatch):
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await _replied_item("u_priya")      # author ids compare case-insensitively
    item = await _pull_dm(env, is_direct=False, mentions_me=True)
    assert item["lane"] == "reply"


async def test_without_reply_history_the_model_may_lower_to_aware(env, monkeypatch):
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await _replied_item("U_SOMEONE_ELSE")
    item = await _pull_dm(env)
    assert item["lane"] == "aware", "the 2026-11-25 rule is unchanged for an author never answered"
    assert "floor_reason" not in json.loads(item["meta"])
    assert store.item_out(item)["floor_reason"] == ""


async def test_history_on_another_source_does_not_count(env, monkeypatch):
    from database import db
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await fx.add_source("s2")
    row = store.message_to_item_row("s2", fx.msg("other", thread=9), Lane.REPLY, Lane.AWARE)
    item_id = (await db.inbox_insert_items([row]))["other"][0]
    await _set(item_id, state="replied")
    assert (await _pull_dm(env))["lane"] == "aware"


@pytest.mark.parametrize("days_ago,lane", [(29, "reply"), (31, "aware")])
async def test_history_older_than_30_days_does_not_apply(env, monkeypatch, days_ago, lane):
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await _replied_item(days_ago=days_ago)
    await _sent_to(days_ago=days_ago)
    assert (await _pull_dm(env))["lane"] == lane


async def test_bot_and_quiet_senders_are_unaffected(env, monkeypatch):
    from database import db
    FakeBedrock(monkeypatch, _answer_all("reply"))
    await db.inbox_update_source("s1", store.ts(store.now()),
                                 config=json.dumps({"quiet_senders": ["u_quiet"]}))
    for author in ("U_BOT", "U_QUIET"):
        await _replied_item(author, ext=f"old-{author}")
    bot = await _pull_dm(env, "bot", author="U_BOT", is_bot=True)
    quiet = await _pull_dm(env, "quiet", author="U_QUIET")
    assert bot["lane"] == "aware", "an automated sender never reaches REPLY (the ceiling wins)"
    assert quiet["lane"] == "aware", "a quiet sender never reaches REPLY"
    assert "floor_reason" not in json.loads(bot["meta"]) and "floor_reason" not in json.loads(quiet["meta"])


async def test_a_failing_history_query_leaves_triage_as_before(env, monkeypatch):
    from database import db
    FakeBedrock(monkeypatch, _answer_all("aware", waiting=True))
    await _replied_item()

    async def broken(*_a, **_k):
        raise RuntimeError("disk")

    monkeypatch.setattr(db, "inbox_replied_authors", broken)
    item = await _pull_dm(env)
    assert item["lane"] == "aware" and item["triaged_at"], "triaged with the rules' floors"


def test_history_floor_only_raises_direct_reply_rule_candidates():
    from core.inbox.models import Candidate
    m = fx.msg("x")
    cands = [
        Candidate(id="dm", source_kind="fake", message=m, rule_lane=Lane.REPLY, floor=Lane.AWARE),
        Candidate(id="skip", source_kind="fake", message=replace(m, is_bot=True), rule_lane=Lane.SKIP, floor=None),
        Candidate(id="aware", source_kind="fake", message=replace(m, is_direct=False), rule_lane=Lane.AWARE, floor=None),
        Candidate(id="other", source_kind="fake", message=replace(m, author_id="U_X"), rule_lane=Lane.REPLY, floor=Lane.AWARE),
        # a mail From is whatever the sender wrote: a forged colleague must not be pinned
        Candidate(id="mail", source_kind="mail", message=m, rule_lane=Lane.REPLY, floor=Lane.AWARE),
    ]
    out, raised = triage.history_floor(cands, {"u_priya"})
    assert raised == {"dm"}
    assert [c.floor for c in out] == [Lane.REPLY, None, None, Lane.AWARE, Lane.AWARE]
    assert triage.history_floor(cands, set()) == (cands, set())
