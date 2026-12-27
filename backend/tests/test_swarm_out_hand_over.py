"""A run whose session does nothing through its wakes moves to the Swarm Out session (design
docs/design/2026-12-27-hive-run-popup.md §3.1, invariants I1-I3).

Each test answers one question:
- I1: does an owner that did nothing through three re-wakes lose the run to the Swarm Out
  session, once, and does a session that works in any way (a turn, background work, a queued
  message, a message in the last three hours, a session table that cannot be read) keep it?
- I2: do the owner record, the plan with its other unsettled runs, the count and the decision
  record all follow; is the new owner told where the run came from every time it is told of
  the run; is the old one told once, and can it, and nobody else, take the run back?
- I3: is a run still woken once a day after the third re-wake, whoever answers for it; is it
  ``stuck`` without waiting on the person while the Swarm Out session has it, on the person
  only when it cannot move or its records go within days, and does neither come and go with
  each wake?
- with no Swarm Out session, is one started, once, and never a session the person left?

The session table is a real SQLite file (naive local times, as the app writes them); the
session router is a fake that writes a woken turn's rows and marks its digest seen.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import config
from core import (attention_authority as aa, restart_continue, session_pending, swarm_hub, swarm_out,
                  swarm_out_actor as act, swarm_out_follow as fol, swarm_out_plans as plans,
                  swarm_out_record as rc, swarm_out_settle as st, swarm_out_wake as wake, swarm_run)

DID, MATE, DONE, ELSE = "so_aaaaaaaaaaaa", "so_bbbbbbbbbbbb", "so_cccccccccccc", "so_dddddddddddd"
OLD, HUB, THIRD = "s-old00001", "s-hub00001", "s-third001"
PLAN = "pl_0123abcd"
H = 3600


class Router:
    def __init__(self, w):
        self.w, self.sent, self.busy, self.background, self.taken = w, [], set(), set(), {}
        self.accept = True

    def is_busy(self, sid):
        return sid in self.busy

    def get_unit(self, sid):
        return SimpleNamespace(has_background_work=sid in self.background)

    def run_conversation(self, **kw):
        self.sent.append(kw)

        async def gen():
            if not self.accept:
                return
            sid, cid = kw["session_id"], kw["client_id"]
            if cid in self.taken:
                yield {"type": "accepted", "sessionId": self.taken[cid], "duplicate": True}
                return
            if sid is None:
                sid = f"s-new{len(self.w.sessions):05d}"
                self.w.session(sid)
            self.taken[cid] = sid
            self.w.message(sid, "user", kw["user_message"])
            self.w.digest(sid)                       # the turn's own digest marks it seen
            self.w.message(sid, "assistant", "I looked at it.")
            yield {"type": "accepted", "sessionId": sid}
        return gen()

    def to(self, sid):
        return [k["user_message"] for k in self.sent if k["session_id"] == sid]


class World:
    def __init__(self, tmp, monkeypatch):
        self.dir, self.mp, self.t, self.sessions = tmp, monkeypatch, 1_800_000_000.0, []
        self.data = {"runs": [], "asks": [], "answered": []}
        self.db = sqlite3.connect(tmp / "data.db")
        self.db.executescript(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, user_id TEXT);"
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, created_at TEXT);"
            "CREATE INDEX idx_messages_session_created ON messages(session_id, created_at);"
            "CREATE TABLE channel_sessions (session_id TEXT);")
        self.router = Router(self)
        self.blocks = []

    def session(self, sid, person=None):
        self.sessions.append(sid)
        self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (sid, "T " + sid, person))
        self.db.commit()

    def message(self, sid, role, text, at=None):
        self.db.execute("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                        (sid, role, json.dumps([{"type": "text", "text": text}]),
                         datetime.fromtimestamp(self.t if at is None else at).isoformat()))
        self.db.commit()

    def tab(self, sid):
        (self.dir / "open_tabs.json").write_text(json.dumps(
            {"tabs": [{"id": swarm_hub.SWARM_OUT_TAB_ID, **({"sessionId": sid} if sid else {})}]}))

    def digest(self, sid):
        block, shown = fol.digest(sid)
        if block:
            fol.mark_seen(sid, shown, keep=fol.listed_ids())
            os.utime(fol._seen_path(sid), (self.t, self.t))     # written at this world's time
            self.blocks.append((sid, block))
        return block

    def step(self, hours=0.0):
        self.t += hours * H
        return asyncio.run(wake.wake_sessions(self.router))

    def exhaust(self, sid=OLD):
        """The first wake and the three re-wakes, the turn of each doing nothing."""
        assert self.step() == [sid]
        assert self.step() == []                       # seen: the count starts
        for n in range(1, wake.MAX_REWAKES + 1):
            assert self.step(3.01) == [sid], n

    def shown(self, did=DID):
        swarm_out.stamp_needs_person(self.data["runs"], self.data["asks"])
        r = next(r for r in self.data["runs"] if r["dispatch_id"] == did)
        out = (r.pop("stuck", False), r.pop("needs_person"))
        return out


def row(did=DID, owner=OLD, **kw):
    return {"dispatch_id": did, "hive_id": "h1", "session_id": "hs-" + did[-4:], "dispatched_from": owner,
            "title": "Fix the parser", "stage": "awaiting", "state": "stopped", "state_reason": "idle",
            "project_agent": {"returns": "commits"}, "settle": {"why_not": ["verdict"], "settled": None}, **kw}


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path / "state")
    world = World(tmp_path, monkeypatch)
    monkeypatch.setattr(swarm_out, "snapshot", lambda: world.data)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [dict(r) for r in reversed(world.data["runs"])])
    monkeypatch.setattr(rc, "observed", lambda d: {})
    monkeypatch.setattr(restart_continue, "waiting", lambda sid: False)
    monkeypatch.setattr(time, "time", lambda: world.t)
    monkeypatch.setattr(rc, "_now", lambda: datetime.fromtimestamp(world.t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    world.queued = set()

    async def pending(sid):
        return int(sid in world.queued)
    monkeypatch.setattr(session_pending, "count_pending", pending)
    for sid in (OLD, HUB, THIRD):
        world.session(sid)
    world.tab(HUB)
    world.data["runs"].append(row())
    yield world
    world.db.close()


def owner(did=DID, frm=OLD):
    return swarm_run.owner_of({"dispatch_id": did, "dispatched_from": frm})


def adoptions(did=DID):
    return [e for e in rc.entries(st.load(did)) if e["decision"] == "adopt"]


# ── I1 ───────────────────────────────────────────────────────────────────────

def test_an_owner_that_did_nothing_loses_the_run_once(w):
    w.exhaust()
    assert w.step(2.9) == [] and owner() == OLD          # its last wake may still be acted on
    assert w.step(0.2) == [HUB]                          # moved, and its new owner woken for it
    assert owner() == HUB
    (e,) = adoptions()
    assert (e["by"], e["why"], e["observed"]["from_session"]) == ("product", act.STALLED_WHY, OLD)
    assert DID not in wake._load_rewake()                # the count is the new owner's
    before = len(w.router.to(OLD))
    for _ in range(12):
        w.step(3.01)
    assert owner() == HUB and len(adoptions()) == 1      # never moved again
    assert len(w.router.to(OLD)) == before               # and the old one is not woken for it


def test_the_last_wake_gets_its_three_hours_even_with_no_message_to_show(w):
    w.exhaust()
    w.db.execute("UPDATE messages SET created_at = '2020-01-01T00:00:00' WHERE session_id = ?", (OLD,))
    w.db.commit()
    w.step(2.9)
    assert owner() == OLD
    w.step(0.2)
    assert owner() == HUB


WORKING = {
    "a turn open": lambda w: w.router.busy.add(OLD),
    "background work": lambda w: w.router.background.add(OLD),
    "a queued message": lambda w: w.queued.add(OLD),
    "a continuation due": lambda w: w.mp.setattr(restart_continue, "waiting", lambda sid: sid == OLD),
    "its wake still read": lambda w: w.mp.setattr(wake, "_DRAINING", {OLD}),
    "a message of the person's": lambda w: w.message(OLD, "user", "go on", w.t + 0.2 * H),
    "a message of its own": lambda w: w.message(OLD, "assistant", "still at it", w.t + 3.1 * H - 60),
    "no router answer": lambda w: w.mp.setattr(Router, "get_unit", lambda self, sid: 1 / 0),
}


@pytest.mark.parametrize("how", sorted(WORKING))
def test_a_session_that_works_never_loses_a_run(w, how):
    w.exhaust()
    WORKING[how](w)
    w.step(3.1)
    assert owner() == OLD and adoptions() == []
    assert w.shown() == (False, False)                   # not stuck, not the person's


@pytest.mark.parametrize("how", ["unreadable", "not a time", "not in it"])
def test_what_the_session_table_cannot_say_counts_as_working(w, how):
    w.exhaust()
    from core import swarm_out_owner
    assert swarm_out_owner.last_message_at(OLD) == pytest.approx(w.t, abs=1)   # local time read as such
    if how == "unreadable":
        def broken():
            raise sqlite3.OperationalError("disk I/O error")
        w.mp.setattr(swarm_out_owner, "_db", broken)
    elif how == "not a time":
        w.db.execute("UPDATE messages SET created_at = 'zz' WHERE session_id = ?", (OLD,))
        w.db.commit()
    else:
        w.mp.setattr(aa, "session_confirmed", lambda sid: True)
        w.db.execute("DELETE FROM sessions WHERE id = ?", (OLD,))
        w.db.commit()
    w.step(3.1)
    assert owner() == OLD


# ── I2 ───────────────────────────────────────────────────────────────────────

def _plan(w, session=OLD, pid=PLAN):
    from core import dispatch_plan
    packages = dispatch_plan.validate({"packages": [
        {"wp": f"W{i}", "title": f"t{i}", "brain": "B", "task": "x", "acceptance": "a", "execution": "native",
         "returns": "answer", "why": "w"} for i in range(1, 6)]}, session=True)
    plans._write(plans._path(pid), {"plan": pid, "session": session, "person": "", "title": "P",
                                     "packages": packages, "created_at": "2026-12-27T00:00:00Z",
                                     "updated_at": "2026-12-27T00:00:00Z", "rev": 1})


def _plan_owner():
    return plans.owner(plans.load(PLAN))


def test_the_plan_moves_with_its_unsettled_runs_of_the_old_session(w):
    _plan(w)
    _plan(w, pid="pl_ffffffff")                          # another open plan of the old session's
    running = {"stage": "running", "state": "running", "state_reason": "streaming"}
    w.data["runs"][:] = [row(plan=PLAN, wp="W1"), row(MATE, plan=PLAN, wp="W2", **running),
                         row(DONE, plan=PLAN, wp="W3", stage="accepted",
                             settle={"why_not": [], "settled": {"outcome": "passed"}}),
                         row(ELSE, THIRD, plan=PLAN, wp="W4", **running),
                         row("so_eeeeeeeeeeee", **running)]            # the old session's, of no plan
    st._update(DONE, lambda rec: rec.update(settled={"outcome": "passed"}))
    fol.mark_seen(OLD, fol.digest(OLD)[1])
    assert w.step() == []
    for _ in range(3):
        assert w.step(3.01) == [OLD]
    w.step(3.1)
    assert _plan_owner() == HUB and swarm_run.handed_over(PLAN)["from"] == OLD
    assert plans.owner(plans.load("pl_ffffffff")) == OLD
    assert (owner(), owner(MATE)) == (HUB, HUB)
    assert owner(DONE) == OLD and owner(ELSE, THIRD) == THIRD and owner("so_eeeeeeeeeeee") == OLD
    assert len(adoptions(MATE)) == 1 and adoptions(MATE)[0]["by"] == "product"
    # the plan's next package is the new owner's to send
    plans.check_dispatch(PLAN, "W5", HUB, plans.load(PLAN)["packages"][4])
    # and it comes back with a run the old session takes back
    assert plans.adopt_plan(w.data["runs"][0], THIRD) is None
    assert plans.adopt_plan(w.data["runs"][0], OLD) == PLAN and _plan_owner() == OLD


def test_a_move_cut_off_after_the_plan_finishes_on_the_next_pass(w):
    _plan(w)
    w.data["runs"][:] = [row(plan=PLAN, wp="W1"), row(MATE, plan=PLAN, wp="W2", stage="running", state="running")]
    fol.mark_seen(OLD, fol.digest(OLD)[1])
    w.step()
    for _ in range(3):
        w.step(3.01)
    real = act.adopt

    def dies(*a):
        raise OSError("disk full")
    w.mp.setattr(act, "adopt", dies)
    w.step(3.1)
    assert _plan_owner() == HUB and owner() == OLD       # cut off: the plan moved, no run did
    w.mp.setattr(act, "adopt", real)
    w.step(0.02)
    assert (owner(), owner(MATE)) == (HUB, HUB)


def test_a_plan_of_another_session_stays_when_a_run_of_it_moves(w):
    _plan(w, THIRD)
    w.data["runs"][:] = [row(plan=PLAN, wp="W1")]
    w.exhaust()
    w.step(3.1)
    assert owner() == HUB and _plan_owner() == THIRD


def test_a_run_another_session_took_meanwhile_is_left_to_it(w):
    w.data["runs"].append(row(MATE))
    w.exhaust()
    real = swarm_run.set_owner

    def raced(did, session, previous, by, at):
        real(did, THIRD, previous, "agent", at)          # another session writes first
        w.mp.setattr(swarm_run, "set_owner", real)
        return real(did, session, previous, by, at)
    w.mp.setattr(swarm_run, "set_owner", raced)
    w.step(3.1)
    assert owner() == THIRD and adoptions() == []
    assert owner(MATE) == HUB                            # the pass goes on to the next run


def test_the_new_owner_is_told_where_the_run_came_from_every_time(w):
    w.exhaust()
    w.blocks.clear()
    w.step(3.1)
    def notes(text):
        return f"taken over from session {OLD}" in text and "do not land the version the Hive returned" in text \
            and f"swarm_out read {DID}" in text and f'--in session --query "{DID}"' in text
    (sid, block), = w.blocks
    assert sid == HUB and notes(block)
    # a later change of the run: its line says it again
    w.data["runs"][0].update(stage="stopped", why="interrupted")
    assert notes(w.digest(HUB))
    # and so does every re-wake, which has no digest line
    w.step()
    for n in (3.01, 3.01, 3.01, 24.1, 24.1):
        assert w.step(n) == [HUB]
        assert notes(w.router.to(HUB)[-1])
    # nothing is left to do on it once it settled
    w.data["runs"][0].update(stage="closed", settle={"why_not": [], "settled": {"outcome": "abandoned"}})
    assert "taken over" not in w.digest(HUB)


def test_a_run_nobody_moved_has_no_note(w):
    w.exhaust()
    assert not any("taken over" in b or "moved away" in b for _s, b in w.blocks)
    assert not any("taken over" in t for t in w.router.to(OLD))
    swarm_run.set_owner(DID, THIRD, OLD, "agent", "2026-12-27T00:00:00Z")   # an ordinary adoption
    assert "taken over" not in w.digest(THIRD) and w.digest(OLD) is None


def test_the_hub_that_had_seen_the_run_is_woken_for_it_again(w):
    """The run went to the Swarm Out session, back, and there again: the same state of the
    run it has seen, but it is its own once more."""
    w.exhaust()
    assert w.step(3.1) == [HUB]
    act.adopt(DID, OLD, HUB, "agent", "the person said go on")
    w.digest(OLD)
    w.step()
    for _ in range(3):
        assert w.step(3.01) == [OLD]
    assert w.step(3.1) == [HUB]
    assert "taken over" in w.blocks[-1][1]


def test_the_old_owner_is_told_once(w):
    w.exhaust()
    w.step(3.1)
    block = w.digest(OLD)
    assert fol.MOVED_HEAD in block and DID in block and f"swarm_out adopt {DID}" in block
    assert "Do not change its code" in block and block.startswith(fol.DIGEST_HEADER)
    assert w.digest(OLD) is None
    w.data["runs"][0].update(stage="stopped")            # a later change of it is not its news
    assert w.digest(OLD) is None and w.digest(THIRD) is None
    # with runs of its own in the block too
    w.data["runs"].append(row(MATE))
    swarm_run.set_owner(DID, HUB, HUB, "product", "x")   # not from this session: nothing to tell
    assert fol.MOVED_HEAD not in w.digest(OLD)


def test_the_old_owner_of_a_run_settled_since_is_not_offered_it_back(w):
    w.exhaust()
    w.step(3.1)
    w.data["runs"][0].update(stage="closed", settle={"why_not": [], "settled": {"outcome": "abandoned"}})
    block = w.digest(OLD)
    assert DID in block and "Do not change its code" in block and "adopt" not in block
    assert w.digest(OLD) is None


def _rows(w, sid):
    return w.db.execute("SELECT COUNT(*) FROM messages WHERE session_id = ?", (sid,)).fetchone()[0]


def test_a_run_taken_back_wakes_its_session_as_before(w):
    """The run's state is the one its session was woken for once already: each wake must
    start a turn (the send ledger answers an id it took before without running anything)."""
    w.exhaust()
    w.step(3.1)
    w.digest(OLD)                                        # the turn in which it takes the run back
    act.adopt(DID, OLD, HUB, "agent", "the person asked me to go on")
    for n, hours in enumerate((0.02, 3.02, 3.02, 3.02)):
        if n == 1:
            assert w.step() == []                        # seen by the first: the count starts
        before = _rows(w, OLD)
        assert w.step(hours) == [OLD] and _rows(w, OLD) == before + 2, n
    assert wake._load_rewake()[DID]["wakes"] == 3
    assert w.step(3.1) == [HUB] and owner() == HUB       # and it moves again only after those


def test_a_run_given_back_before_the_move_was_said_wakes_its_session_as_before(w):
    """The person hands the runs of the Swarm Out session to the one that had lost this one,
    which was not shown the move: it has seen the run as it is, and its count starts over."""
    w.exhaust()
    w.step(3.1)
    assert act.hand_over(HUB, OLD, w.data["runs"]) == [DID]
    assert w.step() == []
    for n in range(3):
        before = _rows(w, OLD)
        assert w.step(3.02) == [OLD] and _rows(w, OLD) == before + 2, n
    assert w.step(3.1) == [HUB]


@pytest.mark.parametrize("reason", ["hive_updating", "probe_failed"])
def test_a_read_that_says_nothing_does_not_restart_the_count(w, reason):
    r = w.data["runs"][0]
    r["dispatched_from"] = HUB
    known = {k: r[k] for k in ("state", "state_reason")}

    def slow_probe():
        r.update(state="unknown", state_reason=reason)
        got = (w.step(0.01), w.shown())
        r.update(known)
        assert w.step(0.01) == []
        return got
    assert w.step() == [HUB] and w.step() == []
    for n in range(1, 4):
        assert w.step(3.01) == [HUB], n
        assert wake._load_rewake()[DID]["wakes"] == n
        assert slow_probe() == ([], (False, False))      # its state is not known now
        assert wake._load_rewake()[DID]["wakes"] == n
        assert w.shown() == (n == 3, False)
    before = _rows(w, HUB)
    assert w.step(24) == [HUB] and _rows(w, HUB) == before + 2


def test_a_change_while_its_hive_does_not_answer_is_not_the_state_it_was_woken_for(w):
    """The person asked for a revert while the Hive updates: the three wakes were about
    another state, so the run stays with the session that has not been told of it."""
    w.exhaust()
    r = w.data["runs"][0]
    r.update(state="unknown", state_reason="hive_updating", why="revert", funnel={"ask": {"state": "revert"}})
    assert wake.exhausted(w.data) == []
    w.step(3.1)
    assert owner() == OLD
    r.update(state="stopped", state_reason="idle")
    assert w.step(0.02) == [OLD] and owner() == OLD


def test_a_run_back_in_an_earlier_state_wakes_its_session_again(w):
    r = w.data["runs"][0]
    for stage in ("awaiting", "stopped", "awaiting", "stopped"):
        r["stage"] = stage
        before = _rows(w, OLD)
        assert w.step(0.02) == [OLD] and _rows(w, OLD) == before + 2, stage


def test_a_wake_whose_turn_has_not_shown_the_run_yet_is_the_same_send(w):
    w.mp.setattr(World, "digest", lambda self, sid: None)
    w.step(), w.step(0.02), w.step(0.02)
    assert len({k["client_id"] for k in w.router.sent}) == 1 and _rows(w, OLD) == 2


def _agent(sid):
    return act.actor("agent", sid, "the person asked me to go on")


def test_only_the_session_it_was_taken_from_takes_it_back(w):
    r = w.data["runs"][0]
    assert "still exists" in act.adopt_blocker(_agent(THIRD), r)
    w.exhaust()
    w.step(3.1)
    assert "another session" in act.row_blocker(_agent(OLD), "discard", r)
    assert "still exists" in act.adopt_blocker(_agent(THIRD), r)
    assert act.adopt_blocker(_agent(OLD), r) is None
    # through the command's own route
    from core.caller_identity import Caller
    from routers import swarm_out as route

    async def run_row(d):
        return r
    w.mp.setattr(swarm_out, "run_row", run_row)
    w.mp.setattr(swarm_out, "_refresh_soon", lambda: None)
    out = asyncio.run(route.run_adopt(DID, route.ActorBody(why="the person asked me to go on"),
                                      SimpleNamespace(state=SimpleNamespace(caller=Caller("agent", OLD)))))
    assert out == {"adopted": True, "from_session": HUB} and owner() == OLD
    assert swarm_run.handed_over(DID) is None
    # taken back by its own command: the Swarm Out session has no such way back
    assert "still exists" in act.adopt_blocker(_agent(HUB), r)
    assert "still exists" in act.adopt_blocker(_agent(THIRD), r)


def test_the_persons_new_session_in_the_tab_keeps_the_history(w):
    w.exhaust()
    w.step(3.1)
    moved = act.hand_over(HUB, THIRD, w.data["runs"])    # New session in the Swarm Out tab
    assert moved == [DID] and owner() == THIRD
    assert f"taken over from session {OLD}" in w.digest(THIRD)
    assert DID in w.digest(OLD) and act.adopt_blocker(_agent(OLD), w.data["runs"][0]) is None
    # handed to the very session it came from: an ordinary owner again
    act.hand_over(THIRD, OLD, w.data["runs"])
    assert owner() == OLD and swarm_run.handed_over(DID) is None


# ── I3 ───────────────────────────────────────────────────────────────────────

def test_the_swarm_out_sessions_own_run_is_stuck_never_the_persons_and_woken_daily(w):
    w.data["runs"][0]["dispatched_from"] = HUB
    w.exhaust(HUB)
    # from the third wake on, whatever the time since: it does not come and go
    for hours in (0, 0.5, 2, 3, 17):
        assert w.step(hours) == [], hours
        assert w.shown() == (True, False), hours
    for n in range(3):                                   # once a day, with no end but the run's own
        assert w.step(24 - 22.5 if n == 0 else 24.01) == [HUB]
        assert "for 24 hours or more" in w.router.to(HUB)[-1]
        assert w.shown() == (True, False)
        assert w.step(1) == []
        w.t -= 1 * H
    assert owner(frm=HUB) == HUB and adoptions() == []
    w.data["runs"][0].update(stage="stopped")            # it moved: a new state counts anew
    assert w.shown() == (False, False)
    w.data["runs"][0].update(stage="closed", settle={"why_not": [], "settled": {"outcome": "expired"}})
    w.digest(HUB)
    assert w.step(48) == []                              # settled: no one is woken any more


def test_a_working_owner_past_its_wakes_is_woken_daily_too(w):
    w.exhaust()
    for _ in range(7):
        w.message(OLD, "assistant", "still at it")
        assert w.step(2.9) == []
    w.message(OLD, "assistant", "still at it")
    assert w.step(2.9) == [] and w.shown() == (False, False)
    w.message(OLD, "assistant", "still at it")
    assert w.step(0.9) == [OLD] and owner() == OLD       # 24 hours after the third


@pytest.mark.parametrize("person", ["someone-else", act.UNKNOWN_PERSON])
def test_a_run_that_cannot_move_is_the_persons_and_still_woken(w, person):
    w.data["runs"][0]["dispatched_person"] = person
    w.exhaust()
    assert w.shown() == (True, True)                     # at once, and it stays so
    assert w.step(3.1) == [] and owner() == OLD
    assert w.shown() == (True, True)
    assert w.step(21) == [OLD] and w.shown() == (True, True)


@pytest.mark.parametrize("who", [OLD, HUB])
def test_records_that_go_within_days_are_the_persons_whoever_has_the_run(w, who):
    w.data["runs"][0].update(dispatched_from=who, cleanup_soon=True)
    assert w.shown() == (False, False)                   # not before its wakes are used up
    w.exhaust(who)
    assert w.shown() == (True, True)


def test_a_moved_run_is_nobodys_problem_until_the_new_owner_did_nothing_too(w):
    w.exhaust()
    assert w.shown() == (False, False)                   # about to move: not stuck
    w.step(3.1)
    assert w.shown() == (False, False)
    w.step()
    for _ in range(3):
        assert w.step(3.01) == [HUB]
    assert w.shown() == (True, False)


# ── no Swarm Out session ─────────────────────────────────────────────────────

def test_with_no_swarm_out_session_one_is_started_for_it(w):
    w.tab(None)
    w.exhaust()
    n = len(w.router.sent)
    w.step(3.1)
    first = w.router.sent[n]
    assert first["session_id"] is None and first["user_message"] == wake.HAND_OVER_TEXT
    assert wake.is_wake_text(first["user_message"]) and first["input_origin"] == "system"
    meta = first["row_metadata"]
    assert meta["origin"] == "wake" and meta["wake"]["dispatches"][0]["id"] == DID
    new = owner()
    assert new.startswith("s-new") and swarm_hub.find() == new
    w.step(0.02)
    assert any(s == new and "taken over from session" in b for s, b in w.blocks)   # and is told of it
    assert sum(k["session_id"] is None for k in w.router.sent) == 1


def test_a_start_that_was_not_taken_is_the_same_send_again_and_the_wakes_go_on(w):
    w.tab(None)
    w.data["runs"].append(row(MATE, THIRD))
    w.step(), w.step()
    for _ in range(3):
        w.step(3.01)
    w.router.accept = False
    w.mp.setattr(swarm_hub, "ACCEPT_WAIT_S", 0.01)
    w.data["runs"][1].update(stage="stopped")            # news for the other session
    n = len(w.router.sent)
    w.step(3.1)
    assert owner() == OLD
    tried = w.router.sent[n]
    assert tried["session_id"] is None
    assert any(k["session_id"] == THIRD for k in w.router.sent[n:])   # the pass went on
    w.router.accept = True
    w.step(0.02)
    again = [k for k in w.router.sent[n + 1:] if k["session_id"] is None]
    assert again[0]["client_id"] == tried["client_id"] and owner().startswith("s-new")


def test_a_session_the_person_left_is_never_written_to_again(w):
    """The run's own start was taken before, by a session the person has since left (New
    session in the tab): the same run in the same state starts another one."""
    w.tab(None)
    w.exhaust()
    real = wake._stalled
    asked = []

    async def once(router, sid):                         # it moved while the session started
        asked.append(sid)
        return len(asked) == 1 and await real(router, sid)
    w.mp.setattr(wake, "_stalled", once)
    w.step(3.1)
    left = swarm_hub.pending()
    assert left and owner() == OLD                       # started, and the run stayed
    w.mp.setattr(wake, "_stalled", real)
    swarm_hub.adopt(left)                                # shown in the tab, then left
    w.step(0.02)
    assert owner() not in (OLD, left) and owner().startswith("s-new")
