"""What the Hive container on an SSH machine gives a Feature Map replay (hive/ssh_seccomp,
hive/ssh_provisioner _RUN_HIVE, hive/ssh_image, hive/replay-host.sh namespace).

Questions: does the shipped seccomp profile open nothing but bubblewrap's calls; is the container started with it, with ``systempaths=unconfined`` and with the volume that
keeps the tools outside the home, on an install and on an update; does a docker that knows no
such option still start the Hive; and does the image step install what replay needs?

Whether bubblewrap works under the profile is asked of the kernel: tests/test_ssh_hive_seccomp.py.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from hive import ssh_image, ssh_seccomp
from hive import ssh_provisioner as sp
from tests.test_hive_replay_host import SCRIPT, _stub_host


def test_the_profile_opens_nothing_else():
    default, ours = json.loads(ssh_seccomp.DOCKER_DEFAULT), json.loads(ssh_seccomp.profile())
    added = ours["syscalls"].pop()
    assert added["names"] == list(ssh_seccomp.CALLS) and added["action"] == "SCMP_ACT_ALLOW"
    assert ours["defaultAction"] == "SCMP_ACT_ERRNO" and "'" not in ssh_seccomp.profile()
    gone = [r for r in default["syscalls"] if r not in ours["syscalls"]]
    assert all(r["names"] == ["clone"] and r["args"] for r in gone) and len(gone) == 2
    assert [r for r in ours["syscalls"] if r not in default["syscalls"]] == []
    open_to_all = {n for r in json.loads(ssh_seccomp.profile())["syscalls"] if not r.get("includes") for n in r["names"]
                   if r["action"] == "SCMP_ACT_ALLOW"}
    assert not open_to_all & {"keyctl", "add_key", "request_key", "bpf", "perf_event_open", "userfaultfd",
                              "io_uring_setup", "setns", "kexec_load", "init_module", "open_by_handle_at"}


def _start(tmp_path: Path, script: str, *args: str, client: str = "25.0.18",
           security: str = "[name=seccomp,profile=builtin name=cgroupns]") -> tuple[list[str], str]:
    """The ``docker run`` arguments of *script* and the seccomp file docker read then."""
    bin_, home = tmp_path / "bin", tmp_path / "home"
    bin_.mkdir()
    home.mkdir()
    (bin_ / "docker").write_text(
        '#!/bin/bash\ncase "$1" in\n'
        f'  version) [ -n "{client}" ] || exit 1; echo "{client}" ;;\n  info) echo "{security}" ;;\n'
        '  inspect) exit 1 ;;\n'
        '  run) printf "%s\\n" "$@" > "$OUT/run"\n'
        '    for a in "$@"; do case "$a" in seccomp=*) cp "${a#seccomp=}" "$OUT/profile" ;; esac; done ;;\nesac\n')
    (bin_ / "docker").chmod(0o755)
    r = subprocess.run(["bash", "-c", script, "bash", *args], input=b"SWARMAI_MODE=hive\n", capture_output=True,
                       env={"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(home), "OUT": str(tmp_path)}, timeout=30)
    assert r.returncode == 0, r.stderr
    profile = tmp_path / "profile"
    return (tmp_path / "run").read_text().splitlines(), profile.read_text() if profile.exists() else ""


def _options(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--security-opt"]


@pytest.mark.parametrize("script,args", [(sp.START_SH, ("v1",)), (sp.SWAP_SH, ("v1", "a1b2"))])
def test_the_container_starts_with_what_replay_needs(tmp_path, script, args):
    argv, profile = _start(tmp_path, script, *args)
    first, second = _options(argv)
    assert first == "systempaths=unconfined" and re.fullmatch(r"seccomp=/tmp/swarmai-hive-env\.\w+/seccomp\.json", second)
    assert json.loads(profile) == json.loads(ssh_seccomp.profile())
    assert not Path(second.split("=", 1)[1]).exists()              # gone with the environment file
    assert "type=volume,src=swarmai-hive-replay,dst=/var/lib/swarmai/replay" in argv
    assert not any("unconfined" in a and a != first for a in argv) and "--privileged" not in argv
    assert argv[-1] == "swarmai-hive-ssh:v1"


@pytest.mark.parametrize("client,security,want", [
    ("18.09.9", "[name=seccomp,profile=default]", []), ("", "", []), ("weird", "[name=seccomp]", []),
    ("25.0.18", "[name=cgroupns]", ["systempaths=unconfined"])])
def test_a_docker_without_the_options_still_starts_the_hive(tmp_path, client, security, want):
    argv, profile = _start(tmp_path, sp.START_SH, "v1", client=client, security=security)
    assert _options(argv) == want and profile == ""


def test_the_scripts_fit_one_argument_of_a_remote_command():
    """Linux takes no single argument over 128 KiB, and ssh hands the script over as one."""
    assert max(len(sp._bash(s, *["x" * 200] * 20)) for s in (sp.START_SH, sp.SWAP_SH)) < 100_000


def test_removing_the_hive_removes_its_tools_volume_only():
    assert "docker volume rm swarmai-hive-replay " in sp.REMOVE_SH
    assert sp.REMOVE_SH.count("docker volume") == 1 and "volume prune" not in sp.REMOVE_SH


def test_the_image_step_runs_the_namespace_mode_for_the_hives_own_user():
    text = re.sub(r"\\\n\s*", " ", ssh_image.DOCKERFILE)
    [step] = [ln for ln in text.splitlines() if ln.startswith("RUN ") and "replay-host.sh" in ln]
    assert 'SWARM_USER="${HIVE_USER}"' in step and "replay-host.sh namespace" in step
    assert "|| echo" in step and step.endswith("&& dnf clean all && rm -rf /var/cache/dnf")
    assert text.index("useradd") < text.index(step) < text.index("\nUSER ")


def test_the_namespace_mode_installs_bubblewrap_and_makes_the_shared_folder(tmp_path):
    """No replay user, no sudoers, no firewall: the packages with bubblewrap, and the shared
    folder for the Hive's own user, made also when dnf fails."""
    env, log = _stub_host(tmp_path)
    r = subprocess.run(["bash", str(SCRIPT), "namespace"], capture_output=True, text=True, timeout=30, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = log.read_text()
    [asked] = [c for c in calls.splitlines() if c.startswith("rpm -q ")]
    assert " bubblewrap" in asked and "libnss3.so()(64bit)" in asked and "fontconfig" in asked and "nftables" not in asked
    assert re.search(rf"^install -d -o swarm -g \d+ -m 0750 {re.escape(str(tmp_path / 'state' / 'replay'))}$", calls, re.M)
    assert not re.search(r"^(useradd|visudo|nft|systemctl|setfacl|runuser) ", calls, re.M)
    stubs = Path(env["PATH"].split(":")[0])
    (stubs / "rpm").write_text("#!/bin/sh\nexit 1\n")
    (stubs / "dnf").write_text("#!/bin/sh\nexit 1\n")
    log.write_text("")
    r = subprocess.run(["bash", str(SCRIPT), "namespace"], capture_output=True, text=True, timeout=30, env=env)
    assert r.returncode != 0 and "dnf could not install" in r.stdout and "-m 0750" in log.read_text()


def test_only_a_host_installs_the_firewall():
    def packages(*mode):
        return subprocess.run(["bash", str(SCRIPT), "packages", *mode], capture_output=True, text=True,
                              timeout=30).stdout.split()
    host, image = packages(), packages("image")
    assert "nftables" in host and "bubblewrap" not in host          # an EC2 Hive is as before
    assert set(image) - set(host) == {"bubblewrap"} and image == packages("namespace")
