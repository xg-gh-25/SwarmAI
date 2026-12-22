"""An SSH machine whose Hive has no SSH certificate file takes no internal-repository work
(core/hive_ssh_mode ``ssh_cert_missing``, core/carriers/ssh ``cert_missing``).

The incident: a machine reported running while its container could clone no internal
repository. The container signs in to internal git with the certificate FILE in ``~/.ssh``,
and the sign-in had put its certificate only in the SSH agent, which the container cannot
reach. Every dispatch placed there failed at "could not prepare the workspace" and nothing
said why. A certificate file that ended breaks the same way.

Questions answered:
- the Hive's reading: no file (no ``~/.ssh`` at all, or an empty one) is ``ssh_cert_missing``;
  an ended certificate is not missing but has its end in the past, which the Host reads as
  ``cert_expired``; a valid one is neither and its end is recorded; a folder that cannot be
  read says nothing;
- placement and dispatch: a task that needs a private network (an internal repository) skips
  the machine with ``cert_missing`` and goes elsewhere, and when nothing else can take it the
  refusal says why and names the fix (the person's renew command); a general task still goes
  there; ``open_run`` refuses a private or named task before anything is sent;
- what the person sees: the machine's row, the fleet and ``hives`` say ``cert_missing``; it is
  a review-tier Needs You item whose words name the fix; the dispatch hint still offers it for
  general runs; a Bot that needs the private network is not homed there.

Hosts and commands are made up (example.com); the renew command is the test store's.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time

import pytest

from core.carriers.base import EC2, TIER_WARM, Needs, Offer
from core.carriers.placement import place
from tests import _ssh_machine_store as store

GOOD = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True, "cert_valid_until": None,
        "cert_unreadable": False, "cert_missing": False}
NO_FILE = dict(GOOD, cert_missing=True)
PRIVATE = Needs(private=("swarm-internal is an internal repository",))
WORKS = {"work_orders": True, "fixed_reserved": True, "zero_touch": True, "saturated": False}


@pytest.fixture
def looks(monkeypatch):
    """The carrier's per-machine state, empty, and put back after the test."""
    from core.carriers import ssh
    for name in ("_LAST", "_WHY", "_BLOCKED", "_PROBING", "_HEALTH", "_LOOKING", "_FORGOTTEN"):
        monkeypatch.setattr(ssh, name, {})
    return ssh._HEALTH


# ── the Hive's reading of its certificate files ─────────────────────────────

def _keygen(*args):
    subprocess.run(["ssh-keygen", "-q", *args], check=True)


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="no ssh-keygen here")
def test_no_file_an_ended_one_and_a_valid_one(tmp_path, monkeypatch):
    from core import hive_ssh_mode as m
    from core.carriers import ssh
    monkeypatch.setattr(m, "_cache", {})
    home = tmp_path / "home"
    # no ~/.ssh at all, then an empty one: no certificate file
    assert m.cert_state(home) == {"ssh_cert_valid_until": None, "ssh_cert_unreadable": False,
                                  "ssh_cert_missing": True}
    (home / ".ssh").mkdir(parents=True)
    _keygen("-t", "ecdsa", "-f", str(home / ".ssh" / "id_ecdsa"), "-N", "")
    assert m.cert_state(home)["ssh_cert_missing"] is True, "a key without its certificate is not one"
    # an ended certificate: there, so not missing, and its end has passed
    _keygen("-t", "ed25519", "-f", str(tmp_path / "ca"), "-N", "")
    _keygen("-s", str(tmp_path / "ca"), "-I", "t", "-n", "alice", "-V", "20200101:20200102",
            str(home / ".ssh" / "id_ecdsa.pub"))
    ended = m.cert_state(home)
    assert ended["ssh_cert_missing"] is False and ended["ssh_cert_valid_until"] < time.time()
    probe = ssh.parse_admission({"streaming_count": 0, "saturated": False, "work_orders": True,
                                 "fixed_reserved": True, "zero_touch": True, **ended})
    assert ssh.fault(probe, time.time()) == ssh.CERT_EXPIRED and ssh.missing(probe) is None
    # a valid one: neither, and its end recorded
    (home / ".ssh" / "id_ecdsa-cert.pub").unlink()
    _keygen("-s", str(tmp_path / "ca"), "-I", "t", "-n", "alice", "-V", "+10h",
            str(home / ".ssh" / "id_ecdsa.pub"))
    valid = m.cert_state(home)
    assert valid["ssh_cert_missing"] is False and valid["ssh_cert_unreadable"] is False
    assert abs(valid["ssh_cert_valid_until"] - (time.time() + 36000)) < 2 * 86400
    probe = ssh.parse_admission({"streaming_count": 0, "saturated": False, "work_orders": True,
                                 "fixed_reserved": True, "zero_touch": True, **valid})
    cfg = ssh.config({"carrier_config": store.ssh_config()})
    assert ssh.blocked(probe, cfg, PRIVATE) is None


def test_a_folder_that_cannot_be_read_is_not_missing(tmp_path):
    from core import hive_ssh_mode as m
    home = tmp_path / "home"
    home.mkdir()
    (home / ".ssh").write_text("not a folder\n")
    assert m.cert_state(home)["ssh_cert_missing"] is False


def test_only_a_hive_that_says_so_is_missing():
    from core.carriers import ssh
    base = {"streaming_count": 0, "saturated": False, "work_orders": True, "fixed_reserved": True,
            "zero_touch": True}
    assert ssh.parse_admission({**base, "ssh_cert_missing": True})["cert_missing"] is True
    assert ssh.parse_admission(base)["cert_missing"] is False, "a Hive from before the field"


# ── placement, open_run and the dispatch refusal ────────────────────────────

def test_blocked_keeps_only_private_and_named_tasks_away():
    from core.carriers import ssh
    cfg = ssh.config({"carrier_config": store.ssh_config()})
    assert ssh.blocked(dict(NO_FILE), cfg, PRIVATE) == ssh.CERT_MISSING
    assert ssh.blocked(dict(NO_FILE), cfg, Needs(named="dev-dsk")) == ssh.CERT_MISSING
    assert ssh.blocked(dict(NO_FILE), cfg, Needs()) is None
    # what is wrong with the machine itself says more
    assert ssh.blocked(None, cfg, PRIVATE) == ssh.UNREACHABLE
    assert ssh.blocked(dict(NO_FILE), cfg, PRIVATE, health=ssh.DISK_FULL) == ssh.DISK_FULL


def _machine(tmp_path, monkeypatch, probe):
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})

    async def admission(self, build=True):
        return dict(probe)
    monkeypatch.setattr(ssh.SshLocation, "admission", admission)
    monkeypatch.setattr(ssh_tunnel, "ensure_soon", lambda lid, *a: None)
    return db


class _Ec2:
    """A carrier with one running EC2 Hive: it reaches no private network."""
    kind = EC2

    async def offers(self, needs):
        return [Offer(EC2, "e1", "hive-one", TIER_WARM)]


def test_an_internal_repository_skips_the_machine_and_the_refusal_names_the_fix(tmp_path, monkeypatch, looks):
    from core import swarm_out as so
    from core.carriers import registry, ssh
    _machine(tmp_path, monkeypatch, NO_FILE)
    monkeypatch.setattr(registry, "carriers", lambda: [ssh.SshCarrier(), _Ec2()])
    recorded = []
    monkeypatch.setattr(so, "_record_refusal", lambda *a: recorded.append(a))
    p = asyncio.run(so._place(PRIVATE, so._Deadline(so.DISPATCH_DEADLINE_S)))
    assert p.offer is None
    assert ("dev-dsk", ssh.CERT_MISSING) in p.skipped and ("hive-one", "private") in p.skipped
    err = asyncio.run(so._placement_refused("SwarmAI", "t", p, "none", private=True,
                                            why_private=PRIVATE.private))
    assert isinstance(err, so.SwarmOutRefused)
    said = str(err)
    assert "dev-dsk: cert_missing (it has no SSH certificate file in ~/.ssh" in said
    assert "never the SSH agent" in said and "on the machine, run mwinit -o" in said
    assert recorded and any("no SSH certificate file" in r for r in recorded[0][2])
    # another machine that reaches the private network takes it
    other = Offer(ssh.SSH, "s2", "lab-box", TIER_WARM, reaches_private=True)
    (offer,) = asyncio.run(ssh.SshCarrier().offers(PRIVATE))
    assert place(PRIVATE, [offer, other]).offer.location_id == "s2"


def test_general_work_still_goes_to_the_machine(tmp_path, monkeypatch, looks):
    from core import swarm_out as so
    from core.carriers import registry, ssh
    _machine(tmp_path, monkeypatch, NO_FILE)
    monkeypatch.setattr(registry, "carriers", lambda: [ssh.SshCarrier()])
    p = asyncio.run(so._place(Needs(), so._Deadline(so.DISPATCH_DEADLINE_S)))
    assert p.offer is not None and p.offer.name == "dev-dsk" and p.skipped == ()


def test_open_run_refuses_a_private_or_named_task_and_sends_a_general_one(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    from core.carriers.base import LocationUnavailable
    _machine(tmp_path, monkeypatch, NO_FILE)

    async def up(*a, **k):
        return "http://127.0.0.1:28411"
    monkeypatch.setattr(ssh_tunnel, "ensure", up)

    async def no_file(inst, needs=None):
        return dict(WORKS, ssh_cert_missing=True, ssh_cert_valid_until=None)
    monkeypatch.setattr(swarm_out, "_require_work_orders", no_file)
    for needs in (PRIVATE, Needs(named="dev-dsk")):
        with pytest.raises(LocationUnavailable) as e:
            asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1, needs=needs))
        assert e.value.why == ssh.CERT_MISSING
        assert "no SSH certificate file" in str(e.value) and "run mwinit -o" in str(e.value)
        assert "nothing was sent" in str(e.value)
    for needs in (Needs(), None):
        assert asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1, needs=needs)).location_id == "s1"


def test_an_ended_certificate_still_keeps_every_task_away(tmp_path, monkeypatch, looks):
    """Unchanged: a certificate file whose end passed keeps internal work away like a missing
    one, and general work too (the decision when the carrier was built)."""
    from core.carriers import ssh
    cfg = ssh.config({"carrier_config": store.ssh_config()})
    ended = dict(GOOD, cert_valid_until=time.time() - 60)
    assert ssh.blocked(ended, cfg, PRIVATE) == ssh.CERT_EXPIRED
    assert ssh.blocked(ended, cfg, Needs()) == ssh.CERT_EXPIRED
    words = asyncio.run(ssh.skipped_words((("nobody", ssh.CERT_EXPIRED),)))
    assert words == (("nobody", ssh.CERT_EXPIRED),), "a machine not known keeps the code alone"
    assert "has expired" in ssh.refusal_words(ssh.CERT_EXPIRED, cfg) and "mwinit -o" in ssh.refusal_words(
        ssh.CERT_EXPIRED, cfg)


# ── what the person sees ────────────────────────────────────────────────────

def test_the_row_the_fleet_and_the_clock_name_it(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh
    from routers import hive as route
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr(route, "_require_desktop", lambda: None)
    monkeypatch.setattr(ssh, "probe_soon", lambda *a: None)
    monkeypatch.setattr("core.hive_ssh_mode.cert_valid_until", lambda: None)
    now = time.time()
    ssh._LAST["s1"] = (now, dict(NO_FILE), False)
    assert ssh.machine_reason("s1", now) == ssh.CERT_MISSING and ssh.shown_reason("s1") == ssh.CERT_MISSING
    (m,) = asyncio.run(route.ssh_machines())["machines"]
    assert m["blocked"] == ssh.CERT_MISSING and "no SSH certificate file" in m["blocked_detail"]
    (row,) = asyncio.run(swarm_out.hives())["hives"]
    assert row["blocked"] == ssh.CERT_MISSING
    assert asyncio.run(ssh.private_reach()) is False, "no machine can take private work now"
    ssh.observe("s1", now)
    ssh.observe("s1", now + 300)
    assert ssh.blocked_for("s1", now + 300) == (ssh.CERT_MISSING, 300.0)
    ssh._LAST["s1"] = (now + 400, None, False)           # then it stops answering: a new clock
    ssh.observe("s1", now + 400)
    reason, seen = ssh.blocked_for("s1", now + 400)
    assert reason == ssh.UNREACHABLE and seen < ssh.BLOCKED_AFTER_S
    ssh._LAST["s1"] = (now + 500, dict(GOOD), False)     # the file is there again
    assert ssh.machine_reason("s1", now + 500) is None


def test_the_needs_you_words_and_tier(monkeypatch):
    from core import attention_authority as aa
    from core.carriers import ssh
    from tests.attention_text_cases import _ssh
    title, detail = ssh.attention_words("m1", "box", ssh.CERT_MISSING, {"cert_renew_hint": "mwinit -o"})
    assert title == "Put an SSH certificate file on box"
    assert "never the SSH agent" in detail and "other tasks still go there" in detail
    assert "on the machine, run mwinit -o" in detail
    _, plain = ssh.attention_words("m1", "box", ssh.CERT_MISSING, {})
    assert "writes the certificate to a file in ~/.ssh" in plain
    zh_title, zh_detail = ssh.attention_words("m1", "box", ssh.CERT_MISSING, {"cert_renew_hint": "mwinit -o"},
                                              lang="zh")
    assert "box" in zh_title and "mwinit -o" in zh_detail
    assert aa._ssh_swarm_fix("m1", ssh.CERT_MISSING) is False, "the person's sign-in is theirs to run"
    (item,) = _ssh(monkeypatch, [ssh.CERT_MISSING], waiting=2, hint="mwinit -o")
    assert item.tier == "review" and item.title == "Put an SSH certificate file on box0"


def test_the_dispatch_hint_and_a_bot(monkeypatch):
    from core.bots import runtime
    from core.carriers import ssh
    from core.run_protocol import child_cli, cli_commands
    rows = [{"name": "dev-dsk", "status": "running", "carrier": "ssh", "blocked": "cert_missing"},
            {"name": "full-box", "status": "running", "carrier": "ssh", "blocked": "disk_full"}]
    monkeypatch.setattr(child_cli, "_http", lambda *a, **k: {"hives": rows})
    assert cli_commands._running_hives() == ["dev-dsk"]
    offer = Offer(ssh.SSH, "s1", "dev-dsk", TIER_WARM, reaches_private=True, blocked=ssh.CERT_MISSING)
    assert runtime._obstacles(offer, {"s1": 1}) == [runtime.CERT_MISSING]
    assert runtime.CERT_MISSING in runtime.TRANSIENT
    assert "no SSH certificate file" in runtime.words(runtime.CERT_MISSING, "cloud-desktop:dev-dsk")


# ── review round 1: a folder that cannot be opened, and a machine that uses plain keys ──────

@pytest.mark.skipif(os.geteuid() == 0, reason="root opens any folder")
def test_a_folder_that_cannot_be_opened_is_not_missing(tmp_path):
    """Path.glob reads a folder it may not open as an empty one: a container whose user cannot
    read ~/.ssh would be told to write a file it still could not read."""
    from core import hive_ssh_mode as m
    d = tmp_path / "home" / ".ssh"
    d.mkdir(parents=True)
    (d / "id_ecdsa-cert.pub").write_text("x\n")
    d.chmod(0)
    try:
        assert m.cert_state(tmp_path / "home")["ssh_cert_missing"] is False
    finally:
        d.chmod(0o700)


class _Answering:
    """A client to a Hive whose admission state says it has no certificate file."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, path):
        import httpx
        assert path == "/api/chat/sessions/admission-state"
        return httpx.Response(200, json={"streaming_count": 0, "saturated": False, "memory_percent": 5,
                                         "work_orders": True, "fixed_reserved": True, "zero_touch": True,
                                         "ssh_cert_valid_until": None, "ssh_cert_missing": True})


def test_only_a_machine_that_uses_certificates_is_judged_missing(tmp_path, monkeypatch, looks):
    """A machine that signs in with plain keys never had a certificate file: it keeps its private
    work (no renew command set, no toolkit renewal for its host). One with a renew command set
    loses it."""
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "plain-box", carrier="ssh", carrier_config=store.ssh_config(28411, cert_renew_hint=""))
    store.add(db, "s2", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28412))
    monkeypatch.setattr(swarm_out, "_client", lambda rec, timeout=None: _Answering())
    monkeypatch.setattr(ssh_tunnel, "alive", lambda lid, port: True)
    monkeypatch.setattr(ssh, "look_soon", lambda *a, **k: None)
    monkeypatch.setattr("hive.ssh_provisioner.mint_declared", lambda host: None)
    assert ssh.uses_certificates({"cert_renew_hint": "", "ssh_host": "h"}) is False
    assert ssh.uses_certificates({"cert_renew_hint": "mwinit -o", "ssh_host": "h"}) is True
    plain = asyncio.run(ssh.SshLocation("s1", "plain-box").admission())
    assert plain["cert_missing"] is False and ssh.machine_reason("s1") is None
    cert = asyncio.run(ssh.SshLocation("s2", "dev-dsk").admission())
    assert cert["cert_missing"] is True and ssh.machine_reason("s2") == ssh.CERT_MISSING
    # the toolkit renews this host's certificate: judged so without a renew command
    monkeypatch.setattr("hive.ssh_provisioner.mint_declared", lambda host: object())
    assert ssh.uses_certificates({"cert_renew_hint": "", "ssh_host": "h"}) is True
    assert asyncio.run(ssh.SshLocation("s1", "plain-box").admission())["cert_missing"] is True


def test_open_run_sends_a_private_task_to_a_machine_that_uses_plain_keys(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "plain-box", carrier="ssh", carrier_config=store.ssh_config(28411, cert_renew_hint=""))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})
    monkeypatch.setattr("hive.ssh_provisioner.mint_declared", lambda host: None)

    async def up(*a, **k):
        return "http://127.0.0.1:28411"
    monkeypatch.setattr(ssh_tunnel, "ensure", up)

    async def no_file(inst, needs=None):
        return dict(WORKS, ssh_cert_missing=True, ssh_cert_valid_until=None)
    monkeypatch.setattr(swarm_out, "_require_work_orders", no_file)
    assert asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1, needs=PRIVATE)).location_id == "s1"


# ── review round 2: a real toolkit manifest, and a renew command saved ──────────────────────

def test_a_toolkit_that_renews_the_hosts_certificate_makes_it_judged(monkeypatch):
    """The toolkit's ``[ssh_machine]`` declaration, read from its manifest: a machine its
    ``hosts`` cover uses certificates without a renew command; another host does not."""
    from core import internal_toolkit as tk
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    monkeypatch.setattr(sp, "_MINT_ERRORS", set())
    tk.toolkit_dir().mkdir(parents=True, exist_ok=True)
    (tk.toolkit_dir() / tk.MANIFEST).write_text(
        '[ssh_machine]\ncert_mint = "example-cli renew"\nhosts = ["dev-dsk-*.example.com"]\n', encoding="utf-8")
    try:
        assert ssh.uses_certificates({"cert_renew_hint": "", "ssh_host": "dev-dsk-test.example.com"}) is True
        assert ssh.uses_certificates({"cert_renew_hint": "", "ssh_host": "box.example.org"}) is False
    finally:
        (tk.toolkit_dir() / tk.MANIFEST).unlink()
    assert ssh.uses_certificates({"cert_renew_hint": "", "ssh_host": "dev-dsk-test.example.com"}) is False


def test_saving_a_renew_command_probes_the_machine_again(tmp_path, monkeypatch, looks):
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "plain-box", carrier="ssh", carrier_config=store.ssh_config(28411, cert_renew_hint=""))
    probed: list = []
    monkeypatch.setattr(ssh, "probe_soon", lambda lid, name: probed.append(lid))
    asyncio.run(sp.set_options("s1", general_tasks=True))
    assert probed == [], "another setting says nothing about certificates"
    asyncio.run(sp.set_options("s1", cert_renew_hint="example-cli renew"))
    assert probed == ["s1"]
