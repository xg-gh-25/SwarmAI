"""The fixed Voice session (core/voice_session, /api/voice/session) and the voice entry settings.

Questions: is there no Voice session before the first transcript; is a recorded session reused
while it exists and forgotten once it is deleted; is only an existing session recorded, and only
by the person; are the engine and shortcut settings checked on write.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def _person() -> dict:
    from core import caller_identity
    return {caller_identity.HEADER: caller_identity.start_person()}


@pytest.fixture
def voice_dir(tmp_path, monkeypatch):
    from core import voice_session
    monkeypatch.setattr(voice_session, "_path", lambda: tmp_path / "voice_session.json")
    known: set[str] = set()

    async def exists(sid):
        return sid in known
    monkeypatch.setattr(voice_session, "_exists", exists)
    return known


@pytest.fixture
def client():
    from main import app
    return TestClient(app, headers=_person())


def test_the_voice_session_is_made_on_first_use_and_reused(voice_dir, client):
    assert client.get("/api/voice/session").json() == {"session_id": None}
    voice_dir.add("sess-1")
    assert client.put("/api/voice/session", json={"session_id": "sess-1"}).json() == {"session_id": "sess-1"}
    assert client.get("/api/voice/session").json() == {"session_id": "sess-1"}
    voice_dir.discard("sess-1")                                   # the person deleted it
    assert client.get("/api/voice/session").json() == {"session_id": None}


def test_only_an_existing_session_is_recorded(voice_dir, client):
    r = client.put("/api/voice/session", json={"session_id": "not-there"})
    assert r.status_code == 422
    r = client.put("/api/voice/session", json={"session_id": "../../etc"})
    assert r.status_code == 422


def test_only_the_person_records_it(voice_dir):
    from main import app
    voice_dir.add("sess-1")
    r = TestClient(app).put("/api/voice/session", json={"session_id": "sess-1"})
    assert r.status_code in (401, 403)


def test_engines_lists_both_and_the_selection(client):
    data = client.get("/api/voice/engines").json()
    assert data["engines"] == ["transcribe", "sensevoice"] and data["default"] == "transcribe"
    assert data["selected"] in data["engines"]


@pytest.mark.parametrize("body", [
    {"voice_stt_engine": "whisper"},
    {"voice_ptt_shortcut": "Alt+Shift+Space; rm -rf /"},
    {"voice_ptt_shortcut": ""},
    {"voice_ptt_shortcut": "Space"},                              # no modifier: taken from every app
    {"voice_ptt_shortcut": "Alt+Shift"},                          # no key
    {"voice_ptt_shortcut": "Foo+Space"},
    {"voice_ptt_shortcut": "Alt+Shift+Escape", "voice_stop_shortcut": "alt+shift+escape"},
])
def test_settings_refuse_bad_voice_values(body, client):
    assert client.put("/api/settings", json=body).status_code == 422


@pytest.mark.parametrize("value", ["Alt+Shift+Space", "CommandOrControl+Shift+K", "Ctrl+Alt+F5"])
def test_settings_accept_modifier_shortcuts(value):
    from routers.settings import _shortcut_ok
    assert _shortcut_ok(value)
