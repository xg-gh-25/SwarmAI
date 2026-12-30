"""What the page shows of the automatic replies (``bot_plugins.inbox.schemas``).

Public: ``listing``, ``reply_out``, ``for_items``, ``held_back``.
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any, Optional

from bot_plugins.inbox import assistants
from bot_plugins.inbox.auto_reply import directory, engine, settings as person
from core.messages import store

logger = logging.getLogger(__name__)

KEPT = timedelta(days=30)
SENDERS = 40
VIEWS = {"waiting": ("waiting", "sending"), "trial": ("would_send",), "answered": ("done",)}


def _state(row: dict, sent: Optional[dict]) -> str:
    if row["taken_back_at"]:
        return "taken_back"
    if row["state"] == "done":
        return {"reserved": "sending"}.get(sent["status"], sent["status"]) if sent else "unknown"
    return row["state"]


async def reply_out(row: dict, named: Optional[assistants.Named] = None) -> dict:
    from database import db
    item = await db.inbox_get_item(row["item_id"]) or {}
    sent = await db.inbox_get_send(row["send_id"]) if row["send_id"] else None
    facts = json.loads(row["facts"] or "{}")
    shown = store.item_out((named or await assistants.load()).row(item)) if item else {}
    asked = facts.get("asked") or {}
    return {"id": row["id"], "item_id": row["item_id"], "state": _state(row, sent), "line": row["line"],
            "reason": row["reason"], "params": _params(facts), "author": shown.get("author", ""),
            "account_name": shown.get("account_name", ""),
            "where": shown.get("where", ""), "message": shown.get("excerpt", ""), "message_url": shown.get("url", ""),
            "text": row["text"], "why": str(asked.get("reasoning") or ""),
            "sources": [{"kind": f["kind"], "label": f["label"], "url": f["url"], "text": f["text"]}
                        for f in json.loads(row["sources"] or "[]")],
            "writer": facts.get("writer"), "mark": row["mark"], "due_at": row["due_at"],
            "at": (sent or {}).get("sent_at") or row["created_at"], "url": (sent or {}).get("url") or "",
            "can_take_back": bool(sent and sent["status"] == "sent" and sent["external_msg_id"] and not row["taken_back_at"])}


def _params(facts: dict) -> dict:
    return {str(k): v for k, v in (facts.get("params") or {}).items() if isinstance(v, (str, int))}


async def listing() -> dict:
    """The setting, the counts and every list of the page."""
    from database import db
    s = await store.run_blocking(person.load)
    since = store.ts(store.now() - KEPT)
    lists, named = {}, await assistants.load()
    for view, states in VIEWS.items():
        lists[view] = [await reply_out(r, named) for r in await db.inbox_auto_rows(states, since=since)]
    return {"settings": s.out(), "outside": s.outside, "mode_now": await store.run_blocking(person.mode_now, s),
            "has_directory": await store.run_blocking(directory.installed), "marks": await db.inbox_auto_marks(), **lists}


async def for_items(ids: list[str]) -> dict[str, dict]:
    """Why each of these items was not answered by itself, or that it is about to be."""
    from database import db
    out = {}
    for item_id, row in (await db.inbox_auto_of_items(ids)).items():
        facts = json.loads(row["facts"] or "{}")
        out[item_id] = {"id": row["id"], "state": "taken_back" if row["taken_back_at"] else row["state"],
                        "line": row["line"], "reason": row["reason"], "params": _params(facts)}
    return out


async def held_back(*, again: bool = False) -> dict:
    """Who the leader rule holds now, among the person's managers and those who wrote lately.
    ``problem`` says why it cannot be told."""
    from database import db
    if not await store.run_blocking(directory.installed):
        return {"at": None, "people": [], "problem": "no_directory"}
    row = next((r for r in await db.inbox_list_sources() if r["kind"] == "slack" and r["enabled"]), None)
    if row is None:
        return {"at": None, "people": [], "problem": "no_slack"}
    try:
        me, senders = await _names(row)
        if not me:
            return {"at": None, "people": [], "problem": "directory_you"}
        return {**await store.run_blocking(lambda: directory.held_now(me, senders, again=again)), "problem": ""}
    except directory.DirectoryError:
        return {"at": None, "people": [], "problem": "directory_silent"}
    except Exception as exc:  # noqa: BLE001 — the workspace could not be asked who they are
        logger.warning("inbox: who the leader rule holds could not be asked (%s)", type(exc).__name__)
        return {"at": None, "people": [], "problem": "slack_silent"}


#: author id -> user name; a name rarely changes, and a send asks for it anew (this process)
_handles: dict[str, str] = {}


async def _names(row: dict) -> tuple[str, list[str]]:
    from core.messages.sources.common import operation_budget
    from database import db
    items = [i for i in await db.inbox_list_items("reply", owner="inbox") if i["source_id"] == row["id"]]
    ids = list(dict.fromkeys(i["author_id"] for i in items if i["author_id"]))[:SENDERS]
    source: Any = await store.open_source(row)
    try:
        with operation_budget(engine.LAST_LOOK_S):
            me = await source.whoami()
            mine = [i for i in sorted(me.ids) if i[:1] in "UW" and i.isalnum() and i.isupper()]
            for author in [*mine, *ids]:
                if author not in _handles and callable(getattr(source, "who", None)):
                    _handles[author] = (await source.who(author)).handle.lower()
    finally:
        await source.close()
    return next((_handles[i] for i in mine if _handles.get(i)), ""), [_handles[i] for i in ids if _handles.get(i)]
