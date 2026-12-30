"""A review Bot with a week of made-up reviews and the live state its runtime keeps
(core/bots/review_live), for the walk that opens its Work page (start state
``review-bot``, targets/app.yaml). Run from backend/ by the start state; it writes the
Bot's folder in the workspace and its ledger and store under the app data folder.

The changes, people and packages are made up. The shapes are the backend's own: each
review line is what core/bots/review writes, the store what review_live writes.

Usage: python seed.py [--json <path>]  (``--json``: write the table the page reads,
review_table.rows, for the page's unit test fixture
desktop/src/components/layout/__fixtures__/bot-reviews.json; it seeds a temporary data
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


def _line(kind: str, at: datetime, **fields) -> dict:
    return {**fields, "v": 1, "at": at.isoformat(), "bot": BOT, "kind": kind}


def _review(cid: str, at: datetime, *, title: str, author: str, status: str = "open",
            comments: list | None = None, for_you: list | None = None, view: str = "looks-good",
            summary: str = "", fit: str = "aligned") -> dict:
    refs = ["r2p1"] + [c["ref"] for c in comments or [] if c.get("ref")]
    return _line("review", at, stage="done", outcome="done", thread=f"{SOURCE}:{cid}@2",
                 key=f"{SOURCE}:{cid}", source=SOURCE, change=cid, revision=2,
                 url=f"{HOST}/r/{cid}", status=status, view=view, refs=refs if comments else [],
                 top_ref="r2p1" if comments else None, published=bool(comments),
                 title=title, author=author, created_at=(at - timedelta(hours=2)).isoformat(),
                 packages=["OrderService"],
                 thread_ref={"source": SOURCE, "change": cid, "revision": 2, "packages": ["OrderService"]},
                 what=f"{title}.", decisions=[], direction={"fit": fit, "why": "Matches the service's design."},
                 summary=summary, comments=comments or [], for_you=for_you or [])


def _bug(ref: str, title: str, line: int) -> dict:
    return {"severity": "blocking", "title": title, "file": "OrderService:src/orders/cache.py",
            "line": line, "end_line": line + 2, "body": f"{title}: the request path can fail here.",
            "blocking": True, "ref": ref, "published": True}


def seed(now: datetime, *, accept: bool = True) -> list[dict]:
    from config import get_swarmws
    from core.bots import ledger, review_live, store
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
    if accept:
        store.accept(ws, BOT, inputs=["code_review"])
    h = lambda n: now - timedelta(hours=n)  # noqa: E731
    records = [
        _line("wake", h(30), wake="w1", trigger={"kind": "input", "value": "code_review"}, outcome="done"),
        _line("wake", h(6), wake="w2", trigger={"kind": "input", "value": "code_review"}, outcome="done"),
        _review("CR-1001", h(5), title="Add retry to the order lookup", author="maria", summary="No problems found."),
        _review("CR-1002", h(30), title="Rename the cache metrics", author="tom"),
        _review("CR-1003", h(50), title="Cache order totals", author="li", status="open", view="has-blocking",
                comments=[_bug("r2p2", "Cache never evicts", 40)]),
        _review("CR-1004", h(48), title="Bound the session map", author="maria", view="has-blocking",
                comments=[_bug("r2p2", "Missing size bound", 12)]),
        _review("CR-1005", h(4), title="Read the price from the new table", author="tom", view="has-blocking",
                comments=[_bug("r2p2", "Price can be null", 88)]),
        _review("CR-1006", h(3), title="Log the slow queries", author="li",
                for_you=[{"severity": "non-blocking", "confidence": 6, "title": "Log line holds the customer id",
                          "file": "OrderService:src/orders/log.py", "line": 7, "end_line": 7,
                          "body": "The id may count as personal data in this log."}]),
        _review("CR-1007", h(70), title="Bump the client library", author="maria", status="merged"),
        _review("CR-1008", h(90), title="Fix a typo in the README", author="tom", status="merged"),
        # given up on, a newer version out, and merged unfixed but fixed by a later change
        _review("CR-1009", h(20), title="Try the new queue client", author="maria"),
        _review("CR-1010", h(8), title="Page the order history", author="tom"),
        _review("CR-1011", h(60), title="Load the rates at start", author="li", view="has-blocking",
                comments=[_bug("r2p2", "Rates are read before they load", 21)]),
    ]
    path = ledger.ledger_path(BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in sorted(records, key=lambda r: r["at"]):
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    fresh, old = h(0.05).isoformat(), h(2).isoformat()

    def news(what: str, at: datetime, revision: int | None = None) -> dict:
        return {"what": what, "at": at.isoformat(), "seen": at.isoformat(), "by": [], "revision": revision}

    def check(verdict: str, why: str, *by: str) -> dict:
        return {"verdict": verdict, "at": h(1).isoformat(), "looked_at": h(1).isoformat(), "why": why, "sha": "",
                "seen": [], "by": [{"change": c, "url": f"{HOST}/r/{c}", "revision": None} for c in by]}

    def entry(status: str, at: str, details: dict | None = None, *, revision: int = 2, changes: tuple = (),
              checks: dict | None = None) -> dict:
        return {"state": {"status": status, "approved": False, "revision": revision}, "state_at": at, "facts": {},
                "changes": list(changes), "checks": checks or {},
                "details": details or {}, "details_at": at, "refs": sorted(details or {}), "error": "",
                "tried_at": at}
    detail = lambda fixed, replies=(): {"fixed": fixed, "content": "", "location": None,  # noqa: E731
                                        "replies": list(replies)}
    _write_json(review_live._path(BOT), {"v": review_live.VERSION, "changes": {
        f"{SOURCE}:CR-1001": entry("open", fresh),
        f"{SOURCE}:CR-1002": entry("open", old),
        f"{SOURCE}:CR-1003": entry("merged", fresh, {"r2p1": {**detail(False), "location": "TOP"}, "r2p2": detail(False)},
                                   changes=(news("merged", h(40)),),
                                   checks={"r2p2": check("there", "Entries are still only ever added.")}),
        f"{SOURCE}:CR-1004": entry("merged", fresh, {"r2p1": {**detail(False), "location": "TOP"},
                                                     "r2p2": detail(True, [{"author": "maria", "text": "Bounded at 1000."}])}),
        f"{SOURCE}:CR-1005": entry("open", fresh, {"r2p1": {**detail(False), "location": "TOP"}, "r2p2": detail(False)}),
        f"{SOURCE}:CR-1006": entry("open", fresh),
        f"{SOURCE}:CR-1009": entry("abandoned", fresh, changes=(news("cancelled", h(2)),)),
        f"{SOURCE}:CR-1010": entry("open", fresh, revision=3, changes=(news("revision", h(1), 3),)),
        f"{SOURCE}:CR-1011": entry("merged", fresh, {"r2p1": {**detail(False), "location": "TOP"}, "r2p2": detail(False)},
                                   changes=(news("merged", h(50)),),
                                   checks={"r2p2": check("gone", "The rates are loaded before the first read now.", "CR-1012")}),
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
        from core.bots import ledger, review_live, review_table
        table = review_table.rows(ledger.read_ledger(BOT), review_live.load(BOT), now=now,
                                  stale_s=review_live.stale_after_s(), late_s=review_live.late_after_s())
        table["refreshing"] = False
        Path(args.json).write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
