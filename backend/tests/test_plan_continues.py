"""A plan is the piece of work, and it continues across waves (design
docs/design/2026-11-30-runs-grouped-by-plan.md §4.1).

The CLI runs against the real routes, plan store and plan check (the ``daemon`` fixture of
tests/test_runs_grouped_by_plan.py); only what reaches a Hive and the Task Spec build are
stand-ins.

Questions answered:
- C1: does ``dispatch-many --plan`` add its items as new packages of that plan, continuing
  its W numbering (or an item's own ``wp``), keeping the plan's title, and send only them,
  each naming the plan? Does ``dispatch --plan`` add one package the same way?
- C2: does adding to a done plan reopen it (``done`` false, a later ``updated_at``)?
- C3: is a session that answers for a plan refused when a command names neither ``--plan``
  nor ``--new``, with its plans listed, and nothing specced, written or sent?
- C4: does ``--new`` start a new plan (dispatch-many, plan write, and a single dispatch as a
  one-package plan), and does a session with no plan dispatch as before (a loose run)?
- C5: is ``--plan`` of another session's plan refused with nothing sent?
- C6: do the caps of a continued plan say to start ``--new``?
"""
from __future__ import annotations

import json

import pytest

from core import dispatch_plan, swarm_out_plans as sp
from tests.test_runs_grouped_by_plan import SID, _item, _many, daemon  # noqa: F401 — the fixture


def _paths(d, since=0):
    return [(m, p) for m, p, _b in d["calls"][since:]]


def _single(d, *extra, title="one more", capsys):
    rc = d["cli"].main(["dispatch", "--title", title, "--brief", "b", "--brain", "Lib", "--task", f"do {title}",
                        "--acceptance", "tests pass", "--execution", "native", "--why", "small",
                        "--returns", "commits", "--revision", "rev1", *extra])
    out = capsys.readouterr().out
    head = out.split("\n\n", 1)[0]
    return rc, json.loads(head)


def _first_plan(d, capsys):
    rc, out, _ = _many(d, [_item("parser"), _item("docs")], "--title", "Ship loop", capsys=capsys)
    assert rc == 0, out
    return out["plan"]


# ── C1 ──────────────────────────────────────────────────────────────────────

def test_c1_plan_adds_packages_and_continues_numbering(daemon, capsys):
    d = daemon
    pid = _first_plan(d, capsys)
    at = len(d["calls"])
    rc, out, text = _many(d, [_item("ci watch"), _item("texts", wp="E")], "--plan", pid,
                          "--title", "round 2", capsys=capsys)
    assert rc == 0, out
    assert out["plan"] == pid
    doc = sp.load(pid)
    assert [c["wp"] for c in doc["packages"]] == ["W1", "W2", "W3", "E"]
    assert doc["title"] == "Ship loop"                                    # the piece of work keeps its name
    assert len(list((sp._dir()).glob("pl_*[0-9a-f].json"))) == 1          # no second plan
    [batch] = [b for m, p, b in d["calls"][at:] if p == "/dispatch/batch"]
    assert [(i["plan"], i["wp"]) for i in batch["items"]] == [(pid, "W3"), (pid, "E")]
    assert [(r["index"], r["wp"], r["ok"]) for r in out["results"]] == [(0, "W3", True), (1, "E", True)]
    assert f"plan {pid} · Ship loop · 4 packages" in text
    # a single dispatch adds the next one
    rc, got = _single(d, "--plan", pid, capsys=capsys)
    assert rc == 0, got
    [one] = got["dispatched"]                                              # plan dispatch's shape
    assert got["plan"] == pid and one["wp"] == "W4" and one["ok"] is True and one["dispatch_id"].startswith("so_")
    assert d["sent"][-1]["plan"] == pid and d["sent"][-1]["wp"] == "W4" and d["sent"][-1]["revision"] == "rev1"
    assert [c["wp"] for c in sp.load(pid)["packages"]] == ["W1", "W2", "W3", "E", "W4"]
    # a new item naming a package the plan has is refused (a redo is --again), nothing sent
    n = len(d["sent"])
    rc, out, _ = _many(d, [_item("again", wp="W2")], "--plan", pid, capsys=capsys)
    assert rc == 1 and "W2 is already a package" in out["detail"] and len(d["sent"]) == n


# ── C2 ──────────────────────────────────────────────────────────────────────

def test_c2_adding_to_a_done_plan_reopens_it(daemon, capsys, monkeypatch):
    d = daemon
    clock = iter(f"2026-12-01T0{h}:00:00Z" for h in range(1, 10))
    monkeypatch.setattr(sp, "_now", lambda: next(clock))
    pid = _first_plan(d, capsys)
    for r in d["log"]:
        r["stage"] = "accepted"                                           # every package done
    [before] = sp.session_views(SID)
    assert before["done"] is True
    rc, out, _ = _many(d, [_item("implementation")], "--plan", pid, capsys=capsys)
    assert rc == 0, out
    [after] = sp.session_views(SID)
    assert after["plan"] == pid and after["done"] is False                 # open again
    assert after["updated_at"] > before["updated_at"]
    assert [i["state"] for i in after["packages"]] == ["done", "done", "sent"]


# ── C3 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("done", [False, True])
def test_c3_a_session_with_a_plan_must_name_it_or_new(daemon, capsys, tmp_path, done):
    d = daemon
    pid = _first_plan(d, capsys)
    if done:
        for r in d["log"]:
            r["stage"] = "accepted"
    sent = len(d["sent"])
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"title": "Other", "packages": [{**_item("x"), "wp": "W1"}]}))
    for run in (lambda: _many(d, [_item("round 2")], "--title", "Fixes", capsys=capsys)[:2],
                lambda: _single(d, capsys=capsys),
                lambda: (d["cli"].main(["plan", "write", "--file", str(plan_file)]),
                         json.loads(capsys.readouterr().out))):
        at = len(d["calls"])
        rc, out = run()
        assert rc == 1 and out["ok"] is False
        assert "--plan" in out["detail"] and "--new" in out["detail"] and "Nothing was sent" in out["detail"]
        assert out["plans"] == [{"plan": pid, "title": "Ship loop", "state": "done" if done else "open"}]
        assert _paths(d, at) == [("GET", "/plans")]                       # only the plans asked for
    assert len(d["sent"]) == sent and len(list(sp._dir().glob("pl_*[0-9a-f].json"))) == 1


# ── C4 ──────────────────────────────────────────────────────────────────────

def test_c4_new_starts_a_new_plan_and_no_plan_needs_no_flag(daemon, capsys, tmp_path):
    d = daemon
    # no plan yet: a single dispatch is a loose run, as before
    rc, got = _single(d, title="loose", capsys=capsys)
    assert rc == 0 and got.get("plan") is None and d["sent"][-1]["plan"] is None
    assert ("POST", "/dispatch") in _paths(d)
    pid = _first_plan(d, capsys)                                           # still no plan needed for this
    rc, out, _ = _many(d, [_item("other work")], "--new", "--title", "Pollinate fixes", capsys=capsys)
    assert rc == 0 and out["plan"] != pid and sp.load(out["plan"])["title"] == "Pollinate fixes"
    rc, got = _single(d, "--new", title="design gap", capsys=capsys)
    assert rc == 0, got
    assert got["dispatched"][0]["ok"] is True
    one = sp.load(got["plan"])
    assert got["plan"] not in (pid, out["plan"]) and one["title"] == "design gap"
    assert [c["wp"] for c in one["packages"]] == ["W1"] and d["sent"][-1]["plan"] == got["plan"]
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"title": "Written", "packages": [{**_item("x"), "wp": "W1"}]}))
    assert d["cli"].main(["plan", "write", "--new", "--file", str(plan_file)]) == 0
    assert "Written" in capsys.readouterr().out
    assert len(list(sp._dir().glob("pl_*[0-9a-f].json"))) == 4


# ── C5 ──────────────────────────────────────────────────────────────────────

def test_c5_plan_of_another_session_is_refused(daemon, capsys):
    d = daemon
    other = sp.write("s-other9", {"title": "Theirs", "packages": [{**_item("a"), "wp": "W1"}]},
                     log=lambda: list(d["log"]))["plan"]
    for run in (lambda: _many(d, [_item("b")], "--plan", other, capsys=capsys)[:2],
                lambda: _single(d, "--plan", other, capsys=capsys)):
        at = len(d["calls"])
        rc, out = run()
        assert rc == 1 and "another session's plan" in out["detail"] and "--new" in out["detail"]
        assert _paths(d, at) == [("GET", "/plans")]
    assert d["sent"] == [] and [c["wp"] for c in sp.load(other)["packages"]] == ["W1"]


# ── C6 ──────────────────────────────────────────────────────────────────────

def test_c6_caps_say_new(daemon, capsys, tmp_path):
    d = daemon
    rc, out, _ = _many(d, [_item(f"t{i}") for i in range(19)], "--title", "Big", capsys=capsys)
    assert rc == 0, out
    pid = out["plan"]
    n = len(d["sent"])
    rc, out, _ = _many(d, [_item("x"), _item("y")], "--plan", pid, capsys=capsys)
    assert rc == 1 and "at most 20" in out["detail"] and "--new" in out["detail"] and len(d["sent"]) == n
    # a whole-plan rewrite past the cap says the same, from the plan's own write
    doc = sp.load(pid)
    more = [dict(c) for c in doc["packages"]] + [{**_item("y"), "wp": "Y1"}, {**_item("z"), "wp": "Z1"}]
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"title": "Big", "packages": more}))
    assert d["cli"].main(["plan", "write", "--plan", pid, "--file", str(plan_file)]) == 1
    got = json.loads(capsys.readouterr().out)
    assert "at most 20" in got["detail"] and "--new" in got["detail"]
    # the 40-dispatch cap of a plan
    rows = [{"dispatch_id": f"so_{i:012x}", "plan": pid, "wp": f"X{i}"} for i in range(40)]
    with pytest.raises(dispatch_plan.CountRefused, match="--new"):
        dispatch_plan.reserve(pid, "Q1", rows, belongs=lambda r: True, again=False, is_open=lambda r: False)


# ── C7: two waves at once ───────────────────────────────────────────────────

def test_c7_a_wave_never_overwrites_another_written_meanwhile(daemon, capsys, monkeypatch):
    d = daemon
    clock = iter(f"2026-12-01T0{h}:00:00Z" for h in range(1, 10))
    monkeypatch.setattr(sp, "_now", lambda: next(clock))
    pid = _first_plan(d, capsys)
    real = d["cli"]._which_plan
    theirs = iter(("Z8", "Z9"))

    def racing(args, session, how):
        view, rc = real(args, session, how)
        if view is not None:                # another wave is written between this read and its write
            doc = sp.load(pid)
            sp.write(SID, {"title": doc["title"], "packages": doc["packages"] + [{**_item("theirs"), "wp": next(theirs)}]},
                     pid, log=lambda: list(d["log"]))
        return view, rc
    monkeypatch.setattr(d["cli"], "_which_plan", racing)
    n = len(d["sent"])
    rc, out, _ = _many(d, [_item("mine")], "--plan", pid, capsys=capsys)
    assert rc == 1 and "changed since it was read" in out["detail"] and len(d["sent"]) == n
    assert [c["wp"] for c in sp.load(pid)["packages"]] == ["W1", "W2", "Z8"]   # the other wave kept
    rc, got = _single(d, "--plan", pid, capsys=capsys)
    assert rc == 1 and "changed since it was read" in got["detail"] and len(d["sent"]) == n


def test_c7_the_same_second_is_no_hole(daemon, capsys, monkeypatch):
    """Two writes in one second: the plan's write count, not its time, tells them apart."""
    d = daemon
    monkeypatch.setattr(sp, "_now", lambda: "2026-12-01T01:00:00Z")
    pid = _first_plan(d, capsys)
    real = d["cli"]._which_plan

    def racing(args, session, how):
        view, rc = real(args, session, how)
        doc = sp.load(pid)
        sp.write(SID, {"title": doc["title"], "packages": doc["packages"] + [{**_item("theirs"), "wp": "Z8"}]},
                 pid, log=lambda: list(d["log"]))
        return view, rc
    monkeypatch.setattr(d["cli"], "_which_plan", racing)
    rc, got = _single(d, "--plan", pid, capsys=capsys)
    assert rc == 1 and "changed since it was read" in got["detail"]
    assert [c["wp"] for c in sp.load(pid)["packages"]] == ["W1", "W2", "Z8"] and sp.load(pid)["rev"] == 2


def test_c8_a_hand_edited_rev_reads_as_zero(daemon, capsys):
    """A plan file whose ``rev`` is not a whole number neither breaks the views nor
    errors the write: it reads as 0."""
    d = daemon
    pid = _first_plan(d, capsys)
    doc = sp.load(pid)
    sp._write(sp._path(pid), {**doc, "rev": "x"})
    [v] = sp.session_views(SID)
    assert v["plan"] == pid and v["rev"] == 0
    assert sp.write(SID, {"title": doc["title"], "packages": doc["packages"]}, pid, log=lambda: list(d["log"]),
                    expect=0)["rev"] == 1
