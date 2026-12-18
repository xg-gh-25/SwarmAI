"""scripts/precommit_uv_lock.sh: a commit that changes backend/pyproject.toml must keep
backend/uv.lock in step (design 2026-10-31-swarm-out-agent-owns-its-runs §2.9). CI,
release builds and Hives install with ``uv sync --locked``, which refuses a stale lock.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# The uv on PATH, else the one the backend's dev environment installs beside this python
# (pyproject.toml lists uv in both dev lists): a shell whose PATH has no uv (a Hive agent's)
# still runs these tests against a real uv.
UV = shutil.which("uv") or shutil.which("uv", path=str(Path(sys.executable).parent))
PYPROJECT = '[project]\nname = "demo"\nversion = "{v}"\nrequires-python = ">=3.11"\ndependencies = []\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True, timeout=30)


def _uv() -> str:
    if UV is None:
        pytest.fail("uv is neither on PATH nor beside this python: run `uv sync --extra dev` in backend/")
    return UV


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    (repo / "scripts").mkdir(parents=True)
    (repo / "backend").mkdir()
    shutil.copy(ROOT / "scripts" / "precommit_uv_lock.sh", repo / "scripts")
    (repo / "backend" / "pyproject.toml").write_text(PYPROJECT.format(v="0.1.0"))
    subprocess.run([_uv(), "lock", "-q"], cwd=repo / "backend", check=True, timeout=60)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, timeout=30)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def _check(repo: Path) -> subprocess.CompletedProcess:
    # the hook looks uv up with `command -v`: the same uv these tests locked with comes first
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(_uv()).parent), os.environ.get("PATH", "")])}
    return subprocess.run(["bash", "scripts/precommit_uv_lock.sh"], cwd=repo, env=env,
                          capture_output=True, text=True, timeout=90)


def test_a_pyproject_change_without_its_lock_is_stopped(tmp_path):
    repo = _repo(tmp_path)
    (repo / "backend" / "pyproject.toml").write_text(PYPROJECT.format(v="0.2.0"))
    _git(repo, "add", "backend/pyproject.toml")
    got = _check(repo)
    assert got.returncode == 1 and "uv lock" in got.stderr


def test_the_same_change_with_its_lock_passes(tmp_path):
    repo = _repo(tmp_path)
    (repo / "backend" / "pyproject.toml").write_text(PYPROJECT.format(v="0.2.0"))
    subprocess.run([_uv(), "lock", "-q"], cwd=repo / "backend", check=True, timeout=60)
    _git(repo, "add", "-A")
    assert _check(repo).returncode == 0


def test_a_commit_that_does_not_touch_pyproject_is_not_checked(tmp_path):
    repo = _repo(tmp_path)
    (repo / "backend" / "pyproject.toml").write_text(PYPROJECT.format(v="0.2.0"))   # changed, not staged
    (repo / "notes.md").write_text("x")
    _git(repo, "add", "notes.md")
    assert _check(repo).returncode == 0


def test_without_uv_the_hook_says_so_and_lets_the_commit_through(tmp_path):
    """The hook's designed branch for a shell without uv: exit 0 and a warning on stderr
    (scripts/precommit_uv_lock.sh header), even with pyproject.toml staged."""
    repo = _repo(tmp_path)
    (repo / "backend" / "pyproject.toml").write_text(PYPROJECT.format(v="0.2.0"))
    _git(repo, "add", "backend/pyproject.toml")
    bin_dir = tmp_path / "bin"     # bash and git only, linked, so no uv beside them
    bin_dir.mkdir()
    (bin_dir / "bash").symlink_to(shutil.which("bash"))
    # git itself, from its exec path: the `git` first on an agent's PATH is SwarmAI's exec shim
    # (core/exec_shims), which looks the real git up on PATH and finds none on this one
    git_exec = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True,
                              timeout=30).stdout.strip()
    (bin_dir / "git").symlink_to(Path(git_exec) / "git")
    got = subprocess.run([str(bin_dir / "bash"), "scripts/precommit_uv_lock.sh"], cwd=repo,
                         env={**os.environ, "PATH": str(bin_dir)}, capture_output=True, text=True, timeout=90)
    assert got.returncode == 0 and "uv is not installed" in got.stderr
