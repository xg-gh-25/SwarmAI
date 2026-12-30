"""A small company for the automatic-reply tests (not a test module): a Slack in memory that posts
and deletes, a made-up people directory brought by a toolkit, and a model that answers each of the
four questions as told. Nothing here reaches Slack, a directory or a model.

Ana (``ana``) asks the person (``me``) which region the staging cluster runs in; three days ago
the person wrote it to her. Every line holds until a test changes one thing.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Optional

from core.messages import runner, store
from bot_plugins.inbox.auto_reply import directory, engine, questions, settings as person, views
from core.messages.sources import base
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.inbox_model_fake import tool_reply
from tests.inbox_slack_world import ME, Models, SlackWorld

DM, ANA = "D0ANA", "U0ANA"
FACT = "The staging cluster runs in eu-west-1."
ASK = "Which region does the staging cluster run in?"
REPLY = f"{FACT}\n(sent automatically)"
LOOKUP = """#!/usr/bin/env python3
import json, pathlib, sys
here = pathlib.Path(__file__).parent
(here / "asked").open("a").write(" ".join(sys.argv[1:]) + "\\n")
answer = json.loads((here / "people.json").read_text())
if isinstance(answer, str):
    print(answer); sys.exit(3 if answer == "broken" else 0)
if "exit" in answer:
    print(json.dumps({"people": answer})); sys.exit(1)
print(json.dumps({"people": {n: answer.get(n, {"found": False}) for n in sys.argv[1:]}}))
"""


class World(SlackWorld):
    def __init__(self) -> None:
        super().__init__()
        self.posted: list[dict] = []
        self.deleted: list[str] = []
        self.post_error: Optional[BaseException] = None
        self.on_read: Any = None
        self.users: dict[str, dict] = {}
        self.places: dict[str, dict] = {}
        self.person(ME, "me")
        self.person(ANA, "ana")
        self.mcp.handlers.update({
            "lookup_user": lambda a: self.users.get(a["query"], {}), "post_message": self._post,
            # as the server answers on a company-wide Slack: a DM is "shared" among its workspaces
            "get_channel": lambda a: {"id": a["channel"], "name": self.names.get(a["channel"], ""), "isShared": a["channel"].startswith("D"), "isPrivate": False,
                                      **self.places.get(a["channel"], {})},
            "delete_message": lambda a: {"preview": "Delete this message?", "messageTs": a["messageTs"],
                                         "token": "550e8400-e29b-41d4-a716-446655440000"},
            "confirm_message": self._confirm})
        self.keeps_messages = False
        self.dm(DM, ANA)
        self.said = self.say(DM, ME, FACT, ago=3 * 24 * 60)

    def person(self, user_id: str, handle: str, **more: Any) -> None:
        """What slack-mcp says of somebody: no team, and not whether they are a guest."""
        self.users[user_id] = {"id": user_id, "name": handle, "realName": handle.title(), "isBot": False,
                               "email": f"{handle}@acme.example", **more}

    def _confirm(self, a: dict) -> dict:
        """Deletes the last message posted, or says no and keeps it."""
        if self.keeps_messages:
            return {"ok": False, "message": "This message cannot be deleted."}
        self.deleted.append(a["token"])
        last = max(m["ts"] for m in self.messages if m["user"] == ME)
        self.messages = [m for m in self.messages if m["ts"] != last]
        return {"ok": True}

    def _post(self, a: dict) -> dict:
        self.posted.append(a)
        if self.post_error is not None:
            raise self.post_error
        return {"ok": True, "ts": self.say(a["channel"], ME, a["text"], thread=a.get("replyTo")),
                "permalink": "https://acme.slack.com/archives/D0ANA/p1"}

    def _messages(self, a: dict) -> dict:
        if self.on_read is not None:
            self.on_read()
        return super()._messages(a)


class Mind(Models):
    """The four questions' answers; a test changes one of them. None is an answer nobody can use."""

    def __init__(self, monkeypatch) -> None:
        super().__init__(monkeypatch)
        self.says: dict[str, Any] = {
            "asked": {"reasoning": "One fact.", "asks": "one_fact", "subjects": [], "emotional": False, "steers": False,
                      "clear": True, "question": ASK, "searches": ["staging cluster region"]},
            "choose": {"answerable": True, "source": "s1", "lang": "en"},
            "agrees": {"reasoning": "It is what the source says.", "verdict": "yes"},
            "refuses": {"objections": [], "verdict": "nothing_found"}}
        self.on: dict[str, Any] = {}

    def _reply(self, kw: dict) -> dict:
        system = "".join(p["text"] for p in kw["system"])
        text = "".join(p["text"] for p in kw["messages"][0]["content"])
        for kind, start in (("asked", questions.ASKED_SYSTEM), ("choose", questions.CHOOSE_SYSTEM),
                            ("agrees", questions.AGREES_SYSTEM), ("refuses", questions.REFUSES_SYSTEM)):
            if system.startswith(start):
                self.asked.append((kind, text))
                if kind in self.on:
                    self.on[kind]()
                answer = self.says[kind]
                if isinstance(answer, BaseException):
                    raise answer
                item = re.search(r'<item-[0-9a-f]+ id="(it_[0-9a-f]+)">', text).group(1)
                return tool_reply({"items": [{"id": item, **answer}]} if answer is not None else {"wrong": True})
        return super()._reply(kw)

    def change(self, kind: str, **values: Any) -> None:
        self.says[kind] = {**self.says[kind], **values}


class Company:
    """The world, the model, the directory and the person's setting of one test."""

    def __init__(self, world: World, mind: Mind, bin_dir: Any) -> None:
        self.world, self.mind, self.bin = world, mind, bin_dir
        self.people: Any = {"me": {"found": True, "level": 6, "chain": ["kim", "lou"]},
                            "ana": {"found": True, "level": 6, "chain": ["kim", "lou"]}}

    def answer(self, people: Any) -> None:
        (self.bin / "people.json").write_text(json.dumps(people))

    def asked_directory(self) -> int:
        log = self.bin / "asked"
        return len(log.read_text().splitlines()) if log.exists() else 0

    async def ask(self, text: str = ASK, *, ago: float = 0.1, channel: str = DM, who: str = ANA,
                  thread: Optional[str] = None) -> dict:
        """*who* writes, the Inbox pulls it: the stored item."""
        from database import db
        ts = self.world.say(channel, who, text, ago=ago, thread=thread)
        self.answer(self.people)
        assert await runner.pull_source(await db.inbox_get_source("s1")) == "ok"
        return await fx.item_by_external("s1", f"{channel}:{ts}")

    async def decided(self, item: dict) -> dict:
        from database import db
        await engine.decide_new()
        row = (await db.inbox_auto_of_items([item["id"]])).get(item["id"])
        assert row is not None, "no decision was stored"
        return row

    async def waiting(self, **ask: Any) -> dict:
        """A reply that passed every line and waits."""
        row = await self.decided(await self.ask(**ask))
        assert row["state"] == "waiting", (row["line"], row["reason"], row["facts"])
        return row

    async def time_is_up(self, row: dict, seconds_ago: float = 0) -> dict:
        from datetime import timedelta
        from database import db
        await db.inbox_auto_move(row["id"], store.ts(store.now()), expect="waiting",
                                 due_at=store.ts(store.now() - timedelta(seconds=seconds_ago)))
        await engine.send_due()
        return await db.inbox_auto_get(row["id"])


def make(monkeypatch, tmp_path) -> Company:
    from core import internal_toolkit
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    root = internal_toolkit.toolkit_dir()
    (root / "bin").mkdir(parents=True)
    (root / "toolkit.toml").write_text('[people_directory]\nlookup = "bin/people-lookup"\n')
    (root / "bin" / "people-lookup").write_text(LOOKUP)
    (root / "bin" / "people-lookup").chmod(0o755)
    monkeypatch.setattr(directory, "_page", None)
    views._handles.clear()
    engine._offered.clear()
    company = Company(World(), Mind(monkeypatch), root / "bin")
    company.answer(company.people)
    return company


async def open_company(monkeypatch, tmp_path, mode: str = "on") -> Company:
    await fx.clear()
    monkeypatch.setitem(base._REGISTRY, "slack", None)      # put back after the test
    company = make(monkeypatch, tmp_path)
    await company.world.connect()
    if mode != "off":
        await turn(mode)
    return company


async def turn(mode: str, **changes: Any) -> None:
    """The person's route's work; the mode counts from an hour ago, so a message of now is after it."""
    from datetime import timedelta
    real = store.now
    try:
        store.now = lambda: real() - timedelta(hours=1)
        await store.run_blocking(lambda: person.save(mode=mode, **changes))
    finally:
        store.now = real
    if mode != "on":
        await engine.stop_all("turned_off")


def ago(minutes: float) -> str:
    return f"{time.time() - minutes * 60:.6f}"
