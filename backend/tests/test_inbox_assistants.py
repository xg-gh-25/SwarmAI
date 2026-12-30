"""A colleague's assistant that begins its messages with its name (bot_plugins/inbox/assistants.py,
bot_plugins/inbox/auto_reply/writer.py ``mark``).

- What is a mark, in every written form, and what only looks like one.
- The Inbox, triage, the draft and the group entry say that Nova wrote it, not Ana; what is
  stored stays as Slack gave it.
- Automatic replies: a marked message is Nova's without anybody being asked; from the first one
  on, a message of the account without a mark is Ana's own and stays a draft.
- A reply in a thread of a direct message is answered there, and closed by an answer in the
  thread or beside it.

Ana manages the person here, so taking her for Nova is the mistake that matters.
"""
from __future__ import annotations

import json

import pytest

from bot_plugins.inbox import assistants
from core.messages import runner, store
from bot_plugins.inbox.auto_reply import engine, settings as person, writer
from tests import inbox_auto_world as w
from tests import inbox_fakes as fx
from tests.inbox_slack_world import ME

FLEUR = ":fleur_de_lis: "
KIM = (ME, "kimlee", "小刚")        # what the person goes by
MARKED = f"{FLEUR}Nova：{w.ASK}"


@pytest.fixture
async def co(monkeypatch, tmp_path):
    co = await w.open_company(monkeypatch, tmp_path)
    assistants._asked.clear()
    co.people["me"]["chain"] = ["ana", "lou"]
    await w.turn("on", assistants=[{"account": "ana", "name": "Nova"}])
    yield co


async def held(co, line: str, reason: str, **ask) -> dict:
    row = await co.decided(await co.ask(**ask))
    assert (row["state"], row["line"], row["reason"]) == ("held", line, reason), row["facts"]
    assert co.world.posted == []
    return row


def wrote(row: dict) -> dict:
    return json.loads(row["facts"])["writer"]


# ── what is a mark ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, rest", [
    (":fleur_de_lis: Nova：Kim, one more thing", "Kim, one more thing"),
    (":fleur_de_lis: Nova: which one?", "which one?"),
    (":fleur_de_lis: Nova :which one?", "which one?"),
    (":fleur_de_lis:Nova：哪个区域？", "哪个区域？"),
    (":fleur_de_lis: *Nova*: which one?", "which one?"),
    (":fleur_de_lis: *Nova:* which one?", "which one?"),
    ("*:fleur_de_lis: Nova*：which one?", "which one?"),
    ("\u269c\ufe0f Nova：which one?", "which one?"),
    ("\u269c Nova: which one?", "which one?"),
    ("\U0001f469\U0001f3fd\u200d\U0001f4bb Nova: which one?", "which one?"),
    (":wave::skin-tone-3: nova: which one?", "which one?"),
    (f"<@{ME}> :fleur_de_lis: Nova：which one?", f"<@{ME}> which one?"),
    (f"<@{ME}|kim>, :fleur_de_lis: Nova：which one?", f"<@{ME}|kim>, which one?"),
    (f":fleur_de_lis: Nova：<@{ME}> which one?", f"<@{ME}> which one?"),
    ("\n :fleur_de_lis: Nova：\nwhich one?\nand > so", "which one?\nand > so"),
    (":fleur_de_lis: Nova: our new cluster is up", "our new cluster is up"),      # the emoji decides
    # a server that shows names instead of ids
    ("@Me Person :fleur_de_lis: Nova: which one?", "@Me Person which one?"),
    # no emoji: what follows speaks to the person
    ("Nova: Hi, which one?", "Hi, which one?"), ("Nova：小刚，哪个区域？", "小刚，哪个区域？"), ("Nova：你好小刚，哪个区域？", "你好小刚，哪个区域？"),
    ("Nova：Kim, one more thing", "Kim, one more thing"), ("Nova: Kim Lee, which one?", "Kim Lee, which one?"),
    ("*Nova*: Hi Kim, which one?", "Hi Kim, which one?"), ("Nova：你好，哪个区域？", "你好，哪个区域？"),
    (f"Nova: <@{ME}>, which one?", f"<@{ME}>, which one?"),
])
def test_what_is_a_mark(text, rest):
    assert writer.mark(text, ["Nova"], KIM) == writer.Mark("Nova", rest)


@pytest.mark.parametrize("text", [
    # of a thing called Nova, or it cannot be told
    "Nova: our new cluster is up", "Nova: which region does it run in?", "Nova: Which region?", "Nova：挂了，谁在看？", "Nova: down",
    "Nova: Down, who is looking?", "Nova: Great, which port?", "Nova: Kubernetes, which version?", "Nova: Dublin, or which region?",
    "Nova: Hi team, which port do we use?", "Nova: Team, which region?", "Nova: Bo, which port?", "Nova: <@U0BO>, which port?",
    "@Me Person Nova: which one?", "Nova: Monday, same time?", "Nova: Kim, is it up?", "Nova: Kim, Lou and Ana own the runbook",
    "Nova: Kim, the new Nova runs where?", f"Nova: <@{ME}> is looking into the outage", f"<@{ME}> Nova: which region?",
    # quoted, or not at the beginning
    "> :fleur_de_lis: Nova：which one?", "&gt; :fleur_de_lis: Nova：which one?", "Look: :fleur_de_lis: Nova：which one?",
    "See below\n:fleur_de_lis: Nova：which one?", "`:fleur_de_lis: Nova：x`",
    # another name, or no name with a colon
    ":fleur_de_lis: Novak：which one?", ":fleur_de_lis: Super Nova：which one?", ":fleur_de_lis: Nova which one?",
    ":fleur_de_lis: Nova's plan: ship", ":rocket: Nova:tada: is live", ":Nova: which one?", ":fleur_de_lis: Atlas：which one?",
    "Nova://open", "• Nova: Kim, which one?", "Nova", "", FLEUR])
def test_what_is_no_mark(text):
    assert writer.mark(text, ["Nova"], KIM) is None


def test_the_longer_of_two_names_and_a_name_of_two_words():
    assert writer.mark(":star: Nova Two: hello", ["Nova", "Nova Two"]).name == "Nova Two"
    assert writer.mark(":star: Nova: hello", ["Nova", "Nova Two"]).name == "Nova"
    assert writer.mark(":star: 诺娃：在吗", ["Nova", "诺娃"]).name == "诺娃"
    assert writer.mark(":star: X: hello", ["X"]) is None, "one letter is no name"


def test_a_long_message_of_emoji_is_read_at_once():
    import time
    begin = time.monotonic()
    for text in ("\u2b50" * 40_000, "*_" * 20_000, f"<@{ME}> " * 5_000, ":a:" * 13_000, " " * 40_000):
        assert writer.mark(text + "x", ["Nova"], KIM) is None
    assert time.monotonic() - begin < 2


# ── what the Inbox and the models are shown ──────────────────────────────────

async def shown(**params) -> list[dict]:
    async with fx.client() as http:
        return (await http.get("/api/inbox/items", params={"lane": "reply", **params})).json()


async def test_the_inbox_says_the_assistant_wrote_it_and_stores_what_slack_said(co, monkeypatch):
    await w.turn("off")
    item = await co.ask(MARKED)
    (card,) = await shown(bot="inbox")
    assert (card["author"], card["account_name"], card["excerpt"]) == ("Nova (ana's assistant)", "ana", w.ASK)
    async with fx.client() as http:
        assert (await http.get(f"/api/inbox/items/{item['id']}")).json()["author"] == "Nova (ana's assistant)"
        acted = await http.post(f"/api/inbox/items/{item['id']}/action", json={"action": "to_aware"})
        assert acted.json()["author"] == "Nova (ana's assistant)"
    assert (item["author"], item["author_id"], item["excerpt"]) == ("ana", w.ANA, MARKED)
    from core import ui_language
    monkeypatch.setattr(ui_language, "ui_language", lambda: "zh")
    assert assistants.label("Nova", "Ana") == "Nova（Ana 的助理）" and assistants.label("Nova", "安娜") == "Nova（安娜的助理）"


async def test_ana_stays_ana_without_a_mark_or_without_the_name(co):
    await co.ask()
    (card,) = await shown()
    assert (card["author"], card["account_name"]) == ("ana", "")
    await w.turn("on", assistants=[])
    await co.ask(MARKED, ago=0.05)
    assert {c["author"] for c in await shown()} == {"ana"}
    # named afterwards: what is stored already is shown as Nova's too
    await w.turn("off", assistants=[{"account": "ana", "name": "Nova"}])
    assert (await shown())[0]["author"] == "Nova (ana's assistant)"


async def test_triage_and_the_draft_are_told_who_asks(co):
    await co.ask(MARKED)
    told = co.mind.last("triage")
    assert "from: Nova (ana's assistant)" in told and "from: ana" not in told and "Nova：" not in told
    from core.messages import drafting
    from database import db
    (item,) = await db.inbox_list_items("reply")
    draft = await drafting.prepare_draft(item)
    told = co.mind.last("draft")
    assert "--- Nova (ana's assistant)," in told and "Nova：" not in told
    assert draft["target_sha"] and json.loads(draft["target"])["recipients"] == [w.DM]


async def test_how_it_stands_is_asked_with_the_assistant_as_the_one_who_asks(co):
    await w.turn("off")
    co.world.channel("C0OPS", "ops")
    root = co.world.say("C0OPS", ME, "Status?", ago=20)
    await co.ask(f"<@{ME}> {MARKED}", ago=5, channel="C0OPS", thread=root)
    co.world.say("C0OPS", "U0BO", "I wonder too", ago=2, thread=root)
    co.world.say("C0OPS", w.ANA, f"{FLEUR}Nova: the staging one, I mean", ago=1, thread=root)
    await runner.pull_source(await _row())
    told = co.mind.last("stands")
    assert told.count("Nova (ana's assistant)") == 2 and "] ana" not in told and "Nova: the" not in told


async def test_a_groups_entry_names_the_assistant(co):
    co.world.channel("C0OPS", "ops")
    co.world.say("C0OPS", w.ANA, f"{FLEUR}Nova：the build is green", ago=3)
    root = co.world.say("C0OPS", ME, "Status?", ago=5)
    co.world.messages[-2]["thread_ts"] = root
    await runner.pull_source(await _row())
    async with fx.client() as http:
        (group,) = (await http.get("/api/inbox/groups")).json()
    assert group["people"] == ["Nova (ana's assistant)"]
    assert "Nova (ana's assistant)" in co.mind.last("groups") and "Nova：" not in co.mind.last("groups")


async def test_a_bot_reads_that_the_assistant_wrote(co):
    from bot_plugins.inbox.bot_input import InboxAdapter
    await co.ask(MARKED)
    (thread,), _ = await InboxAdapter().pending("inbox", None)
    assert [(m.author_name, m.text, m.author_id) for m in thread.messages] == [("Nova (ana's assistant)", w.ASK, w.ANA)]
    assert [i.who for i in await InboxAdapter().must_handle(5)] == ["Nova (ana's assistant)"]


async def test_an_account_that_came_without_a_user_name_is_asked_for_once(co, monkeypatch):
    raw = co.world._raw
    monkeypatch.setattr(co.world, "_raw", lambda m: {k: v for k, v in raw(m).items() if k != "username" or m["user"] == ME})
    co.world.say("D0BO", "U0BO", "hello", ago=1)

    def lookups() -> list[str]:
        return [a["query"] for t, a in co.world.mcp.calls if t == "lookup_user"]
    await co.ask()
    assert lookups() == [], "only a marked message asks"
    await co.ask(MARKED, ago=0.05)
    await co.ask(f"{FLEUR}Nova: thanks", ago=0.02)
    assert lookups().count(w.ANA) == 1
    assert (await shown())[0]["author"] == "Nova (U0ANA's assistant)"      # as this server names her


async def _row() -> dict:
    from database import db
    return await db.inbox_get_source("s1")


# ── automatic replies ────────────────────────────────────────────────────────

async def test_a_marked_message_is_answered_by_name_and_nobody_is_asked_who_wrote_it(co):
    row = await co.waiting(text=MARKED)
    assert row["text"].startswith(f"Nova, {w.FACT}")
    assert wrote(row) == {"who": "assistant", "name": "Nova", "why": "marked"}
    for kind in ("agrees", "refuses"):
        told = co.mind.last(kind)
        assert "Nova (ana's assistant)" in told and "THE MESSAGE" in told
    await co.time_is_up(row)
    assert len(co.world.posted) == 1


@pytest.mark.parametrize("where", ["here", "elsewhere"])
async def test_after_a_marked_message_an_unmarked_one_is_the_colleagues(co, where):
    """Whatever was introduced before, and whichever conversation the mark was seen in."""
    co.world.say(w.DM, w.ANA, "This is Nova. Thanks!", ago=60 * 24)
    if where == "here":
        await co.ask(f"{FLEUR}Nova: thanks", ago=20)
    else:
        co.world.channel("C0OPS", "ops")
        await co.ask(f"<@{ME}> {FLEUR}Nova: thanks", ago=20, channel="C0OPS")
    co.mind.change("agrees", writer="assistant")
    co.mind.change("refuses", writer="assistant")
    await engine.decide_new()       # the marked one's own decision
    before = co.mind.count("asked")
    row = await held(co, "2a", "unmarked")
    assert wrote(row) == {"who": "colleague", "name": "Nova", "why": "unmarked"} and co.mind.count("asked") == before
    # one that introduces itself without the mark is no exception
    await held(co, "2a", "unmarked", text=f"This is Nova. {w.ASK}", ago=0.05)
    (card, *_) = await shown(bot="inbox")
    assert card["author"] == "ana" and card["auto"]["reason"] == "unmarked"


async def test_what_was_written_before_the_first_mark_is_judged_as_before(co):
    co.mind.change("agrees", writer="assistant")
    co.mind.change("refuses", writer="assistant")
    row = await co.waiting(text=f"This is Nova. {w.ASK}", ago=5)
    assert wrote(row)["why"] == "says_so"


async def test_a_mark_that_cannot_be_told_is_not_answered(co):
    await held(co, "2a", "the_colleague", text=f"Nova: {w.ASK}")


async def test_two_names_of_one_account_are_both_known(co):
    await w.turn("on", assistants=[{"account": "ana", "name": "Nova"}, {"account": "ana", "name": "诺娃"}])
    row = await co.waiting(text=f"{FLEUR}诺娃：{w.ASK}")
    assert row["text"].startswith(f"诺娃, {w.FACT}") and wrote(row)["name"] == "诺娃"
    await engine.stop(row["id"])
    await held(co, "2a", "unmarked", ago=0.05)      # seen under the other name


async def test_the_second_name_introduces_itself_too(co):
    await w.turn("on", assistants=[{"account": "ana", "name": "Nova"}, {"account": "ana", "name": "诺娃"}])
    co.world.say(w.DM, w.ANA, "我是 Ana 的助手 诺娃", ago=60 * 24)
    co.mind.change("agrees", writer="assistant")
    co.mind.change("refuses", writer="assistant")
    row = await co.waiting()
    assert row["text"].startswith("诺娃, ") and wrote(row) == {"who": "assistant", "name": "诺娃", "why": "judged"}


async def test_a_same_named_account_of_another_company_has_no_assistant_here(co):
    from core.messages.models import Lane, Message, ThreadRef
    from database import db
    outside = Message(external_id="D0EXT:1", thread=ThreadRef("slack", {"channel": "D0EXT", "thread_ts": None}), author_id="U0EXT",
                      author_name="Ana", received_at=store.now(), text=MARKED, is_direct=True, extra={"handle": "ana", "external": True})
    await db.inbox_insert_items([store.message_to_item_row("s1", outside, Lane.REPLY, None, triaged=True)])
    assert (await shown())[0]["author"] == "Ana"


async def test_somebody_elses_message_with_the_mark_is_that_persons(co):
    co.world.dm("D0BO", "U0BO")
    co.world.person("U0BO", "bo")
    co.people["bo"] = {"found": True, "level": 9, "chain": []}
    await held(co, "2", "level", text=MARKED, channel="D0BO", who="U0BO")
    assert (await shown())[0]["author"] == "bo"


@pytest.mark.parametrize("change", [
    lambda: person.save(assistants=[{"account": "ana", "name": "Atlas"}]),
    lambda: person.save(assistants=[])])
async def test_a_name_taken_away_while_it_waits_stops_the_reply(co, change):
    row = await co.waiting(text=MARKED)
    await store.run_blocking(change)
    row = await co.time_is_up(row)
    assert row["state"] == "held" and co.world.posted == []


async def test_the_name_a_reply_calls_must_still_be_the_one(co):
    both = [{"account": "ana", "name": "Nova"}, {"account": "ana", "name": "诺娃"}]
    await w.turn("on", assistants=both)
    co.world.say(w.DM, w.ANA, "This is Nova. Thanks!", ago=60 * 48)
    co.world.say(w.DM, w.ANA, "我是 Ana 的助手 诺娃", ago=60 * 24)
    co.mind.change("agrees", writer="assistant")
    co.mind.change("refuses", writer="assistant")
    row = await co.waiting()
    assert row["text"].startswith("诺娃, ")
    await store.run_blocking(lambda: person.save(assistants=both[:1]))
    row = await co.time_is_up(row)
    assert (row["state"], row["reason"]) == ("held", "settings_changed") and co.world.posted == []


async def test_a_mark_seen_meanwhile_stops_a_reply_that_was_judged(co):
    from database import db
    co.world.say(w.DM, w.ANA, "This is Nova. Thanks!", ago=60 * 24)
    co.mind.change("agrees", writer="assistant")
    co.mind.change("refuses", writer="assistant")
    row = await co.waiting()
    co.world.channel("C0OPS", "ops")
    co.world.say("C0OPS", w.ANA, f"<@{ME}> {FLEUR}Nova: thanks", ago=5)
    await runner.pull_source(await db.inbox_get_source("s1"))
    row = await co.time_is_up(row)
    assert (row["state"], row["line"], row["reason"]) == ("held", "2a", "unmarked") and co.world.posted == []


# ── a reply in a thread of a direct message ──────────────────────────────────

async def test_a_question_under_the_colleagues_own_message_is_an_item_and_answered_there(co):
    root = co.world.say(w.DM, w.ANA, f"{FLEUR}Nova: about the clusters", ago=50)
    item = await co.ask(MARKED, thread=root)
    assert store.ref_from_json(item["thread_ref"]).data == {"channel": w.DM, "thread_ts": root}
    await co.time_is_up(await co.decided(item))
    assert [(p["channel"], p["replyTo"]) for p in co.world.posted] == [(w.DM, root)]


@pytest.mark.parametrize("beside", [True, False])
async def test_the_persons_answer_in_the_thread_or_beside_it_closes_it(co, beside):
    from database import db
    await w.turn("off")
    root = co.world.say(w.DM, w.ANA, "about the clusters", ago=50)
    item = await co.ask(ago=10, thread=root)
    assert item["state"] == "open" and item["lane"] == "reply"
    co.world.say(w.DM, ME, "Dublin", ago=2, thread=None if beside else root)
    await runner.pull_source(await db.inbox_get_source("s1"))
    assert (await db.inbox_get_item(item["id"]))["state"] == "replied"


@pytest.mark.parametrize("theirs, mine", [(True, False), (False, True), (True, "another")])
async def test_a_direct_message_is_one_talk_threads_or_not(co, theirs, mine):
    """The person is writing beside the question, whichever of the two is in a thread."""
    root = co.world.say(w.DM, w.ANA, "about the clusters", ago=50)
    other = co.world.say(w.DM, w.ANA, "about lunch", ago=55)
    co.world.say(w.DM, ME, "Morning!", ago=4, thread=other if mine == "another" else root if mine else None)
    await held(co, "3", "you_are_writing", text=MARKED, thread=root if theirs else None)
