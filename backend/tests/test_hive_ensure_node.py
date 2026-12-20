"""hive/ensure-node.sh: the Hive's default Node is the newest installed one, and an
install fails when even that one is older than the frontend needs (design
docs/design/2026-10-31-swarm-out-single-loop-fixes.md §2.7).

Run against fake ``node`` binaries in a temporary directory (ENSURE_NODE_SEARCH /
ENSURE_NODE_BIN_DIR): no real Node and no root needed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "hive" / "ensure-node.sh"


def _fake(directory: Path, name: str, version: str) -> None:
    p = directory / name
    p.write_text(f"#!/bin/sh\necho v{version}\n")
    p.chmod(0o755)


def _run(search: Path, links: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, ENSURE_NODE_SEARCH=str(search), ENSURE_NODE_BIN_DIR=str(links))
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)


def test_the_newest_node_becomes_the_default_with_its_own_npm(tmp_path):
    search, links = tmp_path / "usr-bin", tmp_path / "local-bin"
    search.mkdir()
    _fake(search, "node", "18.20.0")              # the one the plain npm package brings
    _fake(search, "npm", "10.0.0")
    _fake(search, "node-20", "20.19.5")
    _fake(search, "npm-20", "10.8.2")
    _fake(search, "npx-20", "10.8.2")
    got = _run(search, links)
    assert got.returncode == 0, got.stderr
    assert os.readlink(links / "node") == str(search / "node-20")
    assert os.readlink(links / "npm") == str(search / "npm-20")
    assert os.readlink(links / "npx") == str(search / "npx-20")


def test_an_install_whose_newest_node_is_too_old_fails_and_says_why(tmp_path):
    search, links = tmp_path / "usr-bin", tmp_path / "local-bin"
    search.mkdir()
    _fake(search, "node", "18.20.0")
    _fake(search, "node-20", "20.18.1")
    got = _run(search, links)
    assert got.returncode == 1
    assert "20.18.1" in got.stderr and ">= 20.19.0" in got.stderr


def test_no_node_at_all_fails(tmp_path):
    search, links = tmp_path / "usr-bin", tmp_path / "local-bin"
    search.mkdir()
    assert _run(search, links).returncode == 1


@pytest.mark.parametrize("versions,want", [(("20.19.0", "22.1.0"), "node-22"), (("20.10.0", "20.9.9"), "node-20")])
def test_versions_compare_as_numbers(tmp_path, versions, want):
    search, links = tmp_path / "usr-bin", tmp_path / "local-bin"
    search.mkdir()
    _fake(search, "node-20", versions[0])
    _fake(search, "node-22" if want == "node-22" else "node-21", versions[1])
    got = _run(search, links, "1.0.0")
    assert got.returncode == 0, got.stderr
    assert os.readlink(links / "node") == str(search / want)


def test_the_minimum_is_the_frontends_declared_engine():
    engines = json.loads((ROOT / "desktop" / "package.json").read_text())["engines"]["node"]
    script_min = re.search(r'^MIN_NODE="([0-9.]+)"', SCRIPT.read_text(), re.M).group(1)
    assert engines == f">={script_min}"


def test_provision_and_update_run_it():
    from hive import user_data
    assert 'bash "$INSTALL_DIR/hive/ensure-node.sh"' in Path(user_data.__file__).read_text()
    provisioner = (ROOT / "backend" / "hive" / "provisioner.py").read_text()
    # the update runs the checked package's copy as root and warns, never rolls back
    assert "-O '*/hive/ensure-node.sh' > \"$ensure_node\"" in provisioner
    assert '&& [ -s "$ensure_node" ] && bash "$ensure_node"; }}' in provisioner   # f-string braces
    assert "bash /opt/swarmai/hive/ensure-node.sh" not in provisioner


def test_every_hive_image_installs_node_22():
    """Node 20 is past its end of life (2026-04-30): the EC2 first boot (the full and the
    prebaked render strip the same line), the Elastic image, the Amazon Linux smoke and the
    SSH machine image all install nodejs22, and none installs nodejs20."""
    from hive import user_data
    from hive.ssh_image import DOCKERFILE

    rendered = user_data.render_user_data("bucket", "1.2.3", "host", "$2b$14$" + "a" * 53, "us-east-1")
    dnf = [ln for ln in rendered.splitlines() if ln.startswith("dnf install -y python3.12")]
    assert len(dnf) == 1, dnf
    docker = (ROOT / "hive" / "agentcore" / "Dockerfile").read_text()
    smoke = re.search(r'^BASE_PACKAGES="([^"]*)"',
                      (ROOT / "hive" / "smoke_al2023.sh").read_text(), re.M).group(1)
    installs = {
        "user_data": dnf[0],
        "user_data prebaked segment": user_data._DNF_SEGMENT.splitlines()[-1],
        "agentcore": docker.split("RUN dnf install", 1)[1].split("&&", 1)[0],
        "smoke_al2023": smoke,
        "ssh_image": DOCKERFILE.split("RUN dnf install", 1)[1].split("&&", 1)[0],
    }
    for where, line in installs.items():
        words = line.replace("\\", " ").split()
        assert "nodejs22" in words and "nodejs20" not in words, (where, line)


# ── The update installs Node 22 on a Hive made with an older one ──────────────────────

#: what the real dnf leaves behind: node-22 and npm-22 in NODE22_DIR
_DNF_INSTALLS = ('printf "#!/bin/sh\\necho v22.12.0\\n" > "$NODE22_DIR/node-22"; '
                 'cp "$NODE22_DIR/node-22" "$NODE22_DIR/npm-22"; '
                 'chmod +x "$NODE22_DIR/node-22" "$NODE22_DIR/npm-22"')


def _node22_step(tmp_path: Path, dnf_body: str, have=(), deadline: int | None = None):
    """Run the update's Node 22 step under the update script's own `set -euo pipefail` and
    ERR trap, with a fake dnf (logs its arguments, then runs *dnf_body*) first on PATH and
    NODE22_DIR in *tmp_path* holding the binaries named in *have* (node-22, npm-22)."""
    from hive.provisioner import UPDATE_NODE22_DEADLINE_S, _UPDATE_NODE22_SH

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "dnf.log"
    (bin_dir / "dnf").write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n{dnf_body}\n')
    (bin_dir / "dnf").chmod(0o755)
    if shutil.which("timeout") is None:
        # macOS has no timeout(1); the step runs on Amazon Linux, which does. A pass-through
        # stands in so the step's other branches run here too (the deadline itself is tested
        # by the hanging-dnf test, skipped where timeout(1) is missing).
        (bin_dir / "timeout").write_text('#!/bin/sh\nshift\nexec "$@"\n')
        (bin_dir / "timeout").chmod(0o755)
    node22_dir = tmp_path / "usr-bin"
    node22_dir.mkdir()
    for name in have:
        _fake(node22_dir, name, "22.12.0")
    step = _UPDATE_NODE22_SH
    if deadline is not None:
        step = step.replace(f"timeout {UPDATE_NODE22_DEADLINE_S} ", f"timeout {deadline} ")
    script = ("set -euo pipefail\n"
              "trap 'echo \"ERR TRAP: $BASH_COMMAND\"; exit 1' ERR\n"
              + step + "\necho AFTER\n")
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
               NODE22_DIR=str(node22_dir))
    r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60)
    return r, (log.read_text() if log.exists() else "")


def test_the_update_runs_the_node22_step_bounded_before_ensure_node():
    from hive.provisioner import UPDATE_NODE22_DEADLINE_S, _UPDATE_NODE22_SH
    from tests.test_tree_sitter_bundle_setup import _update_script

    update = _update_script()
    assert update.count(_UPDATE_NODE22_SH) == 1
    at = update.index(_UPDATE_NODE22_SH)
    # after the new package is synced in (the rollback is armed), before the step that links
    # the newest Node as the default, and before the restart
    assert update.index("UPDATE_ARMED=1\n") < update.index("/tmp/hive-new/ /opt/swarmai/") < at
    assert at < update.index('bash "$ensure_node"') < update.index("systemctl restart swarmai-hive &&")
    dnf = [ln.strip() for ln in update.splitlines() if "dnf install" in ln and not ln.lstrip().startswith("#")]
    assert dnf == [f"timeout {UPDATE_NODE22_DEADLINE_S} dnf install -y nodejs22 nodejs22-npm 2>&1 "
                   f"| tail -5 || node22_rc=$?"]
    r = subprocess.run(["bash", "-n"], input=update, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr


def test_a_missing_node22_is_installed(tmp_path):
    r, calls = _node22_step(tmp_path, _DNF_INSTALLS)
    assert r.returncode == 0, r.stderr
    assert calls.split() == ["install", "-y", "nodejs22", "nodejs22-npm"]
    assert "Node 22: installed" in r.stdout and r.stdout.rstrip().endswith("AFTER")


def test_an_installed_node22_skips_dnf(tmp_path):
    r, calls = _node22_step(tmp_path, "exit 0", have=("node-22", "npm-22"))
    assert r.returncode == 0, r.stderr
    assert calls == ""
    assert "Node 22: already installed" in r.stdout and r.stdout.rstrip().endswith("AFTER")


def test_node22_without_its_npm_is_installed_again(tmp_path):
    # a dnf ended between nodejs22 and nodejs22-npm: ensure-node.sh would link node-22 with
    # the old npm, so the step does not count it as installed
    r, calls = _node22_step(tmp_path, f'cp "$NODE22_DIR/node-22" "$NODE22_DIR/npm-22"',
                            have=("node-22",))
    assert r.returncode == 0, r.stderr
    assert calls.split() == ["install", "-y", "nodejs22", "nodejs22-npm"]
    assert "Node 22: installed" in r.stdout


def test_a_dnf_that_installs_nothing_warns(tmp_path):
    from hive.provisioner import NODE22_WARN
    r, _ = _node22_step(tmp_path, "exit 0", have=("node-22",))      # npm-22 still missing
    assert r.returncode == 0, r.stderr
    assert f"{NODE22_WARN} (dnf exited 0 but node-22 or npm-22 is missing)" in r.stdout
    assert "Node 22: installed" not in r.stdout


def test_a_failed_dnf_only_warns_and_the_update_goes_on(tmp_path):
    from hive.provisioner import NODE22_WARN
    r, calls = _node22_step(tmp_path, "echo 'No match for argument: nodejs22' >&2; exit 1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls
    assert "ERR TRAP" not in r.stdout and f"{NODE22_WARN} (dnf exited 1)" in r.stdout
    assert r.stdout.rstrip().endswith("AFTER")


@pytest.mark.skipif(subprocess.run(["sh", "-c", "command -v timeout"], capture_output=True).returncode != 0,
                    reason="no timeout(1) on this machine (the step runs on Amazon Linux)")
def test_a_hanging_dnf_is_ended_at_the_deadline_and_only_warns(tmp_path):
    from hive.provisioner import NODE22_WARN
    started = time.monotonic()
    r, calls = _node22_step(tmp_path, "sleep 30", deadline=1)
    assert time.monotonic() - started < 20
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ERR TRAP" not in r.stdout and f"{NODE22_WARN} (dnf took over " in r.stdout
    assert r.stdout.rstrip().endswith("AFTER")


@pytest.mark.parametrize("output,on_card", [("Node 22: installed\n", False),
                                            ("WARN: nodejs22 could not be installed (dnf exited 1); ...\n", True)])
@pytest.mark.parametrize("other_build", [False, True])
def test_a_failed_node22_step_is_said_on_the_hives_card(output, on_card, other_build):
    """The update succeeds either way; only the card says Node 22 is missing (nothing else
    reads a successful update's output for it), next to a build note when there is one."""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock, patch
    from hive.provisioner import HiveProvisioner

    p = HiveProvisioner(Path("/tmp/test.db"))
    ssm = MagicMock()
    ssm.send_command.return_value = {"Command": {"CommandId": "c-1"}}
    ssm.get_command_invocation.return_value = {"Status": "Success", "StandardOutputContent": output}
    session = MagicMock()
    session.client.return_value = ssm

    async def fake_to_thread(fn, *args, **kwargs):
        return fn() if getattr(fn, "__name__", "") == "_run_command" else None

    instance = {"id": "inst-1", "name": "test-hive", "account_ref": "acc-1", "region": "us-east-1",
                "ec2_instance_id": "i-abc123", "s3_bucket": "swarmai-hive-test"}
    with patch.object(p, "_get_instance", new_callable=AsyncMock, return_value=instance), \
         patch.object(p, "_get_account", new_callable=AsyncMock, return_value={}), \
         patch.object(p, "_update_instance", new_callable=AsyncMock) as upd, \
         patch.object(p, "_sync_release_to_s3", new_callable=AsyncMock, return_value="hive-build"), \
         patch("core.build_identity.reported_id", return_value="host-build" if other_build else None), \
         patch("hive.host_artifacts.package_reason", return_value="no package of it was found"), \
         patch.object(p, "_wait_healthy_via_ssm", new_callable=AsyncMock, return_value=True), \
         patch.object(p, "_get_session", return_value=session), \
         patch("hive.provisioner.asyncio.to_thread", side_effect=fake_to_thread):
        asyncio.run(p.update("inst-1", "9.9.9", claimed=True))
    final = upd.call_args.kwargs
    assert final["status"] == "running" and final["version"] == "9.9.9"
    msg = final["error_message"] or ""
    assert ("Node 22 could not be installed" in msg) is on_card, msg
    assert ("not this Host's build host-build" in msg) is other_build, msg
    if not (on_card or other_build):
        assert final["error_message"] is None
