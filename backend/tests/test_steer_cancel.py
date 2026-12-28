"""Cancel a message that was written into the running turn and not read yet.

Design docs/design/2026-10-24-chat-steer.md D9. The message is on the CLI's stdin, so
the CLI takes it off its own queue first and its answer decides. The real
``run_conversation`` admission path and the real reader (tests/test_steer_send), over
a fake SDK whose control request gives the answers measured with the bundled CLI.

Each test fails with its branch reverted.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from core import prompt_parts, session_pending
from core.session_router import SessionRouter
from tests.test_cli_stream_reader import _settle
from tests.test_cli_stream_reader_steer import _echo, _tool_result, _unread_steer
from tests.test_steer_send import _Busy, _no_drain  # noqa: F401 -- an autouse fixture


class _Query:
    """``client._query``: records the control requests, answers as told."""

    def __init__(self, answer=None, on_ask=None):
        self.asked: list[dict] = []
        self.answer, self.on_ask = answer, on_ask

    async def _send_control_request(self, request, timeout=60.0):
        self.asked.append(request)
        if self.on_ask is not None:
            await self.on_ask()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


async def _steered(sid: str, answer=None, on_ask=None, **kw) -> _Busy:
    b = _Busy(sid)
    await b.open_turn()
    (receipt,) = await b.send(**kw)
    assert receipt["steer"] is True
    b.sdk._query = _Query(answer, on_ask)
    return b


async def _rows(b: _Busy) -> list[dict]:
    from database import db
    return [r for r in await db.messages.list_by_session(b.sid, include_pending=True) if r["role"] == "user"]


async def _ledger(cid: str):
    from core.session_pending import _get_db_path, _pooled
    async with _pooled(_get_db_path(), readonly=True) as conn:
        cur = await conn.execute("SELECT status, user_message_id FROM send_requests WHERE client_id = ?", (cid,))
        return await cur.fetchone()


@pytest.mark.asyncio
async def test_a_steer_taken_back_is_gone_and_the_same_message_can_be_sent_again():
    b = await _steered("s-cancel-ok", {"cancelled": True},
                       terminal_context={"buffer_tail": "Traceback: boom", "cwd": "/tmp"})
    (msg,) = b.sdk.written
    b.unit._last_ui_block = "## Current UI State"
    assert "Traceback" in prompt_parts.given(b.unit)["terminal"]["text"]
    assert await b.router.cancel_message(b.sid, b.cid) == "cancelled"
    assert b.sdk._query.asked == [{"subtype": "cancel_async_message", "message_uuid": msg["uuid"]}]
    assert await _rows(b) == [] and tuple(await _ledger(b.cid)) == ("failed", None)
    assert b.unit._steer_rows == {} and _unread_steer(b.reader) is None
    # what it carried did not reach the model
    assert b.unit._last_ui_block is None and "terminal" not in prompt_parts.given(b.unit)
    (receipt,) = await b.send()
    assert receipt["steer"] is True and len(b.sdk.written) == 2
    b.close()


@pytest.mark.asyncio
async def test_a_steer_already_read_stays_as_it_is():
    b = await _steered("s-cancel-read", {"cancelled": False})
    (msg,) = b.sdk.written
    assert await b.router.cancel_message(b.sid, b.cid) == "claimed"
    b.sdk.feed([_tool_result("t1"), _echo(msg["uuid"])])   # its echo was on the way
    await _settle(b.sdk)
    await asyncio.sleep(0.05)
    (r,) = await _rows(b)
    assert r["sent"] == 1 and r["metadata"]["steered"] == "during"
    b.close()


@pytest.mark.parametrize("answer", [RuntimeError("Control request timeout"), None])
@pytest.mark.asyncio
async def test_no_answer_from_the_process_changes_nothing(answer):
    b = await _steered(f"s-cancel-noanswer-{answer is None}", answer)
    assert await b.router.cancel_message(b.sid, b.cid) == "failed"
    (r,) = await _rows(b)
    assert r["metadata"]["steer"] == "inflight" and len(b.unit._steer_rows) == 1
    assert _unread_steer(b.reader) is not None
    b.close()


@pytest.mark.asyncio
async def test_an_answer_after_the_wait_still_settles_the_message(monkeypatch):
    """The CLI took it back late: left alone, the message would wait for a read that never
    comes, and the reader would take the next round for it (shown read, never sent)."""
    monkeypatch.setattr(SessionRouter, "_CANCEL_STEER_WAIT_S", 0.05)
    late = asyncio.Event()
    b = await _steered("s-cancel-late", {"cancelled": True}, late.wait)
    assert await b.router.cancel_message(b.sid, b.cid) == "failed"
    assert len(b.unit._steer_rows) == 1
    assert await b.router.cancel_message(b.sid, b.cid) == "failed"      # waits on the same request
    assert len(b.sdk._query.asked) == 1
    told: list[str] = []
    monkeypatch.setattr(b.router, "publish_queue", told.append)
    late.set()
    await asyncio.sleep(0.05)
    assert told == [b.sid]                                             # nobody waits: the tabs learn it here
    assert b.unit._steer_rows == {} and _unread_steer(b.reader) is None and await _rows(b) == []
    assert SessionRouter._STEER_CANCELS == {}
    b.close()


@pytest.mark.asyncio
async def test_read_and_gone_are_not_the_same_answer():
    b = await _steered("s-cancel-gone", {"cancelled": True})
    (msg,) = b.sdk.written
    b.sdk.feed([_tool_result("t1"), _echo(msg["uuid"])])
    await _settle(b.sdk)
    await asyncio.sleep(0.05)
    assert await b.router.cancel_message(b.sid, b.cid) == "claimed"     # read: its row is history
    assert await b.router.cancel_message(b.sid, "never-sent") == "missing"
    b.close()


@pytest.mark.parametrize("answer", [RuntimeError("the process exited"), {"cancelled": False}])
@pytest.mark.asyncio
async def test_a_steer_that_went_back_to_the_queue_meanwhile_is_cancelled_there(answer):
    """A Stop or a dead process while the CLI is asked: the row is a queued message now."""
    async def _dies():
        b.reader.close()
        await asyncio.sleep(0.05)
        assert [p["client_id"] for p in await session_pending.list_pending(b.sid)] == [b.cid]
    b = await _steered(f"s-cancel-requeued-{type(answer).__name__}", answer, _dies)
    assert await b.router.cancel_message(b.sid, b.cid) == "cancelled"
    assert await _rows(b) == []


@pytest.mark.asyncio
async def test_a_row_that_cannot_be_deleted_goes_back_to_the_queue_not_lost(monkeypatch):
    b = await _steered("s-cancel-dbfail", {"cancelled": True})

    async def _boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(session_pending, "cancel_unclaimed", _boom)
    assert await b.router.cancel_message(b.sid, b.cid) == "failed"
    assert [p["client_id"] for p in await session_pending.list_pending(b.sid)] == [b.cid]
    b.close()


@pytest.mark.asyncio
async def test_only_a_message_the_cli_gave_up_is_deleted_while_in_flight():
    b = await _steered("s-cancel-row")
    assert await session_pending.cancel_unclaimed(b.sid, b.cid) == "claimed"
    assert len(await _rows(b)) == 1
    assert await session_pending.cancel_unclaimed(b.sid, b.cid, taken_back=True) == "cancelled"
    b.close()


# ── the route ────────────────────────────────────────────────────────────────

@pytest.fixture
def route(monkeypatch):
    from core import session_state
    from routers import chat
    published: list[str] = []
    monkeypatch.setattr(session_state, "publish", lambda router, sid: published.append(sid))

    async def call(b, cid=None):
        monkeypatch.setattr(chat, "_get_router", lambda: b.router)
        return await chat.cancel_pending_message(b.sid, cid or b.cid)
    call.published = published
    return call


@pytest.mark.asyncio
async def test_the_reply_gives_the_whole_text_back_and_says_files_were_attached(route):
    text = "long " * 100
    b = await _steered("s-cancel-route", {"cancelled": True}, text=None,
                       content=[{"type": "text", "text": text},
                                {"type": "text", "text": "--- File: a.txt ---\nx\n--- End: a.txt ---"}])
    route.published.clear()
    assert await route(b) == {"status": "cancelled", "clientId": b.cid, "text": text, "blocks": 2}
    assert set(route.published) == {b.sid}
    b.close()


@pytest.mark.parametrize("answer,status", [({"cancelled": False}, 409), (RuntimeError("timeout"), 503)])
@pytest.mark.asyncio
async def test_a_message_not_taken_back_is_an_error_with_its_own_status(route, answer, status):
    b = await _steered(f"s-cancel-route-{status}", answer)
    route.published.clear()
    with pytest.raises(HTTPException) as e:
        await route(b)
    assert e.value.status_code == status and route.published == []
    b.close()


@pytest.mark.asyncio
async def test_a_queued_message_is_still_cancelled_without_asking_the_process(route):
    b = _Busy("s-cancel-queued")
    await b.open_turn()
    b.sdk._query = _Query({"cancelled": True})
    assert (await b.send(steer=False, text="later"))[0]["queued"] is True
    assert await route(b) == {"status": "cancelled", "clientId": b.cid, "text": "later", "blocks": 1}
    assert b.sdk._query.asked == [] and await _rows(b) == []
    with pytest.raises(HTTPException) as e:
        await route(b)
    assert e.value.status_code == 410
    b.close()


def test_the_sdk_still_has_the_control_request_the_cancel_uses():
    """A private name of the SDK: an upgrade that moves it fails here, not in the chat."""
    import inspect

    from claude_agent_sdk import ClaudeSDKClient
    from claude_agent_sdk._internal.query import Query
    assert list(inspect.signature(Query._send_control_request).parameters)[1:] == ["request", "timeout"]
    assert "_query" in vars(ClaudeSDKClient())
