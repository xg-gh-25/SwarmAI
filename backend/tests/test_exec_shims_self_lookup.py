"""The exec shims (core/exec_shims) look up the real command on PATH, past their own
directory. A link to a shim in another directory on PATH (a test or a script that links
``which git`` into a PATH of its own, as tests/test_precommit_uv_lock.py does) is the shim
again: taking it made the shim exec itself forever, a call that never returned and was
left running after its caller timed out."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from core import exec_shims


@pytest.fixture
def shims(tmp_path, monkeypatch):
    monkeypatch.setattr(exec_shims, "shim_root", lambda: tmp_path / "exec-shims")
    exec_shims.install()
    return exec_shims.bin_dir()


def _real_git_dir() -> Path:
    """The directory of git itself (its exec path), never a shim's."""
    out = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True, timeout=30)
    return Path(out.stdout.strip())


def _links(tmp_path: Path, shim_dir: Path) -> Path:
    d = tmp_path / "linked"
    d.mkdir()
    for name in ("git", "rm"):
        (d / name).symlink_to(shim_dir / name)
    return d


@pytest.mark.parametrize("name", ["git", "rm"])
def test_a_link_to_the_shim_is_not_taken_for_the_command(tmp_path, shims, name):
    linked = _links(tmp_path, shims)
    got = subprocess.run([str(linked / name), "--version"], env={**os.environ, "PATH": str(linked)},
                         capture_output=True, text=True, timeout=10)
    assert got.returncode == 127 and f"{name}: command not found" in got.stderr


def test_past_the_link_the_real_command_runs(tmp_path, shims):
    linked = _links(tmp_path, shims)
    got = subprocess.run([str(linked / "git"), "--version"],
                         env={**os.environ, "PATH": os.pathsep.join([str(linked), str(_real_git_dir())])},
                         capture_output=True, text=True, timeout=10)
    assert got.returncode == 0 and got.stdout.startswith("git version")


def test_a_hard_link_to_the_shim_is_skipped_too(tmp_path, shims):
    d = tmp_path / "hard"
    d.mkdir()
    os.link(shims / "git", d / "git")
    got = subprocess.run([str(d / "git"), "--version"], env={**os.environ, "PATH": str(d)},
                         capture_output=True, text=True, timeout=10)
    assert got.returncode == 127


def test_two_installs_on_one_path_do_not_exec_each_other(tmp_path, monkeypatch):
    """Two SwarmAI installs (two app data dirs) whose shim directories are both on PATH: the
    first shim finds the second, which must not find the first again."""
    dirs = []
    for n in ("one", "two"):
        monkeypatch.setattr(exec_shims, "shim_root", lambda n=n: tmp_path / n / "exec-shims")
        exec_shims.install()
        dirs.append(exec_shims.bin_dir())
    env = {k: v for k, v in os.environ.items() if k != "SWARM_SHIM_SEEN"}
    for order in (dirs, dirs[::-1]):
        path = os.pathsep.join([*map(str, order), str(_real_git_dir())])
        got = subprocess.run([str(order[0] / "git"), "--version"], env={**env, "PATH": path},
                             capture_output=True, text=True, timeout=10)
        assert got.returncode == 0 and got.stdout.startswith("git version")
        alone = os.pathsep.join(map(str, order))          # no git past the shims: said, not looped
        got = subprocess.run([str(order[0] / "git"), "--version"], env={**env, "PATH": alone},
                             capture_output=True, text=True, timeout=10)
        assert got.returncode == 127 and "git: command not found" in got.stderr
