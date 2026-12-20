"""A sign-in check the internal toolkit declares for SSH machines, so a private task is not
sent to a machine whose sign-in for private work has lapsed (core/internal_toolkit
``session_check``, hive/ssh_provisioner ``machine_health`` / ``signin_valid``,
core/carriers/ssh ``signin_expired``). A machine with a valid SSH certificate but a lapsed
sign-in was sent private tasks that each failed at their first internal call.

Questions answered:
- the reader: no toolkit, no table or no key gives None; a plain command is read with the
  table's hosts; shell syntax, an unknown key or a table with neither command is refused
  whole; ``cert_mint()`` reads a manifest with ``session_check`` as before, and None for a
  table that declares only the check;
- the health look: the check runs over ssh with its marker, exit 0 is valid and another exit
  is not; a timeout, exit 255 or a check that never began says nothing; the look records
  ``signin_ok`` only when the check answered, and runs no check where none applies;
- placement: a private task and one naming the machine skip a machine whose last look found
  the sign-in lapsed, a general task does not; ``open_run`` refuses the same tasks before the
  machine's Hive is asked anything; an old look blocks nothing;
- the row and Needs You: ``signin_expired`` is on the machine's row, counts toward its blocked
  clock, is the person's to fix, and its words say what to do with or without the person's
  login command; a lapsed sign-in is looked at again after HEALTH_RETRY_S.

Hosts and commands are made up (example.test / example.com).
"""
from __future__ import annotations

import asyncio
import os
import shutil
import time
from pathlib import Path

import pytest

from core import internal_toolkit as tk
from core.carriers.base import EC2, TIER_WARM, Needs, Offer
from core.carriers.placement import place
from hive import ssh_provisioner as sp
from tests import _ssh_machine_store as store

HOST = "dev-dsk-test.example.com"
CHECK = "example-cli status -q"
GOOD = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True, "cert_valid_until": None}
WELL = {"home_free_gb": 40, "docker_free_gb": 40, "state": "running", "restarting": False, "restarts": 0,
        "uptime_s": 86400}
PRIVATE = Needs(private=("an internal build",))


def _kit(body: str) -> Path:
    tk.toolkit_dir().mkdir(parents=True, exist_ok=True)
    f = tk.toolkit_dir() / tk.MANIFEST
    f.write_text(body, encoding="utf-8")
    return f


@pytest.fixture
def looks(monkeypatch):
    """The carrier's per-machine state, empty, and put back after the test."""
    from core.carriers import ssh
    for name in ("_LAST", "_WHY", "_BLOCKED", "_PROBING", "_HEALTH", "_LOOKING", "_FORGOTTEN"):
        monkeypatch.setattr(ssh, name, {})
    monkeypatch.setattr(sp, "_CHECK_ERRORS", set())
    return ssh._HEALTH


# ── the reader ──────────────────────────────────────────────────────────────

def test_the_toolkit_declares_a_sign_in_check():
    assert tk.session_check() is None                               # no toolkit
    _kit('[internal_brain]\nskills = []\n')
    assert tk.session_check() is None                               # no [ssh_machine]
    _kit('[ssh_machine]\ncert_mint = "example-cli renew"\nhosts = ["*.example.com"]\n')
    assert tk.session_check() is None                               # no session_check
    assert tk.cert_mint() is not None
    _kit(f'[ssh_machine]\ncert_mint = "example-cli renew"\nforward_agent = "/tmp/a.sock"\n'
         f'session_check = "{CHECK}"\nhosts = ["dev-dsk-*.example.com", "dev-dsk-*.example.com"]\n')
    got = tk.session_check()
    assert got == tk.SessionCheck(CHECK, ("dev-dsk-*.example.com",))
    assert got.covers(HOST) and got.covers(HOST.upper()) and not got.covers("box.example.com")
    # cert_mint reads the manifest that has the check as before
    assert tk.cert_mint() == tk.CertMint("example-cli renew", "/tmp/a.sock", ("dev-dsk-*.example.com",))
    # the check alone: no renewal, the check is read
    _kit(f'[ssh_machine]\nsession_check = "{CHECK}"\nhosts = ["*.example.com"]\n')
    assert tk.cert_mint() is None and tk.session_check() == tk.SessionCheck(CHECK, ("*.example.com",))
    assert sp.mint_declared(HOST) is None and sp.check_declared(HOST) == tk.session_check()
    assert sp.check_declared("box.example.org") is None


@pytest.mark.parametrize("table", [
    'session_check = "status; rm -rf ~"\nhosts = ["*"]',
    'session_check = "status $(id)"\nhosts = ["*"]',
    'session_check = "status | sh"\nhosts = ["*"]',
    'session_check = 3\nhosts = ["*"]',
    'session_check = "status"\nhosts = []',
    'session_check = "status"\nhosts = ["*"]\nextra = 1',
    'cert_mint = "renew"\nsession_check = "status && true"\nhosts = ["*"]',
    'forward_agent = "/tmp/a.sock"\nhosts = ["*"]',
])
def test_a_check_that_cannot_be_used_is_refused_whole(table):
    _kit(f"[ssh_machine]\n{table}\n")
    with pytest.raises(tk.ToolkitError):
        tk.session_check()
    with pytest.raises(tk.ToolkitError):
        tk.cert_mint()                                              # the table is read whole
    assert sp.check_declared(HOST) is None and sp.mint_declared(HOST) is None   # logged, never raised


# ── the health look ─────────────────────────────────────────────────────────

@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    """An ``ssh`` on PATH that runs its last argument (the remote command) here with bash."""
    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "ssh").write_text('#!/usr/bin/env bash\nexec bash -c "${@: -1}"\n')
    (bin_ / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    return bin_


def test_the_check_runs_over_ssh_and_its_exit_decides(fake_ssh):
    assert asyncio.run(sp.signin_valid(HOST, "true")) is True
    assert asyncio.run(sp.signin_valid(HOST, "false")) is False
    assert asyncio.run(sp.signin_valid(HOST, "exit 3")) is False
    # ssh's own failure code, a check that ran past its time: not known, so nothing is said
    assert asyncio.run(sp.signin_valid(HOST, "exit 255")) is None
    t0 = time.monotonic()
    assert asyncio.run(sp.signin_valid(HOST, "sleep 20", timeout=0.5)) is None
    assert time.monotonic() - t0 < 10, "the check is ended at its timeout"


def test_a_check_that_never_began_says_nothing(fake_ssh, monkeypatch):
    # ssh could not connect: it never ran the command, so no marker on stdout
    (fake_ssh / "ssh").write_text('#!/usr/bin/env bash\necho "ssh: connect to host: timed out" >&2\nexit 1\n')
    assert asyncio.run(sp.signin_valid(HOST, "true")) is None
    (fake_ssh / "ssh").unlink()                                     # no ssh at all
    monkeypatch.setenv("PATH", str(fake_ssh))
    assert asyncio.run(sp.signin_valid(HOST, "true")) is None


def test_the_look_records_the_check_only_when_it_answered(monkeypatch, looks):
    health_text = "home_free_gb=40\ndocker_free_gb=40\nnow=1000\ncontainer=running false 0 1970-01-01T00:00:00Z\n"
    ran: list = []

    async def run(host, remote, data=None, timeout=0, step="", tries=1, forward_agent=""):
        assert forward_agent == "", "no agent is forwarded for a look"
        return health_text
    monkeypatch.setattr(sp, "_run", run)
    answer = {"ok": True}

    async def check(host, command, timeout=sp.SIGNIN_CHECK_TIMEOUT_S):
        ran.append((host, command))
        return answer["ok"]
    monkeypatch.setattr(sp, "signin_valid", check)
    got = asyncio.run(sp.machine_health(HOST))
    assert "signin_ok" not in got and ran == [], "no toolkit: no check"
    _kit(f'[ssh_machine]\nsession_check = "{CHECK}"\nhosts = ["*.example.com"]\n')
    assert asyncio.run(sp.machine_health("box.example.org")).get("signin_ok") is None and ran == []
    assert asyncio.run(sp.machine_health(HOST))["signin_ok"] is True and ran == [(HOST, CHECK)]
    answer["ok"] = False
    assert asyncio.run(sp.machine_health(HOST))["signin_ok"] is False
    answer["ok"] = None                                             # timed out, ssh failed
    got = asyncio.run(sp.machine_health(HOST))
    assert "signin_ok" not in got and got["home_free_gb"] == 40

    async def broken(*a, **k):
        raise sp.SshInstallError("health: Permission denied (publickey)")
    monkeypatch.setattr(sp, "_run", broken)
    answer["ok"] = False
    with pytest.raises(sp.SshInstallError):                         # a failed look is a failed look
        asyncio.run(sp.machine_health(HOST))


def test_a_lapsed_sign_in_is_looked_at_again_soon(monkeypatch, looks):
    from core.carriers import ssh
    hosts: list = []
    found = {"ok": False}

    async def health(host):
        hosts.append(host)
        return dict(WELL, signin_ok=found["ok"])
    monkeypatch.setattr(sp, "machine_health", health)
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])

    async def look():
        ssh.look_soon("s1", "dev-dsk", HOST, answered=True)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
    asyncio.run(look())
    assert ssh.signin_reason("s1") == ssh.SIGNIN_EXPIRED and ssh.health_reason("s1") is None
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    found["ok"] = True                                              # the person signed in again
    asyncio.run(look())
    assert len(hosts) == 2 and ssh.signin_reason("s1") is None, "HEALTH_RETRY_S, not HEALTH_FRESH_S"
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(look())
    assert len(hosts) == 2, "all well again: HEALTH_FRESH_S"
    # a restart's disk measurement keeps what the check found
    looks["s1"] = (clock["now"], dict(WELL, signin_ok=False))
    ssh.record_disk("s1", "40", "40")
    assert ssh.signin_reason("s1") == ssh.SIGNIN_EXPIRED


# ── placement and open_run ──────────────────────────────────────────────────

def test_blocked_keeps_only_private_and_named_tasks_away(looks):
    from core.carriers import ssh
    cfg = ssh.config({"carrier_config": store.ssh_config()})
    lapsed = ssh.SIGNIN_EXPIRED
    assert ssh.blocked(dict(GOOD), cfg, PRIVATE, signin=lapsed) == lapsed
    assert ssh.blocked(dict(GOOD), cfg, Needs(named="dev-dsk"), signin=lapsed) == lapsed
    assert ssh.blocked(dict(GOOD), cfg, Needs(), signin=lapsed) is None
    assert ssh.blocked(dict(GOOD), cfg, PRIVATE, signin=None) is None
    # what is wrong with the machine itself says more
    assert ssh.blocked(None, cfg, PRIVATE, signin=lapsed) == ssh.UNREACHABLE
    assert ssh.blocked(dict(GOOD), cfg, PRIVATE, health=ssh.DISK_FULL, signin=lapsed) == ssh.DISK_FULL
    now = time.time()
    looks["m1"] = (now, dict(WELL, signin_ok=False))
    assert ssh.signin_reason("m1", now) == lapsed
    assert ssh.signin_reason("m1", now + ssh.HEALTH_MAX_AGE_S + 1) is None, "an old look blocks nothing"
    looks["m1"] = (now, dict(WELL))
    assert ssh.signin_reason("m1", now) is None, "no check ran: nothing is known"


def _machine(tmp_path, monkeypatch):
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})

    async def admission(self, build=True):
        return dict(GOOD)
    monkeypatch.setattr(ssh.SshLocation, "admission", admission)
    monkeypatch.setattr(ssh_tunnel, "ensure_soon", lambda lid, *a: None)
    return db


def test_placement_sends_a_private_task_elsewhere_and_a_general_one_there(tmp_path, monkeypatch, looks):
    from core.carriers import ssh
    _machine(tmp_path, monkeypatch)
    looks["s1"] = (time.time(), dict(WELL, signin_ok=False))
    (offer,) = asyncio.run(ssh.SshCarrier().offers(PRIVATE))
    assert offer.blocked == ssh.SIGNIN_EXPIRED
    other = Offer(ssh.SSH, "s2", "lab-box", TIER_WARM, reaches_private=True)
    p = place(PRIVATE, [offer, other])
    assert p.offer.location_id == "s2" and ("dev-dsk", ssh.SIGNIN_EXPIRED) in p.skipped
    assert place(PRIVATE, [offer]).offer is None
    (general,) = asyncio.run(ssh.SshCarrier().offers(Needs()))
    assert general.blocked is None
    assert place(Needs(), [general, Offer(EC2, "e1", "hive-one", TIER_WARM)]).offer is not None
    looks["s1"] = (time.time(), dict(WELL, signin_ok=True))       # signed in again
    (offer,) = asyncio.run(ssh.SshCarrier().offers(PRIVATE))
    assert offer.blocked is None


def test_open_run_refuses_a_private_or_named_task_on_a_lapsed_sign_in(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    from core.carriers.base import LocationUnavailable
    _machine(tmp_path, monkeypatch)

    async def up(*a, **k):
        return "http://127.0.0.1:28411"
    monkeypatch.setattr(ssh_tunnel, "ensure", up)
    asked: list = []

    async def fine(inst, needs=None):
        asked.append(inst["id"])
        return {"work_orders": True, "fixed_reserved": True, "zero_touch": True, "saturated": False}
    monkeypatch.setattr(swarm_out, "_require_work_orders", fine)
    looks["s1"] = (time.time(), dict(WELL, signin_ok=False))
    for needs in (PRIVATE, Needs(named="dev-dsk")):
        with pytest.raises(LocationUnavailable) as e:
            asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1, needs=needs))
        assert e.value.why == ssh.SIGNIN_EXPIRED and "nothing was sent" in str(e.value)
    assert asked == [], "its Hive is not asked anything"
    for needs in (Needs(), None):                                   # a general task goes there
        assert asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1, needs=needs)).location_id == "s1"
    assert asked == ["s1", "s1"]


# ── the row and Needs You ───────────────────────────────────────────────────

def test_the_row_and_the_blocked_clock_name_the_lapsed_sign_in(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh
    from routers import hive as route
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr(route, "_require_desktop", lambda: None)
    monkeypatch.setattr(ssh, "probe_soon", lambda *a: None)
    monkeypatch.setattr("core.hive_ssh_mode.cert_valid_until", lambda: None)
    now = time.time()
    looks["s1"] = (now, dict(WELL, signin_ok=False))
    ssh._LAST["s1"] = (now, dict(GOOD), False)
    assert ssh.machine_reason("s1", now) == ssh.SIGNIN_EXPIRED and ssh.shown_reason("s1") == ssh.SIGNIN_EXPIRED
    (m,) = asyncio.run(route.ssh_machines())["machines"]
    assert m["blocked"] == ssh.SIGNIN_EXPIRED and "sign-in" in m["blocked_detail"]
    (row,) = asyncio.run(swarm_out.hives())["hives"]
    assert row["blocked"] == ssh.SIGNIN_EXPIRED
    ssh.observe("s1", now)
    ssh.observe("s1", now + 300)
    assert ssh.blocked_for("s1", now + 300) == (ssh.SIGNIN_EXPIRED, 300.0)


def test_the_needs_you_words_for_a_lapsed_sign_in():
    from core import attention_authority as aa
    from core.carriers import ssh
    title, detail = ssh.attention_words("m1", "box", ssh.SIGNIN_EXPIRED, {})
    assert title == "Sign in again on box"
    assert "names it" in detail and "other tasks still go there" in detail
    assert detail.endswith("sign in again on the machine. It takes them again once the check passes.")
    _, with_hint = ssh.attention_words("m1", "box", ssh.SIGNIN_EXPIRED, {"login_renew_hint": "mwinit -s"})
    assert "run mwinit -s here" in with_hint
    zh_title, zh_detail = ssh.attention_words("m1", "box", ssh.SIGNIN_EXPIRED, {"login_renew_hint": "mwinit -s"},
                                              lang="zh")
    assert zh_title == "在 box 上重新登录" and "mwinit -s" in zh_detail
    assert aa._ssh_swarm_fix("m1", ssh.SIGNIN_EXPIRED) is False, "the person's sign-in is theirs to renew"


def test_a_bot_that_needs_the_private_network_is_not_homed_on_a_lapsed_sign_in():
    from core.bots import runtime
    from core.carriers import ssh
    offer = Offer(ssh.SSH, "s1", "dev-dsk", TIER_WARM, reaches_private=True, blocked=ssh.SIGNIN_EXPIRED)
    assert runtime._obstacles(offer, {"s1": 1}) == [runtime.SIGNIN_EXPIRED]
    assert runtime.SIGNIN_EXPIRED in runtime.TRANSIENT


# ── review round 1: the answer's own lifetime, and what a lapsed sign-in does not block ──────

def test_a_check_that_could_not_answer_keeps_the_last_answer_by_its_own_time(monkeypatch, looks):
    from core.carriers import ssh
    found = {"ok": False, "checked": True}

    async def health(host):
        got = dict(WELL, signin_checked=found["checked"])
        if found["ok"] is not None:
            got["signin_ok"] = found["ok"]
        return got
    monkeypatch.setattr(sp, "machine_health", health)
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])

    async def look():
        ssh.look_soon("s1", "dev-dsk", HOST, answered=True)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
    asyncio.run(look())
    assert ssh.signin_reason("s1") == ssh.SIGNIN_EXPIRED
    found["ok"] = None                                  # the check timed out this time
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(look())
    assert ssh.signin_reason("s1") == ssh.SIGNIN_EXPIRED, "no answer leaves the last one standing"
    assert ssh.last_health("s1")[1]["signin_at"] == 1000.0
    # a restart's disk measurement keeps it too, with its own time, not a fresh one
    ssh.record_disk("s1", "40", "40")
    assert ssh.last_health("s1")[1]["signin_at"] == 1000.0
    # past HEALTH_MAX_AGE_S from that answer it blocks nothing, however many looks came since
    clock["now"] = 1000.0 + ssh.HEALTH_MAX_AGE_S + 1
    assert ssh.signin_reason("s1") is None
    asyncio.run(look())
    assert "signin_ok" not in ssh.last_health("s1")[1], "an old answer is not carried on"
    found["ok"] = True
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(look())
    assert ssh.signin_reason("s1") is None
    # the toolkit no longer declares a check for it: a lapse found before is not carried on
    found["ok"] = False
    clock["now"] += ssh.HEALTH_FRESH_S + 1                 # all was well: looked at after HEALTH_FRESH_S
    asyncio.run(look())
    assert ssh.signin_reason("s1") == ssh.SIGNIN_EXPIRED
    found.update(ok=None, checked=False)
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(look())
    assert ssh.signin_reason("s1") is None


def test_a_lapse_is_warned_about_once_when_it_begins(monkeypatch, looks, caplog):
    import logging
    from core.carriers import ssh

    async def health(host):
        return dict(WELL, signin_checked=True, signin_ok=False)
    monkeypatch.setattr(sp, "machine_health", health)
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])

    async def look():
        ssh.look_soon("s1", "dev-dsk", HOST, answered=True)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
    with caplog.at_level(logging.DEBUG, logger="core.carriers.ssh"):
        for _ in range(3):
            asyncio.run(look())
            clock["now"] += ssh.HEALTH_RETRY_S + 1
    said = [r for r in caplog.records if "sign-in check failed" in r.getMessage()]
    assert [r.levelno for r in said] == [logging.WARNING, logging.DEBUG, logging.DEBUG]


def test_a_check_that_cannot_be_read_leaves_the_look_whole(monkeypatch, looks):
    async def run(host, remote, data=None, timeout=0, step="", tries=1, forward_agent=""):
        return "home_free_gb=7\ndocker_free_gb=40\n"
    monkeypatch.setattr(sp, "_run", run)

    def boom():
        raise RuntimeError("config unreadable")
    monkeypatch.setattr(tk, "session_check", boom)
    got = asyncio.run(sp.machine_health(HOST))
    assert got["home_free_gb"] == 7 and "signin_ok" not in got and "signin_checked" not in got


def test_the_blocked_clock_starts_again_between_a_lapsed_sign_in_and_another_reason(looks):
    from core.carriers import ssh
    now = 10_000.0
    ssh._HEALTH["s1"] = (now, dict(WELL, signin_ok=False, signin_at=now))
    for i in range(4):                                  # a lapse seen for 30 minutes
        t = now + i * 600
        ssh._HEALTH["s1"] = (t, dict(WELL, signin_ok=False, signin_at=t))
        ssh._LAST["s1"] = (t, dict(GOOD), False)
        ssh.observe("s1", t)
    assert ssh.blocked_for("s1", now + 1800) == (ssh.SIGNIN_EXPIRED, 1800.0)
    ssh._LAST["s1"] = (now + 2000, None, False)         # then one probe gets no answer
    ssh.observe("s1", now + 2000)
    reason, seen = ssh.blocked_for("s1", now + 2000)
    assert reason == ssh.UNREACHABLE and seen < ssh.BLOCKED_AFTER_S, "no instant Needs You item"
    ssh._LAST["s1"] = (now + 2300, None, False)         # the other reasons still add up
    ssh.observe("s1", now + 2300)
    assert ssh.blocked_for("s1", now + 2300) == (ssh.UNREACHABLE, 300.0)


def test_the_row_says_the_sign_in_only_when_it_is_the_reason(looks):
    from core.carriers import ssh
    now = time.time()
    ssh._HEALTH["s1"] = (now, dict(WELL, signin_ok=False, signin_at=now))
    ssh._LAST["s1"] = (now, dict(GOOD, cert_unreadable=True), False)
    assert ssh.machine_reason("s1") == ssh.CERT_UNREADABLE and ssh.health_words("s1") == ""
    ssh._LAST["s1"] = (now, dict(GOOD), False)
    assert "sign-in" in ssh.health_words("s1")


def test_the_check_is_never_what_makes_a_look_fail(monkeypatch, looks):
    def boom():
        raise RuntimeError("config unreadable")
    monkeypatch.setattr(tk, "session_check", boom)
    assert sp.check_declared(HOST) is None


def test_the_dispatch_hint_still_offers_a_machine_whose_sign_in_lapsed(monkeypatch):
    from core.run_protocol import child_cli, cli_commands
    rows = [{"name": "dev-dsk", "status": "running", "carrier": "ssh", "blocked": "signin_expired"},
            {"name": "full-box", "status": "running", "carrier": "ssh", "blocked": "disk_full"}]
    monkeypatch.setattr(child_cli, "_http", lambda *a, **k: {"hives": rows})
    assert cli_commands._running_hives() == ["dev-dsk"]


def test_a_lapsed_sign_in_is_never_a_blocking_needs_you_item(monkeypatch):
    from core.carriers import ssh
    from tests.attention_text_cases import _ssh
    (item,) = _ssh(monkeypatch, [ssh.SIGNIN_EXPIRED], waiting=2)
    assert item.tier == "review" and item.title == "Sign in again on box0"
    (cert,) = _ssh(monkeypatch, [ssh.CERT_EXPIRED], waiting=2)
    assert cert.tier != item.tier, "a certificate that ended blocks the tasks there"
