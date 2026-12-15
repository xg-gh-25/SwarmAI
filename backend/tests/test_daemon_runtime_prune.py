"""The dev deploy removes the version dirs from before runtime/active/ (design
docs/design/2026-12-16-host-disk-growth.md §2.3, §4 item 3).

What is tested: ``_runtime_drop_pre_slot_dirs`` (scripts/daemon-lib.sh) removes
``runtime/<x.y.z>/`` and ``runtime/<x.y.z>.prev/`` only once the daemon answering on the
port is confirmed to run from ``runtime/active/`` (its /health boot_id is backend.json's,
and that pid's command line is under active/); keeps ``active/``, ``previous/``,
``active.prev``, ``current`` and the app's ``<version>.app-prev``; removes nothing while the
daemon runs from ``runtime/<current>/``; keeps a dir a process still runs from; and
``_daemon_restart_after_deploy`` runs it only after a restart that succeeded.

Methodology: the shell functions run for real in ``bash`` with a temp HOME; ``ps``,
``pgrep``, ``launchctl`` and the health probe are shell stubs, so nothing touches launchd or
a running daemon.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
DAEMON_LIB = REPO / "scripts" / "daemon-lib.sh"

KEPT = ["active", "previous", "active.prev", "2.6.0.app-prev", "current"]
OLD = ["2.5.1", "2.5.1.prev", "2.6.0", "2.6.0.prev"]


def _run(script: str, home: Path) -> subprocess.CompletedProcess:
    prelude = f"""
export HOME="{home}"
export PATH="{Path(sys.executable).parent}:$PATH"
PROJECT_ROOT="{home}/repo"; DESKTOP_DIR="{home}/desktop"; LOG_DIR="{home}/logs"
_log() {{ :; }}; _ok() {{ :; }}; _warn() {{ echo "WARN $*"; }}; _err() {{ :; }}
source "{DAEMON_LIB}"
_daemon_health_line() {{ echo "healthy ${{FAKE_BOOT:-BOOT1}}"; }}
ps() {{ echo "$FAKE_CMD"; }}
pgrep() {{ case "$3" in *"${{FAKE_BUSY:-@none@}}"*) return 0 ;; esac; return "${{FAKE_PGREP_RC:-1}}"; }}
"""
    r = subprocess.run(["bash", "-c", prelude + script], capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    return r


@pytest.fixture
def home(tmp_path):
    rt = tmp_path / ".swarm-ai" / "runtime"
    for d in KEPT + OLD:
        if d == "current":
            (rt / d).write_text("2.6.0")
        else:
            (rt / d).mkdir(parents=True)
            (rt / d / "SwarmAI-Agent").write_text("#!/bin/sh\n")
    (tmp_path / ".swarm-ai" / "backend.json").write_text(
        json.dumps({"pid": 4242, "port": 18321, "boot_id": "BOOT1"}))
    return tmp_path


def _left(home: Path) -> set[str]:
    return {p.name for p in (home / ".swarm-ai" / "runtime").iterdir()}


def _active_cmd(home: Path) -> str:
    return f'FAKE_CMD="{home}/.swarm-ai/runtime/active/SwarmAI-Agent --daemon"; '


def test_daemon_from_active_drops_the_old_version_dirs_only(home):
    _run(_active_cmd(home) + "_runtime_drop_pre_slot_dirs", home)
    assert _left(home) == set(KEPT)


def test_daemon_still_from_current_version_dir_drops_nothing(home):
    _run(f'FAKE_CMD="{home}/.swarm-ai/runtime/2.6.0/SwarmAI-Agent"; _runtime_drop_pre_slot_dirs',
         home)
    assert _left(home) == set(KEPT + OLD)


def test_a_backend_json_of_another_process_drops_nothing(home):
    # /health answers a boot that is not backend.json's: its pid is not the daemon's
    _run(_active_cmd(home) + "FAKE_BOOT=BOOT2; _runtime_drop_pre_slot_dirs", home)
    assert _left(home) == set(KEPT + OLD)


def test_no_backend_json_drops_nothing(home):
    (home / ".swarm-ai" / "backend.json").unlink()
    _run(_active_cmd(home) + "_runtime_drop_pre_slot_dirs", home)
    assert _left(home) == set(KEPT + OLD)


def test_a_dir_a_process_still_runs_from_is_kept(home):
    r = _run(_active_cmd(home) + 'FAKE_BUSY="runtime/2.5.1/"; _runtime_drop_pre_slot_dirs', home)
    assert _left(home) == set(KEPT) | {"2.5.1"}
    assert "Kept" in r.stdout


def test_a_failing_pgrep_keeps_every_dir(home):
    _run(_active_cmd(home) + "FAKE_PGREP_RC=2; _runtime_drop_pre_slot_dirs", home)
    assert _left(home) == set(KEPT + OLD)


_RESTART_STUBS = """
launchctl() { if [ "$1" = print ]; then echo "spawn type = daemon (3)"; fi; return 0; }
plutil() { echo Standard; }
mkdir -p "$HOME/Library/LaunchAgents"; touch "$HOME/Library/LaunchAgents/com.swarmai.backend.plist"
_DAEMON_PLIST_CHANGED=0
"""


@pytest.mark.parametrize("healthy", [True, False])
def test_restart_after_deploy_drops_them_only_after_a_good_restart(home, healthy):
    script = (_RESTART_STUBS + _active_cmd(home)
              + f"_daemon_wait_healthy() {{ return {0 if healthy else 1}; }}\n"
              + '_daemon_restart_after_deploy 30; echo "RC=$?"')
    r = _run(script, home)
    assert ("RC=0" in r.stdout) is healthy
    assert _left(home) == (set(KEPT) if healthy else set(KEPT + OLD))


def test_the_dir_a_previous_pointer_file_names_is_kept(home):
    # the layout before the slots: `previous` is a FILE naming the rollback version dir
    rt = home / ".swarm-ai" / "runtime"
    import shutil
    shutil.rmtree(rt / "previous")
    (rt / "previous").write_text("2.5.1\n")
    _run(_active_cmd(home) + "_runtime_drop_pre_slot_dirs", home)
    assert _left(home) == (set(KEPT) | {"2.5.1"})
