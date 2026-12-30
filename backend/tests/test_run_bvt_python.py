"""scripts/run_bvt.sh: which python it runs, and how it splits the manifest into pytest runs.

Questions the tests answer, each run for real against stub pythons that print their
arguments: does the script pick the venv's python when backend/.venv exists, and PATH's
python when it does not? Does the default run ask xdist for ``-n auto`` (conftest's safe
worker count then decides, down to serial), with a ``serial:`` manifest file run afterwards
in one process? Does ``--serial`` run every file in one ``-n 0`` run? Does a failing first
part still run the serial part, and the exit report it?
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_bvt.sh"


def _stub(path: Path, says: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # one line per pytest run: who ran, then its arguments; exits $STUB_EXIT_<n> for run n
    path.write_text(f"#!/bin/sh\nn=$(( $(cat \"$STUB_LOG.n\" 2>/dev/null || echo 0) + 1 ))\n"
                    f"echo $n > \"$STUB_LOG.n\"\necho {says} \"$@\" >> \"$STUB_LOG\"\n"
                    f"echo {says}\neval exit \\${{STUB_EXIT_$n:-0}}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _checkout(tmp_path: Path, venv: bool, manifest: str = "test_a.py\n") -> Path:
    root = tmp_path / ("with" if venv else "without")
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "run_bvt.sh")
    tests = root / "backend" / "tests"
    tests.mkdir(parents=True)
    for name in ("test_a.py", "test_b.py", "test_c.py"):
        (tests / name).write_text("")
    (tests / "bvt_manifest.txt").write_text(manifest)
    if venv:
        _stub(root / "backend" / ".venv" / "bin" / "python", "VENV_PYTHON")
    return root


def _call(root: Path, tmp_path: Path, *args: str, **exits: int) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "pathbin"
    _stub(bin_dir / "python", "PATH_PYTHON")
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "STUB_LOG": str(tmp_path / "calls"),
           **{f"STUB_EXIT_{k[-1]}": str(v) for k, v in exits.items()}}
    return subprocess.run(["bash", str(root / "scripts" / "run_bvt.sh"), *args], env=env,
                          capture_output=True, text=True, timeout=30)


def _run(root: Path, tmp_path: Path) -> str:
    r = _call(root, tmp_path)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _runs(tmp_path: Path) -> list[list[str]]:
    """Each pytest run the stub saw, as its argument list."""
    return [line.split() for line in (tmp_path / "calls").read_text().splitlines()]


def _n(run: list[str]) -> str:
    return run[run.index("-n") + 1]


def test_a_checkout_with_a_venv_runs_its_python(tmp_path):
    assert "VENV_PYTHON" in _run(_checkout(tmp_path, venv=True), tmp_path)


def test_a_checkout_without_a_venv_runs_the_python_on_path(tmp_path):
    assert "PATH_PYTHON" in _run(_checkout(tmp_path, venv=False), tmp_path)


MANIFEST = "test_a.py  # a\nserial: test_b.py  # shares a port with test_a in parallel\ntest_c.py\n"


def test_the_default_run_is_parallel_then_the_serial_files_alone(tmp_path):
    root = _checkout(tmp_path, venv=False, manifest=MANIFEST)
    r = _call(root, tmp_path, "--junit-dir", str(tmp_path / "junit"))
    assert r.returncode == 0, r.stderr
    first, second = _runs(tmp_path)
    assert _n(first) == "auto" and "loadfile" in first       # conftest decides the real count
    assert "--max-worker-restart=0" in first                 # a timeout ends the run once
    assert [a for a in first if a.endswith(".py")] == ["tests/test_a.py", "tests/test_c.py"]
    assert f"--junitxml={tmp_path / 'junit'}/bvt.xml" in first
    assert _n(second) == "0" and "--dist" not in second
    assert [a for a in second if a.endswith(".py")] == ["tests/test_b.py"]
    assert f"--junitxml={tmp_path / 'junit'}/serial.xml" in second


def test_serial_runs_every_file_in_one_process(tmp_path):
    root = _checkout(tmp_path, venv=False, manifest=MANIFEST)
    assert _call(root, tmp_path, "--serial").returncode == 0
    (only,) = _runs(tmp_path)
    assert _n(only) == "0" and "--dist" not in only and "--junitxml" not in " ".join(only)
    assert sorted(a for a in only if a.endswith(".py")) == [
        "tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]


def test_a_failing_parallel_part_still_runs_the_serial_part(tmp_path):
    root = _checkout(tmp_path, venv=False, manifest=MANIFEST)
    r = _call(root, tmp_path, exit_1=1)
    assert r.returncode == 1 and len(_runs(tmp_path)) == 2
    (tmp_path / "calls").unlink()
    (tmp_path / "calls.n").unlink()
    assert _call(root, tmp_path, exit_2=5).returncode == 5      # the serial part alone failed


def test_a_ci_file_runs_in_ci_only_and_the_check_says_it_was_left(tmp_path):
    root = _checkout(tmp_path, venv=False, manifest="test_a.py\nci: test_b.py  # slow\n")
    r = _call(root, tmp_path)
    assert r.returncode == 0 and "1 slow files" in r.stdout
    assert [a for a in _runs(tmp_path)[0] if a.endswith(".py")] == ["tests/test_a.py"]
    (tmp_path / "calls").unlink()
    assert _call(root, tmp_path, "--all").returncode == 0
    assert [a for a in _runs(tmp_path)[0] if a.endswith(".py")] == ["tests/test_a.py", "tests/test_b.py"]
    assert "tests/test_b.py" in _call(root, tmp_path, "--list").stdout     # the pre-commit check sees it


def test_list_names_every_file_and_runs_nothing(tmp_path):
    root = _checkout(tmp_path, venv=False, manifest=MANIFEST)
    r = _call(root, tmp_path, "--list")
    assert r.returncode == 0 and r.stdout.split() == [
        "tests/test_a.py", "tests/test_c.py", "tests/test_b.py"]
    assert not (tmp_path / "calls").exists()


def test_a_relative_junit_dir_is_the_callers(tmp_path):
    root = _checkout(tmp_path, venv=False)
    bin_dir = tmp_path / "pathbin"
    _stub(bin_dir / "python", "PATH_PYTHON")
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "STUB_LOG": str(tmp_path / "calls")}
    r = subprocess.run(["bash", "scripts/run_bvt.sh", "--junit-dir", "out"], cwd=root, env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    (only,) = _runs(tmp_path)
    assert f"--junitxml={root / 'out'}/bvt.xml" in only and (root / "out").is_dir()
