"""An app that has been used for months, for the walk that opens Bots while the rest of the
app is busy (start state ``busy-app``, targets/app.yaml): 800 Swarm Out runs, 14,000 Inbox
items, an Inbox Bot with a year of measures and a review Bot with 100 reviewed changes.

Run from backend/ by the start state; it writes the app data folder, its database and the
workspace the backend's own configuration names. Everything is made up. The shapes are the
backend's own: the runs are tests/_swarm_out_log's, the review lines and the live state are
fixtures/review_bot's, the rest is written through the backend's stores.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS, FEED_ITEMS, NOTICES, REPLIES, CHANGES = 800, 13_700, 285, 15, 100
PEOPLE = ["Maria Lopez", "Tom Baker", "Li Na", "Sam Okoro", "Ana Costa", "Jo Fischer"]
#: a message of a usual length; the list's row shows only its first sentence
BODY = ("The order service moves to the new table on Thursday. Please look at the two open "
        "questions in the plan and say which option you want.\n\n") * 5


def _source(sid: str, kind: str, category: str, at: str, can_send: bool = False) -> dict:
    return {"id": sid, "kind": kind, "backend": "slack-web" if kind == "slack" else "builtin", "category": category,
            "config": "{}", "enabled": 1, "interval_s": 86400, "cursor": None, "me": None, "can_send": int(can_send),
            "health": "ok", "fix": "", "last_pull_at": at, "last_attempt_at": at, "last_error": "",
            "failing_s": None, "created_at": at, "updated_at": at}


def _item(n: int, lane: str, sid: str, kind: str, at: datetime, **meta) -> dict:
    from core.messages import store
    from core.messages.models import ThreadRef
    who, stamp = PEOPLE[n % len(PEOPLE)], store.ts(at)
    ref = ThreadRef(kind, {"channel": f"D{n}", "thread_ts": str(n)})
    return {"id": f"itm_{lane}_{n}", "source_id": sid, "external_id": f"{lane}-{n}", "source_kind": kind,
            "thread_key": ref.key(), "thread_ref": store.ref_to_json(ref), "origin": "dm", "author": who,
            "author_id": f"U{n % len(PEOPLE)}", "received_at": stamp, "title": f"Order plan {chr(65 + n % 26)}{chr(65 + n // 26 % 26)}",
            "excerpt": BODY, "url": f"https://chat.example.com/{lane}/{n}", "meta": json.dumps(meta), "lane": lane,
            "rule_lane": lane, "floor": None, "priority": 3, "reason": f"{who} asks which option you want for order plan {n}",
            "state": "open", "snooze_until": None, "triaged_at": stamp, "answered_at": None,
            "created_at": stamp, "updated_at": stamp}


async def _seed_inbox(now: datetime) -> None:
    from database.sqlite import close_loop_pools
    try:
        await _inbox(now)
    finally:
        await close_loop_pools()     # its threads would keep this process alive


async def _inbox(now: datetime) -> None:
    from core.messages import store
    from core.messages.models import ReplyTarget, target_sha
    from database import db
    await db.initialize()
    stamp = store.ts(now)
    await db.inbox_put_source(_source("src_slack", "slack", "conversation", stamp, can_send=True))
    ago = lambda minutes: now - timedelta(minutes=minutes)  # noqa: E731
    due = lambda days: (now + timedelta(days=days)).date().isoformat()  # noqa: E731
    items = [_item(n, "reply", "src_slack", "slack", ago(30 + n)) for n in range(REPLIES)]
    items += [_item(n, "aware", "src_slack", "slack", ago(60 + n),
                    **({"needs_action": True, "due": due(1 + n % 5)} if n < 12 else
                       {"needs_action": True, "due": due(20)} if n < 40 else {})) for n in range(NOTICES)]
    items += [_item(n, "trend", "src_feed", "feed:rss", ago(n)) for n in range(FEED_ITEMS)]
    for i in range(0, len(items), 2000):
        await db.inbox_insert_items(items[i:i + 2000])
    for x in items[:REPLIES]:
        ref, target = store.ref_from_json(x["thread_ref"]), ReplyTarget(label=x["author"], recipients=(x["author_id"],))
        await db.inbox_insert_draft({
            "id": f"dr_{x['id']}", "item_id": x["id"], "text": "Option two, please. I will confirm the date today.",
            "lang": "en", "note": "", "model": "bots:inbox", "created_at": stamp, "evidence": "[]",
            "target": json.dumps(asdict(target)), "target_sha": target_sha(target, ref)})


def _bots(now: datetime) -> None:
    from config import get_swarmws
    from bot_plugins.review import review_live
    from core.bots import ledger
    from core.bots.store import _write_json
    from bot_plugins.inbox.template import seed_inbox_bot
    ws = Path(get_swarmws())
    ws.mkdir(parents=True, exist_ok=True)
    seed_inbox_bot(ws, calendar=False)
    line = lambda bot, kind, at, **f: {**f, "v": 1, "at": at.isoformat(), "bot": bot, "kind": kind}  # noqa: E731

    def write(bot: str, rows: list[dict]) -> None:
        path = ledger.ledger_path(bot)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in sorted(rows, key=lambda r: r["at"]))
    # eight wakes a day for a year, each with the measures the weekly report draws
    write("inbox", [line("inbox", "wake", now - timedelta(hours=3 * n), wake=f"w{n}", outcome="done",
                         trigger={"kind": "input", "value": "slack"},
                         threads=[{"thread": f"slack:{n}", "verdict": "aware"}], actions=[],
                         measures={"drafts_sent_as_is": 0.5 + n % 5 / 10, "reply_time_p50_s": 3600 + n,
                                   "missed_replies": n % 3}) for n in range(1, 2900)])
    spec = importlib.util.spec_from_file_location("review_bot_seed", HERE.parent / "review_bot" / "seed.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    review.seed(now)
    more, live = [], json.loads(review_live._path(review.BOT).read_text(encoding="utf-8"))
    at = (now - timedelta(minutes=3)).isoformat()
    for n in range(CHANGES):
        cid = f"CR-{2000 + n}"
        more.append(review._review(cid, now - timedelta(hours=7 + n), title=f"Order change {n}", author="maria",
                                   comments=[review._bug("r2p2", f"Order {n} can be null", n + 1)] if n % 3 else None,
                                   summary="What the change does and what was checked. " * 8))
        details = {ref: {"fixed": False, "content": "", "location": loc, "replies": []}
                   for ref, loc in (("r2p1", "TOP"), ("r2p2", None))} if n % 3 else {}
        live["changes"][f"{review.SOURCE}:{cid}"] = {
            "state": {"status": "merged" if n % 4 == 1 else "open", "approved": False}, "state_at": at, "facts": {},
            "details": details, "details_at": at, "refs": sorted(details), "error": "", "tried_at": at}
    write(review.BOT, more)
    _write_json(review_live._path(review.BOT), live)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from config import default_app_data_dir, get_app_data_dir
    if get_app_data_dir().resolve() == default_app_data_dir().resolve():
        print("busy_app seed: SWARM_DATA_DIR must name a throwaway folder; this is the app's own data", file=sys.stderr)
        return 2
    from core import swarm_out
    from tests import _swarm_out_log
    now = datetime.now(timezone.utc)
    _swarm_out_log.generate(swarm_out._state_dir(), RUNS)
    asyncio.run(_seed_inbox(now))
    _bots(now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
