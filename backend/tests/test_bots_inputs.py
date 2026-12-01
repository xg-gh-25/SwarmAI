"""Shared inputs (design docs/design/2026-12-01-bots-entry.md §3, §8 tests 6 and 9).

What is tested:
- ``definition.without_input`` takes an input out of a ``bot.yaml`` text, with the
  triggers on it, and keeps the rest of the text (flow and block lists); a shape it cannot
  edit on its own is refused;
- ``store.remove_input``: the definition and the acceptance lose the input and its
  triggers, the accepted SOP and scripts stay, the ledger keeps the input's cursor (added
  back later, it reads on instead of again); the last input, an input the Bot does not
  have, or a definition that would change in any other way is refused and nothing changes;
- ``DELETE /api/bots/{id}/inputs/{kind}`` is the person's;
- ``GET /api/bots/inputs``: each Inbox source, the input kinds it serves (every source
  the Inbox; the Outlook mail source also the calendar), and the Bots that ACCEPTED each
  kind -- an input a session wrote into ``bot.yaml`` only is not listed; after the DELETE
  the calendar lists one Bot fewer. It stores nothing.
Methodology: the Inbox Bot fixtures (tests/inbox_bot_fixtures) and the calendar tests'
Outlook source, real store and router, FastAPI in-process.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.bots import ledger, store
from core.bots.definition import load_bot, without_input
from core.bots.executor import record
from core.bots.templates import INBOX_BOT
from tests.caller_helpers import AGENT, PERSON, with_caller
from tests.test_bots_calendar_input import _setup, add_outlook_source

BLOCK = ("name: Mine\n# what it reads\ninputs:\n  - inbox   # the Inbox\n  - calendar\n"
         "triggers:\n  - input: inbox\n  - input: calendar   # new events\n  - timer: \"08:30\"\n"
         "report: weekly\n")


def test_without_input_keeps_the_rest_of_the_text():
    assert without_input(BLOCK, "calendar") == (
        "name: Mine\n# what it reads\ninputs:\n  - inbox   # the Inbox\n"
        "triggers:\n  - input: inbox\n  - timer: \"08:30\"\nreport: weekly\n")
    flow = "inputs: [inbox, calendar]  # mine\ntriggers:\n  - input: calendar\n  - timer: \"08:30\"\n"
    assert without_input(flow, "calendar") == "inputs: [inbox]  # mine\ntriggers:\n  - timer: \"08:30\"\n"
    assert without_input("inputs: [calendar, inbox]\n", "calendar") == "inputs: [inbox]\n"
    for odd in ("inputs: inbox\n", "inputs: [inbox]\n",
                # a comment line inside the list: not a shape this edits on its own
                "inputs:\n  - inbox\n  # the calendar\n  - calendar\n"):
        with pytest.raises(ValueError):
            without_input(odd, "calendar")


def test_without_input_quotes_line_ends_and_whole_values():
    quoted = "inputs:\n  - \"inbox\"\n  - 'calendar'  # c\ntriggers:\n  - input: \"calendar\"\n  - timer: \"08:30\"\n"
    assert without_input(quoted, "calendar") == "inputs:\n  - \"inbox\"\ntriggers:\n  - timer: \"08:30\"\n"
    assert without_input("inputs: [\"inbox\", 'calendar']\n", "calendar") == "inputs: [\"inbox\"]\n"
    crlf = BLOCK.replace("\n", "\r\n")
    assert without_input(crlf, "calendar") == without_input(BLOCK, "calendar").replace("\n", "\r\n")
    # a longer value that starts with the kind is not the kind
    longer = "inputs:\n  - inbox\n  - calendar\ntriggers:\n  - input: calendarish\n  - input: calendar\n"
    assert without_input(longer, "calendar") == "inputs:\n  - inbox\ntriggers:\n  - input: calendarish\n"


async def _with_calendar(monkeypatch, tmp_path):
    ws, _slack = await _setup(monkeypatch, tmp_path)
    store.add_input(ws, INBOX_BOT, "calendar")
    path = ws / "Bots" / INBOX_BOT / "bot.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("  - input: inbox\n", "  - input: inbox\n  - input: calendar\n"),
                    encoding="utf-8")
    assert load_bot(ws, INBOX_BOT).wakes_on_input("calendar")
    record(INBOX_BOT, "wake", wake="w0", trigger={"kind": "manual"}, outcome="done", reason="x",
           cursors={"inbox": "c-inbox", "calendar": "c-cal"})
    return ws, path


async def test_remove_input_takes_it_and_its_triggers_out_and_keeps_its_cursor(tmp_path, monkeypatch):
    ws, path = await _with_calendar(monkeypatch, tmp_path)
    before = store.get_accepted(INBOX_BOT)
    record_ = store.remove_input(ws, INBOX_BOT, "calendar")
    assert record_["inputs"] == ["inbox"] and store.get_accepted(INBOX_BOT)["inputs"] == ["inbox"]
    after = store.get_accepted(INBOX_BOT)
    assert after["sop"] == before["sop"] and after["scripts"] == before["scripts"]
    defn = load_bot(ws, INBOX_BOT)
    assert defn.inputs == ["inbox"] and not defn.wakes_on_input("calendar") and not defn.problems
    assert "calendar" not in path.read_text(encoding="utf-8")
    assert ledger.summary(INBOX_BOT)["cursors"]["calendar"] == "c-cal", "read on, not again, if added back"


async def test_remove_input_refuses_and_changes_nothing(tmp_path, monkeypatch):
    from core.bots import definition
    ws, path = await _with_calendar(monkeypatch, tmp_path)
    original, accepted = path.read_bytes(), store.get_accepted(INBOX_BOT)

    def refused(kind, why):
        with pytest.raises(store.AcceptError, match=why):
            store.remove_input(ws, INBOX_BOT, kind)
        assert path.read_bytes() == original and store.get_accepted(INBOX_BOT) == accepted
    refused("slack", "unknown input")
    real = definition.without_input
    with monkeypatch.context() as m:                   # a definition changing more than that
        m.setattr(definition, "without_input",
                  lambda text, kind: real(text, kind).replace("report: weekly", "report: none"))
        refused("calendar", "on its own")
    # a session writes bot.yaml while the change is checked: nothing of it is overwritten
    def racing(text, kind):
        path.write_text(path.read_text(encoding="utf-8") + "# a session's note\n", encoding="utf-8")
        return real(text, kind)
    with monkeypatch.context() as m:
        m.setattr(definition, "without_input", racing)
        with pytest.raises(store.AcceptError, match="changed meanwhile"):
            store.remove_input(ws, INBOX_BOT, "calendar")
    assert path.read_text(encoding="utf-8").endswith("# a session's note\n")
    assert store.get_accepted(INBOX_BOT) == accepted
    original = path.read_bytes()
    # a trigger in a shape the edit does not take out: refused before anything is written
    flow_trigger = path.read_text(encoding="utf-8").replace("  - input: calendar\n", "  - {input: calendar}\n")
    path.write_text(flow_trigger, encoding="utf-8")
    original = path.read_bytes()
    refused("calendar", "on its own")
    path.write_text(flow_trigger.replace("  - {input: calendar}\n", "  - input: calendar\n"), encoding="utf-8")
    original = path.read_bytes()
    store.remove_input(ws, INBOX_BOT, "calendar")
    original, accepted = path.read_bytes(), store.get_accepted(INBOX_BOT)
    refused("calendar", "not one of this Bot's inputs")
    refused("inbox", "last input")                     # pause it instead


async def test_remove_input_keeps_the_files_line_endings(tmp_path, monkeypatch):
    ws, path = await _with_calendar(monkeypatch, tmp_path)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    store.remove_input(ws, INBOX_BOT, "calendar")
    raw = path.read_bytes()
    assert b"calendar" not in raw and raw.count(b"\r\n") == raw.count(b"\n") > 0


async def test_the_inputs_page_lists_what_was_accepted(tmp_path, monkeypatch):
    from routers import bots as bots_router
    ws, path = await _with_calendar(monkeypatch, tmp_path)
    app = FastAPI()
    app.include_router(bots_router.router)
    who = with_caller(app, AGENT)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        got = (await c.get("/api/bots/inputs")).json()
        assert got["kinds"] == {"inbox": [INBOX_BOT], "calendar": [INBOX_BOT]}
        by_id = {s["id"]: s for s in got["sources"]}
        assert by_id["mail-1"]["serves"] == ["inbox", "calendar"]
        assert by_id["mail-1"]["bots"] == [INBOX_BOT]
        assert all(s["serves"] == ["inbox"] for i, s in by_id.items() if i != "mail-1")
        # the agent may not take an input away
        url = f"/api/bots/{INBOX_BOT}/inputs/calendar"
        assert (await c.delete(url)).status_code == 403
        who["caller"] = PERSON
        r = await c.delete(url)
        assert r.status_code == 200 and r.json()["inputs"] == ["inbox"]
        assert (await c.delete(f"/api/bots/{INBOX_BOT}/inputs/inbox")).status_code == 422
        got = (await c.get("/api/bots/inputs")).json()
        assert got["kinds"]["calendar"] == []
        # a session takes the Inbox out of bot.yaml only: no wake reads it, so it is not listed
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("inputs: [inbox]", "inputs: [calendar]")
                        .replace("  - input: inbox\n", ""), encoding="utf-8")
        assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox"]
        assert (await c.get("/api/bots/inputs")).json()["kinds"] == {"inbox": [], "calendar": []}
        path.write_text(text, encoding="utf-8")
        # a session writes the calendar back into bot.yaml: not accepted, not listed
        path.write_text(path.read_text(encoding="utf-8").replace("inputs: [inbox]", "inputs: [inbox, calendar]"),
                        encoding="utf-8")
        assert (await c.get("/api/bots/inputs")).json()["kinds"]["calendar"] == []
        await add_outlook_source("mail-2")
        assert {s["id"] for s in (await c.get("/api/bots/inputs")).json()["sources"]} >= {"mail-1", "mail-2"}
