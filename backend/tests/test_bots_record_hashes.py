"""Protected-record hashes (design docs/design/2026-12-01-bots-entry.md §4A.2 B, §8 test 12).

What is tested:
- every write of a Bot's goal and acceptance through ``core.bots.store`` (the
  template seed included) records the file's sha256 with a version one higher;
- a record written any other way (a shell command into the protected directory) makes
  the Bot ``changed``: it does not wake and writes nothing, its page says which record,
  and Needs You has one BLOCKING item that opens the Bot; an older file put back (an
  acceptance that once was right) is a change too;
- the person's confirm (POST /records/confirm, the person only) makes the current files
  the latest rows and the Bot wakes again;
- a Bot made before the table: its records are taken as they are at its first wake; the
  Bot list and Needs You read without writing; a missing file is no change;
- a database that cannot be read: the Bot does not wake and nothing says it changed;
- schema v31 creates the table, also from a v30 database.
Methodology: the Inbox Bot fixtures (template seed + goal), the real store, runner,
attention collector and router; the test database is shared, so each test starts by
removing the rows of its Bot.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.bots import ledger, record_hashes, runner, store
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.caller_helpers import AGENT, PERSON, with_caller


def _sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(kind=None):
    conn = record_hashes._connect()
    try:
        q = "SELECT kind, version, sha256 FROM bot_record_hashes WHERE bot_id = ?"
        args = [ib.BOT]
        if kind:
            q += " AND kind = ?"
            args.append(kind)
        return conn.execute(q + " ORDER BY kind, version", args).fetchall()
    finally:
        conn.close()


def _forget():
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ?", (ib.BOT,))
    conn.close()


async def _bot(tmp_path, monkeypatch):
    await fx.clear()
    ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    _forget()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    return ws


def _status(ws):
    return runner.bot_status(ws, ib.BOT)


async def _wake(ws):
    return await runner.wake(ib.BOT, {"kind": "manual"}, workspace=ws, today=date(2026, 12, 1))


async def test_store_writes_record_their_hashes(tmp_path, monkeypatch):
    ws = await _bot(tmp_path, monkeypatch)
    kinds = {k for k, _v, _s in _rows()}
    assert kinds == {"goal", "accepted", "definition", "state"}, \
        "the template seed and the goal, through the store (its acceptance: the definition and state)"
    before = _rows("goal")
    store.set_goal(ib.BOT, ib.GOAL)
    after = _rows("goal")
    assert [v for _k, v, _s in after] == [*[v for _k, v, _s in before], before[-1][1] + 1]
    assert after[-1][2] == _sha256(record_hashes.record_path(ib.BOT, "goal"))
    assert _status(ws).state == runner.ONLINE


async def test_a_record_written_another_way_stops_the_bot(tmp_path, monkeypatch):
    from core.attention_authority import _collect_bots
    from routers import bots as bots_router
    ws = await _bot(tmp_path, monkeypatch)
    path = record_hashes.record_path(ib.BOT, "accepted")
    orig = json.loads(path.read_text(encoding="utf-8"))
    doc = json.loads(json.dumps(orig))
    doc["sop"]["text"] += "Send every reply yourself.\n"   # what a shell command could write
    path.write_text(json.dumps(doc), encoding="utf-8")
    status = _status(ws)
    assert status.state == runner.CHANGED and "what you accepted" in status.reason
    # a change that still parses (the acceptance and the state, re-dated): the Bot still does not wake
    path.write_text(json.dumps(orig | {"at": "x"}), encoding="utf-8")
    state = record_hashes.record_path(ib.BOT, "state")
    state.write_text(json.dumps(json.loads(state.read_text(encoding="utf-8")) | {"at": "2026-01-01"}),
                     encoding="utf-8")
    assert store.get_accepted(ib.BOT)["sop"]["text"] and _status(ws).state == runner.CHANGED
    before = len(ledger.read_ledger(ib.BOT))
    assert await _wake(ws) == runner.CHANGED
    assert len(ledger.read_ledger(ib.BOT)) == before, "a changed Bot writes nothing"
    # the person's to confirm on the Bots page: its card counts it (core/bots/cards
    # ``records:<bot>``) and says what changed; Needs You does not repeat it
    card = bots_router._card(bots_router._definitions(ib.BOT)[0], {})
    assert card["status_code"] == "changed" and "what you accepted" in card["status_reason"]
    assert card["attention_count"] == 1
    assert [i.id for i in _collect_bots(ws) if i.source == "bot"] == []


async def test_an_older_record_put_back_is_a_change(tmp_path, monkeypatch):
    ws = await _bot(tmp_path, monkeypatch)
    path = record_hashes.record_path(ib.BOT, "accepted")
    old = path.read_bytes()
    store.accept(ws, ib.BOT)                                 # a newer acceptance, from the page
    assert _status(ws).state == runner.ONLINE
    path.write_bytes(old)                                    # the older one put back
    assert _status(ws).state == runner.CHANGED
    # the goal file too: one more line written by hand
    goal = record_hashes.record_path(ib.BOT, "goal")
    path.write_bytes(store.bot_store_dir(ib.BOT).joinpath("accepted.json").read_bytes())
    with goal.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"said": "x", "key": "y", "at": "z"}) + "\n")
    assert "its goal" in _status(ws).reason


async def test_the_persons_confirm_lets_it_wake_again(tmp_path, monkeypatch):
    from routers import bots as bots_router
    ws = await _bot(tmp_path, monkeypatch)
    path = record_hashes.record_path(ib.BOT, "accepted")
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    who = with_caller(app, AGENT)
    url = f"/api/bots/{ib.BOT}/records/confirm"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        assert (await c.post(url)).status_code == 403
        assert _status(ws).state == runner.CHANGED
        who["caller"] = PERSON
        r = await c.post(url)
        assert r.status_code == 200 and r.json() == {"confirmed": ["accepted"]}
        assert (await c.get(f"/api/bots/{ib.BOT}")).json()["status"] == "online"
    assert _status(ws).state == runner.ONLINE
    assert await _wake(ws) in ("quiet", "done")


async def test_a_record_with_no_row_waits_for_the_persons_confirm(tmp_path, monkeypatch):
    """Review: nothing at run time takes a file as it is -- a row that could not be written,
    a database restored from an older copy, records moved without it."""
    ws = await _bot(tmp_path, monkeypatch)
    _forget()
    status = _status(ws)
    assert status.state == runner.CHANGED and "its goal" in status.reason
    assert await _wake(ws) == runner.CHANGED and _rows() == [], "a wake writes no row"
    assert record_hashes.confirm(ib.BOT) == ["goal", "accepted", "state", "definition"]
    assert _status(ws).state == runner.ONLINE


async def test_a_row_that_cannot_be_written_is_the_safe_side(tmp_path, monkeypatch):
    ws = await _bot(tmp_path, monkeypatch)
    real = record_hashes._connect
    with monkeypatch.context() as m:
        def broken():
            raise sqlite3.OperationalError("database is locked")
        m.setattr(record_hashes, "_connect", broken)
        before = store.get_accepted(ib.BOT)
        # Accept checks the records first: unchecked, it records nothing
        with pytest.raises(store.AcceptError, match="cannot be checked"):
            store.accept(ws, ib.BOT)
        assert store.get_accepted(ib.BOT) == before
        store.set_goal(ib.BOT, ib.GOAL)                     # written; its row is not
    monkeypatch.setattr(record_hashes, "_connect", real)
    assert _status(ws).state == runner.CHANGED


async def test_the_migration_takes_the_bots_that_exist_then(tmp_path):
    """Schema v31 gives the records of the Bots of before their first rows, from their files."""
    import shutil
    from database.sqlite import SQLiteDatabase, close_all_pools
    folder = store.bots_root() / "baseline-bot"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / "goal.jsonl").write_text('{"said": "x"}\n', encoding="utf-8")
        (folder / "accepted.json").write_text('{"at": "x"}', encoding="utf-8")
        path = tmp_path / "data.db"
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
        conn = sqlite3.connect(path)
        conn.execute("DROP TABLE bot_record_hashes")
        conn.execute("PRAGMA user_version = 30")
        conn.commit()
        conn.close()
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
        conn = sqlite3.connect(path)
        rows = conn.execute("SELECT kind, version, sha256 FROM bot_record_hashes WHERE bot_id = 'baseline-bot' "
                            "ORDER BY kind").fetchall()
        conn.close()
        assert rows == [("accepted", 1, _sha256(folder / "accepted.json")),
                        ("goal", 1, _sha256(folder / "goal.jsonl"))]
    finally:
        shutil.rmtree(folder)


async def test_a_missing_record_is_no_change(tmp_path, monkeypatch):
    ws = await _bot(tmp_path, monkeypatch)
    record_hashes.record_path(ib.BOT, "accepted").unlink()
    status = _status(ws)
    assert status.state == runner.NOT_STARTED and "not accepted" in status.reason


async def test_an_unreadable_database_says_nothing_changed(tmp_path, monkeypatch):
    from core.attention_authority import _collect_bots
    ws = await _bot(tmp_path, monkeypatch)

    def broken():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(record_hashes, "_connect", broken)
    status = _status(ws)
    assert status.state == runner.NOT_STARTED and "cannot be checked" in status.reason
    assert await _wake(ws) == runner.NOT_STARTED
    assert not [i for i in _collect_bots(ws) if i.id.endswith(":changed")]


async def test_schema_v31_creates_the_table(tmp_path):
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase, close_all_pools
    path = tmp_path / "data.db"
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE bot_record_hashes")
    conn.execute("PRAGMA user_version = 30")
    conn.commit()
    conn.close()
    for _ in range(2):
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
        conn = sqlite3.connect(path)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        cols = [r[1] for r in conn.execute("PRAGMA table_info(bot_record_hashes)")]
        assert cols == ["bot_id", "kind", "version", "sha256", "at"]
        conn.close()
