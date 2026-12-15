"""A wake's research delegated through Swarm Out (core/bots/delegate.py; design
docs/design/2026-11-27-bots.md §7, B4).

Questions: (1) does the task a delegated research sends carry only the structured facts
and the group's Brains with their units: no message text, no thread title, no participant
name, no personal fact, no goal or SOP (asserted on the dispatch's own arguments, through
a whole wake); (2) do the notes and actions that come back get decided and drafted at
home, and is the run accepted; (3) does a delegation no place takes, or a group naming no
Brain, fall back to research at home, and say so in the ledger; (4) does a delegated run
that ends without an answer fail the wake, as a local research does?
"""
from __future__ import annotations

import asyncio
import json
from datetime import date

import pytest

from core import swarm_out, swarm_out_results, swarm_out_settle, task_spec
from core.bots import delegate, ledger, runner
from core.bots.inputs import PersonalFact
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT, FakeUnit

TODAY = date(2026, 11, 27)
RAW = "PRIVATE-MESSAGE-BODY: can you send the Acme pricing sheet?"
PERSONAL_TEXT = "PERSONAL-FACT: you wrote to Priya 6 times"
GOAL = "Nobody who needs my reply is missed."
BETA_UNIT = "Beta's margin is 41 percent."


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)



def _setup(tmp_path, monkeypatch, places="[elastic, cloud-desktop:dev-dsk]", commitments=()):
    ws = bf.make_workspace(tmp_path, monkeypatch,
                           runtime_more=f"  delegate:\n    research: {places}\n")
    bf.ready_bot(ws)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(
        threads=[bf.thread("t1", text=RAW)],
        personal=[PersonalFact("counterpart-history", "u-priya", PERSONAL_TEXT)]))
    bf.install_recall(monkeypatch, {
        "Alpha": [FakeUnit("a1a1a1a1", str(ws / "Projects/Alpha/TECH.md"), 3, "Alpha launches 12-02.")],
        "Beta": [FakeUnit("b2b2b2b2", str(ws / "Projects/Beta/TECH.md"), 7, BETA_UNIT)]})
    bf.install_reader(monkeypatch, {"projects": ["Alpha", "Beta"], "people": ["u-priya"],
                                    "ask_kind": "review", "due": "2026-11-28", "needs_reply": True,
                                    "commitments": list(commitments)})
    return ws, adapter


class Dispatch:
    """``swarm_out.dispatch_spec`` and what follows it, faked: each call recorded; a place
    in *refuse* raises as a dispatch no location could take; the run's answer *report*."""

    def __init__(self, monkeypatch, *, report="", ended="completed", refuse=()):
        self.calls: list[dict] = []
        self.verdicts: list[tuple] = []
        self.refuse = set(refuse)

        async def hive_ref(place):
            return {"elastic": "elastic-1"}.get(place, place.split(":", 1)[-1])

        async def dispatch_spec(hive_ref, title, brain, task, acceptance, mode=None, execution=None,
                                origin="swarm-out", **kw):
            self.calls.append({"hive_ref": hive_ref, "title": title, "brain": brain, "task": task,
                               "acceptance": acceptance, "execution": execution, "origin": origin, **kw})
            if hive_ref in self.refuse:
                raise swarm_out.SwarmOutRefused(f"no Hive can take {brain}'s task now ({hive_ref}: at_quota)", False)
            return {"dispatch_id": f"d{len(self.calls)}", "hive": hive_ref}

        async def fetch(row):
            return {"result": {"ended": ended, "report": report, "ended_at": "2026-11-27T09:30:00Z"}}

        monkeypatch.setattr(delegate, "_hive_ref", hive_ref)
        monkeypatch.setattr(task_spec, "build", lambda *a, **k: {"revision": "rev-1"})
        monkeypatch.setattr(swarm_out, "dispatch_spec", dispatch_spec)
        monkeypatch.setattr(swarm_out, "_log_row_of", lambda did: {"dispatch_id": did})
        monkeypatch.setattr(swarm_out_results, "fetch", fetch)
        monkeypatch.setattr(swarm_out_settle, "set_verdict",
                            lambda *a: self.verdicts.append(a) or {"verdict": "pass"})
        monkeypatch.setattr(delegate, "POLL_S", 0)


def _wake(ws):
    return asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, today=TODAY))


def _last_wake():
    return [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"][-1]


ANSWER = bf.actions_block([{"action": "draft_reply", "thread": "t1", "args": {}}],
                          [{"thread": "t1", "text": "Alpha launches on 12-02.", "brain": "Alpha", "unit": "a1a1a1a1"},
                           {"thread": "t1", "text": "a margin", "brain": "Beta", "unit": "b2b2b2b2"},
                           {"thread": "t1", "text": "a forged one", "brain": "Gamma", "unit": "c3c3c3c3"}])


def test_payload_has_no_raw_text_or_personal_facts(tmp_path, monkeypatch):
    # a commitment the reader wrote in the message's own words (or an injected line made it)
    ws, _adapter = _setup(tmp_path, monkeypatch, commitments=[
        {"to": "u-priya", "what": RAW, "due": "2026-11-28"}])
    fake = Dispatch(monkeypatch, report=ANSWER)
    local = bf.install_research(monkeypatch, "should not run")
    assert _wake(ws) == "done"
    assert local == [], "the research went out, not here"
    (call,) = fake.calls
    sent = json.dumps(call, ensure_ascii=False)        # every argument of the dispatch
    sop = (ws / "Bots" / BOT / "SOP.md").read_text(encoding="utf-8").strip()
    for never in (RAW, "Thread t1", "Priya", PERSONAL_TEXT, "counterpart-history", GOAL, sop):
        assert never not in sent, never
    # what travels: the facts and the group's Brains' units, under the first Brain
    assert call["brain"] == "Alpha" and call["hive_ref"] == "elastic-1"
    assert '"ask_kind": "review"' in call["task"] and '"u-priya"' in call["task"]
    assert '"due": "2026-11-28"' in call["task"], "a commitment travels as who and when only"
    assert "[Brain Alpha · unit a1a1a1a1]" in call["task"] and "Alpha launches 12-02." in call["task"]
    assert "[Brain Beta · unit b2b2b2b2]" in call["task"] and BETA_UNIT in call["task"]
    assert call["returns"] == "answer" and call["execution"] == "native" and call["origin"] == f"bot:{BOT}"


def test_payload_filter_is_pure_and_allowlisted():
    from core.bots.research import Group
    t = bf.thread("t1", text=RAW)
    group = Group(brains=("Alpha", "Beta"), threads=[t])
    facts = {"t1": {"projects": ["Alpha", "Beta"], "people": ["u-priya"], "ask_kind": "review",
                    "due": "", "needs_reply": True, "commitments": [], "summary": RAW, "title": "x"}}
    units = [{"brain": "Alpha", "unit": "a1", "text": "ok"},
             {"brain": "Beta", "unit": "b2", "text": BETA_UNIT},
             {"brain": "Alpha", "unit": "a2", "text": "also Alpha"}]
    data = delegate.payload(group, facts, units, ("Alpha",))
    assert set(data["threads"]["t1"]) == {*delegate.FACT_KEYS, "external_or_public"}
    assert data["threads"]["t1"]["projects"] == ["Alpha"]
    assert [u["unit"] for u in data["units"]] == ["a1", "a2"] and data["brains"] == ["Alpha"]
    # units go whole or not at all to fit a Swarm Out task
    big = {**data, "units": [{"brain": "Alpha", "unit": f"u{i}", "text": "x" * 3000} for i in range(10)]}
    fitted = delegate.fit(big, swarm_out.MAX_TASK_CHARS)
    assert 0 < len(fitted["units"]) < 10 and all(len(u["text"]) == 3000 for u in fitted["units"])
    assert len(delegate.task_text(fitted)) <= swarm_out.MAX_TASK_CHARS


def test_delegated_research_notes_come_back(tmp_path, monkeypatch):
    ws, adapter = _setup(tmp_path, monkeypatch)
    fake = Dispatch(monkeypatch, report=ANSWER)
    bf.install_research(monkeypatch, "should not run")
    assert _wake(ws) == "done"
    # drafted at home from the notes that came back; a note naming a unit that did not travel loses it
    ((tid, notes),) = adapter.drafts
    assert tid == "t1"
    assert [(n.text, n.brain, n.unit) for n in notes] == [("Alpha launches on 12-02.", "Alpha", "a1a1a1a1"),
                                                           ("a margin", "Beta", "b2b2b2b2"),
                                                           ("a forged one", "", "")]
    rec = _last_wake()
    assert rec["research_at"] == [{"group": 0, "ran_at": "elastic", "location": "elastic-1",
                                   "dispatch_id": "d1", "tried": []}]
    assert [a["verdict"] for a in rec["actions"]] == ["allow"]
    assert {u["brain"] for u in rec["context"]["units"]} == {"Alpha", "Beta"}
    assert rec["context"]["sessions"] == ["d1"] and rec["context"]["personal"] == []
    # the Bot accepted its run's answer, so the run settles
    assert fake.verdicts == [("d1", "pass", "the Bot took the research notes", "2026-11-27T09:30:00Z")]


def test_failed_placement_falls_back_home_in_ledger(tmp_path, monkeypatch):
    ws, adapter = _setup(tmp_path, monkeypatch)
    fake = Dispatch(monkeypatch, refuse=("elastic-1", "dev-dsk"))
    local = bf.install_research(monkeypatch, bf.actions_block(
        [{"action": "draft_reply", "thread": "t1", "args": {}}]))
    assert _wake(ws) == "done"
    assert [c["hive_ref"] for c in fake.calls] == ["elastic-1", "dev-dsk"]     # each place, in order
    assert len(local) == 1, "research ran at home"
    assert PERSONAL_TEXT in local[0].message, "at home it has the person's own facts"
    rec = _last_wake()
    (row,) = rec["research_at"]
    assert row["ran_at"] == "local" and row["fell_back"] is True
    assert row["why"] == "no place it may go to took it"
    assert [t["place"] for t in row["tried"]] == ["elastic", "cloud-desktop:dev-dsk"]
    assert "at_quota" in row["tried"][0]["why"]
    assert adapter.drafts and rec["outcome"] == "done"


def test_a_group_naming_no_brain_falls_back_without_sending(tmp_path, monkeypatch):
    ws, _adapter = _setup(tmp_path, monkeypatch)
    bf.install_reader(monkeypatch, {"projects": [], "people": ["u-priya"], "ask_kind": "review",
                                    "due": "", "needs_reply": True, "commitments": []})
    fake = Dispatch(monkeypatch, report=ANSWER)
    local = bf.install_research(monkeypatch, bf.actions_block([]))
    assert _wake(ws) == "done"
    assert fake.calls == [] and len(local) == 1
    (row,) = _last_wake()["research_at"]
    assert row["fell_back"] is True and row["why"] == "it names no Brain to send the task under"


def test_following_a_sent_research_that_breaks_fails_the_wake(tmp_path, monkeypatch):
    ws, _adapter = _setup(tmp_path, monkeypatch)
    Dispatch(monkeypatch, report=ANSWER)
    stopped = []

    def gone(did):
        raise swarm_out.SwarmOutError(f"no dispatch {did}")

    async def stop_run(did):
        stopped.append(did)
        return {}
    monkeypatch.setattr(swarm_out, "_log_row_of", gone)
    monkeypatch.setattr(swarm_out, "stop_run", stop_run)
    bf.install_research(monkeypatch, "should not run")
    assert _wake(ws) == "failed"
    rec = _last_wake()
    assert rec["outcome"] == "failed" and "following the research at elastic failed" in rec["reason"]
    assert stopped == ["d1"] and rec["context"]["sessions"] == ["d1"]


@pytest.mark.parametrize("ended,report", [("error", ""), ("completed", "no block here")])
def test_a_delegated_run_without_an_answer_fails_the_wake(tmp_path, monkeypatch, ended, report):
    ws, adapter = _setup(tmp_path, monkeypatch)
    Dispatch(monkeypatch, report=report, ended=ended)
    local = bf.install_research(monkeypatch, "should not run")
    assert _wake(ws) == "failed"
    assert local == [] and adapter.drafts == []
    rec = _last_wake()
    assert rec["outcome"] == "failed" and rec["research_at"] == [{"group": 0, "ran_at": "elastic"}]
    assert rec["context"]["sessions"] == ["d1"]
    assert "cursors" not in rec, "the next wake sees the same threads"


LOOP_WHAT = "LOOP-WHAT: send Priya the reorg list"
LOOP_TITLE = "LOOP-TITLE: Reorg"


def test_a_delegated_research_carries_no_open_loop_and_no_input_facts(tmp_path, monkeypatch):
    """Merged B3/B3c + B4: open loops (what the person promised or waits for, in the
    reader's words) and the input's own facts (who, the lane) never travel; research at
    home still sees the loops of its own threads (``open_for``)."""
    import dataclasses
    from core.bots import executor
    ws, adapter = _setup(tmp_path, monkeypatch)
    adapter.threads = [dataclasses.replace(bf.thread("t1", text=RAW),
                                           facts={"who": "Priya Secretname", "lane": "reply",
                                                  "needs_reply": True})]
    for item, tid in (("p-1", "t1"), ("p-2", "t-other")):
        executor.record(BOT, "open", item=item, loop="promised", thread=tid, input="inbox",
                        what=LOOP_WHAT, to="u-priya", to_name="Priya", title=LOOP_TITLE, due="",
                        since="2026-11-27T09:00:00+00:00", external=False, public=False)
    fake = Dispatch(monkeypatch, report=ANSWER)
    assert _wake(ws) == "done"
    (call,) = fake.calls
    sent = json.dumps(call, ensure_ascii=False)
    for never in (LOOP_WHAT, LOOP_TITLE, "p-1", "p-2", "Secretname", '"lane"', '"input"'):
        assert never not in sent, never
    assert _last_wake()["research_at"][0]["ran_at"] == "elastic"
    # a fallback home: the local research sees the loops (all of them)
    fake = Dispatch(monkeypatch, refuse=("elastic-1", "dev-dsk"))
    local = bf.install_research(monkeypatch, bf.actions_block([]))
    assert _wake(ws) == "done"
    assert len(local) == 1 and LOOP_WHAT in local[0].message
    assert _last_wake()["research_at"][0]["fell_back"] is True
