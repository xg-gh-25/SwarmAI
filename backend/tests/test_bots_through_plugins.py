"""What must not change now that every Bot is read through its plugin
(docs/design/2026-12-30-all-bots-as-plugins.md §4).

What is tested: Bots written by the version before run on with nothing to confirm; the five
protections (the two choice files keep opposite rules; how a message reaches the person is of no
Bot; a process of its own finds every message source; while a plugin does not load nothing but a
pause writes its Bots' records; a source keeps its Bot); and what may go out: an action or an
automatic send nobody declared is refused, one in the person's name is held without their choice.
Methodology: the records in ``fixtures/bots_before_plugins`` were written, and what was said of them
asked, by the code before (its maker is beside them). A plugin "does not load" by the registry's
own word, or for real in a process of its own.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from core import process_group
from bot_plugins.review import sources as review_inputs
from core.bots import actions, inputs, ledger, plugins, record_hashes, runner, store
from core.bots.definition import load_bot
from bot_plugins.inbox.auto_reply import settings
from tests.caller_helpers import with_caller

BACKEND = Path(__file__).resolve().parents[1]
BEFORE = BACKEND / "tests" / "fixtures" / "bots_before_plugins"
READER = "careful-reader"
AT = "2026-12-30T06:11:06.979756+00:00"      # since when it reviews every change, in its acceptance


def _files(ws: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for root in (ws / "Bots", store.bots_root()) for p in sorted(root.rglob("*")) if p.is_file()}


def _sha(text: bytes) -> str:
    return hashlib.sha256(text).hexdigest()


def _hashes_filled_in(bots: Path, kept: Path) -> list:
    """The hashes that version wrote (plain sha256), left out of the repository, where a scan for secrets
    takes them for keys. Returns the hash rows."""
    for path in kept.glob("*/accepted.json"):
        path.write_text(path.read_text().replace("<sha256 of SOP.md>", _sha((bots / path.parent.name / "SOP.md").read_bytes())))
    goal = kept / "inbox" / "goal.jsonl"
    said = "".join(json.loads(goal.read_text())["said"].lower().split())        # without case and spaces
    goal.write_text(goal.read_text().replace("<sha256 of said>", _sha(said.encode())))
    return [[bot, kind, version, _sha(record_hashes.record_path(bot, kind).read_bytes()), at]
            for bot, kind, version, _, at in json.loads((BEFORE / "rows.json").read_text())]


@pytest.fixture
def ws(tmp_path, monkeypatch) -> Path:
    """The disk and the hash rows of a person who had three Bots before."""
    folder = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(folder))
    shutil.copytree(BEFORE / "data" / "Bots", folder / "Bots")
    shutil.rmtree(store.bots_root(), ignore_errors=True)
    shutil.copytree(BEFORE / "data" / "store", store.bots_root())
    rows = _hashes_filled_in(folder / "Bots", store.bots_root())
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes")
        conn.executemany("INSERT INTO bot_record_hashes (bot_id, kind, version, sha256, at) VALUES (?, ?, ?, ?, ?)",
                         rows)
    conn.close()
    yield folder
    shutil.rmtree(store.bots_root(), ignore_errors=True)
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes")
    conn.close()


def _without(monkeypatch, name: str) -> None:
    monkeypatch.setitem(plugins._failed, name, ("load", "ImportError"))


def _app() -> TestClient:
    from routers import bots
    app = FastAPI()
    plugins.include_routes(app)
    app.include_router(bots.router)
    with_caller(app)
    return TestClient(app)


# ── a Bot of the version before ──

@pytest.mark.parametrize("bot", ["inbox", READER, "old-reader"])
def test_a_bot_made_before_runs_on_with_nothing_to_confirm(ws, bot):
    said, before = json.loads((BEFORE / "said.json").read_text())[bot], _files(ws)
    defn, accepted = load_bot(ws, bot), store.get_accepted(bot)
    records, summary = ledger.snapshot(bot)
    view = inputs.BotView(bot, defn, records, summary, None, accepted)
    status = runner.bot_status(ws, bot, defn, summary)
    adapter = object() if bot == "inbox" else review_inputs.REVIEW_SOURCES
    now = {"status": [status.state, status.code, status.params], "changed": record_hashes.changed(bot),
           "problems": defn.problems, "inputs": defn.inputs, "method": defn.method, "review": defn.review.to_dict(),
           "measures": defn.measures, "publishes": store.chosen(bot, "publish"),
           "goal": (store.get_goal(bot) or {}).get("said"), "watch": store.get_watch(bot), "paused": store.is_paused(bot),
           "cursor": inputs.cursor_for(defn.inputs[0], adapter, view)}
    assert json.loads(json.dumps(now)) == said
    assert _files(ws) == before, "nothing of the person's is moved or rewritten"


def test_automatic_replies_set_before_still_go_out(ws):
    assert {**settings.load().out(), "mode_now": settings.mode_now()} == {
        **{k: tuple(v) if isinstance(v, list) else v for k, v in json.loads((BEFORE / "said.json").read_text())["auto_reply"].items()}}


# ── 1. two choice files, two rules ──

def _write_around(bot: str, kind: str, value: dict) -> None:
    record_hashes.record_path(bot, kind).write_text(json.dumps(value))


def test_a_confirm_never_turns_automatic_replies_on(ws):
    settings.save(mode="off")
    _write_around("inbox", "auto_reply", {**settings.load().out(), "mode": "on", "since": "2026-01-01T00:00:00+00:00"})
    assert record_hashes.changed("inbox") == [] and runner.bot_status(ws, "inbox").code != "changed", "it stops no Bot"
    assert (settings.load().mode, settings.load().outside) == ("off", "changed"), "it reads as off"
    (ws / "Bots" / "inbox" / "bot.yaml").write_text((ws / "Bots" / "inbox" / "bot.yaml").read_text() + "# mine\n")
    assert record_hashes.confirm("inbox") == ["definition"], "and it is no part of what the person confirms"
    assert (settings.load().mode, settings.load().outside) == ("off", "changed")


def test_a_publish_choice_written_around_the_page_stops_the_bot(ws):
    store.set_choice(READER, "publish", False)
    _write_around(READER, "publish", {"publish": True})
    assert record_hashes.changed(READER) == ["publish"] and runner.bot_status(ws, READER).code == "changed"
    assert record_hashes.confirm(READER) == ["publish"] and store.chosen(READER, "publish") is True, "the person kept it"
    record_hashes.record_path(READER, "publish").unlink()
    assert record_hashes.changed(READER) == ["publish"], "a choice taken away is a change too"


# ── 2. how a message reaches the person ──

@pytest.fixture
def root(tmp_path) -> Path:
    shutil.copytree(BACKEND / "bot_plugins", tmp_path / "bot_plugins", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def _python(root: Path, code: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SWARM", "AWS_"))}
    got = process_group.run(
        [sys.executable, "-c", textwrap.dedent(code)], cwd=root, capture_output=True, text=True, timeout=60,
        env={**env, "HOME": str(root / "home"), "SWARM_DATA_DIR": str(root / "data"),
             "PYTHONPATH": os.pathsep.join((str(root), str(BACKEND)))})
    assert got.returncode == 0, got.stderr[-3000:]
    return json.loads(got.stdout.splitlines()[-1])


def test_every_bot_can_tell_the_person_something_when_the_inbox_does_not_load(root):
    (root / "bot_plugins" / "inbox" / "plugin.py").write_text("raise RuntimeError('broken')\n")
    said = _python(root, """
        import asyncio, json
        async def start():
            from core.messages import to_person
            from core.bots import dm, plugins
            to_person.install()
            plugins.start_all()
            return {"who": dm._owner_resolver is to_person.owner_slack_id, "how": dm._delivery is to_person.deliver_to_owner,
                    "failed": sorted(plugins._failed)}
        print(json.dumps(asyncio.run(start())))
        """)
    assert said == {"who": True, "how": True, "failed": ["inbox"]}
    main = (BACKEND / "main.py").read_text(encoding="utf-8")
    assert "_to_person.install()" in main and "to_person" not in (BACKEND / "bot_plugins/inbox/plugin.py").read_text()


# ── 3. a process of its own finds every source; 5. and whose it is ──

def test_a_command_of_its_own_finds_every_source_and_its_bot(root):
    """``inbox submit`` starts no plugin; here none of them would load either."""
    for plugin in (root / "bot_plugins").glob("*/plugin.py"):
        plugin.write_text("raise RuntimeError('broken')\n")
    said = _python(root, """
        import asyncio, json
        from core.messages import store, submit
        from core.messages.owners import owner_of, where
        def row(kind, backend):
            return {"id": kind, "kind": kind, "backend": backend, "category": "conversation",
                    "config": json.dumps({"host": "imap.example.com", "username": "me@example.com"})}
        async def opened():
            return {k: type(await submit.store.open_source(row(k, b))).__name__
                    for k, b in (("github", "gh"), ("feed", "feed"), ("mail", "imap"))}
        from core.bots import plugins
        print(json.dumps({"opened": asyncio.run(opened()), "loaded": [n for n in plugins.PLUGINS if plugins.loaded(n)],
                          "owner": [owner_of(k) for k in ("github", "feed:rss", "slack", "of-tomorrow")],
                          "sql": where("inbox")[1]}))
        """)
    assert said["opened"] == {"github": "GitHubSource", "feed": "AllFeedsSource", "mail": "ImapSmtpSource"}
    assert said["loaded"] == [] and said["owner"] == ["github", "signals", "inbox", "inbox"]
    assert "github" in said["sql"] and "feed" in said["sql"], "the Inbox's own list leaves them out"


# ── 4. records nobody can read are left as they are ──

def test_only_a_pause_changes_a_bot_whose_plugin_did_not_load(ws, monkeypatch):
    (ws / "Bots" / READER / "bot.yaml").write_text((ws / "Bots" / READER / "bot.yaml").read_text() + "# mine\n")
    before = _files(ws)
    _without(monkeypatch, "review")
    from routers import bots
    http, asked = _app(), 0
    for route in bots.router.routes:
        method = next(iter(route.methods - {"HEAD"}))
        if "{bot_id}" not in route.path or method == "GET" or route.path.endswith("/pause"):
            continue
        path = route.path.replace("{bot_id}", READER).replace("{kind}", "calendar").replace("{", "").replace("}", "")
        got = http.request(method, path, json={})
        assert (got.status_code, got.json()["detail"]["code"]) == (409, "failed_to_load"), path
        asked += 1
    assert asked >= 13 and _files(ws) == before
    # whoever writes without the routes
    for write in (lambda: record_hashes.confirm(READER), lambda: store.set_goal(READER, "Every change is read whole."),
                  lambda: store.set_watch(READER, {}), lambda: store.set_choice(READER, "publish", False),
                  lambda: store.accept(ws, READER), lambda: store.add_input(ws, READER, "calendar"),
                  lambda: store.remove_input(ws, READER, "code_review"), lambda: store.set_paused(READER, False)):
        with pytest.raises(plugins.NotStarted, match="ImportError"):
            write()
    assert _files(ws) == before
    status = runner.bot_status(ws, READER)
    assert (status.state, status.code, status.params) == ("not_started", "failed_to_load", {"step": "load", "error": "ImportError"})
    from bot_plugins.review import review_table
    assert review_table.stops_of(status) == {"code": "failed_to_load"}, "a reason of its own on the review page"
    assert asyncio.run(runner.wake(READER, {"kind": "manual"}, workspace=ws)) == "not_started"
    card = http.get("/api/bots").json()
    assert {c["id"]: c["status_code"] for c in card} == {"inbox": "online", READER: "failed_to_load", "old-reader": "failed_to_load"}

    assert http.post(f"/api/bots/{READER}/pause").status_code == 200 and store.is_paused(READER)
    assert http.post(f"/api/bots/{READER}/resume").status_code == 409, "it would run on what nobody can read"

    monkeypatch.delitem(plugins._failed, "review")          # the next start
    assert record_hashes.confirm(READER) == ["definition"]
    assert store.get_accepted(READER)["every_change"] == {"github": AT}, "since when it reviews every change is kept"


def test_a_plugins_own_routes_change_no_bot_that_reads_through_one_that_failed(ws, monkeypatch):
    """The other plugin's: a review Bot that also reads the Inbox, whose plugin failed at its start."""
    path = ws / "Bots" / READER / "bot.yaml"
    path.write_text(path.read_text().replace("[code_review]", "[code_review, inbox]", 1))
    monkeypatch.setitem(plugins._failed, "inbox", ("start", "RuntimeError"))
    http, before, asked = _app(), _files(ws), 0
    assert {"code_review", "inbox"} <= set(load_bot(ws, READER).inputs)
    for name, router in plugins.having("router"):
        for route in router.routes:
            method = next(iter(route.methods - {"HEAD"}))
            if "{bot_id}" in route.path and method != "GET":
                got = http.request(method, route.path.replace("{bot_id}", READER), json={})
                assert (got.status_code, got.json()["detail"]["code"]) == (409, "failed_to_load"), route.path
                asked += 1
    assert asked >= 3 and _files(ws) == before


def test_automatic_replies_can_only_be_turned_down_while_the_inbox_did_not_start(ws, monkeypatch):
    http = _app()       # its routes are there: it loaded, then failed at its start
    assert http.put("/api/inbox/auto/settings", json={"mode": "on"}).status_code == 200
    monkeypatch.setitem(plugins._failed, "inbox", ("start", "RuntimeError"))
    before = _files(ws)
    for change in ({"mode": "on"}, {"sign": False}, {"mode": "off", "sign": False}):
        got = http.put("/api/inbox/auto/settings", json=change)
        assert (got.status_code, got.json()["detail"]["code"]) == (409, "failed_to_load"), change
    assert _files(ws) == before
    assert settings.save(mode="trial").mode == "trial", "a reply marked wrong sets it back"
    assert http.put("/api/inbox/auto/settings", json={"mode": "on"}).status_code == 409
    assert http.put("/api/inbox/auto/settings", json={"mode": "off"}).status_code == 200 and settings.load().mode == "off"
    assert http.put("/api/inbox/auto/settings", json={"mode": "trial"}).status_code == 409


def test_the_inputs_accepted_count_also_when_the_definition_was_changed(ws, monkeypatch):
    path = ws / "Bots" / READER / "bot.yaml"
    path.write_text("name: X\nkeeps: y\ninputs: [inbox]\ntriggers:\n  - input: inbox\n")
    _without(monkeypatch, "review")
    with pytest.raises(plugins.NotStarted):
        record_hashes.confirm(READER)


# ── what may go out ──

def test_what_each_action_may_do(ws):
    """Every action there is, on a thread of its work: held when it goes out in the person's name, but for
    the one the person's own choice lets go."""
    of = {a.name: a.work for a in plugins.actions().values()}
    said = {}
    for name in actions.ACTIONS:
        facts = {"threads": {"t": {"work": of[name]} if name in of else {}}}
        ask = {"action": name, "thread": "t"}
        said[name] = [actions.decide(ask, {**facts, **chose}).verdict for chose in (
            {}, *({c: True} for c in plugins.choices()), *({c: "true"} for c in plugins.choices()))]
    held, free = ["hold"] * 5, ["allow"] * 5
    assert list(plugins.choices()) == ["auto_reply", "publish"]
    assert said == {**dict.fromkeys(("draft_reply", "close_aware_item", "notify_self", "track_item", "close_item", "escalate",
                                     "propose_sop_change", "draft_review"), free),
                    **dict.fromkeys(("send_reply", "resolve_review"), held),
                    "publish_review": ["hold", "hold", "allow", "hold", "hold"]}


@pytest.mark.parametrize("name, thread", [
    ("publish_everything", {"work": "review"}), ("publish_review", {}), ("draft_reply", {"work": "review"}),
    ("draft_review", {"work": "something"}), (None, {})])
def test_an_action_nobody_declared_is_refused(name, thread):
    facts = {"threads": {"t": thread}, "publish": True, "publish_everything": True}
    assert actions.decide({"action": name, "thread": "t"}, facts).verdict == "refuse"


async def test_nothing_is_sent_by_itself_without_a_declaration_and_the_persons_choice(ws):
    from core.messages import send
    settings.save(mode="on")
    for origin, code in (("auto:something", "not_declared"), ("submit:job", "not_declared"), ("", "not_declared"),
                         ("inbox-reply", "not_declared")):
        with pytest.raises(send.SendRefused) as no:
            await send.send_item("no-item", "hi", "sha", origin=origin)
        assert no.value.code == code, origin
    for origin in (send.CLICK, send.automatic("inbox-reply")):
        with pytest.raises(send.SendRefused) as gone:
            await send.send_item("no-item", "hi", "sha", origin=origin)
        assert gone.value.code == "not_found", "it is let through, there is only no such item"
    _write_around("inbox", "auto_reply", {**settings.load().out(), "sign": True})
    with pytest.raises(send.SendRefused) as no:
        await send.send_item("no-item", "hi", "sha", origin=send.automatic("inbox-reply"))
    assert no.value.code == "not_chosen"
    for mode in ("trial", "off"):       # the person's own word, and it is no yes
        settings.save(mode=mode, only_some=True, only_for=["ana"])
        with pytest.raises(send.SendRefused) as no:
            await send.send_item("no-item", "hi", "sha", origin=send.automatic("inbox-reply"))
        assert no.value.code == "not_chosen", mode


def test_the_message_runner_stops_before_the_plugins():
    """The end of its round starts what a plugin does after one (a model call): nothing would stop that."""
    main = (BACKEND / "main.py").read_text(encoding="utf-8")
    assert 0 < main.index("await _inbox_runner.stop()") < main.index("await _bot_plugins.stop_all()")


def test_the_prompt_a_review_begins_with_is_the_one_declared():
    from bot_plugins.review.review import REVIEW_PREAMBLE
    assert plugins.openings() == (REVIEW_PREAMBLE.split(". ", 1)[0],)


# ── the recent items of the feeds ──

async def test_the_recent_feed_items_are_there_without_the_feeds_plugin(monkeypatch):
    from core.messages import recent, store as messages
    from core.messages.models import Lane
    from database import db
    from tests import inbox_fakes as fx
    await fx.clear()
    fx.install(fx.FakeSource())
    await fx.add_source("feed", "feed", category="feed")
    row = messages.message_to_item_row("feed", fx.msg("https://example.com/a"), Lane.TREND, None)
    await db.inbox_insert_items([{**row, "source_kind": "feed:rss", "url": "https://example.com/a",
                                  "received_at": messages.ts(messages.now())}])
    # a work message that is only news, and another Bot's, are no feed item
    await fx.add_source("mail-1", "mail")
    for source, kind in (("mail-1", "mail"), ("mail-1", "github")):
        other = messages.message_to_item_row(source, fx.msg(f"https://example.com/{kind}"), Lane.TREND, None)
        await db.inbox_insert_items([{**other, "source_kind": kind, "url": f"https://example.com/{kind}",
                                      "received_at": messages.ts(messages.now())}])
    _without(monkeypatch, "signals")
    for name in [m for m in sys.modules if m.startswith("bot_plugins.signals.") and not m.endswith(".manifest")]:
        monkeypatch.setitem(sys.modules, name, None)        # an import of it now fails
    assert [i["url"] for i in await recent.feed_items(1, 5, accepts=lambda _u: True)] == ["https://example.com/a"]
    await fx.clear()
