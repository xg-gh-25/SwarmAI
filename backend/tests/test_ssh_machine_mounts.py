"""Paths of an SSH machine its Hive's container shows too, declared by the internal toolkit
(core/internal_toolkit.machine_mounts, hive/ssh_provisioner._container_mounts).

The defect: the container sees the person's home, so its tools find the sign-in kept there as
a file, which only the person renews; the machine's own live sign-in (its agent's socket and
client, renewed by mint_due) never reached the container, so a long task stalled on sign-in.

Questions answered:
- the toolkit's ``[ssh_machine]`` table reads ``mounts`` into the paths and hosts it applies
  to, alone or beside the renewal and the check; no toolkit, no table or no key gives none;
- a mount that could show too much (relative, shell syntax, not in its normal form, /, /tmp,
  a docker socket or a directory above them, anything under /proc, /sys or /dev, not a list)
  makes the whole table refused, by every reader, by the provisioner's own mount rule;
- an install and an update start the container with the machine's own mounts and then each
  declared path, marked for the machine's check, and never store the declared ones in
  carrier_config;
- a machine the declaration does not cover, no toolkit, or a manifest that cannot be used
  starts with its own mounts only, and the install still succeeds;
- on the machine, a declared path is bound read-only at the place it resolves to
  (--mount, which never creates a missing path), and left out when it is missing, or when it
  or that place passes through anything the person owns or can write (a link a task could
  point at their agent's socket);
- a configured mount whose path the machine does not have is left out of docker run.

Hosts and paths are made up (example.test).
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from core import internal_toolkit as tk
from hive import ssh_provisioner as sp
from tests import _ssh_machine_store as store
from tests.test_ssh_machine_autoconfig import Found
from tests.test_ssh_provisioner import PACKAGE, VERSION, _docker_args, world  # noqa: F401 — the fixture

HOST = "dev-dsk-alice-1a-0123abcd.us-west-2.example.test"
AGENT, CLIENT = "/var/run/example-agent", "/usr/local/bin/example-cli"


def _kit(body: str) -> Path:
    tk.toolkit_dir().mkdir(parents=True, exist_ok=True)
    f = tk.toolkit_dir() / tk.MANIFEST
    f.write_text(body, encoding="utf-8")
    return f


def _declare(mounts: str, hosts: str = '["*.example.test"]', extra: str = "") -> None:
    _kit(f"[internal_brain]\nskills = []\n\n[ssh_machine]\n{extra}mounts = {mounts}\nhosts = {hosts}\n")


# -- the declaration --------------------------------------------------------------------------

def test_the_toolkit_declares_machine_mounts():
    assert tk.machine_mounts() is None                               # no toolkit
    _kit("[internal_brain]\nskills = []\n")
    assert tk.machine_mounts() is None                               # no [ssh_machine]
    _kit('[ssh_machine]\ncert_mint = "example-cli renew"\nhosts = ["*.example.test"]\n')
    assert tk.machine_mounts() is None                               # no mounts key
    assert tk.cert_mint() is not None
    # mounts alone: accepted, and the renewal and the check stay undeclared
    _declare(f'["{AGENT}", "{CLIENT}", "{AGENT}"]', '["dev-dsk-*.example.test", "dev-dsk-*.example.test"]')
    got = tk.machine_mounts()
    assert got == tk.MachineMounts((AGENT, CLIENT), ("dev-dsk-*.example.test",))
    assert got.covers(HOST) and got.covers(HOST.upper()) and not got.covers("box.example.test")
    assert tk.cert_mint() is None and tk.session_check() is None
    assert tk.manifest() == tk.Manifest()                            # read as before beside it
    # beside the renewal: both read
    _declare(f'["{AGENT}"]', extra='cert_mint = "example-cli renew"\n')
    assert tk.machine_mounts().paths == (AGENT,) and tk.cert_mint().command == "example-cli renew"
    assert sp.mounts_declared(HOST) == (AGENT,) and sp.mounts_declared("box.other.test") == ()


@pytest.mark.parametrize("mounts", [
    '"/var/run/example-agent"',            # not a list
    '["var/run/example-agent"]',           # relative
    '["/var/run/agent; rm -rf ~"]',        # shell syntax
    '["/var/run/$(id)"]',
    '["/var/run/a b"]',
    '["/"]',
    '["/tmp"]',
    '["/var/run/docker.sock"]',
    '["/var/run"]',                        # above the docker socket
    '["/var"]',
    '["/run"]',
    '["/var/run/../../etc"]',
    '["/var//run"]',
    '["/usr/local/bin/"]',                 # not in its normal form
    '["/srv/docker.sock.d"]',              # a docker socket's name: the provisioner's rule too
    '["/proc/1/root"]',                    # a kernel link to the machine's whole root
    '["/sys/fs"]',
    '["/dev/shm"]',
    '["/usr/bin:ro"]',
    '[1]',
])
def test_a_mount_that_could_show_too_much_is_refused_whole(mounts):
    _declare(mounts, extra='cert_mint = "example-cli renew"\nsession_check = "example-cli status"\n')
    for reader in (tk.machine_mounts, tk.cert_mint, tk.session_check):
        with pytest.raises(tk.ToolkitError):
            reader()
    assert sp.mounts_declared(HOST) == ()                            # logged, never raised


def test_the_toolkit_and_the_provisioner_judge_a_path_alike():
    for path in ("/var/run/example-agent", "/usr/local/bin/example-cli", "/srv/docker.sock.d", "/proc/1/root",
                 "/tmp", "/tmp/agent", "/var", "/usr/local/bin/", "/a//b"):
        assert tk._mount_path_ok(path) == sp._mount_ok(f"{path}:ro"), path


def test_a_table_with_none_of_the_three_is_refused():
    _kit('[ssh_machine]\nhosts = ["*"]\n')
    with pytest.raises(tk.ToolkitError, match="none of cert_mint, session_check and mounts"):
        tk.machine_mounts()


# -- install and update -----------------------------------------------------------------------

def _install(world, machine) -> str:  # noqa: F811
    world["monkeypatch"].setattr(sp, "_run", machine.run)

    async def go():
        row = await sp.add(HOST)
        await asyncio.gather(*list(sp._TASKS))
        return row["id"]
    return asyncio.run(go())


def _config(db, mid) -> dict:
    with sqlite3.connect(db) as c:
        return json.loads(c.execute("SELECT carrier_config FROM hive_instances WHERE id = ?", (mid,)).fetchone()[0])


def _start_args(machine, step: str) -> str:
    calls = [c[1] for c in machine.calls if c[0] == step and "docker run" in c[1]]
    assert calls, [c[0] for c in machine.calls]
    return calls[-1]


def test_install_and_update_start_the_container_with_the_declared_mounts(world):  # noqa: F811
    # the declaration repeats one of the machine's own mounts: named once, as the machine has it
    _declare(f'["{AGENT}", "{CLIENT}", "/workplace"]')
    m = Found()
    mid = _install(world, m)
    assert store.status_of(world["db"], mid)[:2] == ("running", None)
    start = _start_args(m, "start")
    assert start.endswith(f"bash {sp._tag(VERSION, PACKAGE)} /apollo:ro /workplace {AGENT}:machine {CLIENT}:machine"), start
    assert _config(world["db"], mid)["mounts"] == ["/apollo:ro", "/workplace"]   # never stored
    asyncio.run(sp.claim_update(mid))
    asyncio.run(sp.update(mid, "2.5.6"))
    assert store.status_of(world["db"], mid)[:3] == ("running", None, "2.5.6")
    swap = _start_args(m, "update")
    assert re.search(rf"bash {re.escape(sp._tag('2.5.6', PACKAGE))} [0-9a-f]{{16}} /apollo:ro /workplace "
                     rf"{re.escape(AGENT)}:machine {re.escape(CLIENT)}:machine$", swap), swap
    assert _config(world["db"], mid)["mounts"] == ["/apollo:ro", "/workplace"]


@pytest.mark.parametrize("toolkit", ["none", "other host", "broken"])
def test_an_uncovered_machine_or_no_toolkit_starts_as_before(world, toolkit):  # noqa: F811
    if toolkit == "other host":
        _declare(f'["{AGENT}"]', '["box.other.test"]')
    elif toolkit == "broken":
        _declare('["/tmp"]')
    m = Found()
    mid = _install(world, m)
    assert store.status_of(world["db"], mid)[:2] == ("running", None)
    assert _start_args(m, "start").endswith(f"bash {sp._tag(VERSION, PACKAGE)} /apollo:ro /workplace")
    asyncio.run(sp.claim_update(mid))
    asyncio.run(sp.update(mid, "2.5.6"))
    assert store.status_of(world["db"], mid)[:3] == ("running", None, "2.5.6")
    assert _start_args(m, "update").endswith(" /apollo:ro /workplace")


# -- the start script -------------------------------------------------------------------------

def _binds(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a in ("-v", "--mount")
            and not argv[i + 1].startswith("type=volume,src=swarmai-hive-replay,")]


@pytest.mark.skipif(shutil.which("bash") is None or not Path("/usr/bin").is_dir(), reason="needs bash and /usr/bin")
def test_a_declared_mount_is_bound_where_it_really_is_and_only_when_no_task_can_move_it(tmp_path):
    """A declared path (path:machine) of the system's own, which the person can neither own nor
    write, is bound read-only at the place it resolves to; one that is missing, that is the
    person's, or that a link in a directory of theirs leads to, is left out and said on stderr.
    On an install and on an update."""
    import os
    home = str(tmp_path / "home")
    system = os.path.realpath("/usr/bin")
    if os.access(system, os.W_OK) or os.stat(system).st_uid == os.getuid():
        pytest.skip("the test runs as the owner of /usr/bin")
    theirs = tmp_path / "theirs"                         # the person's own directory
    theirs.mkdir()
    link = tmp_path / "link"                             # a link a task could point elsewhere
    link.symlink_to("/usr/bin")
    for script, attempt in ((sp.START_SH, ()), (sp.SWAP_SH, ("a1b2c3",))):
        argv, _, _ = _docker_args(tmp_path, script, b"SWARMAI_MODE=hive\n", VERSION, *attempt,
                                  "/usr/bin:machine", "/usr/bin/swarmai-test-no-such-file:machine",
                                  f"{tmp_path}/gone:machine", f"{theirs}:machine",
                                  f"{link}:machine")
        assert _binds(argv) == [f"{home}:{home}", f"type=bind,src={system},dst=/usr/bin,readonly"], argv


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_a_mount_missing_on_the_machine_is_left_out_of_docker_run(tmp_path):
    """docker run -v creates a missing source path as an empty directory of root's: a path the
    machine does not have (a declared sign-in agent on a machine without it, a configured mount
    gone since) is left out, on an install and on an update."""
    home = str(tmp_path / "home")
    sock_dir, gone = tmp_path / "agent", tmp_path / "gone"
    sock_dir.mkdir()
    for script, attempt in ((sp.START_SH, ()), (sp.SWAP_SH, ("a1b2c3",))):
        argv, _, _ = _docker_args(tmp_path, script, b"SWARMAI_MODE=hive\n", VERSION, *attempt,
                                  f"{gone}:ro", f"{sock_dir}:ro", str(gone))
        vols = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        assert vols == [f"{home}:{home}", f"{sock_dir}:{sock_dir}:ro"], vols
