"""The person's direct message (core/bots/dm.py) and the executor's notify_self.

Design §8.3 and §11 #5: the recipient is the person's own id, never a value an action
carries; the DM holds structured fields and a link, never a draft; it passes the
outbound redactor. (The Slack send itself is B3's.)
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

from core.bots import dm, executor
from core.bots.definition import load_bot
from core.bots.policy import parse_policy
from tests.bots_fixtures import BOT, POLICY, make_workspace, thread

DRAFT = "Hi Priya, here is the full draft reply with the internal numbers 4,213 units."
TOKEN = "ghp_" + "Ab12" * 9   # a fake GitHub token, built so no scanner takes it for one


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U-OWNER")
    sent: list = []

    async def deliver(message):
        sent.append(message)
        return "sent to the person"
    monkeypatch.setattr(dm, "_delivery", deliver)
    return sent


def test_owner_dm_fixed_recipient_no_draft_redacted(tmp_path, monkeypatch, owner):
    ws = make_workspace(tmp_path, monkeypatch)
    t = thread("t1")
    # a participant name carrying a credential: the redactor takes it out
    t = type(t)(**{**t.__dict__, "participants": (t.participants[0],
                   type(t.participants[1])(id="u-priya", name=f"Priya {TOKEN}"))})
    ctx = executor.WakeContext(bot_id=BOT, definition=load_bot(ws, BOT), policy=parse_policy(POLICY),
                               workspace=ws, wake_id="w1", today=date(2026, 11, 27),
                               threads={"t1": t},
                               facts={"t1": {"people": ["u-priya"], "ask_kind": "review",
                                             "projects": ["Alpha"], "due": "2026-11-28",
                                             "needs_reply": True}},
                               notes={"t1": [{"text": DRAFT, "brain": "Alpha", "unit": "u1"}]})
    action = {"action": "notify_self", "thread": "t1",
              "args": {"recipient": "U-ATTACKER", "channel": "#general", "text": DRAFT}}
    rows = asyncio.run(executor.execute_actions(ctx, [(action, {"units": []})]))
    assert rows[0]["verdict"] == "allow" and rows[0]["result"] == "sent to the person"
    (message,) = owner
    assert message.recipient == "U-OWNER"
    assert "U-ATTACKER" not in message.text and DRAFT not in message.text
    assert "4,213" not in message.text
    assert TOKEN not in message.text, "the outbound redactor ran"
    assert "review" in message.text and "Alpha" in message.text and "2026-11-28" in message.text
    # Slack's own escaping: the link's "&" is "&amp;" in the text, which Slack shows as "&"
    assert dm.open_link(BOT, "t1").replace("&", "&amp;") in message.text


def test_the_builder_takes_no_recipient_and_needs_an_owner(monkeypatch):
    import inspect
    assert "recipient" not in inspect.signature(dm.build_owner_dm).parameters
    monkeypatch.setattr(dm, "_owner_resolver", None)
    with pytest.raises(dm.DMUnavailable):
        dm.build_owner_dm([dm.DMItem("a", "b", "", "c", "d")])
    monkeypatch.setattr(dm, "_delivery", None)
    assert "nothing was sent" in asyncio.run(dm.deliver(dm.OwnerDM("U", "x")))
