"""A small Slack for the Inbox tests (not a test module): people, conversations, messages and
reactions in memory, answered by the slack-mcp tools' shapes, so a test drives the real source,
runner and triage. Only the model is faked (``Models``), one answer per kind of question.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from bot_plugins.inbox import follow_up, prompts as asks
from core.messages import prompts, store
from core.messages.sources import base, slack
from core.messages.sources.slack import SlackMcpSource
from tests import inbox_fakes as fx
from tests.inbox_model_fake import FakeBedrock, text_reply, tool_reply
from tests.inbox_source_fakes import FakeMcp

ME = "U0ME"
SITE = "https://acme.slack.com"


class SlackWorld:
    """``say(channel, who, text, ago=minutes)`` (now without ``ago``); a channel id starting with D is a 1:1 DM."""

    def __init__(self) -> None:
        self.t0 = time.time()
        self.messages: list[dict] = []
        self.dms: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        self.reactions: dict[tuple[str, str], list[dict]] = {}
        self.down: Optional[BaseException] = None
        self.no_reactions: Optional[BaseException] = None
        self.unreadable: dict[str, BaseException] = {}
        #: a server that shows names instead of ids, whose mention search answers late
        self.shows_names = False
        self.search_late = False
        #: channel -> what a search hit says of it (``is_ext_shared``, ...); a message's ``team``
        self.hit_says: dict[str, dict] = {}
        self.teams: dict[str, str] = {}
        # what the source and the follow-up keep per process
        slack._reaction_args.clear()
        slack._reaction_fails.clear()
        follow_up._paused.clear()
        self.mcp = _Mcp({
            "search": self._search, "list_dms": lambda a: {"dms": self._dms()},
            "get_messages": self._messages, "get_thread": self._thread,
            "get_reactions": self._reactions, "post_message": {"ok": True, "ts": "1.1"}})

    def dm(self, channel: str, peer: str) -> str:
        self.dms[channel] = {"id": channel, "userId": peer, "name": peer.lower()}
        return channel

    def group_dm(self, channel: str, *handles: str) -> str:
        self.dms[channel] = {"id": channel, "name": f"mpdm-{'--'.join(handles)}-1"}
        self.names[channel] = self.dms[channel]["name"]
        return channel

    def channel(self, channel: str, name: str) -> str:
        self.names[channel] = name
        return channel

    def say(self, channel: str, who: str, text: str, *, ago: Optional[float] = None, thread: Optional[str] = None) -> str:
        ts = f"{time.time() if ago is None else self.t0 - ago * 60:.6f}"
        self.messages.append({"channel": channel, "ts": ts, "user": who, "text": text, "thread_ts": thread})
        return ts

    def react(self, channel: str, ts: str, name: str, who: str = ME) -> None:
        self.reactions.setdefault((channel, ts), []).append({"name": name, "users": [who], "count": 1})

    # the tools' answers
    def _raw(self, m: dict) -> dict:
        link = f"{SITE}/archives/{m['channel']}/p{m['ts'].replace('.', '')}"
        if m["thread_ts"]:
            link += f"?thread_ts={m['thread_ts']}"
        raw = {"ts": m["ts"], "user": m["user"], "username": m["user"][2:].lower(), "text": m["text"], "permalink": link,
               "channel": {"id": m["channel"], "name": self.names.get(m["channel"], self.dms.get(m["channel"], {}).get("userId", ""))}}
        if m["channel"] in self.teams:
            raw["team"] = self.teams[m["channel"]]
        if self.shows_names:
            raw["text"] = raw["text"].replace(f"<@{ME}>", "@Me Person")
        under = sum(x["channel"] == m["channel"] and x["thread_ts"] == m["ts"] for x in self.messages)
        return {**raw, **({"thread_ts": m["thread_ts"]} if m["thread_ts"] else {}), **({"reply_count": under} if under else {})}

    def _newest_first(self, keep: Callable[[dict], bool]) -> list[dict]:
        if self.down is not None:
            raise self.down
        return [self._raw(m) for m in sorted(self.messages, key=lambda m: float(m["ts"]), reverse=True) if keep(m)]

    def _dms(self) -> list[dict]:
        if self.down is not None:
            raise self.down
        out = []
        for d in self.dms.values():
            last = max((m["ts"] for m in self.messages if m["channel"] == d["id"]), key=float, default=None)
            out.append({**d, **({"latest": {"ts": last}} if last else {})})
        return out

    def _search(self, a: dict) -> dict:
        q = a["query"]
        mine = q == "from:me" or q.startswith(f"from:<@{ME}>")
        if not mine and self.search_late:
            return {"messages": {"matches": []}}
        if q.startswith("in:"):
            hits = self._newest_first(lambda m: q == f"in:#{self.names.get(m['channel'])}")
            return {"messages": {"matches": [
                {**h, "channel": {**h["channel"], **self.hit_says.get(h["channel"]["id"], {})}} for h in hits][:a["count"]]}}
        if q.startswith("to:me after:"):        # DMs and group DMs, thread replies too
            return {"messages": {"matches": self._newest_first(
                lambda m: m["channel"] in self.dms and m["user"] != ME)[:a["count"]]}}
        hits = self._newest_first(lambda m: m["user"] == ME if mine else (f"<@{ME}>" in m["text"] or "<!" in m["text"]))
        return {"messages": {"matches": (hits or [{"ts": "1700000000.000001", "user": ME, "username": "me", "text": "hi", "channel": {"id": "C0OLD"}}])
                             if q == "from:me" else hits}}

    def _messages(self, a: dict) -> dict:
        since = datetime.fromisoformat(a["since"].replace("Z", "+00:00")).timestamp()
        return {"messages": self._newest_first(lambda m: m["channel"] == a["channel"] and float(m["ts"]) >= since
                                               and (a.get("includeThreadReplies") or not m["thread_ts"]))}

    def _thread(self, a: dict) -> dict:
        if a["channel"] in self.unreadable:
            raise self.unreadable[a["channel"]]
        return {"messages": self._newest_first(
            lambda m: m["channel"] == a["channel"] and a["threadTs"] in (m["ts"], m["thread_ts"]))[::-1]}

    def _reactions(self, a: dict) -> dict:
        if self.no_reactions is not None:
            raise self.no_reactions
        return {"message": {"ts": a["timestamp"], "reactions": self.reactions.get((a["channel"], a["timestamp"]), [])}}

    async def connect(self, source_id: str = "s1") -> dict:
        """The world as a stored Slack source."""
        store._modules = []
        base.register_source("slack", lambda cfg: SlackMcpSource(cfg, client=self.mcp))
        return await fx.add_source(source_id, "slack", interval_s=150)


class _Mcp(FakeMcp):
    async def list_tools(self, *, timeout=None):
        return [{"name": t, "inputSchema": {"properties": {"channel": {}, "timestamp": {}}}} for t in self.tools]


class Models:
    """The model, by question. ``ask`` maps a kind to ``(ids, user turn) -> entries``; ``asked``
    counts the calls of each kind; None is an answer nobody can use. Triage puts everything it is offered in REPLY."""

    def __init__(self, monkeypatch) -> None:
        self.asked: list[tuple[str, str]] = []
        self.ask: dict[str, Callable[[list[str], str], list[dict]]] = {
            "triage": lambda ids, text: [{"id": i, "lane": "reply", "waiting_on_reply": True, "priority": 1,
                                          "reason": f"first sentence of {i}"} for i in ids],
            "answered": lambda ids, text: [{"id": i, "answered": False, "message": ""} for i in ids],
            "stands": lambda ids, text: [{"id": i, "standing": "waiting", "message": "", "reason": "as it was", "due": ""}
                                         for i in ids],
            "groups": lambda ids, text: [{"id": i, "summary": "They agreed on Tuesday.\nBo brings the list."} for i in ids],
        }
        self.bedrock = FakeBedrock(monkeypatch, self._reply)

    def count(self, kind: str) -> int:
        return sum(k == kind for k, _ in self.asked)

    def last(self, kind: str) -> str:
        return next(t for k, t in reversed(self.asked) if k == kind)

    def _reply(self, kw: dict) -> dict:
        system = "".join(p["text"] for p in kw["system"])
        text = "".join(p["text"] for p in kw["messages"][0]["content"])
        for kind, start in (("triage", prompts.TRIAGE_SYSTEM), ("answered", asks.ANSWERED_SYSTEM),
                            ("stands", asks.STANDS_SYSTEM), ("groups", asks.GROUPS_SYSTEM)):
            if system.startswith(start):
                self.asked.append((kind, text))
                ids = re.findall(r'<item-[0-9a-f]+ id="((?:it|ig)_[0-9a-f]+)">', text)
                entries = self.ask[kind](ids, text)
                return tool_reply({"items": entries} if entries is not None else {"wrong": True})
        self.asked.append(("draft", text))
        return text_reply(f"LANG: en\n\nDraft number {self.count('draft')}")


async def rows(where: str = "1", *params) -> list[dict]:
    """Stored items by a condition of the test's own, oldest first."""
    from database import db
    return await db._inbox_fetch(f"SELECT {', '.join(db.INBOX_ITEM_COLS)} FROM inbox_items WHERE {where} "
                                 "ORDER BY received_at, id", params, db.INBOX_ITEM_COLS)


def iso(ts: str) -> str:
    return store.ts(datetime.fromtimestamp(float(ts), tz=timezone.utc))
