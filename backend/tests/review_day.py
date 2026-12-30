"""A working day of a review Bot on a clock that jumps (helper of test_bots_review_timing.py):
the real runtime (core/bots/triggers.run_timer_loop), the real ``crux`` source, wake, ledger
and live store, with a made-up review site and a review session that takes made-up time.

``JumpLoop`` is an event loop whose clock moves to the next timer as soon as nothing is left to
run, so a day takes seconds and every time in it is exact. Whatever would run on a thread runs
in place (``patch``), else the clock would jump past it.

``Site`` answers as the measured review site does (tests/test_bots_review_crux.FakeServer) from
a list of ``Change``: a change's revisions, what moves its last update without a new revision
(the build ends, an approval, a check), and its merge, each at its time. It counts every call.
"""
from __future__ import annotations

import asyncio
import random
import selectors
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from tests.test_bots_review_crux import ALIAS, HEADER, SEP, FakeServer, blob_url, SHA_A

#: when the made-up day starts
START = 1_800_000_000.0
MIN = 60.0


class _Jump(selectors.DefaultSelector):
    now = 0.0

    def select(self, timeout=None):
        got = super().select(0)
        if not got and timeout:
            self.now += timeout
        return got


class JumpLoop(asyncio.SelectorEventLoop):
    """The clock moves by itself to the next timer (module docstring)."""

    def __init__(self) -> None:
        self._jump = _Jump()
        super().__init__(self._jump)
        self._clock_resolution = 1e-6

    def time(self) -> float:
        return self._jump.now


def now() -> float:
    """The made-up time, in epoch seconds."""
    try:
        return START + asyncio.get_running_loop().time()
    except RuntimeError:
        return START


class _Datetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(now(), tz or timezone.utc) if tz else datetime.fromtimestamp(now())


def patch(monkeypatch) -> None:
    """The made-up clock in every module that reads one, and no thread (module docstring)."""
    from core import executors
    from bot_plugins.review import review, review_after_merge, review_live, review_table
    from core.bots import ledger, runner, store, triggers

    async def here(_pool, fn, *args):
        return fn(*args)

    async def in_place(fn, *args, **kw):
        return fn(*args, **kw)
    monkeypatch.setattr(executors, "run_in", here)
    monkeypatch.setattr(asyncio, "to_thread", in_place)
    for module in (ledger, review, review_live, review_table, runner, store, triggers):
        if hasattr(module, "datetime"):
            monkeypatch.setattr(module, "datetime", _Datetime)
    monkeypatch.setattr(review_after_merge, "start", lambda bot_id: None)
    monkeypatch.setitem(triggers._state, "running", False)
    for name in ("_checked", "_reconnected", "_held", "_running", "_again"):
        monkeypatch.setattr(triggers, name, {})
    for name in ("_rounds", "_started", "_singles", "_looks"):
        monkeypatch.setattr(review_live, name, {}, raising=False)


@dataclass
class Change:
    id: str
    #: when each revision was made (seconds into the day), the first one first
    made: list[float]
    #: what moves its last update and is no revision
    touched: list[float] = field(default_factory=list)
    merged: Optional[float] = None
    #: (when, who) approves the revision current then
    approved: list[tuple[float, str]] = field(default_factory=list)
    author: str = "alice"

    def revision(self, t: float) -> int:
        return sum(1 for m in self.made if m <= t)

    def touch(self, t: float) -> float:
        return max(x for x in (*self.made, *self.touched, *(a for a, _w in self.approved), self.merged or -1e9) if x <= t)

    def is_merged(self, t: float) -> bool:
        return self.merged is not None and self.merged <= t

    def approvers(self, t: float, revision: Optional[int] = None) -> list[str]:
        rev = revision or self.revision(t)
        return [w for a, w in self.approved if a <= t and self.revision(a) == rev]


#: how long the site takes to answer: the queue page, a change's own page, any other read
PAGE_S, OWN_PAGE_S, SINGLE_S = 2.0, 3.0, 0.7


class Site(FakeServer):
    def __init__(self, changes: list[Change]):
        super().__init__()
        self.all = {c.id: c for c in changes}
        #: (when, "page" | "single" | "other", what, change)
        self.log: list[tuple[float, str, str, str]] = []
        #: answers with a rate limit while the day is inside one of these
        self.limited: list[tuple[float, float]] = []
        self.blobs[blob_url("PkgA", SHA_A, "src/x.py")] = "x = 1\n"

    def _build(self, c: Change, t: float) -> None:
        self.add_change(c.id, c.revision(t), merged=c.is_merged(t), updated=START + c.touch(t))
        self.changes[c.id].update(createdAt=START + c.made[c.revision(t) - 1], author={"id": c.author})

    def _page(self, t: float) -> str:
        rows = []
        for c in self.all.values():
            if not c.revision(t):
                continue
            at = datetime.fromtimestamp(START + c.touch(t), timezone(timedelta(hours=-8)))
            rows.append(f"|[{c.author}][1]|[{c.id}][2]|[{c.revision(t)}][3]|[Change {c.id}][2]|"
                        f"{', '.join(c.approvers(t))}|{'SHIPPED' if c.is_merged(t) else 'OPEN'}|now{at:%Y-%m-%d %H:%M:%S} PST|")
        return "\n".join(["# Reviews", "", HEADER, SEP, *rows, "", f'**Metadata:** {{"cr_count":"({len(rows)})"}}'])

    async def call_tool(self, name, args, *, timeout=None):
        url = (args.get("urls") or [""])[0]
        action = str(args.get("action") or name)
        kind = "page" if "/to-user/" in url or "/from-user/" in url else \
            "single" if name == "CodeReviewReadActions" else "other"
        cid = str(args.get("cr") or args.get("crId") or (url.split("/reviews/")[-1].split("?")[0] if "CR-" in url else ""))
        self.log.append((now() - START, kind, action, cid))
        await asyncio.sleep(PAGE_S if kind == "page" else SINGLE_S if kind == "single" else OWN_PAGE_S)
        t = now() - START
        if any(a <= t < b for a, b in self.limited) and kind != "other":
            from core.mcp_stdio_client import McpToolError
            raise McpToolError("Request failed with status code 429: Too Many Requests")
        if kind == "page":
            self.queue = self._page(t)
        elif cid in self.all:
            self._build(self.all[cid], t)
        if action == "get-approval-status":
            by = self.all[cid].approvers(t, args.get("revision"))
            from tests.test_bots_review_crux import wrap
            return wrap({"content": {"status": "success", "data": {
                "approved": False, "allApprovals": [{"id": w} for w in by], "analyzers": []}}})
        return await super().call_tool(name, args, timeout=timeout)


def busy_day(seed: int = 7, hours: int = 9) -> list[Change]:
    """About thirty revisions as the measured week had them: one by one and in bursts of up to
    five (a person sends several changes at once), each followed by its build (3 to 9 minutes),
    a check and an approval, a third merged about ten to fourteen minutes after its last one."""
    rnd, out, t, n = random.Random(seed), [], 7 * MIN, 0
    while t < (hours - 1) * 60 * MIN:
        for _ in range(rnd.choice([1, 1, 1, 2, 3, 5])):
            n += 1
            made = [t + rnd.uniform(0, 90)]
            if rnd.random() < 0.3:
                made.append(made[0] + rnd.uniform(12, 50) * MIN)
            last = made[-1]
            touched = [m + rnd.uniform(3, 9) * MIN for m in made] + [last + rnd.uniform(0.4, 2.5) * MIN]
            out.append(Change(f"CR-{100000 + n}", made, touched, merged=last + rnd.uniform(10, 14) * MIN if rnd.random() < 0.35 else None,
                              approved=[(last + rnd.uniform(4, 9) * MIN, "ana")] if rnd.random() < 0.5 else []))
        t += rnd.expovariate(1 / (24 * MIN))
    return out


def past_week(count: int = 170, seed: int = 3) -> tuple[list[Change], dict[str, bool]]:
    """The changes the Bot reviewed in the six days before, merged since, and of the ones it
    commented on (six in ten) whether that comment was resolved after the merge (three in ten:
    after a merge hardly anybody resolves one)."""
    rnd, out, said = random.Random(seed), [], {}
    for n in range(count):
        at = -rnd.uniform(0.3, 6) * 86400
        out.append(Change(f"CR-{50000 + n}", [at], [at + 300], merged=at + 700))
        if rnd.random() < 0.6:
            said[out[-1].id] = rnd.random() < 0.3
    return out, said


def remember(site: "Site", week: tuple[list[Change], dict[str, bool]], bot: str) -> None:
    """Put *week* into the Bot's ledger and its comments on the review site."""
    import json
    from core.bots import ledger
    from tests.test_bots_review_crux_follow import comment
    changes, said = week
    path = ledger.ledger_path(bot)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for i, c in enumerate(sorted(changes, key=lambda c: c.made[0])):
            at = datetime.fromtimestamp(START + c.made[0] + 1000, timezone.utc).isoformat()
            refs = ["r1p1", "r1p2"] if c.id in said else []
            ref = {"source": "crux", "change": c.id, "revision": 1, "packages": ["PkgA"]}
            fh.write(json.dumps({
                "v": 1, "at": at, "bot": bot, "kind": "review", "stage": "done", "outcome": "done", "wake": f"old{i}",
                "thread": f"crux:{c.id}@1", "key": f"crux:{c.id}", "source": "crux", "change": c.id, "revision": 1,
                "url": "", "status": "open", "refs": refs, "blocking_refs": refs[1:], "top_ref": refs[0] if refs else None,
                "title": c.id, "author": "alice", "packages": ["PkgA"], "thread_ref": ref, "published": True,
                "drafted_at": at, "first_seen": at,
                "comments": [{"ref": r, "blocking": True, "title": "t", "body": "b", "file": "PkgA:src/x.py", "line": 1,
                              "end_line": 1, "severity": "blocking", "published": True} for r in refs[1:]]}) + "\n")
            if refs:
                site.comments[(c.id, 1)] = [{**comment(r, rev=1), "fixed": said[c.id]} for r in refs]


def review_time(rnd: random.Random) -> float:
    """How long one review's session takes: 1.4 minutes in the middle, some much longer."""
    return min(600.0, max(35.0, 70.0 * rnd.lognormvariate(0, 0.55)))


@dataclass
class Ran:
    #: (change, revision) -> when its review session started and ended (seconds into the day)
    started: dict = field(default_factory=dict)
    ended: dict = field(default_factory=dict)
    most_at_once: int = 0


def waits_of(changes: list[Change], times: dict) -> list[float]:
    """For each revision with a time in *times*, the seconds since it was made."""
    made = {(c.id, i + 1): m for c in changes for i, m in enumerate(c.made)}
    return sorted(at - made[k] for k, at in times.items() if k in made)


def share(values: list[float], p: float) -> float:
    return values[max(0, -(-int(len(values) * p * 100) // 100) - 1)] if values else float("nan")


def run(site: Site, hours: float, *, seed: int = 7) -> Ran:
    """Run the runtime over the made-up day; needs ``patch``, a ready Bot and the source
    registered. The session answers a clean review of the change it is asked about."""
    import re
    from core import unattended
    from core.bots import triggers
    from tests.test_bots_review import block
    out, rnd, at_once = Ran(), random.Random(seed), 0

    async def session(message: str, **_kw: Any):
        nonlocal at_once
        cid = re.search(r'"change": "([^"]+)"', message).group(1)
        rev = int(re.search(r'"revision": (\d+)', message).group(1))
        out.started.setdefault((cid, rev), now() - START)
        at_once += 1
        out.most_at_once = max(out.most_at_once, at_once)
        try:
            await asyncio.sleep(review_time(rnd))
        finally:
            at_once -= 1
        out.ended.setdefault((cid, rev), now() - START)
        return unattended.UnattendedRun(text=block(cid=cid, rev=rev, view="looks-good", summary="Fine."), session_id="s")
    was, unattended.run_unattended = unattended.run_unattended, session

    async def day() -> None:
        task = asyncio.get_running_loop().create_task(triggers.run_timer_loop(_Datetime.now))
        await asyncio.sleep(hours * 3600)
        task.cancel()
        await asyncio.gather(task, *triggers._tasks, return_exceptions=True)
    try:
        with asyncio.Runner(loop_factory=JumpLoop) as runner:
            runner.run(day())
    finally:
        unattended.run_unattended = was
    return out
