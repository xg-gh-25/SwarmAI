"""Need-You for the SwarmAI account (core/attention_authority._collect_aws_account; design
2026-10-31-swarmai-aws-account §7.1).

Questions answered:
1. a sign-in that expired or reaches another account is one BLOCKING item that opens
   Settings → Account and model; a connected account adds nothing.
2. how many Hives the account has is never an item: not for any number of them, not
   when Hives cannot be created there, not from what an older version left in
   ``hive_fleet`` (a desired count, "later"); a Hive (cloud instance) adds nothing.
3. the status names the price per type.
"""
from __future__ import annotations

import pytest

from core import attention_authority as aa_
from core import aws_account
from hive import accounts as ha
from hive import fleet


@pytest.fixture
def state(monkeypatch):
    rec = {"state": aws_account.CONNECTED, "account_id": "111111111111", "source": "ada"}
    monkeypatch.setattr(aws_account, "get_record", lambda: rec)
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: False)
    return rec


def _items():
    return aa_._collect_aws_account()


@pytest.mark.parametrize("st", ["needs_login", "account_mismatch"])
def test_a_broken_sign_in_is_blocking_and_opens_the_page(state, st):
    state["state"] = {"needs_login": aws_account.NEEDS_LOGIN, "account_mismatch": aws_account.MISMATCH}[st]
    (item,) = _items()
    assert item.tier == aa_.TIER_BLOCKING and item.source == "aws_account"
    assert item.dispatch["context"] == {"kind": "aws_account", "settings_tab": "aws-account"}
    assert item.summary == "111111111111"


@pytest.mark.parametrize("cfg", [{}, {"desired_count": 3, "dismissed": False},
                                 {"desired_count": 8, "dismissed": True}])
def test_no_hive_count_is_ever_an_item(state, cfg):
    """A person with one EC2 Hive, an SSH machine and Elastic Workers saw "2 Hives short"
    for ever from a stale count: no count, and no "cannot be created", is an item."""
    fleet._save_config(cfg)
    try:
        assert _items() == []
        state["capabilities"] = {"hive": {"status": "missing", "detail": "missing ec2:RunInstances"}}
        assert _items() == []
    finally:
        fleet._save_config({})
    assert not any(k.startswith("hive_") for k in aa_._TEXT_EN)
    assert not any(k.startswith("hive_") for k in aa_._TEXT_ZH)


def test_a_hive_adds_nothing(state, monkeypatch):
    state["state"] = aws_account.NEEDS_LOGIN
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: True)
    assert _items() == []


def test_it_is_in_the_channel(state, monkeypatch, tmp_path):
    state["state"] = aws_account.NEEDS_LOGIN
    ids = [i.id for i in aa_.collect(tmp_path).items]
    assert "aws_account:needs_login" in ids


@pytest.mark.asyncio
async def test_status_names_prices(tmp_path, monkeypatch):
    from database import db
    monkeypatch.setattr(ha, "swarmai_account", lambda: {"account_id": "111111111111", "region": "us-east-1"})
    fleet._save_config({})
    try:
        st = await fleet.status(db.db_path)
    finally:
        fleet._save_config({})
    assert st["prices"]["m7g.xlarge"] == fleet.MONTHLY_USD["m7g.xlarge"]
