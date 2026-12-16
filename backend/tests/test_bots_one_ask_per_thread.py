"""A Bot asks the person one thing per thread, and an ask nothing can act on is not shown.

The Inbox Bot proposed eight times, in eight wordings, to leave SwarmAI's own Slack DM out
of the Inbox: each a ``policy-change-request`` the removed Bot policy layer recorded (no
SOP text, nothing to accept), each its own row on 等你决定. These tests pin:

- an older version's Bot policy change (``policy-change-request`` with no ``proposal``) is
  never open, as an older reply-class proposal is not; an older SOP proposal (the same kind
  with a proposal) still is;
- an SOP proposal about a thread is one subject whatever its text: asked again about the
  thread it is "already waiting", Accept or Decline of one closes every open one about the
  thread, and the page lists only the newest;
- the page's open escalations are one row per subject, as the card counts.
"""
from __future__ import annotations

import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import executor, ledger, store
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT
from tests.caller_helpers import PERSON, with_caller


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(bots_router.router)
    who = with_caller(app)
    who["caller"] = PERSON
    return TestClient(app)


def test_an_older_bot_policy_change_is_never_open_an_older_sop_proposal_is(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    for n in range(3):
        ledger.append_record(BOT, "escalation", escalation=f"pol{n}", asks="policy-change-request",
                             summary=f"leave the Bot's own DM out, wording {n}", thread="t1",
                             proposal=None)
    pid = store.add_proposal(BOT, "# SOP v2\n")
    ledger.append_record(BOT, "escalation", escalation="oldsop", asks="policy-change-request",
                         summary="a new SOP", thread=None, proposal=pid)
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["oldsop"]


def test_sop_proposals_about_one_thread_are_one_subject():
    a = {"escalation": "a", "asks": "sop-change-request", "thread": "t1", "text_sha": "1" * 64}
    b = {"escalation": "b", "asks": "sop-change-request", "thread": "t1", "text_sha": "2" * 64}
    old = {"escalation": "c", "asks": "policy-change-request", "thread": "t1", "proposal": "p"}
    other = {"escalation": "d", "asks": "sop-change-request", "thread": "t2", "text_sha": "1" * 64}
    assert ledger.escalation_subject(a) == ledger.escalation_subject(b) == ledger.escalation_subject(old)
    assert ledger.escalation_subject(other) != ledger.escalation_subject(a)
    # about no thread: the text says what it is about, as before
    x = {"escalation": "x", "asks": "sop-change-request", "thread": None, "text_sha": "1" * 64}
    y = {"escalation": "y", "asks": "sop-change-request", "thread": None, "text_sha": "2" * 64}
    assert ledger.escalation_subject(x) != ledger.escalation_subject(y)


async def test_a_reworded_sop_proposal_about_the_same_thread_is_not_asked_again(monkeypatch):
    from core import executors

    class Ctx:
        wake_id = "w-1"

        def __init__(self):
            self.open_escalations, self.records, self.proposals = [], [], []

        async def arecord(self, kind, **fields):
            rec = {"kind": kind, **fields}
            self.records.append(rec)
            return rec

        def add_proposal(self, text):
            self.proposals.append(text)
            return f"p{len(self.proposals)}"

    async def run_in(_pool, fn, *args):
        return fn(*args)
    monkeypatch.setattr(executors, "run_in", run_in)
    ctx = Ctx()

    async def propose(thread, text):
        return await executor._escalate(ctx, {"action": "propose_sop_change", "thread": thread,
                                              "args": {"summary": "s", "text": text}})

    assert (await propose("t1", "Skip the Bot's own DM")).startswith("waiting for the person")
    assert (await propose("t1", "Leave SwarmAI's own Slack DM out")).startswith("already waiting")
    assert (await propose("t2", "Leave SwarmAI's own Slack DM out")).startswith("waiting"), \
        "another thread is another ask"
    assert ctx.proposals == ["Skip the Bot's own DM", "Leave SwarmAI's own Slack DM out"]


def _reworded_proposals() -> list[str]:
    """Three pending proposals an older version recorded about thread t1, one per wording,
    and one about t2."""
    pids = []
    for n, (thread, text) in enumerate((("t1", "# v1\n"), ("t1", "# v2\n"), ("t1", "# v3\n"),
                                        ("t2", "# other\n"))):
        pid = store.add_proposal(BOT, text)
        executor.record(BOT, "escalation", escalation=f"e{n}", asks="sop-change-request",
                        summary=f"wording {n}", thread=thread, proposal=pid, text_sha=_sha(text))
        pids.append(pid)
    return pids


def test_the_page_lists_the_newest_proposal_per_thread_and_one_row_per_subject(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pids = _reworded_proposals()
    for n in range(3):          # an older version's asks about one thread, one per wording
        executor.record(BOT, "escalation", escalation=f"ask{n}", asks="only-person-can-decide",
                        summary=f"decide, wording {n}", thread="t9", proposal=None)
    got = _client().get(f"/api/bots/{BOT}").json()
    assert [p["id"] for p in got["proposals"]] == [pids[2], pids[3]]
    assert [e["escalation"] for e in got["summary"]["open_escalations"]] == ["e2", "e3", "ask2"]
    card = next(c for c in _client().get("/api/bots").json() if c["id"] == BOT)
    assert card["open_escalations"] == 3


def test_declining_the_shown_proposal_closes_every_one_about_its_thread(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pids = _reworded_proposals()
    r = _client().post(f"/api/bots/{BOT}/proposals/{pids[2]}/decline")
    assert r.status_code == 200 and r.json() == {"declined": pids[2], "closed": 3}
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["e3"]
    assert [p["id"] for p in _client().get(f"/api/bots/{BOT}").json()["proposals"]] == [pids[3]]
