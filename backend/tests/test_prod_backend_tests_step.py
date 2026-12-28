"""`./prod.sh release` and `./prod.sh preflight` see a failing backend test.

Both piped pytest into `tail`, whose success hid pytest's failure, so a release went on
with red tests and said "Backend tests passed".

Questions answered (the function is run from prod.sh with a stand-in `python`):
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
    script = (f"python() {{ echo 'the summary line'; return {code}; }}\n{_body('_backend_tests')}"
              "if _backend_tests; then echo PASSED; else echo FAILED; fi")
    out = subprocess.run(["bash", "-ec", script], capture_output=True, text=True, timeout=30)
    assert out.stdout.split("\n")[:2] == ["the summary line", "PASSED" if code == 0 else "FAILED"], out


@pytest.mark.parametrize("command", ["cmd_release", "cmd_preflight"])
def test_release_and_preflight_use_the_step(command: str) -> None:
    body = _body(command)
    assert "if _backend_tests; then" in body
    assert "pytest" not in body
