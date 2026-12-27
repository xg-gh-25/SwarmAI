"""Which session made an output (core/session_recall ``session_naming``).

Questions: is it the session whose messages name the output most, the later one on a tie;
is one that only mentions it no answer; is the name matched as one phrase; do an unsent
message, an empty name and a store that cannot be read give nothing wrong; what does the
route say.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.session_manager import SessionManager
from core.session_recall import session_naming
from database import db

DECK = "2026-11-20-quokka-deck"


async def _say(sid: str, text: str, times: int, **row) -> None:
    await SessionManager().store_session(sid, "default", sid)
    for n in range(times):
        await db.messages.put({"session_id": sid, "role": "assistant", "content": [{"type": "text", "text": text}],
                               "created_at": f"2026-12-01T00:00:{n:02d}", **row})


async def test_the_session_that_names_it_most():
    await _say("na-made", f"wrote {DECK}/index.html", 5)
    await _say("na-other", f"see {DECK}", 3)
    assert session_naming(db.db_path, DECK) == "na-made"
    await _say("na-later", f"{DECK} revised", 5)
    assert session_naming(db.db_path, DECK) == "na-later"


async def test_a_mention_the_words_apart_or_an_unsent_message_is_no_answer():
    await _say("na-few", "wombat-report.html", 2)
    await _say("na-apart", "report about a wombat", 5)
    await _say("na-unsent", "wombat-report.html", 5, sent=0)
    assert session_naming(db.db_path, "wombat-report.html") is None


def test_nothing_to_look_for_or_nothing_to_read(tmp_path):
    assert session_naming(db.db_path, ' " ') is None
    assert session_naming(tmp_path / "none.db", DECK) is None


async def test_the_route():
    from routers import artifacts
    await _say("na-route", "numbat-poster.png", 4)
    app = FastAPI()
    app.include_router(artifacts.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/artifacts/session", params={"key": "numbat-poster.png"})).json() == {"session_id": "na-route"}
        assert (await c.get("/artifacts/session", params={"key": "nobody-made-this"})).json() == {"session_id": None}
        assert (await c.get("/artifacts/session", params={"key": "x"})).status_code == 422
