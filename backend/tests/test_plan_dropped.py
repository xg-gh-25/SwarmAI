"""Swarm Out plans that end: a package discarded on purpose counts as ended (``dropped``),
and a plan nothing went out of is not kept (core/dispatch_plan.derive,
core/swarm_out_plans, scripts/swarm_out ``dispatch-many`` / ``dispatch --new``).

Questions answered:
- D1: is a plan of one package whose run the agent discarded done, the package ``dropped``
  with the discard's why, while one closed by expiry keeps the plan open, and one sent
  again with ``--again`` and running is not done?
- D2: is a plan of W1 accepted + W2 discarded done; is W3, waiting for the discarded W2
  (directly, or through another package dropped that way), dropped with "upstream W2
  dropped" and the plan done; does a closed upstream that was not discarded keep it open?
- D3: does the plan's view read the discard from the run's settle record (the person's
  too), and do the text DAG and ``plan show`` say "W2 dropped: <why>"?
- D4: does a done-by-drop plan older than DONE_SHOWN_DAYS leave the listings, and an old
  plan nothing went out of too, while a young one stays listed?
- D5: is ``outcome()`` still "open" for an unfinished plan with a dropped package?
- D6: does ``dispatch-many --new`` (and ``dispatch --new``) whose every send fails leave
  no plan, saying so, while ``--plan <existing>`` and a partly sent batch keep it?
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from core import dispatch_plan as dp, swarm_out, swarm_out_plans as sp, swarm_out_settle
from tests.test_runs_grouped_by_plan import SID, _item, _many, daemon  # noqa: F401 — the fixture


def _pkg(wp, after=()):
    return {"wp": wp, "title": f"t {wp}", "task": f"do {wp}", "acceptance": "ok", "execution": "native",
            "returns": "commits", "after": list(after)}


def _at(minutes: int) -> str:
    return (datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _row(did, wp, minutes=0):
    return {"dispatch_id": did, "wp": wp, "sent_at": _at(minutes)}


DISCARDED = {"stage": "closed", "closed_at": _at(20), "discarded": True,
             "discard_why": "a duplicate of the same task already running in another plan"}


# ── D1 / D2: the derived picture ─────────────────────────────────────────────

def test_d1_a_plan_whose_only_package_was_discarded_is_done_and_one_expired_is_not():
    packages = dp.validate([_pkg("W1")])
    v = dp.derive(packages, [_row("so_1", "W1")], {"so_1": DISCARDED}, now=_at(30))
    [w1] = v["packages"]
    assert w1["state"] == "closed" and w1["dropped"] is True
    assert w1["dropped_why"] == DISCARDED["discard_why"]
    assert v["done"] is True
    # closed by expiry: no discard command, the agent still has to decide
    v = dp.derive(packages, [_row("so_1", "W1")], {"so_1": {"stage": "closed", "closed_at": _at(20)}}, now=_at(30))
    assert v["packages"][0]["dropped"] is False and v["packages"][0]["dropped_why"] is None
    assert v["done"] is False
    # discarded, then sent again with --again and running: the latest dispatch decides
    rows = [_row("so_1", "W1"), _row("so_2", "W1", 25)]
    v = dp.derive(packages, rows, {"so_1": DISCARDED, "so_2": {"stage": "running"}}, now=_at(30))
    assert v["packages"][0]["state"] == "sent" and v["packages"][0]["dropped"] is False
    assert v["done"] is False


def test_d2_accepted_and_discarded_is_done_and_a_package_behind_a_discard_is_dropped():
    packages = dp.validate([_pkg("W1"), _pkg("W2")])
    facts = {"so_1": {"stage": "accepted", "done_at": _at(10)}, "so_2": DISCARDED}
    v = dp.derive(packages, [_row("so_1", "W1"), _row("so_2", "W2")], facts, now=_at(30))
    assert v["done"] is True
    # W3 waits for the discarded W2, W4 for W3: both dropped, the plan done
    packages = dp.validate([_pkg("W1"), _pkg("W2"), _pkg("W3", ["W2"]), _pkg("W4", ["W3"])])
    v = dp.derive(packages, [_row("so_1", "W1"), _row("so_2", "W2")], facts, now=_at(30))
    by = {i["wp"]: i for i in v["packages"]}
    assert by["W3"]["state"] == "upstream_closed" and by["W3"]["dropped"] is True
    assert by["W3"]["dropped_why"] == "upstream W2 dropped"
    assert by["W4"]["state"] == "upstream_closed" and by["W4"]["closed_upstream"] == ["W3"]
    assert by["W4"]["dropped"] is True and by["W4"]["dropped_why"] == "upstream W3 dropped"
    assert v["done"] is True and v["ready"] == []
    text = dp.render_text({**v, "plan": "pl_00000000", "title": "t"})
    assert f"W2 dropped: {DISCARDED['discard_why']}" in text and "W3 dropped: upstream W2 dropped" in text
    # W2 expired (not discarded): W3 is not dropped and the plan stays open
    facts2 = {**facts, "so_2": {"stage": "closed", "closed_at": _at(20)}}
    v = dp.derive(packages, [_row("so_1", "W1"), _row("so_2", "W2")], facts2, now=_at(30))
    by = {i["wp"]: i for i in v["packages"]}
    assert by["W3"]["state"] == "upstream_closed" and by["W3"]["dropped"] is False
    assert by["W4"]["state"] == "waiting" and v["done"] is False
    # one upstream discarded, another closed some other way: not dropped
    packages = dp.validate([_pkg("W1"), _pkg("W2"), _pkg("W3", ["W1", "W2"])])
    facts3 = {"so_1": {"stage": "closed", "closed_at": _at(5)}, "so_2": DISCARDED}
    v = dp.derive(packages, [_row("so_1", "W1"), _row("so_2", "W2")], facts3, now=_at(30))
    w3 = next(i for i in v["packages"] if i["wp"] == "W3")
    assert w3["state"] == "upstream_closed" and w3["dropped"] is False and v["done"] is False
    # a package still ready keeps a plan with a dropped one open
    packages = dp.validate([_pkg("W1"), _pkg("W2")])
    v = dp.derive(packages, [_row("so_2", "W2")], {"so_2": DISCARDED}, now=_at(30))
    assert v["ready"] == ["W1"] and v["done"] is False


# ── D3..D5: the plan store reads the discard from the settle record ─────────

@pytest.fixture
def plans(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(dp, "_INFLIGHT", {})
    log: list[dict] = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(log))
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": list(reversed(log))})
    records: dict[str, dict] = {}
    monkeypatch.setattr(swarm_out_settle, "load", lambda did: records.get(did, {}))
    return log, records


def _write(packages):
    return sp.write(SID, {"title": "t", "packages": [{**p, "brain": "Lib"} for p in packages]}, log=lambda: [])


def _discard(records, did, *, by="agent", why="the person said stop", at=None):
    at = at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    records[did] = {"abandoned_at": at, "commands": [
        {"at": at, "by": by, "decision": "discard", "command": "discard", "why": why}]}


def _later(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_d3_the_view_reads_the_discard_and_the_text_says_dropped(plans):
    log, records = plans
    doc = _write([_pkg("W1"), _pkg("W2")])
    pid = doc["plan"]
    log += [{"dispatch_id": "so_000000000001", "plan": pid, "wp": "W1", "stage": "accepted"},
            {"dispatch_id": "so_000000000002", "plan": pid, "wp": "W2", "stage": "closed"}]
    records["so_000000000001"] = {"settled": {"outcome": "passed", "at": _later(0)}}
    _discard(records, "so_000000000002", why="the mission was closed DONE outside this run")
    [v] = sp.session_views(SID)
    w2 = next(i for i in v["packages"] if i["wp"] == "W2")
    assert w2["dropped"] is True and w2["dropped_why"] == "the mission was closed DONE outside this run"
    assert v["done"] is True and not v.get("finished_at")
    assert "W2 dropped: the mission was closed DONE outside this run" in v["text"]
    # the person's discard from the panel, with no why: still dropped, said as theirs
    records["so_000000000002"] = {"abandoned_at": _later(0), "commands": [
        {"at": _later(0), "by": "person", "decision": "discard", "command": "discard", "why": ""}]}
    [v] = sp.session_views(SID)
    w2 = next(i for i in v["packages"] if i["wp"] == "W2")
    assert w2["dropped"] is True and w2["dropped_why"] == "discarded by the person" and v["done"] is True
    # expired instead: not dropped, the plan open
    records["so_000000000002"] = {"settled": {"outcome": "expired", "at": _later(0)}}
    [v] = sp.session_views(SID)
    assert next(i for i in v["packages"] if i["wp"] == "W2")["dropped"] is False and v["done"] is False


def test_d4_done_by_drop_and_never_sent_plans_age_out_of_the_listings(plans):
    log, records = plans
    dropped = _write([_pkg("W1")])
    log.append({"dispatch_id": "so_000000000001", "plan": dropped["plan"], "wp": "W1", "stage": "closed"})
    _discard(records, "so_000000000001")
    never = _write([_pkg("W1"), _pkg("W2", ["W1"])])
    open_ = _write([_pkg("W1")])
    log.append({"dispatch_id": "so_000000000002", "plan": open_["plan"], "wp": "W1", "stage": "running"})
    young = {v["plan"] for v in sp.session_views(SID)}
    assert young == {dropped["plan"], never["plan"], open_["plan"]}
    old = {v["plan"] for v in sp.session_views(SID, now=_later(sp.DONE_SHOWN_DAYS + 1))}
    assert old == {open_["plan"]}
    # its file stays on disk, and it is still read by its id
    assert sp.load(never["plan"]) is not None and sp.plan_view(never["plan"]) is not None
    # the Swarm Out panel's listing the same way
    old_all = {v["plan"] for v in sp.all_views("", now=_later(sp.DONE_SHOWN_DAYS + 1))}
    assert dropped["plan"] not in old_all and never["plan"] not in old_all


def test_d5_outcome_is_unchanged_for_an_unfinished_plan_with_a_dropped_package(plans):
    log, records = plans
    doc = _write([_pkg("W1")])
    log.append({"dispatch_id": "so_000000000001", "plan": doc["plan"], "wp": "W1", "stage": "closed"})
    _discard(records, "so_000000000001")
    assert sp.plan_view(doc["plan"])["done"] is True
    assert sp.outcome(doc["plan"]) == "open"


# ── D6: a plan nothing went out of is not kept ───────────────────────────────

@pytest.fixture
def failing(daemon, monkeypatch):  # noqa: F811
    """The daemon whose Hive side refuses every task containing FAILSEND (nothing sent)."""
    real = swarm_out._dispatch_spec

    async def hive_side(*a, **k):
        if "FAILSEND" in a[6]:
            raise swarm_out.SwarmOutError("placement refused it: no Hive takes this task")
        return await real(*a, **k)
    monkeypatch.setattr(swarm_out, "_dispatch_spec", hive_side)
    return daemon


def _plan_files(d):
    """Every file of the plans folder: plans and their sent marks."""
    return sorted(p.name for p in (d["tmp"] / "state" / "plans").glob("pl_*")) \
        if (d["tmp"] / "state" / "plans").exists() else []


def test_d6_dispatch_many_new_that_sends_nothing_keeps_no_plan(failing, capsys):
    d = failing
    rc, out, text = _many(d, [_item("a", task="do a FAILSEND"), _item("b", task="do b FAILSEND"),
                              _item("c", after=["W1"])], "--title", "Nothing goes", capsys=capsys)
    assert rc == 1 and out["ok"] is False
    assert out.get("plan") is None and out["plan_kept"] is False
    assert "plan not kept: nothing went out" in out["detail"]
    assert _plan_files(d) == []
    assert all(r["ok"] is False for r in out["results"] if r.get("sent") is not False)
    # fixed and sent again: one plan, and it went out
    rc, out, _ = _many(d, [_item("a"), _item("b")], "--title", "Nothing goes", capsys=capsys)
    assert rc == 0 and _plan_files(d) == [f"{out['plan']}.json", f"{out['plan']}.sent.json"]


def test_d6_a_partly_sent_batch_and_an_existing_plan_keep_the_plan(failing, capsys):
    d = failing
    rc, out, _ = _many(d, [_item("a"), _item("b", task="do b FAILSEND")], "--title", "Half", capsys=capsys)
    assert rc == 1 and sp.load(out["plan"]) is not None
    pid = out["plan"]
    assert [r["ok"] for r in out["results"]] == [True, False]
    # adding to the plan, every send failing: the plan stays as it was
    rc, out, _ = _many(d, [_item("c", task="do c FAILSEND")], "--plan", pid, capsys=capsys)
    assert rc == 1 and out["plan"] == pid and sp.load(pid) is not None
    assert "plan not kept" not in json.dumps(out)


def test_d6_dispatch_new_that_sends_nothing_keeps_no_plan(failing, capsys):
    d = failing
    rc = d["cli"].main(["dispatch", "--title", "one", "--brief", "b", "--brain", "Lib", "--task", "do FAILSEND",
                        "--acceptance", "tests pass", "--execution", "native", "--why", "small",
                        "--returns", "commits", "--revision", "rev1", "--new"])
    out = json.loads(capsys.readouterr().out.split("\n\n", 1)[0])
    assert rc == 1 and out["plan_kept"] is False and "plan not kept: nothing went out" in out["detail"]
    assert _plan_files(d) == []


def test_d6_forget_refuses_a_plan_anything_went_out_of(plans):
    log, _records = plans
    doc = _write([_pkg("W1")])
    pid = doc["plan"]
    with pytest.raises(sp.PlanRefused):
        sp.forget_unsent("s-other999", pid)                       # another session's
    log.append({"dispatch_id": "so_000000000001", "plan": pid, "wp": "W1", "stage": "running"})
    with pytest.raises(sp.PlanRefused, match="went out"):
        sp.forget_unsent(SID, pid)
    assert sp.load(pid) is not None
    log.clear()
    rewritten = sp.write(SID, {"title": "t", "packages": [{**_pkg("W1"), "brain": "Lib"}, {**_pkg("W2"), "brain": "Lib"}]},
                         pid, log=lambda: [])
    assert rewritten["rev"] == 2
    with pytest.raises(sp.PlanRefused, match="written more than once"):
        sp.forget_unsent(SID, pid)
    fresh = _write([_pkg("W1")])
    sp._write(sp._sent_path(fresh["plan"]), ["W1"])               # a dispatch that may have gone out
    with pytest.raises(sp.PlanRefused, match="went out"):
        sp.forget_unsent(SID, fresh["plan"])
    sp._sent_path(fresh["plan"]).unlink()
    sp.forget_unsent(SID, fresh["plan"])
    assert sp.load(fresh["plan"]) is None and not sp._sent_path(fresh["plan"]).exists()


# ── what the review asked: one signal for a discard, every reader of it ──────

def test_a_discard_is_read_from_its_own_mark_and_from_the_snapshot_row(plans):
    log, records = plans
    doc = _write([_pkg("W1"), _pkg("W2")])
    pid = doc["plan"]
    log += [{"dispatch_id": "so_000000000001", "plan": pid, "wp": "W1", "stage": "accepted"},
            {"dispatch_id": "so_000000000002", "plan": pid, "wp": "W2", "stage": "closed"}]
    records["so_000000000001"] = {"settled": {"outcome": "passed", "at": _later(0)}}
    # discarded, its decision-record entry lost: the discard's own mark and note decide
    records["so_000000000002"] = {"abandoned_at": _later(0), "discard_note": "re-dispatched with the repository"}
    w2 = next(i for i in sp.plan_view(pid)["packages"] if i["wp"] == "W2")
    assert w2["dropped"] is True and w2["dropped_why"] == "re-dispatched with the repository"
    # the change block's line reads no settle record: the snapshot row says discarded
    log[1]["why"] = "discarded"
    key, line = sp.digest_line(log[1], {"runs": list(reversed(log))})
    assert key == pid and line == "plan t: all 2 packages ended (1 dropped)"
    log[1]["why"] = "expired"
    assert sp.digest_line(log[1], {"runs": list(reversed(log))})[1] == "plan t: every package sent, none waiting to go"


def test_a_failed_owner_write_keeps_the_plan_whole(plans, monkeypatch):
    from core import swarm_run
    doc = _write([_pkg("W1")])
    pid = doc["plan"]
    swarm_run.set_owner(pid, SID, None, "person", "2026-12-24T00:00:00Z")     # an entry to drop

    def fail(*a, **k):
        raise OSError("disk full")
    import os
    with monkeypatch.context() as m:
        m.setattr(os, "replace", fail)
        with pytest.raises(sp.PlanRefused, match="could not be removed"):
            sp.forget_unsent(SID, pid)
    assert sp.load(pid) is not None and swarm_run.adopted(pid) == SID
    assert not [p for p in swarm_run._owners_path().parent.iterdir() if p.name.endswith(".tmp")]


def test_a_handover_moves_an_unfinished_plan_with_a_dropped_package(plans, monkeypatch):
    log, records = plans
    doc = _write([_pkg("W1")])
    log.append({"dispatch_id": "so_000000000001", "plan": doc["plan"], "wp": "W1", "stage": "closed"})
    _discard(records, "so_000000000001")
    assert sp.plan_view(doc["plan"])["done"] is True
    assert sp.hand_over(SID, "s-next0001", "", by="person") == [doc["plan"]]
    assert sp.owner(sp.load(doc["plan"])) == "s-next0001"


def test_a_failed_file_removal_after_the_owner_step_keeps_plan_and_owner(plans, monkeypatch):
    from core import swarm_run
    doc = _write([_pkg("W1")])
    pid = doc["plan"]
    swarm_run.set_owner(pid, SID, None, "person", "2026-12-24T00:00:00Z")
    import os
    real = os.replace
    calls = []

    def flaky(src, dst):
        calls.append(str(src))
        if str(src).endswith(f"{pid}.json"):               # the plan file cannot be moved away
            raise PermissionError("busy")
        return real(src, dst)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", flaky)
        with pytest.raises(sp.PlanRefused, match="it is kept"):
            sp.forget_unsent(SID, pid)
    assert sp.load(pid) is not None and swarm_run.adopted(pid) == SID
    # the owner step fails after the file was moved: the file comes back, the entry stays
    with monkeypatch.context() as m:
        m.setattr(swarm_run, "forget_owner", lambda key: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(sp.PlanRefused, match="it is kept"):
            sp.forget_unsent(SID, pid)
    assert sp.load(pid) is not None and swarm_run.adopted(pid) == SID
    assert [p.name for p in (sp._dir()).iterdir() if p.name.endswith(".gone")] == []
    # and when every step works, nothing of it is left
    sp.forget_unsent(SID, pid)
    assert sp.load(pid) is None and swarm_run.adopted(pid) is None
    assert [p.name for p in sp._dir().iterdir()] == []


def test_a_new_plan_never_takes_an_id_whose_sent_mark_is_still_on_disk(plans, monkeypatch):
    import secrets
    sp._dir().mkdir(parents=True, exist_ok=True)
    sp._write(sp._sent_path("pl_0000aaaa"), [])                      # a leftover mark, no plan
    ids = iter(["0000aaaa", "0000bbbb"])
    real = secrets.token_hex
    monkeypatch.setattr(secrets, "token_hex", lambda n: next(ids) if n == 4 else real(n))   # the plan ids only
    assert _write([_pkg("W1")])["plan"] == "pl_0000bbbb"
