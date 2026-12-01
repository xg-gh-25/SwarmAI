"""A Bot made in chat (design docs/design/2026-12-01-bots-entry.md §4A; §8 tests 11, 14, 17).

What is tested:
- POST /api/bots/{id}/draft (the skill ``s_bot-builder``, with its chat session's caller
  key) writes draft.json for the Bot it wrote in the workspace: the owner session is the
  caller's own (never the body's), the goal's message is found among what the person
  wrote in that chat, even when it is the first message and not the latest; the person,
  a job and a channel peer's session are refused; the Bot is a draft and not started;
- nothing is written when the definition names an unknown input, the policy an unknown
  action or an automatic send_reply, the goal is not whole sentences of the person's
  message (or only of a message the product wrote), or the id has records already;
  only the chat that made a draft revises it (not another chat, not over a template's or
  an unreadable draft.json), and draft.json is never written through a folder link;
- enabling with the goal from the chat sets it from that message (source "session", its
  event); refused when draft.json was changed to name another session's message, or the
  form's goal is not the draft's; the person can always type the goal instead.
Methodology: a session ledger (session_inputs + messages) in a tmp SQLite file
monkeypatched into core.session_inputs; the real drafts, store, record hashes, runner and
router on a bare FastAPI app with a fixed caller.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core import session_inputs
from core.bots import drafts, record_hashes, runner, store
from core.caller_identity import Caller
from tests import inbox_bot_fixtures as ib
from tests.caller_helpers import AGENT, JOB, PERSON, with_caller

BOT = "meeting-prep"
SESSION = AGENT.id
YAML = ("name: Meeting prep\nkeeps: you walk into every meeting prepared\ninputs: [calendar]\n"
        "triggers:\n  - timer: \"07:45\"\nruntime:\n  home: local\nreport: weekly\n")
SOP = "# Meeting prep\n\nBefore each meeting, list what you need to know.\n"
POLICY = {"read": {"brains": [], "personal": []}, "act": {"create_todo": "auto", "send_reply": "person"},
          "escalate": ["only-person-can-decide", "policy-change-request"]}
GOAL = "I walk into every meeting knowing what it is for."
FIRST = f"Help me build a Bot. {GOAL} It should be ready half an hour before."


class Ledger:
    """A session ledger: each ``say`` is one message row and its ``session_inputs`` event."""

    def __init__(self, path):
        self.path = path
        self.n = 0
        self.t0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE session_inputs (event_id TEXT PRIMARY KEY, session_id TEXT, "
                         "kind TEXT, trust TEXT, content_hash TEXT, ref TEXT, root_id TEXT, created_at TEXT)")
            conn.execute("CREATE TABLE messages (id TEXT, session_id TEXT, content TEXT)")

    def say(self, text: str, *, session: str = SESSION, kind: str = "user_message") -> str:
        self.n += 1
        event, msg = f"ev{self.n}", f"m{self.n}"
        at = (self.t0 + timedelta(minutes=self.n)).isoformat()
        digest = hashlib.sha256(text.encode()).hexdigest()
        with sqlite3.connect(self.path) as conn:
            conn.execute("INSERT INTO messages VALUES (?,?,?)",
                         (msg, session, json.dumps([{"type": "text", "text": text}])))
            conn.execute("INSERT INTO session_inputs VALUES (?,?,?,?,?,?,?,?)",
                         (event, session, kind, "user" if kind == "user_message" else "external",
                          digest, msg, None, at))
        return event


def _forget():
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ?", (BOT,))
    conn.close()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    shutil.rmtree(store.bot_store_dir(BOT), ignore_errors=True)
    _forget()
    w = ib.make_workspace(tmp_path, monkeypatch)
    folder = w / "Bots" / BOT
    folder.mkdir(parents=True)
    (folder / "bot.yaml").write_text(YAML, encoding="utf-8")
    (folder / "SOP.md").write_text(SOP, encoding="utf-8")
    return w


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "ledger.db"
    led = Ledger(path)
    monkeypatch.setattr(session_inputs, "_db_path", lambda: path)
    return led


def _app(caller=AGENT):
    from routers import bots as bots_router
    app = FastAPI()
    app.include_router(bots_router.router)
    holder = with_caller(app, caller)
    return app, holder


def _client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1")


def _draft_file(ws):
    return ws / "Bots" / BOT / drafts.DRAFT_FILE


async def test_the_skill_makes_a_draft_for_its_own_chat(ws, ledger):
    """§8 11: the owner session is the caller's, the goal's message is the first one (not
    the latest), and the draft is not started."""
    first = ledger.say(FIRST)
    ledger.say("Calendar only, and ask me before anything.")
    ledger.say(GOAL, session="sess-other")               # the same words in another chat
    app, _ = _app()
    async with _client(app) as c:
        r = await c.post(f"/api/bots/{BOT}/draft",
                         json={"goal_said": GOAL, "proposed_policy": POLICY,
                               "owner_session": "sess-other", "goal_event": "ev3"})
    assert r.status_code == 200, r.text
    assert r.json() == {"draft": BOT, "goal_event": first}
    doc = json.loads(_draft_file(ws).read_text(encoding="utf-8"))
    assert doc["made_by"] == "s_bot-builder" and doc["owner_session"] == SESSION
    assert doc["goal_event"] == first and doc["goal_said"] == GOAL
    assert drafts.read_draft(ws, BOT)[1] == []
    assert drafts.is_draft(ws, BOT)
    assert drafts.draft_view(ws, BOT)["goal_check"] == {"ok": True, "reason": None}
    assert runner.bot_status(ws, BOT) == runner.Status(runner.NOT_STARTED, runner.DRAFT_REASON, code="draft")
    assert await runner.wake(BOT, {"kind": "manual"}, workspace=ws) == runner.NOT_STARTED
    assert not store.bot_store_dir(BOT).exists()


@pytest.mark.parametrize("caller", [PERSON, JOB, Caller("agent", "sess-peer", restricted=True)])
async def test_only_an_owner_chat_session_makes_a_draft(ws, ledger, caller):
    ledger.say(FIRST, session=caller.id or SESSION)
    app, _ = _app(caller)
    async with _client(app) as c:
        r = await c.post(f"/api/bots/{BOT}/draft", json={"goal_said": GOAL, "proposed_policy": POLICY})
    assert r.status_code == 403
    assert not _draft_file(ws).exists()


@pytest.mark.parametrize("change, why", [
    (lambda ws: (ws / "Bots" / BOT / "bot.yaml").write_text(YAML.replace("[calendar]", "[ci]"), encoding="utf-8"),
     "unknown input 'ci'"),
    (lambda ws: (ws / "Bots" / BOT / "SOP.md").write_text("  \n", encoding="utf-8"), "SOP.md"),
])
async def test_an_unknown_part_writes_no_draft(ws, ledger, change, why):
    """§8 17: a definition the product cannot run is refused with what is missing."""
    ledger.say(FIRST)
    change(ws)
    app, _ = _app()
    async with _client(app) as c:
        r = await c.post(f"/api/bots/{BOT}/draft", json={"goal_said": GOAL, "proposed_policy": POLICY})
    assert r.status_code == 422 and why in r.json()["detail"]["message"], r.text
    assert not _draft_file(ws).exists()


@pytest.mark.parametrize("policy, why", [
    ({**POLICY, "act": {"open_fix_run": "auto"}}, "unknown action 'open_fix_run'"),
    ({**POLICY, "act": {"send_reply": "auto"}}, "send_reply cannot be auto"),
])
def test_an_unknown_or_forbidden_action_writes_no_draft(ws, ledger, policy, why):
    ledger.say(FIRST)
    with pytest.raises(drafts.DraftError, match=why):
        drafts.make_chat_draft(ws, BOT, SESSION, GOAL, policy)
    assert not _draft_file(ws).exists()


def test_the_goal_must_be_whole_sentences_the_person_wrote_in_this_chat(ws, ledger):
    ledger.say(FIRST)
    ledger.say("Every meeting prepared, nothing owed forgotten.", kind="system_prompt")
    ledger.say("Something else entirely is what I want here.", session="sess-other")
    for said in ("I walk into every meeting",                       # not a whole sentence
                 "Every meeting prepared, nothing owed forgotten.",  # the product's words
                 "Something else entirely is what I want here."):    # another chat's
        with pytest.raises(drafts.DraftError, match="whole sentences"):
            drafts.make_chat_draft(ws, BOT, SESSION, said, POLICY)
    assert not _draft_file(ws).exists()


def test_a_bot_with_records_is_not_made_a_draft(ws, ledger):
    ledger.say(FIRST)
    store.set_goal(BOT, GOAL)
    with pytest.raises(drafts.DraftError, match="records already"):
        drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    assert not _draft_file(ws).exists()


def _enable(ws, goal=GOAL, goal_from="chat"):
    view = drafts.draft_view(ws, BOT)
    return drafts.enable(ws, BOT, view["proposed_policy"], goal, view["sop"]["sha"],
                         {s["measure"]: s["sha"] for s in view["scripts"]}, goal_from,
                         definition_sha=view["definition_sha"])


async def test_enabling_takes_the_goal_from_its_message(ws, ledger):
    """§8 14: the first message of the chat, not the latest, passes the check."""
    first = ledger.say(FIRST)
    ledger.say("Calendar only, and ask me before anything.")
    drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    view = drafts.draft_view(ws, BOT)
    app, _ = _app(PERSON)
    async with _client(app) as c:
        r = await c.post(f"/api/bots/{BOT}/enable", json={
            "policy": view["proposed_policy"], "goal": GOAL, "sop_sha": view["sop"]["sha"],
            "scripts": {}, "goal_from": "chat", "definition_sha": view["definition_sha"]})
    assert r.status_code == 200, r.text
    goal = store.get_goal(BOT)
    assert goal["said"] == GOAL and goal["source"] == "session"
    row = json.loads((store.bot_store_dir(BOT) / "goal.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["event"] == first
    assert not drafts.is_draft(ws, BOT) and record_hashes.changed(BOT) == []


def _rewrite_draft(ws, **fields):
    path = _draft_file(ws)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc.update(fields)
    path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.mark.parametrize("tamper", ["other session", "not the person", "not whole sentences"])
def test_a_goal_that_does_not_check_is_refused_and_can_be_typed(ws, ledger, tamper):
    """§8 14: draft.json changed after it was made to name another chat's message, a
    message the product wrote, or words that are not whole sentences of its message."""
    ledger.say(FIRST)
    drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    if tamper == "other session":
        _rewrite_draft(ws, goal_event=ledger.say(GOAL, session="sess-other"))
    elif tamper == "not the person":
        _rewrite_draft(ws, goal_event=ledger.say(GOAL, kind="system_prompt"))
    else:
        _rewrite_draft(ws, goal_said="I walk into every meeting knowing")
    said = json.loads(_draft_file(ws).read_text(encoding="utf-8"))["goal_said"]
    check = drafts.draft_view(ws, BOT)["goal_check"]
    assert check["ok"] is False and check["reason"]
    with pytest.raises(drafts.DraftError, match="type it yourself"):
        _enable(ws, said)
    assert drafts.is_draft(ws, BOT) and not store.bot_store_dir(BOT).exists()
    _enable(ws, GOAL, "typed")                            # the person types it
    assert store.get_goal(BOT)["source"] == "typed"


def test_the_chat_goal_is_only_the_drafts(ws, ledger):
    ledger.say(FIRST)
    drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    with pytest.raises(drafts.DraftError, match="type it yourself"):
        _enable(ws, "Help me build a Bot.")               # whole sentence, but not the draft's
    with pytest.raises(drafts.DraftError, match="goal_from"):
        _enable(ws, GOAL, "session")
    assert drafts.is_draft(ws, BOT) and not store.bot_store_dir(BOT).exists()


def test_check_goal_by_event_needs_its_session(ledger):
    event = ledger.say(FIRST)
    store.check_goal(GOAL, session_id=SESSION, event_id=event)
    with pytest.raises(store.GoalError):
        store.check_goal(GOAL, event_id=event)
    with pytest.raises(store.GoalError):
        store.check_goal(GOAL, session_id="sess-other", event_id=event)
    assert session_inputs.user_authored_text(event, "sess-other") is None
    assert session_inputs.user_message_events(SESSION) == (event,)


def test_only_the_chat_that_made_a_draft_revises_it(ws, ledger):
    ledger.say(FIRST)
    ledger.say(FIRST, session="sess-other")
    drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    before = _draft_file(ws).read_bytes()
    with pytest.raises(drafts.DraftError, match="made elsewhere"):
        drafts.make_chat_draft(ws, BOT, "sess-other", GOAL, POLICY)
    assert _draft_file(ws).read_bytes() == before
    revised = drafts.make_chat_draft(ws, BOT, SESSION, GOAL, {**POLICY, "act": {"create_todo": "person"}})
    assert revised["proposed_policy"]["act"]["create_todo"] == "person"
    # a template's draft (no owner session) is not a chat's to replace
    _rewrite_draft(ws, made_by="template", owner_session=None)
    with pytest.raises(drafts.DraftError, match="made elsewhere"):
        drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)
    _draft_file(ws).write_text("{ not json", encoding="utf-8")
    with pytest.raises(drafts.DraftError, match="made elsewhere"):
        drafts.make_chat_draft(ws, BOT, SESSION, GOAL, POLICY)


def test_the_draft_is_never_written_through_a_link(ws, tmp_path):
    """The folder swapped for a link after the checks: the write opens the folder without
    following a link, so nothing lands where the link points."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = ws / "Bots" / BOT
    shutil.rmtree(folder)
    folder.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(drafts.DraftError, match="not a folder"):
        drafts._replace_at(ws, BOT, drafts.DRAFT_FILE, b"{}")
    assert list(elsewhere.iterdir()) == []
