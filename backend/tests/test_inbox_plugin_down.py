"""The Inbox Bot's plugin does not load (docs/design/2026-12-30-all-bots-as-plugins.md §4).

What is tested: with automatic replies on, the person's messages are still collected, sorted and stored,
and what they answer themselves is closed; nothing is answered for them; the Inbox says that it could not
start and why, with the Bot's folder there and without it; once the plugin loads again what came meanwhile
is all there and taken up. And what the plugin's start does to an Inbox Bot the person changed, paused or
deleted: nothing.
Methodology: the real source, runner, store and decisions over a Slack in memory (``inbox_auto_world``); the
plugin fails by the registry's own word, and its modules cannot be imported meanwhile.
"""
from __future__ import annotations

import shutil
import sys

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from bot_plugins.inbox.auto_reply import engine
from bot_plugins.inbox.template import INBOX_BOT, seed_if_connected
from core.bots import plugins, runner as bots, store as records
from core.messages import runner, store
from tests import inbox_auto_world as w
from tests.caller_helpers import with_caller
from tests.inbox_slack_world import ME, rows


@pytest.fixture
async def co(monkeypatch, tmp_path):
    yield await w.open_company(monkeypatch, tmp_path)
    await engine.stop_tasks()


async def pull() -> None:
    from database import db
    assert await runner.pull_source(await db.inbox_get_source("s1")) == "ok"


def roster() -> dict:
    from routers import bots as page
    app = FastAPI()
    app.include_router(page.router)
    with_caller(app)
    (row,) = [b for b in TestClient(app).get("/api/bots/roster").json()["bots"] if b["id"] == INBOX_BOT]
    return row


async def test_messages_are_kept_nothing_is_answered_and_all_is_there_once_it_loads(co, monkeypatch):
    from config import get_swarmws
    from database import db
    with monkeypatch.context() as down:
        down.setitem(plugins._failed, "inbox", ("load", "ImportError"))
        for name in [m for m in sys.modules if m.startswith("bot_plugins.inbox") and not m.endswith((".inbox", ".manifest"))]:
            down.setitem(sys.modules, name, None)       # an import of it now fails
        co.world.channel("C0TEAM", "team")
        lunch = co.world.say("C0TEAM", "U0BO", f"<@{ME}> lunch?", ago=20)
        co.world.group_dm("C0TRIO", "ana", "cat", "me")
        co.world.say("C0TRIO", "U0CAT", "release notes are up", ago=15)
        asked = await co.ask()
        assert (asked["lane"], asked["state"], bool(asked["triaged_at"])) == ("reply", "open", True)
        assert [r["state"] for r in await rows("author_id = 'U0BO'")] == ["open"]
        co.world.say("C0TEAM", ME, "yes", thread=lunch)
        await pull()
        assert [r["state"] for r in await rows("author_id = 'U0BO'")] == ["replied"], "what the person answered is closed all the same"

        assert "inbox" not in [name for name, _start in plugins.having("start")]
        assert co.world.posted == [] and await db.inbox_auto_of_items([asked["id"]]) == {}
        said = roster()
        assert (said["status"], said["status_code"], said["status_params"]) == (
            "not_started", "failed_to_load", {"step": "load", "error": "ImportError"})
        assert "could not be loaded (ImportError)" in said["status_reason"]
        assert await bots.wake(INBOX_BOT, {"kind": "manual"}, workspace=get_swarmws()) == "not_started"

    # the next start
    await pull()
    assert (await db.inbox_get_item(asked["id"]))["state"] == "open"
    (trio,) = await db.inbox_group_entries(source_id="s1")
    assert trio["title"] == "ana, cat", "what the groups said meanwhile is told"
    row = await co.decided(asked)
    assert row["state"] == "waiting" and co.world.posted == [], "decided now, and it waits its two minutes"
    assert roster()["status_code"] != "failed_to_load"


async def test_without_its_folder_the_inbox_says_so_too(co, monkeypatch):
    from config import get_swarmws
    shutil.rmtree(get_swarmws() / "Bots" / INBOX_BOT)
    monkeypatch.setitem(plugins._failed, "inbox", ("start", "RuntimeError"))
    said = roster()
    assert (said["status_code"], said["status_params"]) == ("failed_to_load", {"step": "start", "error": "RuntimeError"})


@pytest.mark.parametrize("what", ["changed", "paused", "deleted"])
async def test_an_inbox_bot_the_person_changed_paused_or_deleted_stays_so(co, what):
    """``seed_if_connected`` runs at every start, with a work channel connected."""
    from config import get_swarmws
    folder = get_swarmws() / "Bots" / INBOX_BOT
    if what == "changed":
        (folder / "bot.yaml").write_text((folder / "bot.yaml").read_text().replace("name: ", "name: My ", 1))
    elif what == "paused":
        records.set_paused(INBOX_BOT, True)
    else:
        shutil.rmtree(folder)
    kept = {p: p.read_bytes() for root in (folder, records.bot_store_dir(INBOX_BOT)) for p in sorted(root.rglob("*")) if p.is_file()}
    assert kept
    await seed_if_connected()
    assert {p: p.read_bytes() for root in (folder, records.bot_store_dir(INBOX_BOT)) for p in sorted(root.rglob("*"))
            if p.is_file()} == kept
    assert folder.exists() is (what != "deleted") and records.is_paused(INBOX_BOT) is (what == "paused")
    asked = await co.ask()
    await engine.decide_new()
    from database import db
    assert await db.inbox_auto_of_items([asked["id"]]) == {}, "and it answers nothing: a changed one waits for the person's word"
