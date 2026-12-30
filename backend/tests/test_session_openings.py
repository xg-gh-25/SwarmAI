"""What History shows of a session (core/session_manager ``session_openings``).

Questions: is a session named by the first words the person sent, whatever came later and
whatever its stored title says; are a wake, a queued message and an attachment no name; is
a session SwarmAI started by itself told apart, both one recorded as such and one stored
before that was recorded; does a stored title stay once it says something; do the list, the
single read and the content search say the same.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core import session_manager as sm
from database import db


async def _say(sid: str, text, n: int, **row) -> None:
    content = text if isinstance(text, list) else [{"type": "text", "text": text}]
    await db.messages.put({"session_id": sid, "role": "user", "content": content,
                           "created_at": f"2026-12-01T00:00:{n:02d}", **row})


@pytest.mark.asyncio
async def test_a_session_keeps_the_name_of_its_first_message():
    m = sm.SessionManager()
    await m.store_session("op-1", "default", "New Chat")
    await m.store_session("op-1", "default", "Fix the parser")
    await m.store_session("op-1", "default", "push")
    assert (await db.sessions.get("op-1"))["title"] == "Fix the parser"


@pytest.mark.asyncio
async def test_the_first_words_the_person_sent_name_it():
    m = sm.SessionManager()
    await m.store_session("op-2", "default", "a later message")       # as stored before the rule
    await _say("op-2", "Runs you dispatched need you", 1, metadata={"origin": "wake"})
    await _say("op-2", "never sent", 2, sent=0)
    await _say("op-2", [{"type": "image", "source": {}}, {"type": "text", "text": "Fix\n the  parser " + "x" * 200}], 3)
    await _say("op-2", "push", 4)
    await m.store_session("op-3", "default", "only a stored title")
    got = await sm.session_openings(["op-2", "op-3", "gone"])
    assert set(got) == {"op-2", "op-3"}
    assert got["op-2"].title.startswith("Fix the parser xxx") and len(got["op-2"].title) == sm.TITLE_MAX
    assert got["op-3"] == sm.Opening("only a stored title", False)
    assert await sm.session_openings([]) == {}


@pytest.mark.asyncio
async def test_a_session_swarmai_started_by_itself_is_told_apart():
    from core.attention_auto import PREAMBLE as auto
    from core.bots.research import RESEARCH_PREAMBLE
    from bot_plugins.review.review import REVIEW_PREAMBLE
    from core.todo_close_judge import PREAMBLE as judge
    m = sm.SessionManager()
    await m.store_session("op-marked", "default", "Reviewer: Fix the parser", unattended=True)
    await _say("op-marked", REVIEW_PREAMBLE, 1)
    for i, words in enumerate((auto, RESEARCH_PREAMBLE, REVIEW_PREAMBLE, judge)):
        await m.store_session(f"op-old-{i}", "default", "x")
        await _say(f"op-old-{i}", words + "the rest", 1)
    await m.store_session("op-mine", "default", "x")
    await _say("op-mine", "What does [Bot review] mean?", 1)
    got = await sm.session_openings()
    assert {k for k, v in got.items() if k.startswith("op-") and v.unattended} == {
        "op-marked", "op-old-0", "op-old-1", "op-old-2", "op-old-3"}
    assert got["op-marked"].title == "Reviewer: Fix the parser"    # what it is about, not its instruction


@pytest.mark.asyncio
async def test_the_routes_say_it():
    from routers import chat, search
    m = sm.SessionManager()
    await m.store_session("op-route", "default", "a later message")
    await _say("op-route", "Quokka census", 1)
    app = FastAPI()
    app.include_router(chat.router, prefix="/chat")
    app.include_router(search.router, prefix="/search")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        rows = [next(r for r in (await c.get("/chat/sessions")).json() if r["id"] == "op-route"),
                (await c.get("/chat/sessions/op-route")).json(),
                *(await c.get("/search/sessions", params={"query": "quokka"})).json()]
    assert len(rows) == 3
    assert {(r["title"], r["unattended"]) for r in rows} == {("Quokka census", False)}
