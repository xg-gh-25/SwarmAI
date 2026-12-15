"""Where a Bot runs (core/bots/runtime.py; design docs/design/2026-11-27-bots.md §7, B4).

Questions: (1) are a Bot's needs derived from its definition only; (2) does
placement leave out a place that lacks one, and place a Swarm Out task (no Bot needs)
exactly as before; (3) does each place offer what the task lists (this machine, a Cloud
Desktop from what it reports and its per-machine sync setting, an EC2 Hive's always-on
from its own idle stop, Elastic Workers nothing personal); (4) does a Bot with an inbox
input and home=elastic not start and name the need; (5) is a cloud-desktop home accepted
only with that machine's own Inbox sign-ins and, for the person's own facts, its sync setting;
(6) does auto choose with placement among the places that meet every need, and never move
a declared home elsewhere?
"""
from __future__ import annotations

import pytest

import asyncio

from core.bots import record_hashes, runner, runtime
from core.bots.definition import BotDefinition, load_bot
from core.carriers.base import AGENTCORE, EC2, SSH, TIER_COLD, TIER_ELASTIC, TIER_WARM, Needs, Offer
from core.carriers.placement import place
from tests import _ssh_machine_store as hive_store
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT

INBOX = Needs(personal_channels=("inbox",))


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)



def _ssh(name="dev", inputs=("inbox",), private_context=False, blocked=None, lid=None) -> Offer:
    return Offer(SSH, lid or f"id-{name}", name, TIER_WARM, memory_percent=30.0, reaches_private=True,
                 personal_channels=tuple(inputs), private_context=private_context, always_on=True,
                 blocked=blocked)


def _hosting(*offers, version=1):
    return {o.location_id: version for o in offers}


# ── (1) needs ────────────────────────────────────────────────────────────────

def test_needs_from_definition_only(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime_more=(
        "  always_on: true\n  needs_private: reads the internal wiki\n"))
    defn = load_bot(ws, BOT)
    needs = runtime.bot_needs(defn)
    assert needs.personal_channels == ("inbox",)                    # inbox reads as the person
    assert needs.private_context is True                            # inbox gives the person's own facts
    assert needs.always_on is True and needs.private == ("reads the internal wiki",)
    calendar = runtime.bot_needs(BotDefinition(id=BOT, inputs=["calendar"]))
    assert calendar.personal_channels == ("calendar",) and calendar.private_context is False
    plain = load_bot(bf.make_workspace(tmp_path / "plain", monkeypatch), BOT)
    got = runtime.bot_needs(plain)
    assert (got.private, got.always_on) == ((), False)


# ── (2) placement ────────────────────────────────────────────────────────────

def test_placement_filters_bot_needs():
    elastic = Offer(AGENTCORE, "rt", "elastic-1", TIER_ELASTIC)
    no_inbox = _ssh("box", inputs=())
    cd = _ssh("dev", private_context=False)
    hive = Offer(EC2, "h1", "hive-1", TIER_WARM, always_on=True)
    got = place(INBOX, [elastic, no_inbox, cd, hive])
    assert got.offer.name == "dev"
    assert dict(got.skipped) == {"elastic-1": "personal_channels", "box": "personal_channels",
                                 "hive-1": "personal_channels"}
    got = place(Needs(personal_channels=("inbox",), private_context=True), [elastic, cd])
    assert got.offer is None and dict(got.skipped)["dev"] == "private_context"
    got = place(Needs(always_on=True), [Offer(EC2, "h2", "hive-2", TIER_WARM), hive])
    assert got.offer.name == "hive-1" and dict(got.skipped) == {"hive-2": "always_on"}
    # a Swarm Out task needs none of them: the same choice as before (elastic first)
    assert place(Needs(), [elastic, no_inbox, cd, hive]).offer.name == "elastic-1"


# ── (3) offers ───────────────────────────────────────────────────────────────

def test_offers_per_place(tmp_path, monkeypatch):
    from core.carriers import ec2, ssh
    local = runtime.local_offer()
    # this machine reads every input kind that is read as the person (the Inbox, through
    # the Outlook sign-in the calendar, and the code reviews with the person's own login)
    assert local.personal_channels == ("calendar", "code_review", "inbox") and local.private_context \
        and local.reaches_private
    assert local.always_on is False

    db = hive_store.make(tmp_path, monkeypatch)
    hive_store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=hive_store.ssh_config(28411))
    hive_store.add(db, "s2", "lab-box", carrier="ssh",
                   carrier_config=hive_store.ssh_config(28412, bot_private_context=True))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": hive_store.ACCOUNT})
    good = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True,
            "cert_valid_until": None}
    probes = {"s1": dict(good, bot_inputs=("inbox",)), "s2": dict(good, bot_inputs=())}

    async def admission(self, build=True):
        return probes[self.id]
    monkeypatch.setattr(ssh.SshLocation, "admission", admission)
    offers = {o.location_id: o for o in asyncio.run(ssh.SshCarrier().offers(Needs()))}
    assert offers["s1"].personal_channels == ("inbox",) and offers["s1"].private_context is False
    assert offers["s2"].personal_channels == () and offers["s2"].private_context is True
    assert offers["s1"].always_on and offers["s2"].always_on
    # the private context setting is off unless the person turned it on for that machine
    assert ssh.config({"carrier_config": hive_store.ssh_config()})["bot_private_context"] is False
    # what the machine reports: only kinds this Host knows
    assert ssh.bot_inputs({"bot_inputs": ["inbox", "fax", 3]}) == ("inbox",)   # unknown kinds drop
    assert ssh.bot_inputs({"bot_inputs": ["inbox", "calendar"]}) == ("calendar", "inbox")
    assert ssh.bot_inputs({}) == ()

    # an EC2 Hive: always on only when its own idle stop is 0; nothing personal
    hive_store.add(db, "h1", "hive-on", idle_stop_minutes=0)
    hive_store.add(db, "h2", "hive-idle", idle_stop_minutes=120)
    rows = {r["id"]: r for r in asyncio.run(ec2._hive_rows())}
    assert ec2._always_on(rows["h1"]) is True and ec2._always_on(rows["h2"]) is False
    assert ec2._always_on({"idle_stop_minutes": None}) is False
    assert (Offer(EC2, "h1", "hive-on", TIER_WARM).personal_channels, Offer(EC2, "h1", "x", 1).private_context) == ((), False)
    # Elastic Workers: none of the Bot fields
    from core.carriers.agentcore import AgentCoreCarrier
    assert AgentCoreCarrier.reaches_private is False


# ── (4) elastic ──────────────────────────────────────────────────────────────

def test_elastic_home_with_personal_channels_not_started(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="elastic")
    bf.ready_bot(ws)
    status = runner.bot_status(ws, BOT)
    assert status.state == runner.NOT_STARTED
    assert "Elastic Workers cannot read your Inbox" in status.reason
    assert status.home.unmet[0] == "personal_channels:inbox"
    # even a Bot needing nothing personal: Elastic Workers keep nothing between runs
    got = runtime.check("elastic", Needs(), [])
    assert not got.accepted and got.unmet == (runtime.NOT_RESIDENT,)


# ── (5) cloud desktop ────────────────────────────────────────────────────────

def test_cloud_desktop_home_needs_inputs_and_sync():
    home = "cloud-desktop:dev"
    needs_personal = Needs(personal_channels=("inbox",), private_context=True)
    # its own Inbox sign-ins are missing
    bare = _ssh(inputs=())
    got = runtime.check(home, needs_personal, [bare], _hosting(bare))
    assert not got.accepted and "personal_channels:inbox" in got.unmet
    assert "Cloud Desktop dev cannot read your Inbox (your Slack and mail, read as you): it has no " \
           "sign-ins of its own for it" in got.reasons
    # sign-ins there, but private context not allowed on that machine
    signed = _ssh()
    got = runtime.check(home, needs_personal, [signed], _hosting(signed))
    assert not got.accepted and got.unmet == ("private_context",)
    assert "allow it for this machine in Swarm Out settings" in got.reasons[0]
    # both: accepted there, and it runs there
    allowed = _ssh(private_context=True)
    got = runtime.check(home, needs_personal, [allowed], _hosting(allowed))
    assert got.accepted and got.remote and got.runs_at == home and got.location_id == "id-dev"
    # a Bot that reads nothing personal needs no sync setting
    got = runtime.check(home, INBOX, [signed], _hosting(signed))
    assert got.accepted
    # a machine that does not answer, or too old to keep a Bot, cannot be accepted now
    got = runtime.check(home, INBOX, [signed], {signed.location_id: None})
    assert not got.accepted and got.reasons == ("Cloud Desktop dev does not answer now",)
    got = runtime.check(home, INBOX, [signed], _hosting(signed, version=0))
    assert not got.accepted and got.unmet == (runtime.OUT_OF_DATE,)
    got = runtime.check(home, INBOX, [], {})
    assert not got.accepted and got.reasons == ("Swarm Out has no Cloud Desktop dev",)


def test_cloud_desktop_check_feeds_the_status(tmp_path, monkeypatch):
    """check_home reads the machines' offers; the Bot starts only from a check for the same
    home and needs, and one whose home is that machine is not woken here."""
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:dev")
    bf.ready_bot(ws)
    offers = {"value": [_ssh(private_context=False)]}

    async def carrier_offers(kind):
        return list(offers["value"]) if kind == SSH else []

    async def hosting(got):
        return {o.location_id: 1 for o in got}
    monkeypatch.setattr(runtime, "_carrier_offers", carrier_offers)
    monkeypatch.setattr(runtime, "_hosting", hosting)
    defn = load_bot(ws, BOT)
    assert runner.bot_status(ws, BOT).reason.startswith("checking whether Cloud Desktop dev")
    asyncio.run(runtime.check_home(BOT, defn))
    status = runner.bot_status(ws, BOT)
    assert status.state == runner.NOT_STARTED and "may not hold your private context" in status.reason
    offers["value"] = [_ssh(private_context=True)]
    asyncio.run(runtime.check_home(BOT, defn))
    status = runner.bot_status(ws, BOT)
    assert status.state == runner.ONLINE and status.home.remote
    # changed needs make the old check not count
    yaml_path = ws / "Bots" / BOT / "bot.yaml"
    yaml_path.write_text(yaml_path.read_text().replace("  home: cloud-desktop:dev\n",
                                                       "  home: cloud-desktop:dev\n  always_on: true\n"))
    record_hashes.confirm(BOT)          # the person changed it and confirms it
    assert runner.bot_status(ws, BOT).reason.startswith("checking whether")


# ── (6) auto, and no silent move ─────────────────────────────────────────────

def test_auto_home_uses_placement():
    # nothing else reads the Inbox as the person: this machine
    got = runtime.check("auto", INBOX, [_ssh(inputs=()), Offer(EC2, "h1", "hive-1", TIER_WARM, always_on=True)],
                        {"id-dev": 1, "h1": 1})
    assert got.accepted and got.runs_at == "local" and not got.remote
    # always on as well: this machine cannot, the Cloud Desktop that reads the Inbox can
    cd = _ssh()
    got = runtime.check("auto", Needs(personal_channels=("inbox",), always_on=True),
                        [cd, Offer(EC2, "h1", "hive-1", TIER_WARM, always_on=True)], {"id-dev": 1, "h1": 1})
    assert got.accepted and got.runs_at == "cloud-desktop:dev"
    # no place meets every need: not started, every place's reason named
    got = runtime.check("auto", Needs(personal_channels=("inbox",), always_on=True),
                        [_ssh(inputs=()), Offer(EC2, "h2", "hive-2", TIER_COLD, always_on=True)],
                        {"id-dev": 1})
    assert not got.accepted
    text = " | ".join(got.reasons)
    for expected in ("this machine: this machine is not always on", "Cloud Desktop dev: Cloud Desktop dev cannot read",
                     "Hive hive-2: Hive hive-2 is stopped", "Elastic Workers: Elastic Workers keep nothing"):
        assert expected in text, expected


def test_a_declared_home_is_never_moved():
    # the declared Cloud Desktop cannot meet the need while another one could: still refused
    other = _ssh("other", private_context=True, lid="id-other")
    mine = _ssh("dev", private_context=False)
    got = runtime.check("cloud-desktop:dev", Needs(personal_channels=("inbox",), private_context=True),
                        [other, mine], _hosting(other, mine))
    assert not got.accepted and got.runs_at is None and got.location_id is None
    # this machine as home, a need it cannot meet: refused, not sent to an always-on place
    got = runtime.check("local", Needs(always_on=True), [_ssh()], {"id-dev": 1})
    assert not got.accepted and got.reasons == ("this machine is not always on",)


def test_a_cloud_desktop_that_cannot_keep_a_task_is_no_home_now():
    """An SSH machine whose disk is nearly full, or whose Hive restarts in a loop
    (core/carriers/ssh health_reason), cannot be a Bot's home now; it is a check that could
    not be decided (TRANSIENT), so a Bot already hosted there is left alone."""
    home = "cloud-desktop:dev"
    for code, words in ((runtime.DISK_FULL, "disk is nearly full"), (runtime.CRASH_LOOP, "keeps restarting")):
        offer = _ssh(blocked=code)
        got = runtime.check(home, INBOX, [offer], _hosting(offer))
        assert not got.accepted and got.unmet == (code,) and words in got.reasons[0]
        assert code in runtime.TRANSIENT
