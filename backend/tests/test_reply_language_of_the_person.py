"""The reply language of a turn whose text does not show the person's (R19).

SwarmAI starts turns by itself in a session the person works in (a Swarm Out wake, a
background notification), in English: the reply still follows the person's own last message
that shows a language. So does a message too short to tell, and a link's English words never
decide a short Chinese message. Methodology: the real hooks over a temporary chat store,
rows stored the way the router stores them (the ledger record; a wake's own mark)."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from core import swarm_out_wake
from core.injected_blocks import DISPATCH_DIGEST_HEADER, SYSTEM_NOTIFICATION_MARKER
from core.runtime_hooks import create_enforcement_injector, create_reply_language_check

ZH = "帮我看看这个钩子为什么没有生效，然后修一下"
EN = "Please look at why this hook does not fire and fix it"
ANSWER = ("Done. I reviewed the run, landed it on main and accepted it. The affected tests are "
          "green and nothing else is waiting on this session right now.")
WAKE = f"{DISPATCH_DIGEST_HEADER}\n- so_1 \"W1\": stopped · idle\n\n{swarm_out_wake.WAKE_TEXT}"
NOTICE = (f"{SYSTEM_NOTIFICATION_MARKER}\nThis is an automated background-task event.\n\n"
          "<task-notification>\n<summary>Monitor ended</summary>\n</task-notification>")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    db = sqlite3.connect(tmp_path / "data.db", isolation_level=None)
    db.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
               "metadata TEXT, created_at TEXT)")
    db.execute("CREATE TABLE session_inputs (event_id TEXT PRIMARY KEY, session_id TEXT, kind TEXT, trust TEXT, "
               "content_hash TEXT, ref TEXT, root_id TEXT, created_at TEXT)")
    yield db
    db.close()


def _row(db, n: int, text: str, sid: str = "s1", mark: str | None = None):
    db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?)",
               (f"{sid}-{n}", sid, "user", json.dumps([{"type": "text", "text": text}]),
                json.dumps({"origin": mark}) if mark else None, f"2026-12-25T10:{n:02d}:00"))


def _turn(prompt: str, sid: str = "s1", **ctx) -> tuple[str, dict]:
    context = {"sdk_session_id": sid, **ctx}
    out = asyncio.run(create_enforcement_injector(context)({"prompt": prompt}, None, None))
    reminder = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
    held = asyncio.run(create_reply_language_check(context)(
        {"hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": ANSWER}, None, None))
    return reminder, held


@pytest.mark.parametrize("prompt", [WAKE, NOTICE, "ok", "https://code.example.com/reviews/CR-1/revisions/2#/details",
                                    "merge failed https://code.example.com/reviews/CR-1"],
                         ids=["a wake", "a background notification", "too short to tell", "a bare link", "command words"])
def test_a_turn_that_shows_no_language_of_the_persons_follows_their_last_message(store, prompt):
    _row(store, 1, EN)
    _row(store, 2, ZH)
    _row(store, 3, swarm_out_wake.WAKE_TEXT, mark="wake")      # an earlier wake, in English
    _row(store, 4, "continue")
    reminder, held = _turn(prompt)
    assert "中文" in reminder
    assert held["decision"] == "block" and "中文" in held["reason"]


def test_a_wake_in_an_english_conversation_stays_english(store):
    _row(store, 1, ZH)
    _row(store, 2, EN)
    reminder, held = _turn(WAKE)
    assert "same language as the user's messages" in reminder and held == {}


def test_the_persons_own_message_decides_when_it_shows_a_language(store):
    _row(store, 1, ZH)
    reminder, held = _turn(EN)
    assert "中文" not in reminder and held == {}


@pytest.mark.parametrize("prompt", [
    "解决 comments https://code.example.com/reviews/CR-335102888/revisions/2#/comments",
    "https://code.example.com/foo/bar，帮我看一下这个 PR review",        # nothing between link and Chinese
    "https://code.example.com/foo/bar这个链接打不开，帮我看看"])
def test_the_words_of_a_link_do_not_make_a_chinese_message_english(store, prompt):
    _row(store, 1, EN)
    assert "中文" in _turn(prompt)[0]


def test_a_message_nobody_typed_decides_nothing_whatever_its_words(store):
    """The router says whose turn it is: a continuation after a restart, or another agent's
    message, opens like nothing the readers know."""
    _row(store, 1, ZH)
    assert "中文" in _turn("[SwarmAI restarted] Continue that work and check what was done", _turn_typed=False)[0]
    assert "中文" not in _turn("Please continue that work and check what was done", _turn_typed=True)[0]


def test_a_few_english_words_are_english_when_nothing_else_was_said(store):
    _row(store, 1, "continue")
    assert "same language" in _turn("fix it now")[0] and "中文" not in _turn(WAKE)[0]


def test_only_this_sessions_messages_are_read(store):
    _row(store, 1, ZH, sid="other")
    reminder, held = _turn(WAKE)
    assert "中文" not in reminder and held == {}
    assert "中文" not in _turn(WAKE, sid="other", _unbound=True)[0]     # no session of the app's


def test_a_store_that_cannot_be_read_leaves_the_messages_own_language(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    assert "same language" in _turn(WAKE)[0]                            # no store
    (tmp_path / "data.db").write_bytes(b"not a database, not a database")
    assert "same language" in _turn(WAKE)[0]
    assert _turn("ok")[0] == ""
