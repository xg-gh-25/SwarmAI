"""The short title of a chat's tab (core/session_titles).

Questions: is a title made once and then answered from the session, also after the session
is stored again; do two askers share one model call; does a session with no message, one
SwarmAI started by itself, a failing model and an answer that is no title give None and
keep nothing; is the title only ever taken from the first message; what does the route say.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core import session_titles as st
from core.session_manager import SessionManager
from database import db


async def _chat(sid: str, *said: str, **kind) -> None:
    await SessionManager().store_session(sid, "default", said[0] if said else "New Chat", **kind)
    for n, text in enumerate(said):
        await db.messages.put({"session_id": sid, "role": "user", "content": [{"type": "text", "text": text}],
                               "created_at": f"2026-12-01T00:00:{n:02d}"})


@pytest.fixture
def model(monkeypatch):
    """The model's answer (`.says`: a dict, or an exception), and the prompts it got."""
    class Model:
        says: object = {"title": "Parser fix"}
        prompts: list[str] = []

        def __call__(self, prompt, **_kw):
            self.prompts.append(prompt)
            if isinstance(self.says, Exception):
                raise self.says
            return self.says
    m = Model()
    m.prompts = []
    monkeypatch.setattr("jobs.bedrock.structured", m)
    return m


async def test_made_once_from_the_first_message_and_kept(model):
    await _chat("ti-1", "Please fix the parser", "now push it")
    assert await st.short_title("ti-1") == "Parser fix"
    assert "Please fix the parser" in model.prompts[0] and "now push it" not in model.prompts[0]
    model.says = {"title": "Another name"}
    await SessionManager().store_session("ti-1", "default", "now push it")   # a later turn
    assert await st.short_title("ti-1") == "Parser fix"
    assert len(model.prompts) == 1
    assert (await db.sessions.get("ti-1"))["title"] == "Please fix the parser"   # History's name


async def test_two_askers_share_one_call(model):
    await _chat("ti-2", "Fix the parser")
    assert await asyncio.gather(st.short_title("ti-2"), st.short_title("ti-2")) == ["Parser fix"] * 2
    assert len(model.prompts) == 1
    assert "ti-2" not in st._running


async def test_no_message_or_not_the_persons_own_asks_no_model(model):
    await _chat("ti-3")
    await _chat("ti-4", "Review this", unattended=True)
    assert [await st.short_title(s) for s in ("ti-3", "ti-4", "gone")] == [None] * 3
    assert model.prompts == []


@pytest.mark.parametrize("says", [RuntimeError("no credentials"), {}, {"title": ""}, {"title": "x" * 41}])
async def test_a_failure_gives_none_and_is_not_kept(model, says):
    await _chat("ti-5", "Fix the parser")
    model.says = says
    assert await st.short_title("ti-5") is None
    model.says = {"title": "Parser fix"}
    assert await st.short_title("ti-5") == "Parser fix"
    await db.set_session_short_title("ti-5", "")          # the next case starts without one


@pytest.mark.parametrize("raw, title", [
    (' "Parser fix." ', "Parser fix"), ("「修复解析器」", "修复解析器"), ("two\nlines", "two lines"), (None, None), (7, None)])
def test_clean(raw, title):
    assert st.clean(raw) == title


async def test_its_calls_are_no_chat_turn_and_have_a_name(monkeypatch):
    from core.attention_authority import _CALLER_LABELS
    from core.usage_accounting import surface_of
    seen = {}
    monkeypatch.setattr("jobs.bedrock.structured", lambda _p, **kw: seen.update(kw) or {"title": "x"})
    st._ask("Fix the parser")
    assert surface_of(seen["feature"]) == "background"     # the usage page counts a chat row as a turn
    assert seen["feature"] in _CALLER_LABELS                 # what a sign-in card calls it


async def test_the_route(model):
    from routers import chat
    await _chat("ti-6", "Fix the parser")
    app = FastAPI()
    app.include_router(chat.router, prefix="/chat")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.post("/chat/sessions/ti-6/short-title")).json() == {"title": "Parser fix"}
        assert (await c.post("/chat/sessions/none/short-title")).json() == {"title": None}
