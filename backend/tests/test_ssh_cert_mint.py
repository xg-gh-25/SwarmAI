"""An SSH machine's own SSH certificate renewed from this computer's sign-in
(hive/ssh_provisioner.mint_due, core/internal_toolkit.cert_mint).

Questions answered:
- the toolkit's ``[ssh_machine]`` table is read into a renewal (command, agent socket, host
  patterns) and refused whole when a value could carry shell syntax, a relative socket, no
  host or an unknown key; ``[internal_brain]`` is read as before beside it;
- ssh forwards this computer's agent only when asked, for that connection, and only a plain
  absolute socket path; every other connection, the tunnel too, passes ForwardAgent=no;
- each round, a running machine the renewal covers whose certificate ends within the hour is
  renewed once, with the agent forwarded, then probed again; not again while the certificate
  that renewal gave has not ended (whatever end the machine reports); not within MINT_EVERY_S,
  not for another host, a far end, an agent socket missing here or no toolkit; a failed try
  is recorded and leaves the machine free for the next;
- hive_idle runs it after the probes that read the certificate's end;
- the Needs You words for an ended certificate point to this computer's sign-in when the
  renewal covers the machine, and to the machine otherwise.

Hosts, commands and sockets are made up (example.test).
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from tests import _ssh_machine_store as store
from core import internal_toolkit as tk
from hive import ssh_provisioner as sp

HOST = "dev-dsk-test.example.com"
COMMAND = "example-cli renew --quiet"


def _kit(body: str) -> Path:
    tk.toolkit_dir().mkdir(parents=True, exist_ok=True)
    f = tk.toolkit_dir() / tk.MANIFEST
    f.write_text(body, encoding="utf-8")
    return f


def _declare(sock: str, hosts: str = '["*.example.com"]') -> None:
    _kit(f'[internal_brain]\nskills = []\n\n[ssh_machine]\ncert_mint = "{COMMAND}"\n'
         f'forward_agent = "{sock}"\nhosts = {hosts}\n')


# ── the declaration ─────────────────────────────────────────────────────────

def test_the_toolkit_declares_how_a_machine_certificate_is_renewed():
    assert tk.cert_mint() is None                                   # no toolkit
    _kit('[internal_brain]\nskills = []\n')
    assert tk.cert_mint() is None                                   # no [ssh_machine]
    _declare("/tmp/example-agent.sock", '["dev-dsk-*.example.com", "dev-dsk-*.example.com"]')
    got = tk.cert_mint()
    assert got == tk.CertMint(COMMAND, "/tmp/example-agent.sock", ("dev-dsk-*.example.com",))
    assert got.covers(HOST) and got.covers(HOST.upper()) and not got.covers("box.example.com")
    assert tk.manifest() == tk.Manifest()                           # read as before beside it


@pytest.mark.parametrize("table", [
    'cert_mint = "renew; rm -rf ~"\nhosts = ["*"]',
    'cert_mint = "renew $(id)"\nhosts = ["*"]',
    'cert_mint = "renew | sh"\nhosts = ["*"]',
    'cert_mint = "renew"\nforward_agent = "tmp/agent.sock"\nhosts = ["*"]',
    'cert_mint = "renew"\nhosts = []',
    'cert_mint = "renew"\nhosts = ["a b"]',
    'cert_mint = "renew"\nhosts = ["*"]\nextra = 1',
    'hosts = ["*"]',
])
def test_a_declaration_that_could_carry_shell_syntax_is_refused_whole(table):
    _kit(f"[ssh_machine]\n{table}\n")
    with pytest.raises(tk.ToolkitError):
        tk.cert_mint()
    assert sp.mint_declared(HOST) is None                           # logged, never raised


def test_ssh_forwards_the_agent_only_when_asked_for_that_connection():
    from core.carriers import ssh_tunnel
    plain = sp._ssh_cmd(HOST, "true")
    assert [a for a in plain if a.startswith("ForwardAgent")] == ["ForwardAgent=no"]
    assert "ForwardAgent=no" in ssh_tunnel.command(HOST, 28411, 18321)
    fwd = sp._ssh_cmd(HOST, "true", "/tmp/example-agent.sock")
    i = fwd.index("ForwardAgent=/tmp/example-agent.sock")
    assert fwd[i - 1] == "-o" and i < fwd.index("--") and "ForwardAgent=no" not in fwd
    for bad in ("relative.sock", "/tmp/a b.sock", "/tmp/x;id", "yes"):
        with pytest.raises(sp.SshInstallError):
            sp._ssh_cmd(HOST, "true", bad)


def test_run_passes_the_agent_socket_to_ssh(monkeypatch):
    seen: list[tuple] = []

    class _Proc:
        returncode = 0
        pid = 2_147_483_646   # no such process: a group kill of it finds nothing

        async def communicate(self, data):
            return (sp.BEGUN + "\n").encode(), b""

    async def spawn(*argv, **kw):
        seen.append(argv)
        return _Proc()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    asyncio.run(sp._run(HOST, COMMAND, step="certificate renewal", forward_agent="/tmp/example-agent.sock"))
    asyncio.run(sp._run(HOST, "true", step="other"))
    assert "ForwardAgent=/tmp/example-agent.sock" in seen[0] and "ForwardAgent=no" in seen[1]


# ── the round ───────────────────────────────────────────────────────────────

@pytest.fixture
def world(tmp_path, monkeypatch):
    from core.carriers import ssh
    for name in ("_LAST", "_WHY", "_BLOCKED", "_PROBING", "_HEALTH", "_LOOKING", "_FORGOTTEN"):
        monkeypatch.setattr(ssh, name, {})
    monkeypatch.setattr(sp, "_MINT_STARTED", {})
    monkeypatch.setattr(sp, "_MINTED", {})
    monkeypatch.setattr(sp, "_MINTING", set())
    from core import hive_ssh_mode
    host = {"until": None}                       # this computer's certificate end (none known)
    monkeypatch.setattr(hive_ssh_mode, "cert_valid_until", lambda home=None: host["until"])
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    sock = tmp_path / "agent.sock"
    sock.write_text("")
    _declare(str(sock))
    calls: list[tuple] = []
    probed: list[str] = []

    async def run(host, remote, data=None, timeout=0, step="", tries=1, forward_agent=""):
        calls.append((host, remote, step, forward_agent))
        if w["fail"]:
            raise sp.SshInstallError(f"{step}: exit code 1")
        return ""
    monkeypatch.setattr(sp, "_run", run)
    monkeypatch.setattr(ssh, "probe_soon", lambda lid, name: probed.append(lid))
    w = {"db": db, "ssh": ssh, "sock": sock, "calls": calls, "probed": probed, "fail": False,
         "host": host}
    return w


def _answer(world, until, now):
    world["ssh"]._LAST["s1"] = (now, {"cert_valid_until": until, "capable": True}, False)


def _round(now):
    async def go():
        started = await sp.mint_due(now)
        await asyncio.gather(*list(sp._TASKS))
        return started
    return asyncio.run(go())


def test_a_certificate_that_ends_within_the_hour_is_renewed_once_with_the_agent(world):
    now = time.time()
    _answer(world, now + 2 * 3600, now)
    assert _round(now) == [] and world["calls"] == []                 # two hours left: not contacted
    _answer(world, now - 60, now)
    assert _round(now) == ["dev-dsk"]
    assert world["calls"] == [(HOST, COMMAND, "certificate renewal", str(world["sock"]))]
    assert world["probed"] == ["s1"] and sp.last_mint("s1")[1] is True
    assert _round(now + 60) == []                                     # not again within MINT_EVERY_S
    # it worked: not again while that certificate holds, whatever end within the hour is reported
    _answer(world, now + 1800, now)
    assert _round(now + sp.MINT_EVERY_S + 1) == [] and len(world["calls"]) == 1
    # once it has ended (this computer's sign-in ended with it), it is tried again
    _answer(world, now - 1, now + sp.MINT_EVERY_S + 1)
    assert _round(now + sp.MINT_EVERY_S + 1) == ["dev-dsk"]
    sp._MINTED.clear()
    sp._MINT_STARTED.clear()
    _answer(world, now + 1800, now)
    assert _round(now) == ["dev-dsk"]                                 # ending soon counts too


def test_a_renewed_sign_in_renews_the_machine_before_its_certificate_ends(world):
    """The last renewal worked and its certificate still runs, so it would not be renewed again
    until it ends: unless this computer's own certificate now ends well after it (the person
    renewed their sign-in), when a renewal gives a longer one and the machine's tasks keep git."""
    now = time.time()
    _answer(world, now - 60, now)
    assert _round(now) == ["dev-dsk"]                                 # the first renewal works
    later = now + sp.MINT_EVERY_S + 1
    _answer(world, now + 1800, later)                                 # its certificate: 30 min left
    world["host"]["until"] = now + 1800                               # this computer's ends with it
    assert _round(later) == [] and len(world["calls"]) == 1
    world["host"]["until"] = now + 1800 + sp.MINT_GAIN_S - 1          # not enough later
    assert _round(later) == [] and len(world["calls"]) == 1
    world["host"]["until"] = now + 12 * 3600                          # the person ran their sign-in
    assert _round(later) == ["dev-dsk"] and len(world["calls"]) == 2


def test_a_failed_renewal_is_recorded_and_tried_again_later(world):
    now = time.time()
    _answer(world, now - 60, now)
    world["fail"] = True
    assert _round(now) == ["dev-dsk"]
    assert sp.last_mint("s1")[1] is False and "s1" not in sp._MINTING and world["probed"] == []
    _answer(world, now + 1800, now)
    assert _round(now + sp.MINT_EVERY_S + 1) == ["dev-dsk"]            # a failure does not hold it back
    world["fail"] = False
    assert _round(now + 2 * sp.MINT_EVERY_S + 2) == ["dev-dsk"] and sp.last_mint("s1")[1] is True


def test_nothing_is_renewed_where_the_declaration_does_not_apply(world, monkeypatch):
    now = time.time()
    _answer(world, now - 60, now)
    _declare(str(world["sock"]), '["other-*.example.org"]')
    assert _round(now) == []                                          # another host
    world["sock"].unlink()
    _declare(str(world["sock"]))
    assert _round(now) == []                                          # no agent here to forward
    (tk.toolkit_dir() / tk.MANIFEST).unlink()
    tk.toolkit_dir().rmdir()
    assert _round(now) == []                                          # no toolkit
    world["ssh"]._LAST["s1"] = (now, None, False)
    assert _round(now) == [] and world["calls"] == []                 # no answer: no end known


def test_the_round_renews_after_the_probes_that_read_the_end(monkeypatch):
    from core import hive_idle
    from core.carriers import registry
    order: list[str] = []

    async def look():
        order.append("look")
        return []

    async def mint():
        order.append("mint")
        return []
    monkeypatch.setattr(hive_idle, "_look_at_ssh_machines", look)
    monkeypatch.setattr(sp, "mint_due", mint)
    monkeypatch.setattr(registry, "with_duty", lambda duty: [])

    async def renew():
        return []
    monkeypatch.setattr(sp, "renew_due", renew)
    asyncio.run(hive_idle.check_once())
    assert order == ["look", "mint"]


# ── the words ───────────────────────────────────────────────────────────────

def test_an_ended_certificate_points_to_this_computers_sign_in_when_it_is_renewed_from_it(world):
    ssh = world["ssh"]
    cfg = dict(store.ssh_config(28411), login_renew_hint="mwinit -f")
    _, detail = ssh.attention_words("s1", "dev-dsk", ssh.CERT_EXPIRED, cfg)
    assert "renews it from this computer's sign-in" in detail and "run mwinit -f here" in detail
    assert "on the machine, run mwinit -o" in detail                  # still the last resort
    _, zh = ssh.attention_words("s1", "dev-dsk", ssh.CERT_EXPIRED, cfg, lang="zh")
    assert "这台电脑的登录" in zh and "在这里运行 mwinit -f" in zh
    _declare(str(world["sock"]), '["other-*.example.org"]')
    _, detail = ssh.attention_words("s1", "dev-dsk", ssh.CERT_EXPIRED, cfg)
    assert detail == ("Its SSH certificate on the machine has expired, so it takes no task: "
                      "on the machine, run mwinit -o.")


def test_a_machine_with_no_certificate_file_gets_its_first_one_the_same_way(world):
    """A machine whose Hive reports no certificate file at all (cert_missing: Midway put its
    certificate only in the SSH agent, which the container never uses) gets one from this
    computer's sign-in at the next round, at most once per MINT_EVERY_S, instead of waiting for
    the person to sign in on it."""
    now = time.time()
    world["ssh"]._LAST["s1"] = (now, {"cert_valid_until": None, "cert_missing": True, "capable": True}, False)
    assert _round(now) == ["dev-dsk"]
    assert world["calls"] == [(HOST, COMMAND, "certificate renewal", str(world["sock"]))]
    assert _round(now + 60) == []                                     # not again within MINT_EVERY_S
    world["ssh"]._LAST["s1"] = (now, {"cert_valid_until": None, "cert_missing": False, "capable": True}, False)
    assert _round(now + sp.MINT_EVERY_S + 1) == []                    # no end reported, not missing: left
