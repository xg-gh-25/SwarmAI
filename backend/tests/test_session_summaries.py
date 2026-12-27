"""Where the chats of a list stopped, and what they made (core/session_summaries).

Questions: is the conclusion the last answer that has text, never a tool's, a thought's or
an unsent draft's; is a chat whose last word is "Done" left without one; how far back is
looked; are only deliverables that exist listed, newest first, with the rest counted; who
gets nothing; does the read use the index and stay off the event loop; what does the route say.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
from contextlib import closing

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core import session_outputs, session_summaries as ss
from core.caller_identity import PERSON, Caller
from core.session_manager import SessionManager
from database import db

TEXT = "text"


async def _chat(sid: str, *messages: tuple) -> None:
    """(role, content blocks or text[, {"sent": 0}]) oldest first."""
    await SessionManager().store_session(sid, "default", "x")
    for n, (role, said, *more) in enumerate(messages):
        await db.messages.put({"session_id": sid, "role": role, "created_at": f"2026-12-01T00:00:{n:02d}",
                               "content": [{"type": TEXT, TEXT: said}] if isinstance(said, str) else said, **(more[0] if more else {})})


TOOL = [{"type": "tool_use", "id": "t1", "name": "Bash", "summary": "Run the tests", "input": {"command": "pytest"}}]
RESULT = [{"type": "tool_result", "tool_use_id": "t1", "content": "All 12 tests passed in the end."}]


async def _of(sid: str) -> dict:
    return (await ss.session_summaries([sid], PERSON))[sid]


async def test_the_conclusion_is_the_last_answer_that_has_text():
    await _chat("su-1", ("user", "Fix the parser"), ("assistant", "An earlier answer."),
                ("user", "And now?"), ("assistant", "## Result\n\nDone. The **parser** is fixed. More."),
                ("assistant", TOOL), ("user", RESULT), ("assistant", [{"type": "thinking", "thinking": "Hm, wait for it."}]),
                ("user", "a draft that was never sent.", {"sent": 0}), ("assistant", "an unsent answer here.", {"sent": 0}))
    assert (await _of("su-1"))["conclusion"] == "The parser is fixed."


async def test_a_last_answer_that_says_nothing_shows_nothing():
    await _chat("su-2", ("assistant", "I will look at the parser."), ("user", "go"), ("assistant", "Done."))
    await _chat("su-3", ("user", "hello there, anybody?"))
    await _chat("su-4")
    assert [(await _of(s))["conclusion"] for s in ("su-2", "su-3", "su-4")] == [None] * 3


async def test_it_looks_back_a_fixed_number_of_messages(monkeypatch):
    monkeypatch.setattr(ss, "LOOK_BACK", 3)
    await _chat("su-5", ("assistant", "The parser is fixed."), ("user", RESULT), ("assistant", TOOL))
    await _chat("su-6", ("assistant", "The parser is fixed."), ("user", RESULT), ("assistant", TOOL), ("user", RESULT))
    assert (await _of("su-5"))["conclusion"] == "The parser is fixed."
    assert (await _of("su-6"))["conclusion"] is None


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "SwarmWS"
    root.mkdir()
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: root)
    return root


def _made(ws, sid: str, path: str, at: str, kind="content", text="x", **ev) -> None:
    p = ws / path
    p.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        p.write_text(text, encoding="utf-8")
    session_outputs.record(sid, [{"path": path, "absolutePath": str(p), "kind": kind, "operation": "written", **ev}], at=at)


async def test_what_it_made_is_deliverables_only_newest_first(ws):
    await _chat("so-1", ("assistant", "The report is written."))
    _made(ws, "so-1", "Knowledge/Designs/2026-12-01-canvas.md", "t1", "knowledge", "# Canvas: what it is\n")
    _made(ws, "so-1", "Knowledge/Reports/week.html", "t3", text="<p>no title</p>")
    _made(ws, "so-1", "Knowledge/Designs/gone.md", "t4", "knowledge", None)          # not on disk any more
    _made(ws, "so-1", "Knowledge/Designs/deleted.md", "t5", "knowledge")
    session_outputs.record("so-1", [{"path": "Knowledge/Designs/deleted.md", "operation": "deleted",
                                     "absolutePath": str(ws / "Knowledge/Designs/deleted.md")}], at="t6")
    _made(ws, "so-1", "Projects/P/tool.py", "t7", "source-final")
    _made(ws, "so-1", "Knowledge/Notes/n.md", "t8", "knowledge")                     # knowledge, no outcome
    _made(ws.parent, "so-1", "elsewhere/Designs/x.md", "t9", "external-nodiff")
    got = await _of("so-1")
    assert got == {"conclusion": "The report is written.", "outputs_total": 2, "outputs": [
        {"path": "Knowledge/Reports/week.html", "title": "week.html"},
        {"path": "Knowledge/Designs/2026-12-01-canvas.md", "title": "Canvas: what it is"}]}


async def test_many_outputs_are_counted(ws, monkeypatch):
    monkeypatch.setattr(ss, "MAX_OUTPUTS", 2)
    await _chat("so-2")
    for n in range(4):
        _made(ws, "so-2", f"Knowledge/Reports/r{n}.md", f"t{n}", "knowledge")
    got = await _of("so-2")
    assert ([o["path"][-5:] for o in got["outputs"]], got["outputs_total"]) == (["r3.md", "r2.md"], 4)


async def test_a_catalog_that_cannot_be_read_still_says_where_it_stopped(ws, monkeypatch):
    await _chat("so-3", ("assistant", "The report is written."))
    _made(ws, "so-3", "Knowledge/Reports/a.md", "t1", "knowledge")
    monkeypatch.setattr("core.product_registry.ProductRegistry.lookup", lambda *_a: 1 / 0)
    assert await _of("so-3") == {"conclusion": "The report is written.", "outputs": [], "outputs_total": 0}


async def test_who_gets_what():
    await _chat("sw-1", ("assistant", "What another person was told."))
    await _chat("sw-2", ("assistant", "What this person was told."))
    ids = ["sw-1", "sw-2", "sw-gone", "sw-1"]
    assert set(await ss.session_summaries(ids, PERSON)) == {"sw-1", "sw-2"}
    # an agent that answers somebody other than the owner in a channel
    assert set(await ss.session_summaries(ids, Caller("agent", "sw-2", restricted=True))) == {"sw-2"}


async def test_it_reads_by_the_index_and_off_the_loop(monkeypatch):
    await _chat("sx-1", ("assistant", "The parser is fixed."))
    with closing(sqlite3.connect(db.db_path)) as conn:
        plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + ss._LAST_MESSAGES, ("sx-1", 30)))
    assert "SEARCH messages USING INDEX idx_messages_session_created" in plan and "TEMP B-TREE" not in plan
    seen = []
    real = ss._read
    monkeypatch.setattr(ss, "_read", lambda *a: seen.append(threading.current_thread().name) or real(*a))
    await asyncio.gather(_of("sx-1"), _of("sx-1"))
    assert all(name.startswith("swarm-nav") for name in seen) and len(seen) == 2


async def test_the_route(ws):
    from routers import chat
    await _chat("sr-1", ("user", "Fix it"), ("assistant", "解析器修好了，测试通过。还有别的吗？"))
    app = FastAPI()
    app.include_router(chat.router, prefix="/chat")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/chat/sessions/summaries", json={"ids": ["sr-1", "none"]})
        assert r.json() == {"summaries": {"sr-1": {"conclusion": "解析器修好了，测试通过。", "outputs": [], "outputs_total": 0}}}
        for bad in ([], [str(n) for n in range(41)]):
            assert (await c.post("/chat/sessions/summaries", json={"ids": bad})).status_code == 422


def test_the_route_needs_a_caller_like_the_short_titles():
    from middleware.caller_identity import refusal
    from core.caller_identity import NONE
    paths = ["/api/chat/sessions/short-titles", "/api/chat/sessions/summaries"]
    assert [refusal("POST", p, NONE)[0] for p in paths] == [401, 401]
    assert [refusal("POST", p, Caller("agent", "s", restricted=True)) for p in paths] == [None, None]
