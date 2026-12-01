"""What the Bots K package handed on (its report, run_fe87200b): a route that closes a
tracked item, the measure sandbox on the accept form, ``definition_io`` as the seed's
writer of ``bot.yaml``, and what the changed-records view shows of a changed definition.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import executor, ledger
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT
from tests.caller_helpers import AGENT, PERSON, with_caller


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)


@pytest.fixture
def client(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)
    return tc, ws


def test_close_tracked_route(client):
    c, ws = client
    bf.ready_bot(ws)
    executor.record(BOT, "open", item="tr-1", thread="t1", what="send the deck", due="2026-12-04")
    executor.record(BOT, "open", item="lp-1", thread="t2", what="waiting on Sam", due="",
                    loop="waiting", input="inbox", to="u-sam", to_name="Sam", owner="u-me",
                    since="2026-11-30T09:00:00+00:00", title="T", ref={}, external=False, public=False)
    url = f"/api/bots/{BOT}/tracked/tr-1/close"
    # only the person: an agent closes nothing
    c.caller["caller"] = AGENT
    r = c.post(url, json={"why": "done"})
    assert r.status_code == 403 and "the person's decision" in r.json()["detail"]
    assert any(i["item"] == "tr-1" for i in ledger.summary(BOT)["open_items"])
    c.caller["caller"] = PERSON
    r = c.post(url, json={"why": "not needed"})
    assert r.status_code == 200 and r.json() == {"closed": "tr-1"}
    (closed,) = [x for x in ledger.read_ledger(BOT) if x["kind"] == "close"]
    assert closed["item"] == "tr-1" and closed["by"] == "person" and "not needed" in closed["why"]
    assert not any(i["item"] == "tr-1" for i in ledger.summary(BOT)["open_items"])
    # closed already, an open loop (its own route closes it), unknown: 404
    assert c.post(url, json={"why": "done"}).status_code == 404
    assert c.post(f"/api/bots/{BOT}/tracked/lp-1/close", json={"why": "done"}).status_code == 404
    assert c.post(f"/api/bots/{BOT}/tracked/nope/close", json={"why": "done"}).status_code == 404
    assert c.post(f"/api/bots/{BOT}/tracked/tr-1/close", json={"why": "other"}).status_code == 422


def test_detail_shows_sandbox_and_changed_definition(client, monkeypatch):
    c, ws = client
    bf.ready_bot(ws)
    monkeypatch.setattr(executor, "measure_sandbox",
                        lambda: {"sandboxed": False, "why": "bubblewrap is not installed"})
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["measure_sandbox"] == {"sandboxed": False, "why": "bubblewrap is not installed"}
    assert page["definition_text"] is None, "shown only when the definition is what changed"
    # a session edits bot.yaml directly: the page shows the file whole, beside the confirm
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace('"08:00"', '"03:00"'), encoding="utf-8")
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status"] == "changed" and "definition" in page["records_changed"]
    assert '"03:00"' in page["definition_text"]


def test_seed_writes_through_definition_io(tmp_path, monkeypatch):
    from core.bots import definition_io, templates
    ws = tmp_path / "ws"
    ws.mkdir()
    made: list = []
    real = definition_io.create_new

    def spy(folder, data):
        made.append(folder.name)
        return real(folder, data)
    monkeypatch.setattr(definition_io, "create_new", spy)
    written: list = []
    real_write = templates._write_new

    def other_files(path, data):
        written.append(path.name)
        return real_write(path, data)
    monkeypatch.setattr(templates, "_write_new", other_files)
    assert templates.seed_inbox_bot(ws, calendar=False) == "created"
    assert made == [templates.INBOX_BOT], "bot.yaml through definition_io.create_new"
    assert "bot.yaml" not in written and written == ["SOP.md"]
    assert (ws / "Bots" / templates.INBOX_BOT / "bot.yaml").read_bytes() == \
        (templates.template_dir() / "bot.yaml").read_bytes()
