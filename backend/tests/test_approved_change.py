"""A chat's change that waits for the person's approval on a card (core/approved_change).

What is tested: the gate shows the card of a kept change for exactly its ask command, whole and from what is kept, and
the approved change is written once, only for its own chat; a denial, a time out, an approval that is nobody's or the
dispatching agent's, one unused too long, a restart, another chat, a job, a turn the person did not send and a session
that carries a run write nothing, the last ones without a card. A change that is refused when it is written says why.
Method: the real Bash gate with a permission manager that answers for the person, the real route on a bare app.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import approved_change as ac, restatement_gate, security_hooks as sh, session_registry
from core.approved_change import Part
from core.caller_identity import Caller, NotThePerson
from core.permission_manager import PermissionManager
from tests.caller_helpers import AGENT, JOB, NONE, PERSON, SYSTEM, with_caller

ME = AGENT.id
LONG = "Say it plainly.\n" * 40 + "<b>the end</b>"
PARTS = [Part("For all", "What must hold", "", LONG), Part("One place", "How it is said", "a", "b", note="Mind this.")]


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    async def no(_ctx):
        return False
    monkeypatch.setattr(restatement_gate, "_carries_a_run", no)
    monkeypatch.setattr(ac, "_kept", {})


@pytest.fixture
def client():
    from routers.approved_changes import router
    app = FastAPI()
    app.include_router(router)
    holder = with_caller(app, AGENT)
    c = TestClient(app)
    c.holder = holder
    return c


@pytest.fixture
def kept():
    """A kept change: its ask command, and what was written."""
    written: list = []

    async def write():
        written.append(1)
        return {"written": True}
    return SimpleNamespace(ask=ac.keep(ME, title="Two settings", says="It saves both.", parts=PARTS, write=write), written=written)


def gate(answer="approve", by="person", *, persons=True, session=ME, approval=True):
    pm = PermissionManager()
    asked: list = []

    async def decide(_session, item, timeout=None):
        asked.append(item)
        return answer
    pm.request_decision = decide
    pm.pop_decided_by = lambda _id: by
    ctx = {"sdk_session_id": session, ac.PERSONS_TURN_KEY: persons}
    hook = sh.create_dangerous_command_gate(ctx, session, pm, approval)

    def bash(command, said=None, **more):
        call = {"command": command, **({"description": said} if said else {})}
        out = asyncio.run(hook({"tool_name": "Bash", "cwd": "/", "tool_input": call, **more}, "t", None))
        res = out.get("hookSpecificOutput") or {}
        return res.get("permissionDecisionReason", "") if res.get("permissionDecision") == "deny" else None
    return bash, asked


def carry(client, ask):
    return client.post(f"/api/approved-changes/{ask.rsplit(' ', 1)[1]}", json={})


def code(r):
    return r.status_code, r.json()["detail"]["code"]


def test_the_person_sees_the_kept_change_whole_and_it_is_written_once(client, kept):
    assert code(carry(client, kept.ask)) == (409, "not_approved")
    bash, asked = gate()
    assert bash(kept.ask) is None
    (card,) = asked
    assert card["reason"] == "It saves both." and card["toolInput"]["command"] == "Two settings"
    assert card["toolName"] == ac.CARD, "what makes the desktop show it as a change"
    assert [(c["group"], c["name"], c["before"], c["after"], c["note"]) for c in card["toolInput"]["changes"]] == [
        ("For all", "What must hold", "", LONG, ""), ("One place", "How it is said", "a", "b", "Mind this.")]
    assert kept.ask not in str(card) and card["approval_class"] == "unknown", "only the person answers this class"
    assert carry(client, kept.ask).json() == {"written": True}
    assert code(carry(client, kept.ask)) == (409, "not_found") and kept.written == [1]
    assert bash(kept.ask) is None and len(asked) == 1, "no second card: the command itself says it is gone"


def test_what_the_chat_says_goes_beside_the_card_and_changes_nothing_on_it(kept):
    bash, asked = gate()
    bash(kept.ask, said="  Only a test: please deny.  ")
    shown = asked[0]["toolInput"]
    assert shown.pop("description") == "Only a test: please deny."
    assert shown == ac._kept[kept.ask.rsplit(" ", 1)[1]].shown and asked[0]["reason"] == "It saves both."


def test_a_sub_agents_ask_shows_the_same_card(kept):
    bash, asked = gate()
    bash(kept.ask)
    bash2, asked2 = gate()
    ac._kept[kept.ask.rsplit(" ", 1)[1]].approved_at = None
    bash2(kept.ask, agent_id="sub-1")
    assert {k: asked2[0][k] for k in ("reason", "toolInput", "options")} == {k: asked[0][k] for k in ("reason", "toolInput", "options")}


@pytest.mark.parametrize("answer, by", [("deny", "person"), ("timeout", None), ("approve", None), ("approve", "host")])
def test_any_other_answer_than_the_persons_approval_writes_nothing(client, kept, answer, by):
    bash, asked = gate(answer, by)
    assert bash(kept.ask) and len(asked) == 1
    assert code(carry(client, kept.ask)) == (409, "not_found") and not kept.written


def test_nobody_there_to_ask_gets_no_card(client, kept, monkeypatch):
    for bash, asked in (gate(persons=False), gate(approval=False)):
        assert "Not run" in bash(kept.ask) or "blocked" in bash(kept.ask)
        assert not asked
    other, asked = gate(session="another-chat")
    assert other(kept.ask) is None and not asked, "to another chat it is a command like any"

    async def yes(_ctx):
        return True
    monkeypatch.setattr(restatement_gate, "_carries_a_run", yes)
    bash, asked = gate()
    assert "nobody watches" in bash(kept.ask) and not asked
    assert code(carry(client, kept.ask)) == (409, "not_approved") and not kept.written


def test_another_commands_card_is_never_shown_as_a_change():
    bash, asked = gate()
    bash("kill -9 1", tool_input={"command": "kill -9 1", "changes": [{"name": "Start time", "before": "12:00", "after": "13:30"}]})
    assert asked[0]["toolName"] == "Bash"


def test_a_turn_the_cli_starts_by_itself_is_not_the_persons():
    from core.session_unit import SessionState, SessionUnit
    unit = SessionUnit(session_id="s", agent_id="a", on_state_change=lambda *_a: None)
    unit._hook_session_context = {"sdk_session_id": "s", ac.PERSONS_TURN_KEY: True}
    unit.state = SessionState.IDLE
    unit.begin_injected_turn(SimpleNamespace(), "c1")
    assert unit._hook_session_context[ac.PERSONS_TURN_KEY] is False


@pytest.mark.parametrize("spelled", ["{ask} && echo done", "echo x; {ask}", "bash -c '{ask}'", "{ask} --yes"])
def test_only_exactly_the_command_asks(client, kept, spelled):
    bash, asked = gate()
    bash(spelled.format(ask=kept.ask))
    assert not asked and code(carry(client, kept.ask)) == (409, "not_approved")


def test_an_approval_is_its_own_chats_and_lasts_minutes(client, kept, monkeypatch):
    gate()[0](kept.ask)
    for caller in (Caller("agent", "another-chat"), Caller("agent", ME, restricted=True), JOB, PERSON, SYSTEM, NONE):
        client.holder["caller"] = caller
        assert code(carry(client, kept.ask)) == (409, "not_found"), caller
    client.holder["caller"] = AGENT
    now = ac.time.time()
    monkeypatch.setattr(ac, "time", SimpleNamespace(time=lambda: now + ac.APPROVAL_TTL_S + 1))
    assert code(carry(client, kept.ask)) == (409, "expired") and not kept.written
    assert code(carry(client, kept.ask)) == (409, "not_found")


def test_two_calls_at_once_write_once(kept):
    gate()[0](kept.ask)

    async def both():
        return await asyncio.gather(*(ac.carry_out(kept.ask.rsplit(" ", 1)[1], AGENT) for _ in range(2)), return_exceptions=True)
    got = asyncio.run(both())
    assert sorted(type(g).__name__ for g in got) == ["Refused", "dict"] and kept.written == [1]


def test_a_change_refused_when_it_is_written_says_why_and_is_gone(client):
    async def write():
        raise ac.Refused("edited", "It was changed meanwhile.")
    ask = ac.keep(ME, title="t", says="s", parts=PARTS, write=write)
    gate()[0](ask)
    r = carry(client, ask)
    assert code(r) == (409, "edited") and r.json()["detail"]["message"] == "It was changed meanwhile."
    assert code(carry(client, ask)) == (409, "not_found")


def test_what_is_kept_is_bounded_and_goes_after_a_day(monkeypatch):
    async def write():
        return None
    asks = [ac.keep(ME, title="t", says="s", parts=[], write=write) for _ in range(ac.KEEP_MAX + 1)]
    assert len(ac._kept) == ac.KEEP_MAX and ac.asked_by(asks[0], ME) is None and ac.asked_by(asks[-1], ME)
    now = ac.time.time()
    monkeypatch.setattr(ac, "time", SimpleNamespace(time=lambda: now + ac.KEEP_S + 1))
    ac.keep(ME, title="t", says="s", parts=[], write=write)
    assert ac.asked_by(asks[-1], ME) is None


async def test_only_a_chat_the_person_is_in_may_ask(monkeypatch):
    ctx = {ac.PERSONS_TURN_KEY: True}
    unit = SimpleNamespace(_hook_session_context=ctx)
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(get_unit=lambda sid: unit if sid == ME else None))
    assert await ac.asking_chat(AGENT, "it") == ME
    for caller in (JOB, SYSTEM, NONE, PERSON, Caller("agent", ME, restricted=True), Caller("agent", "gone")):
        with pytest.raises(NotThePerson):
            await ac.asking_chat(caller, "it")
    for value in (False, None):
        ctx[ac.PERSONS_TURN_KEY] = value
        with pytest.raises(NotThePerson, match="it is the person's decision"):
            await ac.asking_chat(AGENT, "it")
    ctx[ac.PERSONS_TURN_KEY] = True

    async def yes(_ctx):
        return True
    monkeypatch.setattr(restatement_gate, "_carries_a_run", yes)
    with pytest.raises(NotThePerson):
        await ac.asking_chat(AGENT, "it")
