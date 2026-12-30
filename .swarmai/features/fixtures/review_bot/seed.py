"""A review Bot with a week of made-up reviews and the live state its runtime keeps
(bot_plugins/review/review_live), for the walk that opens its Work page (start state
``review-bot``, targets/app.yaml). Run from backend/ by the start state; it writes the
Bot's folder in the workspace and its ledger and store under the app data folder.

The changes, people and packages are made up. The shapes are the backend's own: each
review line is what bot_plugins/review/review writes, the store what review_live writes.

Usage: python seed.py [--json <path>]  (``--json``: write the table the page reads,
review_table.rows, for the page's unit test fixture
desktop/src/botPlugins/review/__tests__/fixtures/bot-reviews.json; it seeds a temporary data
folder and workspace of its own, never the real ones, and does not accept the Bot, which
needs the backend's database)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BOT = "review-bot"
SOURCE = "crux"
HOST = "https://reviews.example.com"
#: the person's own name on the review site
YOU = "sam"


def _line(kind: str, at: datetime, **fields) -> dict:
    return {**fields, "v": 1, "at": at.isoformat(), "bot": BOT, "kind": kind}


def _review(cid: str, at: datetime, *, title: str, author: str, status: str = "open",
            comments: list | None = None, view: str = "looks-good", summary: str = "", fit: str = "aligned",
            why: str = "Matches the service's design.", what: str = "") -> dict:
    refs = ["r2p1"] + [c["ref"] for c in comments or [] if c.get("ref")]
    return _line("review", at, stage="done", outcome="done", thread=f"{SOURCE}:{cid}@2",
                 key=f"{SOURCE}:{cid}", source=SOURCE, change=cid, revision=2,
                 url=f"{HOST}/r/{cid}", status=status, view=view, refs=refs if comments else [],
                 top_ref="r2p1" if comments else None, published=False,
                 title=title, author=author, created_at=(at - timedelta(hours=2)).isoformat(),
                 packages=["OrderService"],
                 thread_ref={"source": SOURCE, "change": cid, "revision": 2, "packages": ["OrderService"]},
                 what=what or f"{title}.", decisions=[], direction={"fit": fit, "why": why},
                 summary=summary, comments=comments or [], for_you=[])


def _bug(ref: str, title: str, line: int) -> dict:
    return {"severity": "blocking", "title": title, "file": "OrderService:src/orders/cache.py",
            "line": line, "end_line": line + 2, "body": f"{title}: the request path can fail here.",
            "blocking": True, "ref": ref, "published": False}


def seed(now: datetime, *, accept: bool = True) -> list[dict]:
    from config import get_swarmws
    from bot_plugins.review import review_live
    from core.bots import ledger, store
    from core.bots.store import _write_json
    ws = Path(get_swarmws())
    folder = ws / "Bots" / BOT
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bot.yaml").write_text(
        "name: CR Bot\nkeeps: every change I am asked to review gets a careful first look\n"
        "inputs: [code_review]\ntriggers:\n  - input: code_review\nruntime:\n  home: local\nreport: none\n"
        "review:\n  every_change_from: [crux]\n",
        encoding="utf-8")
    (folder / "SOP.md").write_text("# SOP\n\nReview each change once; be specific.\n", encoding="utf-8")
    h = lambda n: now - timedelta(hours=n)  # noqa: E731
    if accept:
        # the person confirmed that it reviews every change days ago
        as_it_is, store._now = store._now, lambda: h(100).isoformat()
        try:
            store.accept(ws, BOT, inputs=["code_review"])
        finally:
            store._now = as_it_is
    records = [
        _line("wake", h(30), wake="w1", trigger={"kind": "input", "value": "code_review"}, outcome="done"),
        _line("wake", h(6), wake="w2", trigger={"kind": "input", "value": "code_review"}, outcome="done"),
        _review("CR-1001", h(5), title="Add retry to the order lookup", author="maria", summary="No problems found.",
                what="A lookup that times out is tried twice more, each after a longer wait."),
        _review("CR-1002", h(30), title="Rename the cache metrics", author="tom"),
        _review("CR-1003", h(50), title="Cache order totals", author="li", view="has-blocking",
                comments=[_bug("r2p2", "Cache never evicts", 40)]),
        _review("CR-1004", h(48), title="Bound the session map", author="maria", view="has-blocking",
                comments=[_bug("r2p2", "Missing size bound", 12)]),
        _review("CR-1005", h(4), title="Read the price from the new table", author="tom", view="has-blocking",
                what="The price of an order comes from the new price table instead of the old one.",
                comments=[_bug("r2p2", "Price can be null", 88)]),
        _review("CR-1006", h(3), title="Log the slow queries", author="li",
                what="Queries that take longer than a second are written to the log."),
        _review("CR-1007", h(70), title="Bump the client library", author="maria", status="merged"),
        _review("CR-1008", h(90), title="Fix a typo in the README", author=YOU, status="merged"),
        # given up on, a newer version out, and merged unfixed but fixed by a later change
        _review("CR-1009", h(20), title="Try the new queue client", author="maria"),
        _review("CR-1010", h(8), title="Page the order history", author="tom"),
        _review("CR-1011", h(60), title="Load the rates at start", author="li", view="has-blocking",
                comments=[_bug("r2p2", "Rates are read before they load", 21)]),
        # tried and found too large to read whole
        _line("review", h(8.8), stage="done", outcome="failed", thread=f"{SOURCE}:CR-1016@1", key=f"{SOURCE}:CR-1016",
              source=SOURCE, change="CR-1016", revision=1, unreadable=True, wake="w2",
              reason="the change cannot be read: too large"),
        _review("CR-1015", h(7), title="Keep a second copy of the rates", author="maria", fit="duplicate",
                why="CR-1011 already loads the rates at start; this adds a second copy to keep in step."),
    ]
    path = ledger.ledger_path(BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in sorted(records, key=lambda r: r["at"]):
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    fresh, old = h(0.05).isoformat(), h(2).isoformat()

    def check(verdict: str, why: str, *by: str) -> dict:
        return {"verdict": verdict, "at": h(1).isoformat(), "looked_at": h(1).isoformat(), "why": why, "sha": "",
                "seen": [], "by": [{"change": c, "url": f"{HOST}/r/{c}", "revision": None} for c in by]}

    def entry(status: str, at: str = fresh, details: dict | None = None, *, revision: int = 2, by: tuple = (),
              hours: float = 6, checks: dict | None = None, gates: list | None = None, met: bool = False,
              sent: bool = True, **more) -> dict:
        moved = h(hours).isoformat()
        return {"state": {"status": status, "approved": bool(by), "approved_by": list(by), "revision": revision,
                          "updated_at": moved, **({} if status == "open" else {"changed_at": moved})},
                "state_at": at, "facts": {}, "you": YOU, "queued": {}, "checks": checks or {},
                "gates": {"met": met, "checks": gates or [], "revision": revision, "at": at},
                "details": details or {}, "details_at": at, "refs": sorted(details or {}),
                "published": {ref: sent for ref in details or {}}, "error": "", "tried_at": at, **more}

    def queued(cid: str, title: str, author: str) -> dict:
        return {"title": title, "author": author, "url": f"{HOST}/r/{cid}"}
    detail = lambda fixed, replies=(): {"fixed": fixed, "content": "", "location": None,  # noqa: E731
                                        "replies": list(replies)}
    top = {**detail(False), "location": "TOP"}
    gate = lambda name, status, kind="": {"name": name, "kind": kind, "status": status}  # noqa: E731
    _write_json(review_live._path(BOT), {"v": review_live.VERSION, "changes": {
        f"{SOURCE}:CR-1001": entry("open", by=("ana",), hours=5.5),
        f"{SOURCE}:CR-1002": entry("open", old, hours=31),
        f"{SOURCE}:CR-1003": entry("merged", details={"r2p1": top, "r2p2": detail(False)}, hours=40, by=("ana",), sent=False,
                                   checks={"r2p2": check("there", "Entries are still only ever added.")}),
        f"{SOURCE}:CR-1004": entry("merged", details={"r2p1": top, "r2p2": detail(True, [
            {"author": "maria", "text": "Bounded at 1000."}])}, hours=44, by=(YOU, "ana")),
        f"{SOURCE}:CR-1005": entry("open", details={"r2p1": top, "r2p2": detail(False)}, hours=4.5,
                                   gates=[gate("Coverage", "blocked"), gate("Dry Run Build", "running", "build")]),
        # the person approved its first version by hand, and the author updated it since
        f"{SOURCE}:CR-1006": entry("open", hours=3.5, gates=[gate("Dry Run Build", "failed", "build")],
                                   approvals={"1": [YOU]}),
        # a note the person left by hand at the top of it, resolved since
        f"{SOURCE}:CR-1007": entry("merged", hours=69, by=(YOU,), own={"2": {"at": "", "comments": [
            {**top, "fixed": True, "ref": "r2p9", "blocking": False, "published": True,
             "content": "Say in the title which version."}]}}),
        f"{SOURCE}:CR-1008": entry("merged", hours=88, by=("ana",)),
        f"{SOURCE}:CR-1009": entry("abandoned", hours=2),
        # a newer version than the one the Bot reviewed, a while ago: its turn is next
        f"{SOURCE}:CR-1010": entry("open", revision=3, hours=0.4, met=True, by=("ana",)),
        f"{SOURCE}:CR-1011": entry("merged", details={"r2p1": top, "r2p2": detail(False)}, hours=50,
                                   checks={"r2p2": check("gone", "The rates are loaded before the first read now.", "CR-1012")}),
        f"{SOURCE}:CR-1015": entry("open", hours=7.5),
        # in the person's review queue, and not reviewed yet: just updated, and one that is too
        # large; and one merged without a review
        f"{SOURCE}:CR-1013": entry("open", revision=1, hours=0.1, queued=queued("CR-1013", "Split the order table", "tom")),
        f"{SOURCE}:CR-1016": entry("open", revision=1, hours=9, queued=queued("CR-1016", "Import the old order archive", "li")),
        f"{SOURCE}:CR-1014": entry("merged", revision=1, hours=10, by=(YOU,), own={"1": {"at": "", "comments": [
            {**detail(False), "ref": "r1p1", "blocking": False, "published": True, "content": "Name the limit.",
             "location": "OrderService:src/orders/limits.py::4::4:"}]}},
            queued=queued("CR-1014", "Raise the page limit", "maria")),
    }})
    return records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="also write the table the page reads to this file")
    args = ap.parse_args()
    if args.json:
        # before anything reads config: the fixture is made in a folder of its own
        scratch = Path(tempfile.mkdtemp(prefix="review-bot-fixture-"))
        os.environ["SWARM_DATA_DIR"] = str(scratch / "data")
        os.environ["SWARM_WORKSPACE"] = str(scratch / "ws")
    now = datetime.now(timezone.utc)
    seed(now, accept=not args.json)
    if args.json:
        from bot_plugins.review import review_live, review_table
        from core.bots import ledger
        table = review_table.rows(ledger.read_ledger(BOT), review_live.load(BOT), now=now,
                                  bot={"stable_after_s": 600},
                                  stale_s=review_live.stale_after_s(), late_s=review_live.late_after_s())
        table["refreshing"] = False
        Path(args.json).write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
