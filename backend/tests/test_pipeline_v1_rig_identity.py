"""The pipeline test rig's repos carry their own git identity.

A landing reads the repository's own identity (``git var GIT_AUTHOR_IDENT`` in
core/run_protocol/landing.py) and refuses when git names none, so a rig whose repos had
no identity of their own landed only on a machine with a global one, and its landing
tests failed on a Hive or CI runner without it.

Questions: does every repo the rig creates (``Rig.__init__``, and ``_git``'s init, which
tests use for their own extra repos) hold user.name and user.email in its own config,
and does a rig run land with no global and no system git config at all?
"""
from __future__ import annotations

import subprocess

import pytest

from tests.pipeline_v1_e2e_common import _landed_clean, _main, rig  # noqa: F401  (rig is a fixture)
from tests.pipeline_v1_rig import IDENTITY, _git

pytestmark = pytest.mark.timeout(300)


def _local(repo, key: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "config", "--local", "--get", key],
                          capture_output=True, text=True, timeout=30).stdout.strip()


def test_every_repo_the_rig_creates_has_its_own_identity(rig, tmp_path):
    r = rig()
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q", "-b", "main")
    _git(tmp_path, "init", "-q", "-b", "main", "named")            # a directory init makes
    _git(tmp_path, "init", "-q", "--initial-branch", "main", str(tmp_path / "absolute"))
    for repo in (r.repo, other, tmp_path / "named", tmp_path / "absolute"):
        assert (_local(repo, "user.name"), _local(repo, "user.email")) == IDENTITY, repo


def test_a_rig_landing_needs_no_global_or_system_git_config(rig, monkeypatch):
    # set before the rig copies the environment, so every pipeline command it runs and
    # this process (the hooks) see neither config
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    r = rig("direct")
    assert r.env["GIT_CONFIG_GLOBAL"] == "/dev/null" and r.env["GIT_CONFIG_NOSYSTEM"] == "1"
    base = _main(r)
    r.create()
    _landed_clean(r.drive())
    assert _main(r) != base
    # the landed commit is authored by the repo's own identity, read from its own config
    author = _git(r.repo, "log", "-1", "--format=%an <%ae>", "main")
    assert author == f"{IDENTITY[0]} <{IDENTITY[1]}>", author
