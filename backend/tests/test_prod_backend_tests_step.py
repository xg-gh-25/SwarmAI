"""`./prod.sh release` and `./prod.sh preflight` see a failing backend test.

Both piped pytest into `tail`, whose success hid pytest's failure, so a release went on
with red tests and said "Backend tests passed".

Questions answered (the function is run from prod.sh with a stand-in `bash`):
- a failing suite fails the step, and its last lines are still shown;
- a passing suite passes it;
- release and preflight both run this one step, and pipe no pytest themselves.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

PROD_SH = (Path(__file__).parents[2] / "prod.sh").read_text(encoding="utf-8")


def _body(name: str) -> str:
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", PROD_SH, re.M | re.S)
    assert found, name
    return found.group(0)


@pytest.mark.parametrize("code", [0, 1, 2])
def test_the_step_ends_as_the_suite_did(code: int) -> None:
    script = (f"bash() {{ echo 'the summary line'; return {code}; }}\nPROJECT_ROOT=.\n{_body('_backend_tests')}"
              "if _backend_tests; then echo PASSED; else echo FAILED; fi")
    out = subprocess.run(["bash", "-ec", script], capture_output=True, text=True, timeout=30)
    assert out.stdout.split("\n")[:2] == ["the summary line", "PASSED" if code == 0 else "FAILED"], out


@pytest.mark.parametrize("command", ["cmd_release", "cmd_preflight"])
def test_release_and_preflight_use_the_step(command: str) -> None:
    body = _body(command)
    assert "if _backend_tests; then" in body
    assert "pytest" not in body


WALKS = {
    "all passed": ('{"results": [{"result": "pass"}]}', 0, 0),
    "one never ran, and the replay said 0": ('{"results": [{"result": "pass"}, {"result": "not_run", "feature": "f",'
                                             ' "walk": "w", "project": "p"}]}', 0, 2),
    "a failed one": ('{"results": [{"result": "fail", "feature": "f", "walk": "w", "project": "p"}]}', 0, 1),
    "one on its second try": ('{"results": [{"result": "pass"}, {"result": "flaky"}]}', 3, 3),
    "nothing to replay": ('{"listed": "newer schema", "results": []}', 0, 2),
    "no answer": ("", 1, 2),
}


@pytest.mark.parametrize("answer, code, want", WALKS.values(), ids=WALKS)
def test_the_walks_step_never_calls_a_walk_that_did_not_run_a_pass(tmp_path, answer, code, want) -> None:
    runner = tmp_path / "runner"
    runner.write_text(f"#!/bin/sh\nprintf '%s' '{answer}'\nexit {code}\n")
    runner.chmod(0o755)
    script = (f"_log() {{ :; }}; _ok() {{ echo OK; }}; _warn() {{ echo WARN; }}; _err() {{ echo ERR; }}\n"
              f"PROJECT_ROOT={tmp_path}; BACKEND_DIR={tmp_path}\n{_body('cmd_walks')}\n{_body('_walks_gate')}"
              "rc=0; cmd_walks || rc=$?; echo code=$rc; rc=0; _walks_gate </dev/null || rc=$?; echo gate=$rc")
    out = subprocess.run(["bash", "-ec", script], capture_output=True, text=True, timeout=60,
                         env={"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin", "SWARM_BACKEND_BIN": str(runner), "TMPDIR": str(tmp_path)})
    assert f"code={want}\n" in out.stdout, out
    # nobody says go on: a release stops unless every walk passed
    assert f"gate={0 if want in (0, 3) else 1}" in out.stdout, out
    assert ("OK" in out.stdout) == (want == 0)


@pytest.mark.parametrize("command", ["cmd_release", "cmd_release_hive"])
def test_every_release_goes_through_the_walks(command: str) -> None:
    assert "_walks_gate || _wg_rc=$?" in _body(command)
