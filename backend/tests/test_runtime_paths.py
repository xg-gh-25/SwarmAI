"""One rule for where the deployed backend lives (design
2026-10-24-swarmai-usable-by-anyone §3.1; the fixed path: 2026-11-30-macos-backend-identity
D1): runtime/active/ when it holds the executable, else runtime/<current>/ when that does,
else the legacy daemon/ — in Python (utils/runtime_paths) and in the launchd wrapper
(desktop/resources/daemon/swarmai_backend.sh) alike; daemon-lib.sh deploys into
runtime/active/ and writes `current`; the app copies the wrapper before it switches. In
each dir the executable is SwarmAI-Agent, or python-backend in a copy from a build before
the rename: every reader accepts both.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from utils import runtime_paths as rp

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "desktop" / "resources" / "daemon" / "swarmai_backend.sh"


def _home(tmp_path, monkeypatch):
    data = tmp_path / ".swarm-ai"
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    return data


def test_current_runtime_wins_and_legacy_is_the_fallback(tmp_path, monkeypatch):
    data = _home(tmp_path, monkeypatch)
    assert rp.current_backend_dir() == data / "daemon"
    (data / "runtime" / "2.4.0").mkdir(parents=True)
    (data / "runtime" / "current").write_text("2.4.0\n")
    assert rp.current_backend_dir() == data / "daemon"         # no executable yet
    (data / "runtime" / "2.4.0" / "python-backend").write_text("x")      # a build before the rename
    assert rp.current_backend_dir() == data / "runtime" / "2.4.0"
    (data / "runtime" / "current").write_text("../evil")
    assert rp.current_version() is None and rp.current_backend_dir() == data / "daemon"


def _wrapper_choice(home: Path, wrapper: Path = WRAPPER) -> str:
    """The executable the launchd wrapper would start, under its own `set -euo pipefail`."""
    text = wrapper.read_text()
    start = text.index('_swarm_backend_exe() {')
    end = text.index('LOG_DIR="${HOME}/.swarm-ai/logs"')
    snippet = "set -euo pipefail\n" + text[start:end] + 'echo "$DAEMON_BINARY"\n'
    return subprocess.run(["bash", "-c", snippet], env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                          capture_output=True, text=True, check=True).stdout.strip()


def test_wrapper_runs_the_current_runtime(tmp_path):
    legacy = f"{tmp_path}/.swarm-ai/daemon/SwarmAI-Agent"
    assert _wrapper_choice(tmp_path) == legacy
    rt = tmp_path / ".swarm-ai" / "runtime"
    exe = _exe(rt / "2.4.0")
    (rt / "current").write_text("2.4.0")
    assert _wrapper_choice(tmp_path) == str(exe)
    (rt / "current").write_text("../x")
    assert _wrapper_choice(tmp_path) == legacy


def _exe(d: Path, text: str = "#!/bin/sh\n", name: str = "SwarmAI-Agent") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    exe = d / name
    exe.write_text(text)
    exe.chmod(0o755)
    return exe


def test_active_runtime_wins(tmp_path, monkeypatch):
    data = _home(tmp_path, monkeypatch)
    rt = data / "runtime"
    _exe(rt / "2.4.0")
    (rt / "current").write_text("2.4.0\n")
    assert rp.current_backend_dir() == rt / "2.4.0"          # before the fixed path
    (rt / "active").mkdir()
    assert rp.current_backend_dir() == rt / "2.4.0"          # no executable in active/ yet
    _exe(rt / "active")
    assert rp.current_backend_dir() == rt / "active"
    (rt / "current").write_text("../evil")                   # active/ does not need the pointer
    assert rp.current_backend_dir() == rt / "active"


@pytest.mark.skipif(sys.platform == "win32", reason="bash wrapper")
def test_wrapper_runs_the_active_runtime_first(tmp_path):
    rt = tmp_path / ".swarm-ai" / "runtime"
    old = _exe(rt / "2.4.0")
    (rt / "current").write_text("2.4.0")
    assert _wrapper_choice(tmp_path) == str(old)             # an install not yet moved
    active = _exe(rt / "active")
    assert _wrapper_choice(tmp_path) == str(active)
    (rt / "current").write_text("../x")
    assert _wrapper_choice(tmp_path) == str(active)
    active.chmod(0o644)                                      # not executable: next in line
    assert _wrapper_choice(tmp_path) == f"{tmp_path}/.swarm-ai/daemon/SwarmAI-Agent"


@pytest.mark.skipif(sys.platform == "win32", reason="bash wrapper")
def test_slot_names_are_never_a_current_version(tmp_path, monkeypatch):
    """`current` naming a slot (active, previous, ...) is refused by every reader, as by
    runtime_deploy.rs: the Python lookup and the wrapper fall through to the legacy dir."""
    data = _home(tmp_path, monkeypatch)
    rt = data / "runtime"
    _exe(rt / "previous")                                    # the rollback copy
    for name in ("previous", "active", "current", "failed"):
        (rt / "current").write_text(name)
        assert rp.current_version() is None, name
        assert rp.current_backend_dir() == data / "daemon", name
        assert _wrapper_choice(tmp_path) == f"{data}/daemon/SwarmAI-Agent", name


DAEMON_LIB = ROOT / "scripts" / "daemon-lib.sh"


def _dev_deploy(home: Path, binary: str) -> None:
    """Run daemon-lib.sh's _deploy_daemon_binary with a temp HOME and a fake bundle."""
    bundle = home / "desktop" / "src-tauri" / "binaries" / "python-backend-aarch64-apple-darwin"
    _exe(bundle, binary)
    (bundle / "_internal").mkdir(exist_ok=True)
    res = home / "desktop" / "resources"
    (res / "daemon").mkdir(parents=True, exist_ok=True)
    (res / "default-agent.json").write_text("{}")
    (res / "daemon" / "swarmai_backend.sh").write_text(WRAPPER.read_text())
    conf = home / "repo" / "desktop" / "src-tauri"
    conf.mkdir(parents=True, exist_ok=True)
    (conf / "tauri.conf.json").write_text('{"version": "2.7.0"}')
    script = f"""
export HOME="{home}"
export PATH="{Path(sys.executable).parent}:$PATH"
PROJECT_ROOT="{home}/repo"; DESKTOP_DIR="{home}/desktop"; LOG_DIR="{home}/logs"
_log() {{ :; }}; _ok() {{ :; }}; _warn() {{ :; }}; _err() {{ echo "ERR $*" >&2; }}
source "{DAEMON_LIB}"
_deploy_daemon_binary
"""
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="bash + rsync")
def test_dev_deploy_lands_in_active(tmp_path):
    rt = tmp_path / ".swarm-ai" / "runtime"
    # an install from before the fixed path: runtime/2.6.0/ with its resources, `current`
    old = _exe(rt / "2.6.0", "the old build", name="python-backend")   # before the rename too
    (old.parent / "resources").mkdir()
    (old.parent / "resources" / "seed.db").write_text("seed")
    (rt / "current").write_text("2.6.0")
    (rt / "previous").write_text("2.5.0")
    _dev_deploy(tmp_path, "new build")
    active = rt / "active"
    assert (active / "SwarmAI-Agent").read_text() == "new build"
    assert not (active / "python-backend").exists()                    # the old name is not copied
    assert (active / "resources" / "seed.db").read_text() == "seed"      # seeded from 2.6.0/
    assert (active / "resources" / "default-agent.json").is_file()
    assert (active / ".version").read_text().split()[0] == "2.7.0"
    assert (rt / "current").read_text() == "2.7.0"
    assert (rt / "previous").read_text() == "2.5.0"                    # the app's, untouched
    # the wrapper the deploy installed starts the dev build at the fixed path
    assert _wrapper_choice(tmp_path) == str(active / "SwarmAI-Agent")
    # a second deploy swaps active/ in place; its own rollback copy is active.prev
    _dev_deploy(tmp_path, "a newer dev build")
    assert (active / "SwarmAI-Agent").read_text() == "a newer dev build"
    assert (rt / "active.prev" / "SwarmAI-Agent").read_text() == "new build"
    assert (active / "resources" / "seed.db").is_file()


def _body(text: str, fn: str) -> str:
    m = re.search(rf"^(?:async )?fn {fn}\(.*?^}}", text, re.M | re.S)
    assert m, f"fn {fn} not found in lib.rs"
    return m.group(0)


def test_app_copies_the_wrapper_before_it_switches():
    """Both macOS paths that switch the runtime (the cold start and the upgrade) copy the
    new wrapper first: the old wrapper starts runtime/<current>/, which the switch into
    runtime/active/ moves away. And the upgrade never swaps under a daemon it cannot see
    exit, whatever the version: every switch replaces the files at the running path."""
    lib = (ROOT / "desktop" / "src-tauri" / "src" / "lib.rs").read_text()
    cold = _body(lib, "auto_install_daemon")
    assert cold.index("install_daemon_wrapper(") < cold.index("deploy_bundled_runtime(")
    assert cold.index("install_daemon_wrapper(") < cold.index("migrate_to_active(")
    up = _body(lib, "sync_daemon_version")
    assert up.index("install_daemon_wrapper(") < up.index("deploy_bundled_runtime(")
    assert "let replaces_running = runtime_deploy::FIXED_PATH || same_version;" in up
    assert "if replaces_running && daemon_pid.is_none()" in up
    assert "if !reaped && replaces_running" in up
    deploy = _body(lib, "deploy_bundled_runtime")
    assert "runtime_deploy::install(&resource_dir, &root, &version, runtime_deploy::FIXED_PATH)" in deploy
    assert "Ok(exe)" in deploy and "dir.join(runtime_deploy::exe_name())" not in deploy


def test_screen_capture_docs_name_the_fixed_path():
    doc = (ROOT / "desktop" / "src-tauri" / "src" / "screen_capture.rs").read_text()
    assert "~/.swarm-ai/runtime/active/SwarmAI-Agent" in doc


# ── the executable's name: SwarmAI-Agent, a copy named python-backend still runs ──────

CHANNELS_WRAPPER = ROOT / "backend" / "channels" / "swarmai_backend.sh"


def test_current_backend_dir_finds_either_name(tmp_path, monkeypatch):
    data = _home(tmp_path, monkeypatch)
    rt = data / "runtime"
    _exe(rt / "active", name="python-backend")               # an install not yet updated
    assert rp.current_backend_dir() == rt / "active"
    (rt / "active" / "python-backend").unlink()
    _exe(rt / "active")
    assert rp.current_backend_dir() == rt / "active"
    (rt / "active" / "SwarmAI-Agent").unlink()
    _exe(rt / "2.7.0", name="SwarmAI-Agent.exe")             # Windows
    (rt / "current").write_text("2.7.0")
    assert rp.current_backend_dir() == rt / "2.7.0"


@pytest.mark.skipif(sys.platform == "win32", reason="bash wrapper")
@pytest.mark.parametrize("wrapper", [WRAPPER, CHANNELS_WRAPPER], ids=["app", "channels"])
def test_wrapper_starts_either_name(tmp_path, wrapper):
    rt = tmp_path / ".swarm-ai" / "runtime"
    legacy_dir = tmp_path / ".swarm-ai" / "daemon"
    old = _exe(legacy_dir, name="python-backend")            # the legacy daemon/ of an old build
    assert _wrapper_choice(tmp_path, wrapper) == str(old)
    new = _exe(legacy_dir)
    assert _wrapper_choice(tmp_path, wrapper) == str(new)    # both there: the new name wins
    if wrapper is CHANNELS_WRAPPER:
        return                                               # it runs daemon/ only
    rolled_back = _exe(rt / "active", name="python-backend")  # a rollback swapped back an old build
    assert _wrapper_choice(tmp_path, wrapper) == str(rolled_back)
    (rt / "active" / "python-backend").unlink()
    old_version = _exe(rt / "2.6.0", name="python-backend")
    (rt / "current").write_text("2.6.0")
    assert _wrapper_choice(tmp_path, wrapper) == str(old_version)
    _exe(rt / "active", name="SwarmAI-Agent").chmod(0o644)   # not executable: next in line
    assert _wrapper_choice(tmp_path, wrapper) == str(old_version)


@pytest.mark.skipif(sys.platform == "win32", reason="bash + rsync")
def test_dev_deploy_over_an_active_holding_python_backend(tmp_path):
    rt = tmp_path / ".swarm-ai" / "runtime"
    _exe(rt / "active", "the old build", name="python-backend")
    (rt / "current").write_text("2.6.0")
    _dev_deploy(tmp_path, "new build")
    assert (rt / "active" / "SwarmAI-Agent").read_text() == "new build"
    assert not (rt / "active" / "python-backend").exists()   # never two executables in one dir
    assert (rt / "active.prev" / "python-backend").read_text() == "the old build"
    assert os.access(rt / "active" / "SwarmAI-Agent", os.X_OK)


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_every_shell_lookup_lists_the_same_names_in_the_same_order():
    """The launchd wrappers and verify_installer.sh run on their own and cannot source
    daemon-lib.sh: each carries the lookup, with the same names in the same order."""
    loop = "for _n in SwarmAI-Agent python-backend; do"
    for script in (WRAPPER, CHANNELS_WRAPPER, DAEMON_LIB, ROOT / "scripts" / "verify_installer.sh"):
        text = script.read_text()
        assert "_swarm_backend_exe() {" in text and loop in text, script
