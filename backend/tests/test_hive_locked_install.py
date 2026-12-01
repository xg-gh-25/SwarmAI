"""A Hive installs its backend at exactly the versions backend/uv.lock locks.

Questions:
- does every live install path (the EC2 first boot, the provisioner's update and its
  rollback, the SSH-machine image, the Elastic image, the release smoke) install through
  hive/install-backend.sh, and none of them run a pip install that resolves dependencies
  itself (the newest versions pyproject.toml allows, what every Hive ran before)?
- does install_backend use the package's script, and fall back to an older package's own
  install only when the package has no script?
- does the script install only the locked set (--require-hashes --no-deps -r
  requirements.lock.txt, then the project with --no-deps --no-build-isolation --no-index),
  and refuse a backend without it? Can any pip install it runs fetch a package that is not
  pinned with its hash (the build backend an isolated editable build downloads)?
- is the build backend in the locked set: the build dependency group names pyproject.toml's
  [build-system] requires plus hatchling's editables, and the export pins each with hashes?
- is the exported set uv.lock's: every non-dev package at its locked version, each with
  hashes, no project line, no dev extra; does the release build fail without it, and
  verify_package.sh refuse a package without it?
- does any other file under hive/ install packages itself (only install-backend.sh may)?
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "hive" / "install-backend.sh"

#: a pip install that resolves (or skips) the lock: what no install path may run any more
_PIP_INSTALL = re.compile(r"(\bpip3?(\.\d+)?|-m\s+pip)\s+install\b")


def _logical_lines(text: str) -> list[str]:
    """Shell / Dockerfile lines with backslash continuations joined, comments dropped."""
    joined = re.sub(r"\\\n\s*", " ", text).splitlines()
    return [ln for ln in joined if not ln.lstrip().startswith("#")]


def _first_boot() -> str:
    from hive.user_data import render_user_data
    from tests.test_tree_sitter_bundle_setup import _RENDER
    return render_user_data(**_RENDER)


def _update() -> str:
    from tests.test_tree_sitter_bundle_setup import _update_script
    return _update_script()


def _rollback() -> str:
    from hive.provisioner import _UPDATE_ROLLBACK_SH
    return _UPDATE_ROLLBACK_SH


def _ssh_image() -> str:
    from hive.ssh_image import DOCKERFILE
    return DOCKERFILE


def _file(rel: str):
    return lambda: (REPO / rel).read_text(encoding="utf-8")


# (install path, its text, the line that installs the backend)
_PATHS = [
    ("EC2 first boot", _first_boot, 'install_backend "$INSTALL_DIR" "$SWARM_USER"'),
    ("provisioner update", _update, "install_backend /opt/swarmai swarm ||"),
    ("update rollback", _rollback, "install_backend /opt/swarmai swarm"),
    ("SSH-machine image", _ssh_image,
     "bash /opt/swarmai/hive/install-backend.sh install /opt/swarmai/backend python3.12"),
    ("Elastic image", _file("hive/agentcore/Dockerfile"),
     "bash /opt/swarmai/hive/install-backend.sh install /opt/swarmai/backend python3.12"),
    ("release smoke", _file("hive/smoke_package.sh"),
     'bash "${APP}/hive/install-backend.sh" install "${APP}/backend" "${PY}"'),
]


@pytest.mark.parametrize("name,text,installs", _PATHS, ids=[p[0] for p in _PATHS])
def test_every_install_path_installs_the_locked_set(name, text, installs):
    from hive.user_data import BACKEND_INSTALL_SH
    script = text()
    lines = _logical_lines(script)
    assert any(installs in ln for ln in lines), f"{name} no longer installs through the lock"
    if "install_backend " in installs:
        # the function is defined where it is used (the rollback is part of the update)
        if name != "update rollback":
            assert script.count(BACKEND_INSTALL_SH) == 1, name
    # with install_backend's fallback for an older package taken out, nothing else installs
    rest = _logical_lines(script.replace(BACKEND_INSTALL_SH, ""))
    resolving = [ln for ln in rest if _PIP_INSTALL.search(ln)]
    assert not resolving, f"{name} installs without the lock: {resolving}"


def test_the_prebaked_first_boot_installs_nothing():
    """A prebaked AMI ships its venv; its update installs the lock (the update case above)."""
    from hive.user_data import BACKEND_INSTALL_SH, render_user_data
    from tests.test_tree_sitter_bundle_setup import _RENDER
    script = render_user_data(**_RENDER, prebaked=True).replace(BACKEND_INSTALL_SH, "")
    assert "install_backend " not in script
    assert not [ln for ln in _logical_lines(script) if _PIP_INSTALL.search(ln)]


#: a language package installer (pip, pipx, uv, npm, pnpm, yarn): what only
#: install-backend.sh may run in hive/. An OS package manager (dnf in replay-host.sh, the
#: release smoke and the Elastic image) installs the host's own packages, not the backend's
#: dependency set, and is not this.
_PACKAGE_INSTALL = re.compile(
    r"(\bpip3?(\.\d+)?|\bpipx|-m\s+pip|\buv(\s+pip|\s+tool)?)\s+(install|sync|add)\b"
    r"|\b(npm|pnpm|yarn)\s+(install|i|ci|add)\b")


def test_only_install_backend_installs_packages_in_hive():
    """A file under hive/ that installed packages itself would be an install path the lock
    does not hold (the deprecated setup.sh and update-hive.sh kept such a body below their
    exit 1, and every review of the install paths had to rule them out by hand)."""
    found = []
    for path in sorted((REPO / "hive").rglob("*")):
        rel = path.relative_to(REPO).as_posix()
        if not path.is_file() or path == SCRIPT or "__pycache__" in rel \
                or rel.startswith("hive/seed/"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += [f"{rel}: {ln.strip()}" for ln in _logical_lines(text)
                  if _PACKAGE_INSTALL.search(ln)]
    assert not found, f"only hive/install-backend.sh may install packages: {found}"
    # the pattern does see an install in a script, a Dockerfile and a continued line
    for line in ("sudo -u swarm .venv/bin/pip install -q -e '.[all]'",
                 "RUN python3.12 -m pip install x", "uv sync --locked", "npm ci --quiet",
                 "uv tool install ruff", "uv add x", "pipx install x", "pnpm install", "yarn add x"):
        assert _PACKAGE_INSTALL.search(line), line
    assert not _PACKAGE_INSTALL.search("dnf install -y python3.12-pip nodejs20 npm git")


def test_the_deprecated_install_scripts_are_gone():
    """hive/setup.sh and hive/update-hive.sh are deleted, and no tracked file names them
    (the historical run records under .aidlc/ excepted; this test's own text too)."""
    for rel in ("hive/setup.sh", "hive/update-hive.sh"):
        assert not (REPO / rel).exists(), rel
    if shutil.which("git") is None or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    me = Path(__file__).resolve().relative_to(REPO).as_posix()
    # [pattern, pathspec]: the two paths anywhere, and a bare setup.sh inside hive/
    for pattern, where in ((r"hive/setup\.sh|update-hive\.sh", "."), (r"\bsetup\.sh\b", "hive")):
        r = subprocess.run(["git", "-C", str(REPO), "grep", "-n", "-I", "-E", pattern, "--",
                            where, ":(exclude).aidlc", f":(exclude){me}"],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode in (0, 1), r.stderr
        assert r.returncode == 1, f"still names a deleted script:\n{r.stdout}"


def _fake_tree(tmp_path: Path, with_script: bool) -> tuple[Path, Path]:
    tree = tmp_path / "opt"
    (tree / "backend" / ".venv" / "bin").mkdir(parents=True)
    log = tmp_path / "calls.log"
    pip = tree / "backend" / ".venv" / "bin" / "pip"
    pip.write_text(f'#!/bin/bash\necho "pip $* in $PWD" >> "{log}"\n')
    pip.chmod(0o755)
    (tree / "backend" / ".venv" / "bin" / "python").symlink_to(sys.executable)
    if with_script:
        (tree / "hive").mkdir()
        (tree / "hive" / "install-backend.sh").write_text(f'echo "script $*" >> "{log}"\n')
    return tree, log


@pytest.mark.parametrize("with_script", [True, False])
def test_install_backend_uses_the_packages_script_or_an_older_packages_own_install(tmp_path, with_script):
    from hive.user_data import BACKEND_INSTALL_SH
    tree, log = _fake_tree(tmp_path, with_script)
    # sudo -u <user> <command>: the command itself (the test runs as one user)
    driver = ('set -euo pipefail\nsudo() { shift 2; "$@"; }\n' + BACKEND_INSTALL_SH
              + f'\ninstall_backend "{tree}" swarm\n')
    r = subprocess.run(["bash", "-c", driver], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    calls = log.read_text().splitlines()
    if with_script:
        assert calls == [f"script install {tree}/backend"]
    else:
        assert calls == [f"pip install -q -e . in {tree}/backend"]
        assert "predates hive/install-backend.sh" in r.stdout


def _backend(tmp_path: Path, locked_set: bool) -> tuple[Path, Path, Path]:
    """A backend folder, and a fake python whose venv's python logs each call."""
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
    if locked_set:
        (backend / "requirements.lock.txt").write_text("six==1.17.0 \\\n    --hash=sha256:" + "0" * 64 + "\n")
    log = tmp_path / "python.log"
    logger = (f'#!/bin/bash\nprintf "%s\\n" "$*" >> "{log}"\n'
              'if [ "$1 $2 $3" = "-m venv .venv" ]; then mkdir -p .venv/bin && cp "$0" .venv/bin/python; fi\n')
    fake = tmp_path / "python3.12"
    fake.write_text(logger)
    fake.chmod(0o755)
    return backend, fake, log


def test_install_runs_pip_on_the_locked_set_only(tmp_path):
    backend, fake, log = _backend(tmp_path, locked_set=True)
    r = subprocess.run(["bash", str(SCRIPT), "install", str(backend), str(fake)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    quiet = "-m pip install --quiet --disable-pip-version-check --no-input"
    assert log.read_text().splitlines() == [
        "-m venv .venv",
        f"{quiet} --require-hashes --no-deps -r requirements.lock.txt",
        f"{quiet} --no-deps --no-build-isolation --no-index -e .",
    ]
    # a second install keeps the venv it has
    log.unlink()
    r = subprocess.run(["bash", str(SCRIPT), "install", str(backend), str(fake)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "-m venv .venv" not in log.read_text()


def test_no_install_step_can_fetch_an_unpinned_package(tmp_path):
    """Every pip install the script runs either takes the locked set, each package checked
    against its hash, or cannot reach a package index at all; the project's own editable
    build uses the build backend that set installed (no isolated build environment, which
    pip fills from the index with the newest hatchling)."""
    backend, fake, log = _backend(tmp_path, locked_set=True)
    r = subprocess.run(["bash", str(SCRIPT), "install", str(backend), str(fake)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    installs = [shlex.split(ln) for ln in log.read_text().splitlines()
                if re.match(r"-m pip install\b", ln)]
    assert len(installs) == 2, installs
    for argv in installs:
        locked = "-r" in argv and argv[argv.index("-r") + 1:][:1] == ["requirements.lock.txt"]
        hashed = locked and "--require-hashes" in argv and "--no-deps" in argv
        offline = "--no-index" in argv and "--no-deps" in argv
        assert hashed or offline, f"this install can fetch an unpinned package: {argv}"
        if "-e" in argv:
            assert offline and "--no-build-isolation" in argv, argv
    assert "-r" in installs[0] and "-e" in installs[1], "the build backend comes first"


def _names(specs) -> set[str]:
    return {re.match(r"[A-Za-z0-9._-]+", s).group(0).lower().replace("_", "-") for s in specs}


def test_the_build_backend_is_locked_with_hashes(tmp_path):
    """The build group holds exactly the build requirements: [build-system] requires and
    the editables package hatchling's editable build asks for. The exported set pins each
    with its hashes at uv.lock's version, so the offline project install finds them."""
    pyproject = tomllib.loads((REPO / "backend" / "pyproject.toml").read_text())
    group = pyproject["dependency-groups"]["build"]
    assert _names(group) == _names(pyproject["build-system"]["requires"]) | {"editables"}, group
    pins, lock = _exported(tmp_path)
    for name in _names(group):
        assert name in pins, f"build requirement {name} is not in the locked set"
        assert pins[name] == lock[name]


def test_install_refuses_a_backend_without_the_locked_set(tmp_path):
    backend, fake, log = _backend(tmp_path, locked_set=False)
    r = subprocess.run(["bash", str(SCRIPT), "install", str(backend), str(fake)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1
    assert "no requirements.lock.txt" in r.stderr and "nothing installed" in r.stderr
    assert not log.exists(), "something ran without the locked set"
    assert not (backend / ".venv").exists()


def _uv() -> str:
    found = shutil.which("uv") or str(Path(sys.executable).parent / "uv")
    if not os.access(found, os.X_OK):
        pytest.fail("no uv: the dev extra installs it next to the test's python (pyproject.toml)")
    return found


def _exported(tmp_path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """The export of this repo's backend/uv.lock: (name -> pinned version, every entry
    exact and hashed; name -> uv.lock's version)."""
    backend = tmp_path / "backend"
    backend.mkdir()
    for name in ("pyproject.toml", "uv.lock", "README.md"):
        if (REPO / "backend" / name).exists():
            shutil.copy(REPO / "backend" / name, backend / name)
    r = subprocess.run(["bash", str(SCRIPT), "export", str(backend)], capture_output=True,
                       text=True, timeout=120, env={**os.environ, "UV": _uv()})
    assert r.returncode == 0, r.stderr
    text = (backend / "requirements.lock.txt").read_text()
    lock = {p["name"]: p["version"] for p in tomllib.loads((backend / "uv.lock").read_text())["package"]
            if "version" in p}
    entries = re.split(r"\n(?=[A-Za-z0-9])", "\n".join(
        ln for ln in text.splitlines() if not ln.lstrip().startswith("#")))
    pins = {}
    for entry in filter(str.strip, entries):
        m = re.match(r"([A-Za-z0-9._-]+)==([^\s;\\]+)", entry)
        assert m, f"not an exact pin: {entry[:120]!r}"
        assert "--hash=sha256:" in entry, f"{m.group(1)} has no hash"
        pins[m.group(1).lower()] = m.group(2)
    assert pins, text[:500]
    assert not re.search(r"^-e |^\.\s*$", text, re.M), "the project itself is not exported"
    return pins, lock


def test_export_is_the_locked_set_of_uv_lock(tmp_path):
    pins, lock = _exported(tmp_path)
    for name, version in pins.items():
        assert lock.get(name) == version, f"{name}=={version}, uv.lock locks {lock.get(name)}"
    project = tomllib.loads((REPO / "backend" / "pyproject.toml").read_text())["project"]
    # the project's own direct dependencies are all there, at the lock's versions
    for spec in project["dependencies"]:
        name = re.match(r"[A-Za-z0-9._-]+", spec).group(0).lower().replace("_", "-")
        assert name in pins, f"{name} is missing from the locked set"
    assert pins["tree-sitter-language-pack"] == lock["tree-sitter-language-pack"]
    # no dev extra (pytest is only there), no project line (_exported)
    assert "pytest" not in pins and project["name"] not in pins


def test_the_release_build_exports_the_set_and_the_check_refuses_a_package_without_it(tmp_path):
    release = (REPO / "hive" / "release.sh").read_text()
    call = next(ln for ln in _logical_lines(release) if "install-backend.sh\" export" in ln)
    assert call.lstrip().startswith("if !") and '"${STAGING}/backend"' in call
    after = release[release.index(call.strip()):]
    assert re.match(r"[^\n]*\n[^\n]*\n\s*exit 1", after), "a failed export must stop the build"
    from tests.test_hive_package_publish import BASE, _tar, _verify
    r = _verify(str(_tar(tmp_path, [f for f in BASE if f != "backend/requirements.lock.txt"])))
    assert r.returncode == 1 and "requirements.lock.txt" in r.stdout and "MISSING" in r.stdout
