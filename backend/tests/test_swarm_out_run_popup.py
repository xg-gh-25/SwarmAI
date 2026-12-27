"""What the run's pop-up reads and what looking at it records (design
docs/design/2026-12-27-hive-run-popup.md §3.2-§3.4, invariant I4).

Each test answers one question:
- does ``GET /runs/{id}/owner`` answer the exact shape of §3.2, from the snapshot and one
  query that reads no further than the session's last text, and null when no session
  answers for the run or it is gone; is a table that cannot be read an error, not "none"?
- is ``said`` only ever the last text of the session's own replies: never its thinking, a
  tool's input or output, a sub-agent's or the person's words?
- does the person taking a change back to look at it leave no decision, now and in records
  kept before, while their landing, and an agent's review, still count?
- does the result list the protected files of the repositories taken back, and only those?
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import config
from core import (hive_return, session_registry, swarm_hub, swarm_out, swarm_out_owner,
                  swarm_out_record as rc, swarm_out_results, swarm_out_settle as st, swarm_run)
from core.caller_identity import PERSON, Caller
from core.session_unit import SessionState
from routers import swarm_out as route

DID, SID, HUB = "so_aaaaaaaaaaaa", "s-owner001", "s-hub00001"
KEYS = {"session_id", "title", "hub", "busy", "waiting_input", "said", "said_at", "handed_over"}


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(config, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path / "state")
    runs = [{"dispatch_id": DID, "dispatched_from": SID, "project_agent": {"returns": "commits"}}]
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": runs})

    def never(*a, **k):
        raise AssertionError("the owner answer reads no dispatch log and asks no Hive")
    monkeypatch.setattr(swarm_out, "_read_log", never)
    monkeypatch.setattr(swarm_out, "refresh_runs", never)
    db = sqlite3.connect(tmp_path / "data.db")
    db.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, user_id TEXT);"
        "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, created_at TEXT);"
        "CREATE INDEX idx_messages_session_created ON messages(session_id, created_at);"
        "CREATE INDEX idx_messages_role_session ON messages(role, session_id);")
    db.execute("INSERT INTO sessions VALUES (?, 'Fix the parser', NULL)", (SID,))
    db.commit()
    units: dict = {}
    busy: set = set()
    monkeypatch.setattr(session_registry, "session_router",
                        SimpleNamespace(is_busy=lambda s: s in busy, get_unit=units.get))
    clock = [datetime(2026, 12, 27, 4, 58, 57)]

    def say(*blocks, role="assistant", sid=SID):
        db.execute("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                   (sid, role, blocks[0] if isinstance(blocks[0], str) else json.dumps(list(blocks)),
                    clock[0].isoformat()))
        db.commit()
        clock[0] = clock[0].replace(minute=clock[0].minute + 1 if clock[0].minute < 59 else 0,
                                    hour=clock[0].hour + (clock[0].minute == 59))
    yield SimpleNamespace(db=db, say=say, units=units, busy=busy, runs=runs, dir=tmp_path)
    db.close()


def _text(t, **kw):
    return {"type": "text", "text": t, **kw}


def _owner():
    return asyncio.run(route.run_owner(DID))["owner"]


# ── §3.2 ─────────────────────────────────────────────────────────────────────

def test_the_owner_has_the_agreed_shape(host):
    at = datetime(2026, 12, 27, 4, 58, 57).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    host.say(_text("\n  The last tests passed.  \nMore below."))
    out = _owner()
    assert set(out) == KEYS
    assert out == {"session_id": SID, "title": "Fix the parser", "hub": False, "busy": False,
                   "waiting_input": False, "said": "The last tests passed.", "said_at": at, "handed_over": None}


def test_busy_waiting_and_hub(host):
    assert (_owner()["busy"], _owner()["waiting_input"]) == (False, False)
    host.busy.add(SID)
    assert (_owner()["busy"], _owner()["waiting_input"]) == (True, False)
    host.units[SID] = SimpleNamespace(state=SessionState.WAITING_INPUT, has_background_work=False)
    assert (_owner()["busy"], _owner()["waiting_input"]) == (True, True)
    host.busy.clear()
    host.units[SID] = SimpleNamespace(state=SessionState.IDLE, has_background_work=True)
    assert (_owner()["busy"], _owner()["waiting_input"]) == (True, False)
    # the Swarm Out session: the tab's, else the one started and not shown yet
    swarm_hub._save(swarm_hub._record(SID, False))
    assert _owner()["hub"] is True
    (host.dir / "open_tabs.json").write_text(json.dumps(
        {"tabs": [{"id": swarm_hub.SWARM_OUT_TAB_ID, "sessionId": HUB}]}))
    assert _owner()["hub"] is False


def test_a_moved_run_says_when_and_from_whom(host):
    host.db.execute("INSERT INTO sessions VALUES (?, '', NULL)", (HUB,))
    host.db.commit()
    swarm_run.set_owner(DID, HUB, SID, "product", "2026-12-27T05:00:00Z")
    out = _owner()
    assert (out["session_id"], out["title"]) == (HUB, None)
    assert out["handed_over"] == {"at": "2026-12-27T05:00:00Z", "from_session": SID}
    swarm_run.set_owner(DID, SID, HUB, "agent", "2026-12-27T06:00:00Z")
    assert _owner()["handed_over"] is None


def test_no_owner_is_null_and_an_unreadable_table_is_not(host, monkeypatch):
    from fastapi import HTTPException
    host.runs[0]["dispatched_from"] = None
    assert _owner() is None
    host.runs[0]["dispatched_from"] = "s-gone00001"
    assert _owner() is None
    host.runs.clear()
    assert _owner() is None
    host.runs.append({"dispatch_id": DID, "dispatched_from": SID})
    host.db.execute("ALTER TABLE messages RENAME TO elsewhere")
    host.db.commit()
    with pytest.raises(HTTPException) as e:
        _owner()
    assert e.value.status_code == 503
    with pytest.raises(HTTPException) as e:
        asyncio.run(route.run_owner("../x"))
    assert e.value.status_code == 400
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    with pytest.raises(HTTPException) as e:
        _owner()
    assert e.value.status_code == 403


def test_said_is_the_sessions_last_text_and_nothing_else(host):
    assert _owner()["said"] is None and _owner()["said_at"] is None
    host.say(_text("older"))
    host.say({"type": "thinking", "thinking": "SECRET thought"}, _text("first"), _text("I land it now."),
             {"type": "tool_use", "name": "Bash", "input": {"command": "SECRET", "type": "text", "text": "SECRET"}},
             {"type": "note", "text": "SECRET of a block that is no text"})
    host.say({"type": "tool_result", "tool_use_id": "t", "outcome": "SECRET", "content": [_text("SECRET")]})
    host.say({"type": "thinking", "thinking": "SECRET"})
    host.say(_text("SECRET of a sub-agent", parent_tool_use_id="t"))
    host.say(_text("SECRET of the person"), role="user")
    host.say(_text("SECRET of another session"), sid="s-other0001")
    host.say("not json")
    assert _owner()["said"] == "I land it now."
    host.say(_text("x" * 500))
    assert _owner()["said"] == "x" * swarm_out_owner.MAX_SAID_CHARS
    host.say(_text("  \n "))
    assert _owner()["said"].startswith("xxx")


def test_the_owner_query_is_bounded(host):
    host.say(_text("long ago"))
    for _ in range(swarm_out_owner.SAID_ROWS):
        host.say({"type": "tool_use", "name": "Bash", "input": {}})
    assert _owner()["said"] is None                      # not looked for any further
    plan = " ".join(str(r) for r in host.db.execute(
        "EXPLAIN QUERY PLAN SELECT s.title, m.content, m.created_at FROM sessions s "
        "LEFT JOIN messages m ON m.session_id = s.id AND +m.role = 'assistant' "
        "WHERE s.id = ? ORDER BY m.created_at DESC, m.rowid DESC LIMIT 60", (SID,)))
    assert "idx_messages_session_created" in plan and "TEMP B-TREE" not in plan, plan


# ── §3.3 ─────────────────────────────────────────────────────────────────────

def _prepare(monkeypatch, caller):
    async def allowed(*a, **k):
        return None

    async def prepare(did, url):
        return {"status": "prepared"}
    monkeypatch.setattr(route, "_allowed", allowed)
    monkeypatch.setattr(hive_return, "prepare", prepare)
    monkeypatch.setattr(swarm_out, "_refresh_soon", lambda: None)
    return asyncio.run(route.return_prepare(DID, route.ReturnBody(url="u", why="w"),
                                            SimpleNamespace(state=SimpleNamespace(caller=caller))))


def test_the_person_looking_at_the_change_decides_nothing(host, monkeypatch):
    monkeypatch.setattr(rc, "observed", lambda d: {})
    assert _prepare(monkeypatch, PERSON) == {"status": "prepared"}
    assert not st.load(DID).get("commands")
    _prepare(monkeypatch, Caller("agent", SID))
    (e,) = rc.entries(st.load(DID))
    assert (e["by"], e["decision"]) == ("agent", "review")


def _funnel(rec, code="ready"):
    row = {"dispatch_id": DID, "project_agent": {"returns": "commits"}, "result": {"ended_at": "x"}}
    return {g["key"]: g for g in rc.funnel(row, rec, {"code": code, "stage": "awaiting"})["gates"]}


@pytest.mark.parametrize("old", [{"decision": "review", "command": "return_prepare"}, {"command": "return_prepare"}])
def test_a_look_recorded_before_is_no_decision_either(host, old):
    rec = {"commands": [{"by": "agent", "decision": "dispatch", "at": "1"}, {"by": "person", "at": "2", **old}]}
    kept = json.dumps(rec)
    assert [e["decision"] for e in rc.entries(rec)] == ["dispatch"]
    assert rc.person_decisions(rec, True) == 0
    assert _funnel(rec)["review"]["state"] == "now" and "land" not in _funnel(rec)
    # the person's stop is still their latest decision after they looked at the change
    stopped = {"commands": [{"by": "person", "decision": "stop", "at": "1"}, {"by": "person", "at": "2", **old}]}
    assert rc.person_handled(stopped) == "1"
    # landing it is one: counted, and it is what makes the review done
    rec["commands"].append({"by": "person", "decision": "land", "at": "3"})
    assert rc.person_decisions(rec, True) == 1
    gates = _funnel(rec, "landed")
    assert (gates["review"]["state"], gates["review"]["by"], gates["land"]["by"]) == ("done", "person", "person")
    rec["commands"].pop()
    assert json.dumps(rec) == kept                       # the record itself is not rewritten


def test_an_agents_review_still_counts(host):
    rec = {"commands": [{"by": "agent", "decision": "review", "at": "2"}]}
    assert _funnel(rec)["review"] == {"key": "review", "state": "done", "by": "agent", "at": "2", "ref": None}


# ── §3.4 ─────────────────────────────────────────────────────────────────────

def test_the_result_lists_the_protected_files_of_what_was_taken_back(host, monkeypatch):
    monkeypatch.setattr(swarm_out, "_log_row_of", lambda d: {"dispatch_id": d})
    monkeypatch.setattr(swarm_out_results, "load", lambda d: {"result": {"work": {"repos": [{"url": "a"}, {"url": "b"}]}}})

    async def never(*a, **k):
        raise AssertionError("nothing is taken back for it")
    monkeypatch.setattr(hive_return, "prepare", never)
    assert asyncio.run(swarm_out.run_result(DID))["reviews"] == []
    state = {"url": "a", "key": "0123456789abcdef", "tip": "f" * 40, "status": "prepared", "repo": "/r",
             "protected_files": ["AGENTS.md"], "files": [{"path": "AGENTS.md"}]}
    hive_return._save(DID, state["key"], state)
    want = {"url": "a", "key": state["key"], "tip": "f" * 40, "protected_files": ["AGENTS.md"], "status": "prepared"}
    assert asyncio.run(route.run_result(DID))["reviews"] == [want]
    hive_return._save(DID, state["key"], {**state, "status": "landed"})
    assert asyncio.run(route.run_result(DID))["reviews"] == [{**want, "status": "landed"}]
    assert hive_return.reviews("../x") == []
