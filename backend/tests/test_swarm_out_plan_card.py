"""A dispatch plan as one card in the chat (core/swarm_out_plan_card; design
docs/design/2026-11-30-plan-dag-in-chat.md §4.1, §6.1 V4-V7 and V9).

Questions: (V4) does `plan write` draw a card (wrote / rewrote) only for a plan this
session answers for, and `plan show` none; (V5) does a direct call's card take what went
out from the dispatch log, never from the printed text, and say what did not go out or
may have; (V6) do claimed rows of a plan that cannot be read fall back to a dispatch
card each, and does a plan handed to another session keep its card; (V7) is the second
card of one plan in one turn compact, and is ``attempt`` counted when the card is drawn;
(V9) is the channel text built from the plan and the rows alone (no runs snapshot), the
whole of it in a DM and one line in a group. §6.2: what a card of a 20-package plan at
the size limit costs.
"""
from __future__ import annotations

import json
import statistics
import time

import pytest

from core import dispatch_plan, swarm_out, swarm_out_card, swarm_out_plan_card as plan_card
from core import swarm_out_plans as sp
from tests.test_swarm_out_card import ROW, _bash, _res
from tests.test_swarm_out_dispatch_index import SID, _drive, _send

PID, PID2 = "pl_0123abcd", "pl_4567cdef"
D1, D2, D3, D4 = ("so_" + c * 12 for c in "1234")
CLI = '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out'


@pytest.fixture(autouse=True)
def _isolated_queue():
    from core.permission_manager import permission_manager
    permission_manager.clear_session(SID)
    yield
    permission_manager.clear_session(SID)


def _pkg(wp: str, after=(), task: str = "do it") -> dict:
    return {"wp": wp, "title": f"title of {wp}", "brain": "SwarmAI", "task": task, "acceptance": "tests pass",
            "execution": "native", "returns": "commits", "after": list(after)}


def _keep(pid: str = PID, session: str = SID, packages=None, title: str = "Trust boundary r6") -> dict:
    """A plan kept as core/swarm_out_plans keeps it (its own file writer)."""
    pk = dispatch_plan.validate({"packages": packages or [_pkg("W1"), _pkg("W2"), _pkg("W3", ["W1", "W2"])]},
                                session=True)
    doc = {"plan": pid, "session": session, "person": "", "created_at": "2026-11-30T10:00:00Z",
           "title": title, "packages": pk, "task_at": {}, "updated_at": "2026-11-30T10:00:00Z"}
    sp._write(sp._path(pid), doc)
    return doc


def _plans(events) -> list[dict]:
    return [b for e in events if e.get("type") == "assistant"
            for b in e.get("content") or [] if isinstance(b, dict) and b.get("type") == "swarm_out_plan"]


def _dispatch_cards(events) -> list[dict]:
    return [b for e in events if e.get("type") == "assistant"
            for b in e.get("content") or [] if isinstance(b, dict) and b.get("type") == "swarm_out_dispatch"]


def _text_dag(pid: str = PID) -> str:
    return f"plan {pid} · Trust boundary r6 · 3 packages\nlayer 0  W1 ready   W2 ready\nlayer 1  W3 waits for W1, W2\nready  W1, W2"


def _dispatched(pid: str, items: list[dict]) -> str:
    """What `plan dispatch` prints: its JSON, then the plan's text DAG."""
    return json.dumps({"ok": all(i.get("ok") for i in items), "plan": pid, "dispatched": items, "notes": []},
                      indent=2) + "\n\n" + _text_dag(pid)


# ── V4: plan write ───────────────────────────────────────────────────────────

def test_v4_plan_write_draws_a_card_only_for_a_plan_this_session_answers_for():
    _keep()
    (b,) = plan_card.cards(f"{CLI} plan write --file /tmp/p.json", _text_dag(), time.time(), SID)
    assert (b["type"], b["planId"], b["did"], b["sent"], b["compact"]) == ("swarm_out_plan", PID, "wrote", [], False)
    assert b["title"] == "Trust boundary r6" and b["cardId"].startswith("pc_") and len(b["cardId"]) == 15
    (r,) = plan_card.cards(f"{CLI} plan write --file /tmp/p.json --plan {PID}", _text_dag(), time.time(), SID)
    assert r["did"] == "rewrote" and r["cardId"] != b["cardId"]
    # plan show is for the agent: no card, and it is not watched
    assert not plan_card.watched(f"{CLI} plan show --plan {PID}")
    events = _drive([_bash("tu1", f"{CLI} plan show"), _res("tu1", _text_dag())])
    assert _plans(events) == []
    # another session's plan, a plan id that reads nothing, a refused rewrite: no card
    _keep(PID2, session="sess-other")
    assert plan_card.cards(f"{CLI} plan write --file /tmp/p.json", _text_dag(PID2), time.time(), SID) == []
    assert plan_card.cards(f"{CLI} plan write --file /tmp/p.json", _text_dag("pl_deadbeef"), time.time(), SID) == []
    refused = json.dumps({"ok": False, "detail": "W1 went out already"})
    assert plan_card.cards(f"{CLI} plan write --file /tmp/p.json --plan {PID}", refused, time.time(), SID) == []
    # text quoted in a heredoc runs nothing
    assert not plan_card.watched(f"cat > /tmp/n.md <<'EOF'\n{CLI} plan write --file x\nEOF")


# ── V5: what went out is the log's ───────────────────────────────────────────

def test_v5_a_direct_call_takes_what_went_out_from_the_log():
    _keep(packages=[_pkg(w) for w in ("W1", "W2", "W3", "W4", "W5", "W6")])
    _send(D1, plan=PID, wp="W1")
    _send(D2, plan=PID2, wp="W5")                      # another plan's row
    _send(D3, plan=PID, wp="W6", sid="sess-other")     # another session's row
    items = [{"wp": "W1", "ok": True, "dispatch_id": D1, "index": 0},
             {"wp": "W2", "ok": False, "detail": "its spec was refused", "refused": True, "index": 1},
             {"wp": "W3", "ok": False, "detail": "no answer in time", "maybe_sent": True, "index": 2},
             {"wp": "W4", "ok": True, "dispatch_id": "so_" + "9" * 12, "index": 3},   # not in the log
             {"wp": "W5", "ok": True, "dispatch_id": D2, "index": 4},
             {"wp": "W6", "ok": True, "dispatch_id": D3, "index": 5}]
    cmd = f"{CLI} plan dispatch W1 W2 W3 W4 W5 W6 --plan {PID}"
    (b,) = plan_card.cards(cmd, _dispatched(PID, items), time.time(), SID)
    assert b["did"] == "sent"
    assert [(s["wp"], s["dispatchId"], s["attempt"]) for s in b["sent"]] == [("W1", D1, 1)]
    assert b["notSent"] == [{"wp": "W2", "detail": "its spec was refused", "maybeSent": False},
                            {"wp": "W3", "detail": "no answer in time", "maybeSent": True}]
    assert b["dirty"] == [{"wp": "W1", "count": 3}]            # ROW's repo_notes: 3 files not sent


def test_v5_no_json_but_a_plan_id_is_not_sure_with_the_rows_written_so_far():
    _keep()
    since = time.time()
    _send(D1, plan=PID, wp="W1")
    stderr = (f"plan {PID} written; sending its 3 package(s) in one batch "
              f"(cut off before the result: `plan show --plan {PID}`, never dispatch-many again)\n")
    (b,) = plan_card.cards(f"{CLI} dispatch-many --file /tmp/m.json --title t", stderr, since, SID)
    assert b["did"] == "unsure" and [s["dispatchId"] for s in b["sent"]] == [D1]
    # the id from --plan when nothing was printed
    _send(D2, plan=PID, wp="W2")
    (c,) = plan_card.cards(f"{CLI} plan dispatch W2 --plan {PID} | tail -1", "", since, SID)
    assert c["did"] == "unsure" and [s["dispatchId"] for s in c["sent"]] == [D2]
    # no id anywhere: nothing to draw
    assert plan_card.cards(f"{CLI} plan dispatch W3", "", since, SID) == []


# ── V6: a plan that cannot be read ───────────────────────────────────────────

def test_v6_an_unreadable_plan_falls_back_to_dispatch_cards():
    _send(D1, plan=PID, wp="W1", title="W1 · one")
    _send(D2, plan=PID, wp="W2", title="W2 · two")
    events = _drive([_bash("tu1", "/tmp/go.sh"), _res("tu1", "")])          # the claimed path
    assert _plans(events) == [] and [b["dispatchId"] for b in _dispatch_cards(events)] == [D1, D2]
    _send(D3, plan=PID, wp="W3")
    items = [{"wp": "W3", "ok": True, "dispatch_id": D3, "index": 0}]
    events = _drive([_bash("tu2", f"{CLI} plan dispatch W3 --plan {PID}"),     # the direct path
                     _res("tu2", _dispatched(PID, items))])
    assert _plans(events) == [] and [b["dispatchId"] for b in _dispatch_cards(events)] == [D3]


def test_v6_a_plan_handed_to_another_session_keeps_its_card():
    from core import swarm_run
    _keep()
    swarm_run.set_owner(PID, "sess-new", SID, "person", "2026-11-30T11:00:00Z")
    assert sp.owner(sp.load(PID)) == "sess-new"
    _send(D1, plan=PID, wp="W1")
    events = _drive([_bash("tu1", "/tmp/go.sh"), _res("tu1", "")])
    (b,) = _plans(events)
    assert [s["wp"] for s in b["sent"]] == ["W1"] and _dispatch_cards(events) == []


# ── V7: one full graph per plan per turn; attempt as drawn ───────────────────

def test_v7_the_second_card_of_a_plan_in_one_turn_is_compact():
    _keep()
    _send(D1, plan=PID, wp="W1")
    items = [{"wp": "W1", "ok": True, "dispatch_id": D1, "index": 0}]
    events = _drive([_bash("tu1", f"{CLI} plan write --file /tmp/p.json"), _res("tu1", _text_dag()),
                     _bash("tu2", f"{CLI} plan dispatch W1 --plan {PID}"), _res("tu2", _dispatched(PID, items))])
    first, second = _plans(events)
    assert (first["did"], first["compact"]) == ("wrote", False)
    assert (second["did"], second["compact"]) == ("sent", True)
    # the next turn: a full card again
    _send(D2, plan=PID, wp="W2")
    items = [{"wp": "W2", "ok": True, "dispatch_id": D2, "index": 0}]
    (later,) = _plans(_drive([_bash("tu3", f"{CLI} plan dispatch W2 --plan {PID}"),
                              _res("tu3", _dispatched(PID, items))]))
    assert later["compact"] is False


def test_v7_attempt_is_counted_when_the_card_is_drawn():
    _keep()
    _send(D1, plan=PID, wp="W1", dt=-600)
    _send(D2, plan=PID, wp="W1", again_of=D1)
    again = f"{CLI} plan dispatch --again W1 --note-file /tmp/n.md --plan {PID}"
    (b,) = plan_card.cards(again, _dispatched(PID, [{"wp": "W1", "ok": True, "dispatch_id": D2, "index": 0}]),
                           time.time(), SID)
    assert [(s["wp"], s["attempt"]) for s in b["sent"]] == [("W1", 2)]
    _send(D3, plan=PID, wp="W1", again_of=D2)
    (c,) = plan_card.cards(again, _dispatched(PID, [{"wp": "W1", "ok": True, "dispatch_id": D3, "index": 0}]),
                           time.time(), SID)
    assert c["sent"][0]["attempt"] == 3 and b["sent"][0]["attempt"] == 2      # the earlier card keeps its count


# ── V9: not conversation; the channel's text ─────────────────────────────────

def test_v9_the_plan_card_is_not_conversation_and_a_channel_gets_its_text(monkeypatch):
    from core import context_injector

    def no_snapshot():
        raise AssertionError("the runs snapshot was read")
    monkeypatch.setattr(swarm_out, "snapshot", no_snapshot)
    _keep()
    _send(D1, plan=PID, wp="W1")
    items = [{"wp": "W1", "ok": True, "dispatch_id": D1, "index": 0}]
    (b,) = plan_card.cards(f"{CLI} plan dispatch W1 --plan {PID}", _dispatched(PID, items), time.time(), SID)
    msgs = [{"content": [b]}, {"content": [{"type": "text", "text": "W1 went out"}]}]
    assert context_injector._filter_tool_only_messages(msgs) == [msgs[1]]
    lines = b["text"].split("\n")
    assert lines[0].startswith("✓ Dispatched W1") and PID in lines[0]
    assert any(line.startswith("layer 0") and "W1 sent" in line for line in lines)
    assert plan_card.channel_text(b, direct=True) == b["text"]
    group = plan_card.channel_text(b, direct=False)
    assert group.split("\n") == [lines[0], lines[-1]] and "Swarm Out in SwarmAI" in lines[-1]
    assert "title of W1" not in group
    assert plan_card.channel_text({**b, "compact": True}, direct=True) == lines[0]
    # the gateway appends it after the reply (its take_card)
    assert plan_card.BLOCK_TYPE == "swarm_out_plan"


# ── §6.2: the cost of one card on the Bash result path ───────────────────────

def test_the_card_of_a_twenty_package_plan_at_the_size_limit_is_cheap(capsys):
    """A plan of 20 packages, each task at the limit (20000 characters), and 5000 rows
    in the dispatch log: drawing its card (one log read, one plan read, derive and
    render_text) on the claimed path, the median of 50, within the design's 5 ms."""
    big = "x" * dispatch_plan.MAX_TASK_CHARS
    pk = [_pkg(f"W{i}", [f"W{i - 1}"] if i % 4 != 1 else [], task=big) for i in range(1, 21)]
    _keep(packages=pk)
    rows = [{**ROW, "dispatch_id": f"so_{i:012x}", "dispatched_from": "sess-other", "sent_at": "2026-11-30T09:00:00Z"}
            for i in range(5000)]
    mine = [{**ROW, "dispatch_id": f"so_{9000 + i:012x}", "plan": PID, "wp": f"W{i}", "dispatched_from": SID,
             "sent_at": "2026-11-30T10:00:00Z"} for i in range(1, 21)]
    log = rows + mine
    sent = [(r["wp"], r["dispatch_id"]) for r in mine]
    times = []
    for _ in range(50):
        t0 = time.perf_counter()
        (b,) = plan_card.card_of_plan(PID, time.time(), sent, log)
        times.append((time.perf_counter() - t0) * 1000)
    med, p95 = statistics.median(times), sorted(times)[int(len(times) * 0.95)]
    with capsys.disabled():
        print(f"\nplan card, 20 packages at the size limit, 5000 log rows: median {med:.2f} ms, p95 {p95:.2f} ms")
    assert len(b["sent"]) == 20 and b["text"].count("\n") >= 6
    assert med < 5.0


def test_a_plan_command_is_not_a_literal_dispatch():
    """`dispatch-many` and `plan dispatch` are the plan card's, never the dispatch card's
    literal path (whose refusal card would read a plan's JSON as one dispatch)."""
    for cmd in (f"{CLI} dispatch-many --file f", f"{CLI} plan dispatch W1", f"{CLI} plan write --file f"):
        assert plan_card.watched(cmd) and swarm_out_card.watched(cmd)
        assert not swarm_out_card.dispatch_watched(cmd)
    assert swarm_out_card.dispatch_watched(f"{CLI} dispatch --title t --brain B --task x")
    assert not plan_card.watched(f"{CLI} dispatch --title t --brain B --task x")


# ── review fixes: whose plan, whose rows, a call cut off, a failed draw ─────

def test_a_call_naming_another_sessions_plan_draws_nothing():
    """The call's text alone never brings another session's plan into this chat: no
    card when it sent nothing of it, whether it printed no JSON or only failures."""
    _keep(PID2, session="sess-other")
    stderr = f"plan {PID2} written; sending its 2 package(s) in one batch\n"
    assert plan_card.cards(f"{CLI} dispatch-many --file f --title t", stderr, time.time(), SID) == []
    failed = json.dumps({"ok": False, "plan": PID2, "results": [{"wp": "W1", "ok": False, "detail": "x"}]})
    assert plan_card.cards(f"echo {CLI} dispatch-many --file f", failed, time.time(), SID) == []
    assert plan_card.cards(f"{CLI} plan dispatch W1 --plan pl_deadbeef", "", time.time(), SID) == []
    # this session's own plan: the "not sure" card stands
    _keep()
    (b,) = plan_card.cards(f"{CLI} plan dispatch W1 --plan {PID}", "", time.time(), SID)
    assert b["did"] == "unsure"


def test_a_parallel_call_of_the_same_plan_keeps_its_own_rows():
    """Two calls of one plan at once: each card shows the packages its own call sent; a
    package the first call says may have gone out, and whose row another card drew, is
    not "not sure" on it."""
    _keep()
    since = time.time()
    _send(D1, plan=PID, wp="W1")
    _send(D2, plan=PID, wp="W2")                       # sent by a parallel call
    a = _dispatched(PID, [{"wp": "W1", "ok": True, "dispatch_id": D1, "index": 0}])
    (b,) = plan_card.cards(f"{CLI} plan dispatch W1 --plan {PID}", a, since, SID)
    assert [s["wp"] for s in b["sent"]] == ["W1"]
    c = _dispatched(PID, [{"wp": "W2", "ok": True, "dispatch_id": D2, "index": 0}])
    (d,) = plan_card.cards(f"{CLI} plan dispatch W2 --plan {PID}", c, since, SID)
    assert [s["wp"] for s in d["sent"]] == ["W2"]
    _send(D3, plan=PID, wp="W3")
    from core import swarm_out_dispatch_index as index
    assert index.mark(SID, D3)                          # another call's card drew W3
    maybe = _dispatched(PID, [{"wp": "W3", "ok": False, "maybe_sent": True, "detail": "no answer"}])
    assert plan_card.cards(f"{CLI} plan dispatch W3 --plan {PID}", maybe, since, SID) == []


def test_a_call_the_cli_gave_up_on_is_not_sure():
    """`plan dispatch` that got no answer in time prints only {ok: false, maybe_sent}:
    the card says not sure, with the rows written so far."""
    _keep()
    since = time.time()
    _send(D1, plan=PID, wp="W1")
    out = json.dumps({"ok": False, "maybe_sent": True, "detail": "no answer in time; some of the tasks may be running"})
    (b,) = plan_card.cards(f"{CLI} plan dispatch W1 W2 --plan {PID}", out, since, SID)
    assert b["did"] == "unsure" and [s["dispatchId"] for s in b["sent"]] == [D1]
    assert b["text"].startswith("? Not sure it was dispatched")


def test_what_a_failed_draw_claimed_is_drawn_at_the_next_result(monkeypatch):
    from core import swarm_out_dispatch_index as index
    _keep()
    since = time.time()
    _send(D1, plan=PID, wp="W1")
    real = plan_card._block

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(plan_card, "_block", broken)
    with pytest.raises(OSError):
        plan_card.cards(f"{CLI} plan dispatch W1 --plan {PID}",
                        _dispatched(PID, [{"wp": "W1", "ok": True, "dispatch_id": D1, "index": 0}]), since, SID)
    monkeypatch.setattr(plan_card, "_block", real)
    later = time.time() + 3600
    _ids, _runs, plans = index.claim(SID, later, later)
    assert [(p, pairs) for p, _s, pairs in plans] == [(PID, [("W1", D1)])]


def test_an_unreadable_plans_failure_card_has_the_items_title():
    _send(D1, plan=PID, wp="W1")
    out = json.dumps({"ok": False, "plan": PID, "results": [
        {"index": 0, "wp": "W1", "title": "parser", "ok": True, "dispatch_id": D1},
        {"index": 1, "wp": "W2", "title": "docs", "ok": False, "detail": "its spec was refused"}]}, indent=2)
    cards = plan_card.cards(f"{CLI} dispatch-many --file f --title t", out, time.time(), SID)
    assert [(c["ok"], c["title"]) for c in cards] == [(True, "SwarmAI weekly report"), (False, "docs")]


def test_a_not_sure_card_whose_log_read_fails_keeps_its_rows_for_the_next_result(monkeypatch):
    """The no-answer path claims first and may read the log again: when that read fails,
    every claimed row goes back for the next Bash result (none is lost)."""
    from core import swarm_out_dispatch_index as index
    _keep()
    since = time.time()
    real = swarm_out._read_log
    calls = []

    def log_once():
        calls.append(1)
        if len(calls) == 1:
            return []                                   # read before the row was there
        raise OSError("disk")
    monkeypatch.setattr(swarm_out, "_read_log", log_once)
    _send(D1, plan=PID, wp="W1")
    with pytest.raises(OSError):
        plan_card.cards(f"{CLI} plan dispatch W1 --plan {PID}", "", since, SID)
    monkeypatch.setattr(swarm_out, "_read_log", real)
    later = time.time() + 3600
    _ids, _runs, plans = index.claim(SID, later, later)
    assert [(p, pairs) for p, _s, pairs in plans] == [(PID, [("W1", D1)])]


# ── a single dispatch that adds to a plan ───────────────────────────────────

def test_v10_a_dispatch_with_plan_or_new_draws_the_plan_card_not_a_dispatch_card():
    _keep(packages=[_pkg("W1"), _pkg("W2"), _pkg("W3", ["W1", "W2"]), _pkg("W4")])
    _send(D1, plan=PID, wp="W4")
    one = f"{CLI} dispatch --title t --brain B --task x --acceptance a --execution native --returns commits --revision r"
    cmd = f"{one} --plan {PID}"
    out = _dispatched(PID, [{"wp": "W4", "ok": True, "dispatch_id": D1, "index": 0}])
    events = _drive([_bash("tu1", cmd), _res("tu1", out)])
    assert [(b["planId"], [s["dispatchId"] for s in b["sent"]]) for b in _plans(events)] == [(PID, [D1])]
    assert _dispatch_cards(events) == []
    assert plan_card.watched(f"{one} --new") and not swarm_out_card.dispatch_watched(f"{one} --new")
    assert plan_card.watched(f"{one} --plan={PID}")
    # a plain dispatch stays the dispatch card's; a title that quotes "--new" is no flag
    for plain in (one, f'{CLI} dispatch --title "fix the --new flag" --brain B'):
        assert swarm_out_card.dispatch_watched(plain) and not plan_card.watched(plain)
    # a loose dispatch next to a plan's one keeps its own card, however the two are separated
    for sep in (" ; ", "; ", "\n", " && ", " | "):
        both = f"{one}{sep}{cmd}"
        assert swarm_out_card.dispatch_watched(both) and plan_card.watched(both), repr(sep)
    # a newline inside a quoted argument is part of the word: the flag after it still counts
    assert plan_card.watched(f'{CLI} dispatch --task "two\nlines" --plan {PID}')


def test_v10_a_loose_dispatch_after_a_plans_one_is_carded_from_its_own_answer():
    _keep(packages=[_pkg("W1"), _pkg("W2"), _pkg("W3", ["W1", "W2"]), _pkg("W4")])
    plan_call = (f"{CLI} dispatch --title planned --brain B --task x --acceptance a --execution native "
                 f"--returns commits --revision r --plan {PID}")
    loose = f"{CLI} dispatch --title loose --brain Lib --hive h2 --task y --acceptance a --execution native --returns answer --revision r"
    refused = json.dumps({"ok": False, "detail": "Lib's Project Agent changed"})
    out = _dispatched(PID, [{"wp": "W4", "ok": True, "dispatch_id": D1, "index": 0}]) + "\n" + refused
    b = swarm_out_card.card(f"{plan_call} ; {loose}", out, time.time(), None, SID)
    assert b is not None and (b["title"], b["brain"], b["hive"]) == ("loose", "Lib", "h2") and "changed" in b["error"]
    # alone, a loose dispatch's card reads its first answer as before
    assert swarm_out_card.card(loose, refused, time.time(), None, SID)["title"] == "loose"


def test_a_new_plan_not_kept_draws_each_item_it_could_not_send():
    # dispatch-many --new whose every send was refused removes its plan (scripts/swarm_out
    # `_forget`): the card is each item's failure, from the call's own answer
    stderr = (f"plan {PID} written; sending its 2 package(s) in one batch "
              f"(cut off before the result: `plan show --plan {PID}`, never dispatch-many again)\n")
    answer = json.dumps({"ok": False, "plan": None, "plan_kept": False,
                         "detail": "plan not kept: nothing went out; fix the items and run the same command again",
                         "results": [{"index": 0, "wp": "W1", "title": "one", "ok": False, "detail": "placement refused it"},
                                     {"index": 1, "wp": "W2", "title": "two", "ok": False, "detail": "placement refused it"}]},
                        indent=2)
    got = plan_card.cards(f"{CLI} dispatch-many --file /tmp/m.json --title t --new", stderr + answer, time.time(), SID)
    assert [b["type"] for b in got] == ["swarm_out_dispatch", "swarm_out_dispatch"]
    assert sp.load(PID) is None
