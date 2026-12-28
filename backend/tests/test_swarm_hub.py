"""The backend names the Swarm Out session itself (core/swarm_hub).

What must hold: the Swarm Out tab's session (open_tabs.json) is the one sent to; with no
tab session, a session the backend started and no tab has shown yet; with neither, a send
starts one and records it as not yet shown. Once the tab showed any session, a tab reset
("New session") never brings an old one back. A send is always queued behind a running
turn, never steered into it. Only the person adopts the started session into the tab, and
a started session the tab has not adopted is no orphan.

Methodology: a temp app dir; the session table replaced by a set; the session router by a
fake that records what it was sent and answers with the router's receipt.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from core import swarm_hub


class FakeRouter:
    def __init__(self, session_id: str = "new-1", *, accept: bool = True):
        self.session_id = session_id
        self.accept = accept
        self.calls: list[dict] = []

    async def run_conversation(self, **kwargs):
        self.calls.append(kwargs)
        if not self.accept:
            await asyncio.sleep(5)
            return
        yield {"type": "accepted", "sessionId": kwargs.get("session_id") or self.session_id,
               "queued": False}
        yield {"type": "result"}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    known: set[str] = set()
    monkeypatch.setattr(swarm_hub, "_app_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_hub, "_known", lambda sid: sid in known)

    def tabs(session_id=None):
        tab = {"id": swarm_hub.SWARM_OUT_TAB_ID, "title": "Swarm Out"}
        if session_id:
            tab["sessionId"] = session_id
        (tmp_path / "open_tabs.json").write_text(json.dumps(
            {"tabs": [{"id": "t1", "sessionId": "mine"}, tab]}), encoding="utf-8")
    return {"known": known, "tabs": tabs, "dir": tmp_path}


def test_the_tab_id_is_the_desktops():
    src = (Path(__file__).resolve().parents[2] / "desktop" / "src" / "pages" / "chat" / "swarmOut.ts").read_text()
    assert re.search(r"export const SWARM_OUT_TAB_ID = '([^']+)'", src).group(1) == swarm_hub.SWARM_OUT_TAB_ID


def test_find_names_the_tab_session_else_a_started_one(hub):
    assert swarm_hub.find() is None                       # nothing at all yet
    router = FakeRouter("new-1")
    sent = asyncio.run(swarm_hub.send(router, "hello", client_id="c1", label="t"))
    assert sent == {"session_id": "new-1", "queued": False, "started": True, "duplicate": False}
    assert router.calls[0]["session_id"] is None          # a new session was started
    hub["known"].add("new-1")
    assert swarm_hub.find() == "new-1" and swarm_hub.pending() == "new-1"
    assert swarm_hub.owned() == "new-1"
    # a second send goes to the started one, not to yet another new session
    again = asyncio.run(swarm_hub.send(router, "again", client_id="c2", label="t"))
    assert again["session_id"] == "new-1" and again["started"] is False
    # the tab shows a session of its own (the person typed first): that one is the hub
    hub["tabs"]("tab-1")
    hub["known"].add("tab-1")
    assert swarm_hub.find() == "tab-1"
    assert swarm_hub.pending() is None and swarm_hub.owned() is None
    # the person presses New session: the old one is never used again
    hub["tabs"](None)
    assert swarm_hub.find() is None
    sent = asyncio.run(swarm_hub.send(FakeRouter("new-2"), "x", client_id="c3", label="t"))
    assert sent["started"] is True and sent["session_id"] == "new-2"


def test_a_tab_session_the_table_does_not_know_is_not_used(hub):
    hub["tabs"]("ghost")
    assert swarm_hub.find() is None


def test_adopt_takes_only_the_waiting_session(hub):
    asyncio.run(swarm_hub.send(FakeRouter("new-1"), "x", client_id="c", label="t"))
    hub["known"].add("new-1")
    assert swarm_hub.adopt("other") is False and swarm_hub.pending() == "new-1"
    assert swarm_hub.adopt("new-1") is True
    assert swarm_hub.pending() is None and swarm_hub.owned() is None
    # adopted, then reset by the person: not offered again
    hub["tabs"](None)
    assert swarm_hub.find() is None


def test_send_never_steers(hub):
    hub["tabs"]("tab-1")
    hub["known"].add("tab-1")
    router = FakeRouter()
    asyncio.run(swarm_hub.send(router, "x", client_id="c", label="t"))
    [call] = router.calls
    assert call["steer"] is False and call["session_id"] == "tab-1"
    assert call["input_origin"] == "system" and call["client_id"] == "c"


def test_work_the_backend_puts_in_is_marked_as_not_the_persons(hub):
    """Swarm's own Needs You item and a job's work carry the mark on their row, so the chat
    shows one system line (desktop WakeLine), and it survives the router's filter."""
    from core.caller_identity import Caller
    from core import job_message
    from core.session_router import user_row_metadata
    hub["tabs"]("tab-1")
    hub["known"].add("tab-1")
    router = FakeRouter()
    asyncio.run(job_message.send(router, "nightly sweep", "do it", Caller("person", None)))
    [call] = router.calls
    row = user_row_metadata("c", call["input_origin"], call["row_metadata"])
    assert row["origin"] == "wake" and row["wake"] == {
        "kind": "job", "dispatches": [{"id": "", "title": "nightly sweep", "stage": None}]}
    long = swarm_hub.system_row("needs_you", "a\n b" + "x" * 300)["wake"]["dispatches"][0]["title"]
    assert long.startswith("a bx") and len(long) == 120


class DupRouter(FakeRouter):
    """Answers every send as the router answers a client id it took before: the first
    send's receipt, naming the session that send went to."""

    async def run_conversation(self, **kwargs):
        self.calls.append(kwargs)
        yield {"type": "accepted", "duplicate": True, "sessionId": self.session_id, "queued": False}


def test_a_duplicate_send_never_brings_back_a_session_the_tab_left(hub):
    """With no hub now (the person pressed New session after the first send), the session
    the duplicate names, which the tab showed and left, is not recorded as a hub again."""
    hub["tabs"]("old-1")
    hub["known"].add("old-1")
    assert swarm_hub.find() == "old-1"                    # shown in the tab: recorded
    hub["tabs"](None)                                     # New session
    sent = asyncio.run(swarm_hub.send(DupRouter("old-1"), "x", client_id="c", label="t"))
    assert sent["duplicate"] is True and sent["started"] is False
    assert sent["session_id"] == "old-1"
    assert swarm_hub.pending() is None and swarm_hub.owned() is None


def test_a_duplicate_of_a_start_never_recorded_is_the_hub(hub):
    """The first send started a session but was not taken in time, so nothing recorded it;
    its retry (the same client id) is answered with that session, which is the hub now:
    the tab adopts it and sees the message."""
    hub["known"].add("orphan-1")
    sent = asyncio.run(swarm_hub.send(DupRouter("orphan-1"), "x", client_id="c", label="t"))
    assert sent["duplicate"] is True and sent["started"] is True
    assert swarm_hub.pending() == "orphan-1"


def test_target_names_where_a_send_goes(hub):
    assert swarm_hub._find_with_target()[1] == "new-after:"
    asyncio.run(swarm_hub.send(FakeRouter("new-1"), "x", client_id="c", label="t"))
    hub["known"].add("new-1")
    assert swarm_hub._find_with_target()[1] == "new-1"
    assert swarm_hub.adopt("new-1")
    hub["tabs"]("new-1")                                  # the tab shows it
    assert swarm_hub._find_with_target()[1] == "new-1"
    hub["tabs"](None)                                     # then New session
    assert swarm_hub._find_with_target()[1] == "new-after:new-1"


def test_a_send_not_taken_raises_and_records_nothing(hub):
    with pytest.raises(swarm_hub.HubSendError):
        asyncio.run(swarm_hub.send(FakeRouter(accept=False), "x", client_id="c", label="t"))
    assert not (hub["dir"] / swarm_hub.HUB_FILE).exists()


def test_an_unadopted_started_session_is_owned(hub, monkeypatch):
    from routers import settings
    monkeypatch.setattr(settings, "_get_open_tabs_path", lambda: hub["dir"] / "open_tabs.json")
    hub["tabs"](None)
    assert settings.owned_session_ids() == {"mine"}
    asyncio.run(swarm_hub.send(FakeRouter("new-1"), "x", client_id="c", label="t"))
    assert settings.owned_session_ids() == {"mine", "new-1"}


def test_adopt_is_the_persons_only(client, hub):
    from core import caller_identity
    asyncio.run(swarm_hub.send(FakeRouter("new-1"), "x", client_id="c", label="t"))
    hub["known"].add("new-1")
    assert client.get("/api/swarm-out/hub").json() == {"session_id": "new-1"}
    agent = {caller_identity.HEADER: caller_identity.agent_key("some-session")}
    resp = client.post("/api/swarm-out/hub/adopt", json={"session_id": "new-1"}, headers=agent)
    assert resp.status_code == 403 and swarm_hub.pending() == "new-1"
    assert client.post("/api/swarm-out/hub/adopt", json={"session_id": "nope"}).status_code == 409
    assert client.post("/api/swarm-out/hub/adopt", json={"session_id": "new-1"}).status_code == 200
    assert client.get("/api/swarm-out/hub").json() == {"session_id": None}


def test_only_an_owner_session_in_the_tab_is_used(hub, monkeypatch):
    """open_tabs.json names the session; the session table must hold it, not as another
    person's and not as the session a channel conversation uses now (which records no
    user_id, as the channel gateway stores it)."""
    import sqlite3
    from core import attention_authority
    monkeypatch.undo()   # the real _known, over a fake session table and a real channel table
    monkeypatch.setattr(swarm_hub, "_app_dir", lambda: hub["dir"])
    people = {"owner-1": "", "other-1": "U123", "slack-1": ""}
    monkeypatch.setattr(attention_authority, "session_person",
                        lambda sid: (sid in people, people.get(sid, "")))
    with sqlite3.connect(hub["dir"] / "data.db") as conn:
        conn.execute("CREATE TABLE channel_sessions (id TEXT PRIMARY KEY, session_id TEXT NOT NULL)")
        conn.execute("INSERT INTO channel_sessions VALUES ('c1', 'slack-1')")
    for sid in ("slack-1", "other-1", "ghost"):
        hub["tabs"](sid)
        assert swarm_hub.find() is None, sid
    hub["tabs"]("owner-1")
    assert swarm_hub.find() == "owner-1"
    (hub["dir"] / "data.db").unlink()             # a table that cannot be read is no
    assert swarm_hub.find() is None


def test_send_reads_the_files_off_the_event_loop(hub, monkeypatch):
    import threading
    seen = []
    real = swarm_hub.find

    def find():
        seen.append(threading.current_thread() is threading.main_thread())
        return real()
    monkeypatch.setattr(swarm_hub, "find", find)
    asyncio.run(swarm_hub.send(FakeRouter("new-1"), "x", client_id="c", label="t"))
    assert seen == [False]


def test_only_the_person_writes_the_open_tabs_or_reads_the_hub(client, hub):
    from core import caller_identity
    body = {"tabs": [{"id": swarm_hub.SWARM_OUT_TAB_ID, "sessionId": "agent-own"}]}
    for key in (caller_identity.agent_key("agent-own"), caller_identity.issue_job("job-1")):
        headers = {caller_identity.HEADER: key}
        assert client.put("/api/settings/open-tabs", json=body, headers=headers).status_code == 403
        assert client.get("/api/swarm-out/hub", headers=headers).status_code == 403
    assert client.put("/api/settings/open-tabs", json=body).status_code == 200
