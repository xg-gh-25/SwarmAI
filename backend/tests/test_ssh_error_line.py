"""What ssh said, when an SSH machine cannot be reached (core/carriers/ssh_tunnel.error_line,
_last_line / last_error, hive/ssh_provisioner._run, routers/hive ssh_machines).

OpenSSH 10 prints a three-line "** WARNING: connection is not using a post-quantum key
exchange algorithm" block; where it lands relative to ssh's real error depends on the order
the tunnel's ssh wrote its lines. Questions: (1) does the one picker return ssh's refusal for
the block before and after it, the real line of a plain connect failure, and the last line
that is not an advisory otherwise; (2) does the machine list show the refusal for both orders,
and keep it while a new build has rewritten the log but not yet written its own error; (3) is
the provisioner's reason picked by the same function?
"""
from __future__ import annotations

import asyncio

import pytest

from core.carriers import ssh_tunnel as t
from tests import _ssh_machine_store as store

PQ = ("** WARNING: connection is not using a post-quantum key exchange algorithm.\n"
      "** This session may be vulnerable to \"store now, decrypt later\" attacks.\n"
      "** The server may need to be upgraded. See https://openssh.com/pq.html\n")
REFUSED = "gawan@dev-dsk.example.com: Permission denied (publickey).\n"
BOTH_ORDERS = [PQ + REFUSED, REFUSED + PQ]


@pytest.mark.parametrize("text", BOTH_ORDERS)
def test_the_refusal_whatever_the_order(text):
    assert t.error_line(text) == REFUSED.strip()


@pytest.mark.parametrize("text, want", [
    ("ssh: connect to host box port 22: Connection refused\n", "ssh: connect to host box port 22: Connection refused"),
    ("ssh: connect to host box port 22: Connection refused\n" + PQ, "ssh: connect to host box port 22: Connection refused"),
    ("Warning: Permanently added 'box' (ED25519) to the list of known hosts.\nHost key verification failed.\n",
     "Host key verification failed."),
    ("ssh: Could not resolve hostname box: Name or service not known\nWARNING: something\n",
     "ssh: Could not resolve hostname box: Name or service not known"),
    # two failure lines: the last one, as before (a proxy's dropped handshake)
    ("Connection timed out during banner exchange\nConnection to UNKNOWN port 65535 timed out\n",
     "Connection to UNKNOWN port 65535 timed out"),
    # no line names a failure: the last that is not an advisory
    (PQ + "channel 0: open failed: connect failed: Connection refused\n" + PQ,
     "channel 0: open failed: connect failed: Connection refused"),
    ("docker: Error response from daemon\n" + PQ, "docker: Error response from daemon"),
    (PQ, ""),
    ("", ""),
])
def test_the_line_that_names_the_failure(text, want):
    assert t.error_line(text) == want


def test_a_long_line_is_kept_to_300_characters():
    assert t.error_line("x" * 1000 + "\n") == "x" * 300


@pytest.fixture
def tunnel_dir(tmp_path, monkeypatch):
    from core import swarm_out
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(t, "_PREV_ERROR", {}, raising=False)
    t._LIVE.clear()
    yield tmp_path
    t._LIVE.clear()


@pytest.mark.parametrize("text", BOTH_ORDERS)
def test_last_error_reads_the_refusal_from_the_log(tunnel_dir, text):
    t._log_path("m1").write_text(text)
    assert t.last_error("m1") == REFUSED.strip()


def test_a_rebuild_keeps_the_last_error_until_it_writes_its_own(tunnel_dir, monkeypatch):
    """A new build truncates the log; until its ssh writes an error, the row keeps the last one."""
    t._log_path("m1").write_text(REFUSED + PQ)
    monkeypatch.setattr(t, "reclaim", lambda lid: False)
    monkeypatch.setattr(t, "_port_answers", lambda port, timeout=0.5: False)

    class P:
        pid = 4242

    monkeypatch.setattr(t.subprocess, "Popen", lambda *a, **k: P())
    t._start("m1", ["ssh", "-N", "--", "box"], 28411)
    assert t._log_text("m1") == "", "the log is rewritten at each start"
    assert t.last_error("m1") == REFUSED.strip()
    t._log_path("m1").write_text(PQ)              # the new ssh is half way: only the advisory
    assert t.last_error("m1") == REFUSED.strip()
    t._log_path("m1").write_text(PQ + "ssh: connect to host box port 22: Connection refused\n")
    assert t.last_error("m1") == "ssh: connect to host box port 22: Connection refused"


def test_a_build_that_ends_or_a_stop_forgets_the_last_error(tunnel_dir, monkeypatch):
    t._PREV_ERROR["m1"] = REFUSED.strip()

    async def up(*a, **k):
        return "http://127.0.0.1:28411"
    monkeypatch.setattr(t, "_ensure", up)
    asyncio.run(t.ensure("m1", "box.example.com", 28411, 18321))
    assert t.last_error("m1") == ""
    # a build that failed without writing a reason (only the advisory): its own log decides,
    # never the earlier refusal (a renewed certificate is not blamed again)
    t._PREV_ERROR["m1"] = REFUSED.strip()
    t._log_path("m1").write_text(PQ)

    async def failed(*a, **k):
        raise t.TunnelError("the SSH tunnel to box.example.com did not start: ssh exited with code 255")
    monkeypatch.setattr(t, "_ensure", failed)
    with pytest.raises(t.TunnelError):
        asyncio.run(t.ensure("m1", "box.example.com", 28411, 18321))
    assert t.last_error("m1") == ""
    t._PREV_ERROR["m1"] = REFUSED.strip()
    t.stop("m1")
    assert t.last_error("m1") == ""


@pytest.mark.parametrize("text", BOTH_ORDERS)
def test_the_machine_list_shows_the_refusal_for_both_orders(tmp_path, monkeypatch, text):
    from core import swarm_out
    from core.carriers import ssh
    from routers import hive as route
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(route, "_require_desktop", lambda: None)
    monkeypatch.setattr(ssh, "probe_soon", lambda *a: None)
    monkeypatch.setattr(t, "_PREV_ERROR", {}, raising=False)
    t._log_path("s1").write_text(text)
    ssh._LAST.clear()
    ssh._LAST["s1"] = (ssh._now(), None, False)      # its last probe: unreachable, not starting
    try:
        item = asyncio.run(route.ssh_machines())["machines"][0]
    finally:
        ssh._LAST.clear()
    assert item["reachable"] is False
    assert item["tunnel_error"] == REFUSED.strip()


KNOWN = "Warning: Permanently added 'box.example.com' (ED25519) to the list of known hosts.\n"


def _provisioner_error(monkeypatch, out: bytes, err: str) -> str:
    from hive import ssh_provisioner as sp

    class Proc:
        returncode = None
        pid = 2_147_483_646   # no such process: a group kill of it finds nothing

        async def communicate(self, data=b""):
            self.returncode = 255
            return out, err.encode()

    async def fake(*a, **k):
        return Proc()
    monkeypatch.setattr(sp.asyncio, "create_subprocess_exec", fake)
    with pytest.raises(sp.SshInstallError) as e:
        asyncio.run(sp._run("box.example.com", "true", step="start", tries=1))
    return str(e.value)


@pytest.mark.parametrize("err", BOTH_ORDERS + [REFUSED + KNOWN, KNOWN + REFUSED + PQ])
def test_the_provisioner_reports_the_refusal(monkeypatch, err):
    assert _provisioner_error(monkeypatch, b"", err) == "start: " + REFUSED.strip()


def test_a_command_that_began_reports_its_own_last_line(monkeypatch):
    """The command ran (its BEGUN marker arrived): a refusal it printed is its own (a git
    fetch on the machine), its last line is the reason, never 'this computer cannot sign in'."""
    from hive import ssh_provisioner as sp
    err = PQ + "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n"
    got = _provisioner_error(monkeypatch, sp.BEGUN.encode() + b"\n", err)
    assert got == "start: fatal: Could not read from remote repository."
