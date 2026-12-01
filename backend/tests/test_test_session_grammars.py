"""The test session puts code intel's tree-sitter grammars on disk before any test runs
(tests/_grammar_setup.py, called by tests/conftest.py pytest_sessionstart).

Questions: does the session run the bundle script, as its own process with the session's
interpreter and a deadline, in backend/; does a failure or a timeout only warn; does one run
at a time hold the checkout's lock; does an xdist worker leave it to the controller; and is
the conftest hook the one caller on the test path (run_bvt.sh no longer runs its own)?
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import _grammar_setup as gs

REPO = Path(__file__).resolve().parents[2]


def _ok(*_a, **_k) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], 0, "tree-sitter grammars in x: python\n", "")


def test_the_session_runs_the_bundle_script_with_its_own_interpreter(tmp_path):
    seen = []
    out = gs.ensure_grammars(tmp_path, python="/venv/bin/python",
                             run=lambda argv, **kw: seen.append((argv, kw)) or _ok())
    assert out is None
    (argv, kw), = seen
    assert argv == ["/venv/bin/python", "scripts/bundle_tree_sitter_grammars.py",
                    "generated/tree_sitter_grammars", "--deadline", str(gs.DEADLINE_S)]
    assert kw["cwd"] == str(tmp_path) and kw["timeout"] > gs.DEADLINE_S
    assert gs.ensure_grammars(tmp_path, run=lambda argv, **kw: seen.append(argv) or _ok()) is None
    assert seen[-1][0] == sys.executable                 # default: this session's python


@pytest.mark.parametrize("outcome", ["exit", "timeout", "oserror"])
def test_a_failed_bundle_only_warns(tmp_path, outcome):
    def run(argv, **kw):
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        if outcome == "oserror":
            raise OSError("no such file")
        return subprocess.CompletedProcess(argv, 1, "", "download failed\nSystemExit: offline\n")
    out = gs.ensure_grammars(tmp_path, run=run)
    assert out and out.startswith("tree-sitter grammars not bundled") and "regex path" in out
    if outcome == "exit":
        assert "exit 1" in out and "offline" in out


def test_one_bundle_at_a_time_holds_the_checkouts_lock(tmp_path):
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    held = []

    def run(argv, **kw):
        with open(tmp_path / gs.LOCK, "a") as other:
            try:
                flock_exclusive_nb(other)
                held.append(False)
                flock_unlock(other)
            except (BlockingIOError, OSError):
                held.append(True)
        return _ok()
    assert gs.ensure_grammars(tmp_path, run=run) is None
    assert held == [True]
    with open(tmp_path / gs.LOCK, "a") as after:          # released afterwards
        flock_exclusive_nb(after)
        flock_unlock(after)


def test_an_xdist_worker_leaves_it_to_the_controller():
    assert gs.should_bundle(SimpleNamespace()) is True
    assert gs.should_bundle(SimpleNamespace(workerinput={"workerid": "gw0"})) is False


def test_the_lock_and_the_output_are_ignored_by_git():
    for rel in (gs.LOCK, gs.BUNDLE[1] + "/x.so"):
        r = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", f"backend/{rel}"])
        assert r.returncode == 0, rel


def test_the_conftest_hook_is_the_one_caller_on_the_test_path():
    conftest = (REPO / "backend" / "tests" / "conftest.py").read_text()
    hook = conftest[conftest.index("def pytest_sessionstart("):]
    hook = hook[:hook.index("\ndef ", 1)]
    assert "_grammar_setup.should_bundle(session.config)" in hook
    assert "_grammar_setup.ensure_grammars()" in hook
    assert "bundle_tree_sitter_grammars" not in (REPO / "scripts" / "run_bvt.sh").read_text()


@pytest.mark.skipif(os.name == "nt", reason="the script's deadline is SIGALRM")
def test_the_real_script_in_a_checkout_that_has_its_grammars_is_a_quick_no_op(tmp_path):
    """This session ran it already (conftest): the folder is complete for the installed
    version unless this machine was offline, so a second run changes nothing."""
    stamp = gs.BACKEND / gs.BUNDLE[1] / ".tree-sitter-language-pack-version"
    if not stamp.is_file():
        pytest.skip("this session could not bundle the grammars (offline): nothing to re-run")
    before = stamp.stat().st_mtime_ns
    assert gs.ensure_grammars(deadline=30) is None
    assert stamp.stat().st_mtime_ns == before
