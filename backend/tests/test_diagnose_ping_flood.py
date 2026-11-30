"""``swarm_out diagnose`` on an Elastic Workers round flooded with health pings, and what it
shows of the round's state.json and its backend's own log (core/carriers/agentcore
``_read_logs`` / ``round_state``, core/hive_diagnostics ``_read_carrier``).

The supervisor logged one line per ``/ping`` (every 2 s, on the session's own stream).
``_read_logs`` kept at most LOG_EVENTS_MAX events and the pings were dropped only after it,
so a round longer than about an hour gave 2000 pings and no line at all.

Questions each test answers:
- do more pings than the event cap ever hide the round's real lines, and are they counted?
- does diagnose show the round's state.json (state, exit, restarting, rescue, a bounded
  log tail on single lines), also when no log line can be read, and say so when it cannot
  read it?
- are the backend's own lines (the supervisor's copy of backend.log) their own section?
"""
from __future__ import annotations

import time

from core import hive_diagnostics as hd
from core.carriers import agentcore as ac
from tests.test_carriers_agentcore import world  # noqa: F401 — the fixture
from tests.test_hive_diagnostics_agentcore import _ev, diag  # noqa: F401 — the fixture

PING = 'supervisor: "GET /ping HTTP/1.1" 200 -'


def _stream(h) -> str:
    return f"2026/11/24/[runtime-logs]{h.run_ref}"


async def test_more_pings_than_the_event_cap_never_hide_the_real_lines(diag):
    logs, make = diag
    h = await make(4 * 3600)
    stream = _stream(h)
    logs.streams = [stream]
    now = time.time()
    n = ac.LOG_EVENTS_MAX + 1500                   # a round of about two hours
    logs.events = [_ev(now - 3 * 3600, f"supervisor: start {h.run_ref}", stream),
                   _ev(now - 3 * 3600 + 5, "backend: ERROR stream_error in the turn", stream)]
    logs.events += [_ev(now - 3 * 3600 + 10 + i * 2, PING, stream) for i in range(n)]
    logs.events += [_ev(now - 20, 'supervisor: "GET /ping HTTP/1.1" 503 -', stream),
                    _ev(now - 10, "supervisor: the backend exited (137); starting it again", stream)]
    out = await hd.read(DID_OF(h))
    sec = out["sections"]["session"]
    assert out["reachable"] is True
    assert not any('/ping HTTP/1.1" 200' in x for x in sec["lines"])
    assert any(x.endswith(f"supervisor: start {h.run_ref}") for x in sec["lines"])
    assert any(" 503 " in x for x in sec["lines"])           # a 5xx answer is a finding
    assert any("the backend exited (137)" in x for x in sec["lines"])
    assert sec["access_lines_dropped"] == n
    assert any("ERROR stream_error" in x for x in out["sections"]["backend"]["lines"])
    assert out["findings"][0]["kind"] == "session_error"


def DID_OF(h) -> str:                              # noqa: N802 — the dispatch id of the fixture's row
    from tests.test_carriers_agentcore import DID
    return DID


def _crash(n_lines: int = 100) -> dict:
    tail = "\n".join(f"line {i} \x1b[31mred\x1b[0m ‮turned" for i in range(n_lines))
    return {"state": "crashed", "exit": 137, "restarting": False, "at": 1_764_000_000,
            "rescue": {"uploaded": 3, "sealed": True}, "log_tail": tail + "\nMemoryError: out of memory"}


async def test_diagnose_shows_the_rounds_state_json(diag, world):  # noqa: F811
    logs, make = diag
    h = await make()
    logs.streams = [_stream(h)]
    logs.events = [_ev(time.time() - 60, f"supervisor: start {h.run_ref}", _stream(h))]
    world.s3.put(f"bridge/{h.run_ref}/state.json", _crash())
    out = await hd.read(DID_OF(h))
    rs = out["round_state"]
    assert (rs["state"], rs["exit"], rs["restarting"], rs["at"]) == ("crashed", 137, False, 1_764_000_000)
    assert '"uploaded": 3' in rs["rescue"]
    tail = rs["log_tail"]
    assert 0 < len(tail) <= hd.STATE_TAIL_LINES
    assert sum(len(x.encode()) + 1 for x in tail) <= hd.STATE_TAIL_BYTES
    assert tail[-1] == "MemoryError: out of memory"           # the newest line kept
    assert not any("\x1b" in x or "‮" in x or "\n" in x for x in tail)
    assert out["state"][0] == "state.json: state=crashed exit=137 restarting=False at=1764000000"


async def test_state_json_is_shown_when_no_log_line_can_be_read(diag, world):  # noqa: F811
    logs, make = diag
    h = await make()
    logs.groups = []
    world.s3.put(f"bridge/{h.run_ref}/state.json", _crash(3))
    out = await hd.read(DID_OF(h))
    assert out["reachable"] is False and out["reason"].startswith("no_log_group")
    assert out["round_state"]["state"] == "crashed"


async def test_unreadable_state_json_leaves_the_log_lines(diag, world, monkeypatch):  # noqa: F811
    logs, make = diag
    h = await make()
    logs.streams = [_stream(h)]
    logs.events = [_ev(time.time() - 60, f"supervisor: start {h.run_ref}", _stream(h))]

    async def refuse(handle):
        raise ac.AgentCoreError("S3 did not answer")
    monkeypatch.setattr(world.carrier, "round_state", refuse)
    out = await hd.read(DID_OF(h))
    assert out["reachable"] is True and out["round_state"] is None
    assert out["state"] == ["state.json not read: S3 did not answer"]
    assert len(out["sections"]["session"]["lines"]) == 1


async def test_a_round_without_state_json_says_none(diag):
    logs, make = diag
    h = await make()
    logs.streams = [_stream(h)]
    logs.events = [_ev(time.time() - 60, f"supervisor: start {h.run_ref}", _stream(h))]
    out = await hd.read(DID_OF(h))
    assert out["round_state"] is None and out["state"] == ["state.json: none"]


async def test_the_backends_own_lines_are_their_own_section(diag):
    logs, make = diag
    h = await make()
    stream = _stream(h)
    logs.streams = [stream]
    now = time.time()
    # many backend lines, then the supervisor's last word: neither crowds the other out
    logs.events = [_ev(now - 1000 + i, f"backend: INFO core.session_unit turn step {i} " + "x" * 80, stream)
                   for i in range(400)]
    logs.events += [_ev(now - 5, "supervisor: state.json crashed written", stream)]
    out = await hd.read(DID_OF(h))
    sess, back = out["sections"]["session"], out["sections"]["backend"]
    assert sess["lines"] and sess["lines"][-1].endswith("supervisor: state.json crashed written")
    assert all(x.split(" ", 1)[1].startswith("backend: ") for x in back["lines"])
    assert back["lines"][-1].split(" ", 1)[1].startswith("backend: INFO core.session_unit turn step 399 ")
    assert back["total"] == 400 and back["omitted"] == 400 - len(back["lines"]) > 0
    assert sum(len(x.encode()) + 1 for x in back["lines"]) <= hd.BACKEND_BUDGET


# ── review round: what the worker's text can and cannot do in diagnose ──────────

async def test_a_long_newest_tail_line_is_cut_never_lost(diag, world):  # noqa: F811
    logs, make = diag
    h = await make()
    logs.streams = [_stream(h)]
    long_ascii = "Traceback " + "x" * 6000
    long_cjk = "错误" * 1500                         # 9000 bytes of UTF-8
    world.s3.put(f"bridge/{h.run_ref}/state.json",
                 {"state": "crashed", "restarting": False, "log_tail": f"older\n{long_ascii}\n{long_cjk}"})
    tail = (await hd.read(DID_OF(h)))["round_state"]["log_tail"]
    assert tail and tail[-1].startswith("错误") and len(tail[-1].encode()) <= hd.STATE_TAIL_LINE_BYTES
    assert any(x.startswith("Traceback x") for x in tail)
    assert sum(len(x.encode()) + 1 for x in tail) <= hd.STATE_TAIL_BYTES


async def test_lines_past_the_event_cap_are_counted_in_neither_section(diag, monkeypatch):
    logs, make = diag
    h = await make()
    stream = _stream(h)
    logs.streams = [stream]
    monkeypatch.setattr(ac, "LOG_EVENTS_MAX", 5)
    now = time.time()
    logs.events = [_ev(now - 900 + i, f"backend: INFO old step {i}", stream) for i in range(10)]
    logs.events += [_ev(now - 30 + i, f"supervisor: late line {i}", stream) for i in range(3)]
    logs.events += [_ev(now - 10 + i, f"backend: INFO new step {i}", stream) for i in range(2)]
    out = await hd.read(DID_OF(h))
    sess, back = out["sections"]["session"], out["sections"]["backend"]
    assert (sess["total"], back["total"]) == (3, 2)
    assert out["older_lines_not_kept"] == 10 and out["truncated"] is True


async def test_worker_text_in_log_lines_is_shown_clean(diag):
    logs, make = diag
    h = await make()
    stream = _stream(h)
    logs.streams = [stream]
    now = time.time()
    logs.events = [_ev(now - 20, "backend: ERROR \x1b[31mred\x1b[0m ‮desrever﻿ ⁠x ؜y", stream),
                   _ev(now - 10, "supervisor: \x07bell\x00 line", stream)]
    out = await hd.read(DID_OF(h))
    shown = out["sections"]["backend"]["lines"] + out["sections"]["session"]["lines"]
    bad = ("\x1b", "‮", "﻿", "⁠", "؜", "\x07", "\x00")
    assert len(shown) == 2 and not any(c in x for x in shown for c in bad)
    assert "ERROR" in out["sections"]["backend"]["lines"][0]


async def test_an_s3_refusal_of_state_json_shows_only_its_code(diag, world, monkeypatch):  # noqa: F811
    logs, make = diag
    h = await make()
    logs.streams = [_stream(h)]
    arn = "arn:aws:sts::123456789012:assumed-role/SwarmAIRead/session-x"

    class Refused(Exception):
        response = {"Error": {"Code": "AccessDenied", "Message": f"User: {arn} is not authorized"}}

        def __str__(self):
            return f"An error occurred (AccessDenied) when calling GetObject: User: {arn} is not authorized"

    def get_object(**kw):
        raise Refused()
    monkeypatch.setattr(world.s3, "get_object", get_object)
    out = await hd.read(DID_OF(h))
    assert out["state"] == ["state.json not read: state_unreadable: AccessDenied"]
    assert "123456789012" not in str(out)


async def test_a_refused_request_line_of_the_backend_is_kept(diag):
    """Only access lines answered 1xx-3xx are dropped: a run of 401/403 answers is a
    finding (a broken credential, or someone probing)."""
    logs, make = diag
    h = await make()
    stream = _stream(h)
    logs.streams = [stream]
    now = time.time()
    logs.events = [_ev(now - 30, 'backend: INFO: 10.0.0.1:5 - "POST /api/hive/work HTTP/1.1" 403 Forbidden', stream),
                   _ev(now - 20, 'backend: INFO: 127.0.0.1:5 - "GET /api/hive/busy HTTP/1.1" 200 OK', stream),
                   _ev(now - 10, PING, stream)]
    out = await hd.read(DID_OF(h))
    back = out["sections"]["backend"]["lines"]
    assert len(back) == 1 and '" 403 ' in back[0]
    assert out["sections"]["session"]["access_lines_dropped"] == 2
