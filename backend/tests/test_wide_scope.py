"""The dev-box refusal of a test run wider than one change's tests (tests/conftest.py
``wide_scope_refusal``). Questions: is a run over the file or test count refused with
the way out named, are a scoped run, the BVT and CI allowed, and does nothing in the
repository name a switch for the whole suite?"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from tests.conftest import WIDE_SCOPE_FILES, WIDE_SCOPE_TESTS, _bvt_files, wide_scope_refusal


def _items(files: int, per_file: int = 1):
    return [SimpleNamespace(nodeid=f"tests/test_f{f}.py::test_{t}")
            for f in range(files) for t in range(per_file)]


def test_a_wide_run_is_refused_and_says_how_to_scope_it():
    for items in (_items(WIDE_SCOPE_FILES + 1), _items(2, WIDE_SCOPE_TESTS // 2 + 1)):
        why = wide_scope_refusal(items, environ={})
        assert why and "swarm_select_tests.py" in why and "run_bvt.sh" in why


def test_a_scoped_run_is_allowed():
    assert wide_scope_refusal(_items(WIDE_SCOPE_FILES, WIDE_SCOPE_TESTS // WIDE_SCOPE_FILES), environ={}) is None


def test_ci_and_the_bvt_pass_and_no_switch_opens_the_whole_suite():
    wide = _items(WIDE_SCOPE_FILES + 10)
    assert wide_scope_refusal(wide, environ={"CI": "true"}) is None
    assert wide_scope_refusal(wide, environ={"SWARMAI_SUITE": "1"}) is not None
    bvt = [SimpleNamespace(nodeid=f"{f}::test_x") for f in sorted(_bvt_files())]
    assert len(bvt) > WIDE_SCOPE_FILES and wide_scope_refusal(bvt, environ={}) is None
    assert wide_scope_refusal([*bvt, *_items(1)], environ={}) is not None


def test_make_test_is_the_bvt():
    out = subprocess.run(["make", "-n", "test"], cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and "run_bvt.sh" in out.stdout, out
