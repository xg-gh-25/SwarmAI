"""core/canvas_comments and core/canvas_turn: comments from draft to outcome, and what a
turn's end does.

Methodology: the real stores under conftest's tmp data dir, real git for the diffs, the
real SessionRouter with its real database and drain worker; only the CLI (SessionUnit.send)
is scripted.

Questions:
- is an outcome decided at the comment's own lines, mapped through the diff (lines added
  above, inside, at the edges; CRLF; a file gone; HTML, regions, cells and files with no
  version left to the app);
- are the limits, the states and repeated requests kept, and an unreadable file set aside;
- are the comments of a message that was cancelled or handed back pending again;
- does a turn's end version what a program wrote, after ``turn_end``, without delaying or
  failing the turn; does a batch settle at the end of the turn that READ its message, not
  of the one it waited behind, not of one in which the model said nothing?
"""
from __future__ import annotations

import asyncio
import json
import uuid
from unittest.mock import AsyncMock

from types import SimpleNamespace

import pytest

from core import canvas_comments as cc
from core import canvas_turn, output_versions as ov, session_outputs
from core.session_unit import SessionState
from tests.test_turn_liveness_p1 import (  # noqa: F401 — the shared harness and its fixtures
    _patched, _router, _shut_down_routers, _stop_drain, _wait, hub)


def _history(path):
    return ov.history_now(path)[0]


LINES = "".join(f"line {i}\n" for i in range(1, 21))


@pytest.fixture(autouse=True)
def ws(tmp_path, monkeypatch):
    d = tmp_path / "ws"
    d.mkdir()
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: d)
    monkeypatch.setattr(ov, "_CACHE", {})
    return d


def _sent(sid, f, anchor, client="m1"):
    c = cc.put(sid, str(f), "do this", anchor)
    cc.mark_sent(sid, [c["id"]], client, {str(f): ov.save_for_comments(str(f))})
    return c["id"]


def _settle(sid, *ids):
    cc.settle(sid, ids, {v: cc.changed_lines(v) for v in cc.to_compare(sid, ids)})


def _state(sid, cid):
    c = next(c for c in cc.read(sid) if c["id"] == cid)
    return c["state"], bool(c.get("settled_at"))


# ── changed here? ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("new,anchor,want", [
    ("new top\nand more\n" + LINES, (5, 6), "unchanged"),             # added above: moved
    (LINES.replace("line 4\n", "line 4\nadded\n"), (5, 6), "unchanged"),   # right above it
    (LINES.replace("line 6\n", "line 6\nadded\n"), (5, 6), "unchanged"),   # right below it
    (LINES.replace("line 5\n", "line 5\nadded\n"), (5, 6), "changed"),     # between its lines
    (LINES.replace("line 6\n", "line six\n"), (5, 6), "changed"),
    (LINES.replace("line 6\n", ""), (5, 6), "changed"),
    (LINES.replace("line 4\n", ""), (5, 6), "unchanged"),
    (LINES.replace("line 7\n", "x\n"), (5, 6), "unchanged"),
    ("top\n" + LINES.replace("line 5\n", "x\n"), (5, 5), "changed"),
    (LINES.replace("\n", "\r\n"), (5, 6), "unchanged"),               # line endings only
    (LINES + "end\n", (20, 20), "unchanged"),
    ("", (1, 1), "changed"),
])
def test_a_text_comment_is_compared_at_its_own_lines(ws, new, anchor, want):
    f = ws / "a.md"
    f.write_text(LINES)
    cid = _sent("s1", f, {"kind": "text", "line_start": anchor[0], "line_end": anchor[1]})
    f.write_bytes(new.encode())
    _settle("s1", "m1")
    assert _state("s1", cid) == (want, True)


def test_only_the_batches_that_were_read_settle(ws):
    f = ws / "a.md"
    f.write_text(LINES)
    a, b = _sent("s1", f, {"kind": "file"}, "m1"), _sent("s1", f, {"kind": "file"}, "m2")
    _settle("s1", "m1")
    assert _state("s1", a) == ("unchanged", True) and _state("s1", b) == ("sent", False)


def test_the_same_file_and_a_deleted_one(ws):
    f, g = ws / "a.md", ws / "b.md"
    f.write_text(LINES)
    g.write_text(LINES)
    a, whole = _sent("s1", f, {"kind": "block", "line_start": 3}), _sent("s1", f, {"kind": "file"})
    b = _sent("s1", g, {"kind": "block", "line_start": 3})
    g.unlink()
    _settle("s1", "m1")
    assert [_state("s1", i) for i in (a, whole, b)] == [
        ("unchanged", True), ("unchanged", True), ("changed", True)]


@pytest.mark.parametrize("name,anchor", [
    ("a.html", {"kind": "text", "line_start": 1, "quote": "x"}), ("a.HTM", {"kind": "file"}),
    ("a.md", {"kind": "region", "box": [0, 0, 1, 1]}), ("a.csv", {"kind": "cell", "row": 1, "column": "B"}),
    ("a.md", {"kind": "text", "quote": "no lines"}), ("a.png", {"kind": "file"})])
def test_what_the_backend_cannot_compare_stays_sent_and_settles(ws, name, anchor):
    f = ws / name
    f.write_bytes(b"\x89PNG\x00" if name.endswith("png") else b"x\n")
    cid = _sent("s1", f, anchor)
    f.write_bytes(b"y\n")
    _settle("s1", "m1")
    assert _state("s1", cid) == ("sent", True)


def test_a_comparison_that_fails_still_settles(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text(LINES)
    cid = _sent("s1", f, {"kind": "block", "line_start": 3})
    monkeypatch.setattr(cc, "_diff", lambda *a: 1 / 0)
    _settle("s1", "m1")
    assert _state("s1", cid) == ("sent", True)


# ── the store ────────────────────────────────────────────────────────────────
def test_states_and_repeated_requests(ws):
    f = ws / "a.md"
    f.write_text(LINES)
    c = cc.put("s1", str(f), "one", {"kind": "file"}, "c-1")
    assert cc.put("s1", str(f), "two", {"kind": "file"}, "c-1")["text"] == "two"
    assert c["state"] == "pending" and len(cc.read("s1")) == 1
    other = cc.put("s1", str(f), "x", {"kind": "file"})
    first = cc.mark_sent("s1", ["c-1"], "m1", {str(f): "v"})
    assert first[0]["batch"]["client_id"] == "m1" and first[0]["batch"]["version_id"] == "v"
    assert cc.mark_sent("s1", ["c-1"], "m1", {str(f): "later"}) == first       # sent again
    assert cc.sendable("s1", ["c-1", other["id"]], "m1") == [cc.read("s1")[1]]
    for bad, status in ((lambda: cc.mark_sent("s1", [other["id"], "c-1"], "m2", {}), 409),
                        (lambda: cc.mark_sent("s1", [other["id"], "nope"], "m2", {}), 404),
                        (lambda: cc.put("s1", str(f), "late", {"kind": "file"}, "c-1"), 409),
                        (lambda: cc.remove("s1", "nope"), 404),
                        (lambda: cc.put("../x", str(f), "t", {"kind": "file"}), 404)):
        with pytest.raises(cc.CommentRefused) as e:
            bad()
        assert e.value.status == status
    assert _state("s1", other["id"]) == ("pending", False)        # all or none
    _settle("s1", "m1")
    assert [x["id"] for x in cc.clear("s1")] == [other["id"]]
    cc.remove("s1", other["id"])
    assert cc.read("s1") == []


def test_the_limit_counts_new_comments_only(monkeypatch):
    monkeypatch.setattr(cc, "MAX_COMMENTS", 2)
    cc.put("s1", "/a", "1", {"kind": "file"}, "a")
    cc.put("s1", "/a", "2", {"kind": "file"}, "b")
    with pytest.raises(cc.CommentRefused):
        cc.put("s1", "/a", "3", {"kind": "file"})
    assert cc.put("s1", "/a", "still editable", {"kind": "file"}, "a")["text"] == "still editable"


def test_the_oldest_settled_comment_makes_room(ws, monkeypatch):
    f = ws / "a.md"
    f.write_text("one\n")
    first = _sent("s1", f, {"kind": "file"})
    _settle("s1", "m1")
    monkeypatch.setattr(cc, "MAX_COMMENTS", 2)
    cc.put("s1", "/a", "1", {"kind": "file"}, "a")
    cc.put("s1", "/a", "2", {"kind": "file"}, "b")
    assert [c["id"] for c in cc.read("s1")] == ["a", "b"] and first not in ("a", "b")
    with pytest.raises(cc.CommentRefused):                     # nothing that is not done goes
        cc.put("s1", "/a", "3", {"kind": "file"})


@pytest.mark.asyncio
async def test_a_message_taken_back_makes_its_comments_pending(ws, monkeypatch):
    """Cancelled in the queue, or handed back to the app: no turn will ever settle them."""
    from core import canvas_turn, send_requests, session_pending
    from core.session_router import SessionRouter
    from routers import chat
    f = ws / "a.md"
    f.write_text("one\n")
    ids = {m: _sent("s1", f, {"kind": "file"}, m) for m in ("cancelled", "handed-back", "read", "other")}
    _settle("s1", "read")
    before = {c["id"]: c for c in cc.read("s1")}
    monkeypatch.setattr(session_pending, "message_to_give_back", AsyncMock(return_value=None))
    monkeypatch.setattr("core.session_state.publish", lambda *_a: None)
    monkeypatch.setattr(chat, "_get_router", lambda: SimpleNamespace(cancel_message=AsyncMock(return_value="cancelled")))
    monkeypatch.setattr(send_requests, "release", AsyncMock())
    await chat.cancel_pending_message("s1", "cancelled")
    await SessionRouter.__new__(SessionRouter)._hand_back_send("handed-back", "s1", "a1", "hi", None, None)
    await canvas_turn.taken_back("s1", "read")                 # settled: it was read
    after = {c["id"]: c for c in cc.read("s1")}
    for m in ("cancelled", "handed-back"):
        assert after[ids[m]]["state"] == "pending" and "batch" not in after[ids[m]]
    assert [after[ids[m]] for m in ("read", "other")] == [before[ids[m]] for m in ("read", "other")]
    await canvas_turn.taken_back("nobody", "m")                # no file is made for it
    assert not list(session_outputs.store_dir().glob("nobody*"))


@pytest.mark.asyncio
async def test_a_turn_end_takes_back_what_no_message_carries(ws, monkeypatch):
    """Its message was removed and nobody said so (the file could not be written then)."""
    from datetime import datetime
    from database import db
    f = ws / "a.md"
    f.write_text("one\n")
    lost, queued = (_sent("s1", f, {"kind": "file"}, m) for m in ("lost", "queued"))
    monkeypatch.setattr(type(db.messages), "delivered_client_ids", AsyncMock(return_value=[]))
    monkeypatch.setattr(type(db.messages), "send_state", AsyncMock(side_effect=lambda _s, c: "none" if c == "lost" else "waiting"))
    await canvas_turn._after_turn("s1", datetime.now(), True, ())
    assert (_state("s1", lost), _state("s1", queued)) == (("pending", False), ("sent", False))


def test_an_unreadable_file_is_kept_aside_and_a_deleted_session_leaves_none(ws):
    cc.put("s1", "/a", "1", {"kind": "file"})
    p = session_outputs.store_dir() / "s1.comments.json"
    p.write_text("{broken", encoding="utf-8")
    assert cc.read("s1") == []
    assert [q.read_text() for q in p.parent.glob("s1.comments.json.corrupt-*")] == ["{broken"]
    cc.put("s1", "/a", "1", {"kind": "file"})
    session_outputs.record("s1", [{"path": "a", "absolutePath": "/a", "kind": "content"}])
    cc.forget("s1")
    assert not list(p.parent.glob("s1.comments.json*"))          # the one set aside too
    assert session_outputs.read("s1")["rows"]
    _settle("s1", "m1")                                       # a late turn end
    assert not [q for q in p.parent.iterdir() if q.name.endswith((".json", ".json.lock")) and "comments" in q.name]


# ── the end of a turn, through the real router ───────────────────────────────
def _list(sid, f):
    session_outputs.record(sid, [{"path": f.name, "absolutePath": str(f), "kind": "content"}])


async def _tasks_done():
    while canvas_turn._TASKS:
        await asyncio.gather(*list(canvas_turn._TASKS))


def _scripted(during=None, says="ok", gate=None, reached=None, ends=None):
    """unit.send: *during* runs as the turn's work, like a program the agent ran."""
    turns = []

    async def send(**kw):
        sid = kw.get("app_session_id")
        turns.append(kw.get("query_content"))
        n = len(turns)
        yield {"type": "session_start", "sessionId": sid}
        if reached is not None:
            reached.set()
        if gate is not None and n == 1:
            await gate.wait()
        if during:
            during(n)
        if says:
            yield {"type": "assistant", "content": [{"type": "text", "text": says}], "model": "t"}
        if ends:
            ends(sid)
        yield {"type": "result", "sessionId": sid, "durationMs": 1}
    send.turns = turns
    return send


async def _say(r, sid, client, text="hi"):
    return [e async for e in r.run_conversation(agent_id="default", user_message=text,
                                                session_id=sid, client_id=client)]


async def test_a_turn_versions_what_a_program_wrote_and_settles_its_comments(hub, ws):  # noqa: F811
    r, sid, f = _router(), f"cv-{uuid.uuid4()}", ws / "a.md"
    f.write_text(LINES)
    _list(sid, f)
    top, five = (_sent(sid, f, {"kind": "text", "line_start": n}, f"m1-{sid}") for n in (1, 5))
    a, b = _patched(_scripted(lambda n: f.write_text("above\n" + LINES.replace("line 5\n", "five\n"))))
    with a, b:
        events = await _say(r, sid, f"m1-{sid}")
        await _tasks_done()
    assert not any(e["type"] == "file_changed" for e in events)
    h = _history(str(f))
    assert [(v["n"], v["by"], v["why"]) for v in h] == [
        (2, "swarm", {"kind": "comments", "count": 2}), (1, "swarm", {"kind": "created"})]
    assert _state(sid, top) == ("unchanged", True) and _state(sid, five) == ("changed", True)


async def test_a_queued_message_is_read_by_the_turn_after(hub, ws):  # noqa: F811
    """Sent while turn 1 runs: turn 1's end leaves the batch, turn 2's settles it."""
    r, sid, f = _router(), f"cv-{uuid.uuid4()}", ws / "a.md"
    f.write_text(LINES)
    _list(sid, f)
    unit = r.get_or_create_unit(sid, "default")
    gate, reached = asyncio.Event(), asyncio.Event()
    send = _scripted(gate=gate, reached=reached)
    ends: list = []
    real = canvas_turn.turn_ended

    def noted(s, **kw):
        ends.append(s)
        real(s, **kw)
    a, b = _patched(send)
    with a, b, pytest.MonkeyPatch.context() as mp:
        mp.setattr(canvas_turn, "turn_ended", noted)
        first = asyncio.ensure_future(_say(r, sid, f"m1-{sid}", "work"))
        await asyncio.wait_for(reached.wait(), 5)
        got = await _say(r, sid, f"m2-{sid}", "my comments")
        assert got[0]["type"] == "accepted" and got[0]["queued"]
        cid = _sent(sid, f, {"kind": "file"}, f"m2-{sid}")
        seen = []
        settle = cc.settle
        mp.setattr(cc, "settle", lambda s, ids, h: seen.append((len(ends), list(ids))) or settle(s, ids, h))
        gate.set()
        await asyncio.wait_for(first, 5)
        if unit.state != SessionState.IDLE:
            r.kick(sid)
        assert await _wait(lambda: len(ends) == 2), send.turns
        await _tasks_done()
    assert send.turns[1].endswith("my comments")
    assert seen == [(2, [f"m2-{sid}"])] and _state(sid, cid) == ("unchanged", True)
    await _stop_drain(r)


async def test_a_batch_is_not_read_by_a_turn_that_ended_before_it(ws):
    """The database already says "sent" (the next turn took it) when turn 1's work runs."""
    from datetime import datetime, timedelta
    from database import db
    sid, f = f"cv-{uuid.uuid4()}", ws / "a.md"
    f.write_text(LINES)
    cid = _sent(sid, f, {"kind": "file"}, "m9")
    ended = datetime.now() + timedelta(milliseconds=5)
    await db.messages.put({"id": str(uuid.uuid4()), "session_id": sid, "role": "user", "content": "x",
                           "created_at": (ended + timedelta(seconds=1)).isoformat(),
                           "metadata": {"client_id": "m9"}})
    await canvas_turn._after_turn(sid, ended, True, ())
    assert _state(sid, cid) == ("sent", False)
    await canvas_turn._after_turn(sid, ended + timedelta(seconds=2), True, ())
    assert _state(sid, cid) == ("unchanged", True)


async def test_a_turn_in_which_the_model_said_nothing_read_nothing(hub, ws):  # noqa: F811
    r, sid, f = _router(), f"cv-{uuid.uuid4()}", ws / "a.md"
    f.write_text(LINES)
    _list(sid, f)
    cid = _sent(sid, f, {"kind": "file"}, f"m1-{sid}")
    a, b = _patched(_scripted(lambda n: f.write_text("by a program\n"), says=""))
    with a, b:
        await _say(r, sid, f"m1-{sid}")
        await _tasks_done()
    assert _state(sid, cid) == ("sent", False)
    assert len(_history(str(f))) == 2              # its files are versioned all the same
    a, b = _patched(_scripted())
    with a, b:
        await _say(r, sid, f"m2-{sid}")
        await _tasks_done()
    assert _state(sid, cid) == ("changed", True)


async def test_a_question_is_not_the_end_of_the_turn(hub, ws):  # noqa: F811
    r, sid, f = _router(), f"cv-{uuid.uuid4()}", ws / "a.md"
    f.write_text(LINES)
    _list(sid, f)
    unit = r.get_or_create_unit(sid, "default")
    unit._transition(SessionState.IDLE)

    def asks(_sid):
        unit._transition(SessionState.STREAMING)
        unit._transition(SessionState.WAITING_INPUT)
    a, b = _patched(_scripted(ends=asks))
    with a, b:
        await _say(r, sid, f"m1-{sid}")
        assert not canvas_turn._TASKS
    assert _history(str(f)) == []


async def test_the_pass_starts_after_turn_end_and_never_fails_the_turn(hub, ws, monkeypatch):  # noqa: F811
    r, sid = _router(), f"cv-{uuid.uuid4()}"
    order = []
    publish = hub.publish
    monkeypatch.setattr(hub, "publish", lambda s, ev, **k: order.append(ev["type"]) or publish(s, ev, **k))

    def broken(_sid):
        order.append("pass")
        raise OSError("disk gone")
    monkeypatch.setattr(ov, "changed_outputs", broken)
    monkeypatch.setattr(cc, "waiting", broken)
    a, b = _patched(_scripted())
    with a, b:
        events = await _say(r, sid, f"m1-{sid}")
        assert "pass" not in order                    # the caller had its whole turn first
        await _tasks_done()
    assert events[-1]["type"] == "assistant" and order.index("turn_end") < order.index("pass")
    monkeypatch.setattr(canvas_turn, "_after_turn", lambda *a: 1 / 0)
    canvas_turn.turn_ended(sid, wrote=True)           # scheduling that fails is logged


async def test_one_bad_file_does_not_cost_the_others(ws, monkeypatch):
    f, g = ws / "a.md", ws / "b.md"
    for p in (f, g):
        p.write_text("x")
        _list("s1", p)
    real = ov.save_after_turn

    def save(p, n):
        if p == str(f):
            raise OSError("no")
        real(p, n)
    monkeypatch.setattr(ov, "save_after_turn", save)
    from datetime import datetime
    await canvas_turn._after_turn("s1", datetime.now(), False, ())
    assert _history(str(f)) == [] and len(_history(str(g))) == 1


async def test_a_steered_message_is_read_by_the_running_turn(ws):
    """Its row is confirmed by a task of the router's: the pass waits for it."""
    from core import session_pending
    from database import db
    sid, f, mid = f"cv-{uuid.uuid4()}", ws / "a.md", str(uuid.uuid4())
    from datetime import datetime
    f.write_text(LINES)
    now = datetime.now().isoformat()
    await db.messages.put({"id": mid, "session_id": sid, "role": "user", "content": "x",
                           "created_at": now, "metadata": {"client_id": "st"}})
    assert await session_pending.mark_steer_inflight(sid, mid)
    cid = _sent(sid, f, {"kind": "file"}, "st")
    await canvas_turn._after_turn(sid, datetime.now(), True, ())
    assert _state(sid, cid) == ("sent", False)         # the CLI has not read it

    async def confirm():
        await asyncio.sleep(0.05)
        await session_pending.confirm_steer(sid, mid, now, "folded")
    await canvas_turn._after_turn(sid, datetime.now(), True, (asyncio.ensure_future(confirm()),))
    assert _state(sid, cid) == ("unchanged", True)
    assert json.loads((session_outputs.store_dir() / f"{sid}.comments.json").read_text())["version"] == 1


async def test_each_comparison_and_each_repository_is_a_job_of_its_own(ws, tmp_path, monkeypatch):
    """The pool has one thread and a person's save waits on it: git never runs inside a
    longer job, nor while the comments are locked."""
    import subprocess
    from datetime import datetime
    from core import executors
    from database import db
    sid, files = f"cv-{uuid.uuid4()}", [ws / "a.md", ws / "b.md"]
    for f in files:
        f.write_text(LINES)
        _sent(sid, f, {"kind": "file"}, "j1")
        _sent(sid, f, {"kind": "text", "line_start": 2}, "j1")
    for name in ("r1", "r2"):
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
        (tmp_path / name / "x.py").write_text("x\n")
        _list(sid, tmp_path / name / "x.py")
    await db.messages.put({"id": str(uuid.uuid4()), "session_id": sid, "role": "user", "content": "x",
                           "created_at": datetime.now().isoformat(), "metadata": {"client_id": "j1"}})
    jobs, gits, real, git = [], [], executors.run_in, __import__("core.run_worktree", fromlist=["git"]).git

    async def run_in(pool, fn, *a):
        gits.clear()
        out = await real(pool, fn, *a)
        jobs.append((getattr(fn, "__name__", "?"), len(gits)))
        return out
    monkeypatch.setattr(executors, "run_in", run_in)
    monkeypatch.setattr("core.run_worktree.git", lambda *a, **k: gits.append(a) or git(*a, **k))
    await canvas_turn._after_turn(sid, datetime.now(), True, ())
    assert [n for n in jobs if n[1]] == [("untracked", 1)] * 2 + [("changed_lines", 1)] * 2
    assert len(_history(str(tmp_path / "r1" / "x.py"))) == 1     # untracked code is versioned
    assert {c["state"] for c in cc.read(sid)} == {"unchanged"}


async def test_a_read_right_after_the_turn_waits_for_what_the_turn_left_to_do(ws, monkeypatch):
    """The app asks once, when it hears the turn ended: before the versions are made. Another
    session's read does not wait."""
    go = asyncio.Event()

    async def slow(session_id, *_):
        await go.wait()
    monkeypatch.setattr(canvas_turn, "_after_turn", slow)
    canvas_turn.turn_ended("s1", wrote=True)
    read = asyncio.create_task(canvas_turn.passed("s1"))
    await asyncio.wait_for(canvas_turn.passed("s2"), 1)
    await asyncio.sleep(0.02)
    assert not read.done()
    go.set()
    await asyncio.wait_for(read, 1)
    await asyncio.sleep(0)
    assert not canvas_turn._TASKS
    monkeypatch.setattr(canvas_turn, "PASS_WAIT_S", 0.01)
    go.clear()
    canvas_turn.turn_ended("s1", wrote=True)
    await asyncio.wait_for(canvas_turn.passed("s1"), 1)              # it answers all the same
    go.set()
