"""A Bot's weekly report (design docs/design/2026-11-27-bots.md §6.4: "每周 — 周报，放在 Bot 页上").

``weekly_report(bot_id)`` is read from the Bot's ledger when the Bot page is opened
(``routers.bots``): nothing is written for it and no model is called. Over the last
``DAYS`` days:

- ``wakes``: how many, by outcome (``quiet`` / ``done`` / ``failed``);
- ``threads``: the distinct threads the Bot read;
- ``actions``: how many of each action ran (verdict ``allow``), were prepared for the
  person (``hold``) or refused, and ``drafts``: the drafts it prepared;
- ``messages``: its messages to the person that were delivered, and ``digests`` among them;
- ``measures``: each measure's first and last reading in the window, and how many.

Public: ``DAYS``, ``weekly_report``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

DAYS = 7


def weekly_report(bot_id: str, records: Optional[list[dict]] = None,
                  now: Optional[datetime] = None) -> dict:
    """The report of the last ``DAYS`` days (module docstring). Blocking (a file read)."""
    from core.bots import ledger
    records = ledger.read_ledger(bot_id) if records is None else records
    until = now or datetime.now(timezone.utc)
    since = (until - timedelta(days=DAYS)).isoformat()
    wakes = [r for r in records if r.get("kind") == "wake" and str(r.get("at") or "") >= since]
    outcomes = {k: 0 for k in ("quiet", "done", "failed")}
    threads: set[str] = set()
    actions: dict[str, dict[str, int]] = {}
    drafts = messages = digests = 0
    measures: dict[str, dict] = {}
    for w in wakes:
        if w.get("outcome") in outcomes:
            outcomes[w["outcome"]] += 1
        threads.update(str(t.get("thread")) for t in w.get("threads") or [] if isinstance(t, dict))
        for a in w.get("actions") or []:
            if not isinstance(a, dict):
                continue
            row = actions.setdefault(str(a.get("action")), {"allow": 0, "hold": 0, "refuse": 0})
            if a.get("verdict") in row:
                row[a["verdict"]] += 1
            if a.get("action") == "draft_reply" and str(a.get("result") or "").startswith("draft prepared"):
                drafts += 1
        dm = w.get("dm")
        if isinstance(dm, dict) and dm.get("delivered"):
            messages += 1
            digests += bool(dm.get("digest"))
        for name, value in (w.get("measures") or {}).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            m = measures.setdefault(name, {"first": value, "last": value, "n": 0})
            m["last"] = value
            m["n"] += 1
    return {"days": DAYS, "since": since, "wakes": outcomes, "threads": len(threads),
            "actions": actions, "drafts": drafts, "messages": messages, "digests": digests,
            "measures": measures}
