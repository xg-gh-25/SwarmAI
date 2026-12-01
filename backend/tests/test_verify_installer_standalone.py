"""scripts/verify_installer.sh runs on its own (release.yml verify job).

The verify job checks out only scripts/verify_installer.sh (a sparse checkout), so the
script must not read anything else from the repository: what it checks comes from the
installer and the runtime it installs. And its backend start (C8) must wait at least as long
as the app itself waits for a cold start (COLD_START_CEILING_SECS in lib.rs), or it fails a
build the app would start.
"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify_installer.sh"
LIB_RS = ROOT / "desktop" / "src-tauri" / "src" / "lib.rs"
WF = ROOT / ".github" / "workflows" / "release.yml"

# Lines that may use $REPO_ROOT because what they read is in the sparse checkout.
# Only the script itself is checked out, so nothing is allowed.
REPO_ROOT_ALLOWED: set[str] = set()


def _code_lines() -> list[str]:
    """Script lines without full-line comments."""
    return [ln for ln in SCRIPT.read_text().splitlines() if not ln.lstrip().startswith("#")]


def _section(check_id: str) -> str:
    """The script text of one check: from its `# Cn:` header to the next `# Cn:` header."""
    text = SCRIPT.read_text()
    m = re.search(rf"^# {check_id}:.*?(?=^# C\d+:)", text, re.M | re.S)
    assert m, f"no {check_id} section in verify_installer.sh"
    return m.group(0)


def test_no_repo_root_reads_beyond_the_allowlist():
    uses = {ln.strip() for ln in _code_lines() if "REPO_ROOT" in ln}
    assert uses <= REPO_ROOT_ALLOWED, f"reads from the repo checkout: {sorted(uses - REPO_ROOT_ALLOWED)}"


def test_no_paths_relative_to_the_script_location():
    # "$0" alone (the --help text is the script's own header) is fine; a directory derived
    # from it points into a checkout the verify job does not have.
    bad = [ln.strip() for ln in _code_lines()
           if re.search(r'dirname\s+"?\$0|BASH_SOURCE', ln)]
    assert not bad, bad


def test_c14_imports_the_helper_from_the_installed_runtime():
    c14 = _section("C14")
    assert "from scripts.skill_python_deps import bundled_imports" in c14
    assert "sys.path.insert" not in c14


def _cold_start_ceiling() -> int:
    m = re.search(r"const COLD_START_CEILING_SECS: u64 = (\d+);", LIB_RS.read_text())
    assert m, "COLD_START_CEILING_SECS not found in lib.rs"
    return int(m.group(1))


def test_c8_waits_at_least_the_app_cold_start_ceiling():
    m = re.search(r"^HEALTH_WAIT_SECS=(\d+)\b", SCRIPT.read_text(), re.M)
    assert m, "verify_installer.sh has no HEALTH_WAIT_SECS"
    assert int(m.group(1)) >= _cold_start_ceiling()
    c8 = _section("C8")
    # the C8 wait loop is bounded by HEALTH_WAIT_SECS, not by a fixed attempt count
    assert re.search(r"\$\(\(\s*SECONDS\s*\+\s*HEALTH_WAIT_SECS\s*\)\)", c8), c8
    assert not re.search(r"for _ in \$\(seq 1 \d+\)", c8), "C8 still waits a fixed number of tries"


def test_verify_job_sparse_checkout_lists_only_the_script():
    verify = yaml.safe_load(WF.read_text())["jobs"]["verify"]
    checkouts = [s for s in verify["steps"] if str(s.get("uses", "")).startswith("actions/checkout")]
    assert len(checkouts) == 1
    paths = set(str(checkouts[0]["with"]["sparse-checkout"]).split())
    assert paths == {"scripts/verify_installer.sh"}
    assert checkouts[0]["with"].get("sparse-checkout-cone-mode") is False


# ── C6 / C7 run the way the app runs the backend on macOS (design 2026-11-30-macos-backend-identity) ──

import os
import subprocess
import sys

import pytest

_PRELUDE = 'result() { echo "$1 $2 $3"; }\n'


def _run_section(check_id: str, env_extra: dict, setup: str = "") -> str:
    env = {"PATH": env_extra.pop("PATH", "/usr/bin:/bin"), "HOME": env_extra.get("TEST_HOME", "/tmp")}
    env.update(env_extra)
    r = subprocess.run(["bash", "-c", _PRELUDE + setup + _section(check_id)], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _codesign(tmp_path, req: str, ident: str = "com.swarmai.backend") -> str:
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    fake = d / "codesign"
    fake.write_text(f"""#!/bin/sh
case "$1" in
  -v) exit 0 ;;
  -dv) echo "Identifier={ident}" >&2 ;;
  -d) cat <<'REQ'
# designated => {req}
REQ
  ;;
esac
""")
    fake.chmod(0o755)
    return f"{d}:/usr/bin:/bin"


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_c6_fails_on_a_bare_cdhash_when_an_identity_was_set(tmp_path):
    base = {"OS": "macos", "BIN": "/x/SwarmAI-Agent"}
    adhoc = _codesign(tmp_path, 'cdhash H"0123"')
    out = _run_section("C6", {**base, "PATH": adhoc, "SWARMAI_SIGNING_IDENTITY": "SwarmAI Release"})
    assert out.startswith("FAIL C6") and "cdhash" in out, out
    # no identity (a fork, a PR build): ad-hoc is what the build does, C6 passes
    assert _run_section("C6", {**base, "PATH": adhoc}).startswith("PASS C6")
    assert _run_section("C6", {**base, "PATH": adhoc, "SWARMAI_SIGNING_IDENTITY": "-"}).startswith("PASS C6")
    signed = _codesign(tmp_path, 'identifier "com.swarmai.backend" and certificate leaf = H"ab"')
    out = _run_section("C6", {**base, "PATH": signed, "SWARMAI_SIGNING_IDENTITY": "SwarmAI Release"})
    assert out.startswith("PASS C6"), out
    wrong = _codesign(tmp_path, 'identifier "python-backend" and certificate leaf = H"ab"', ident="python-backend")
    out = _run_section("C6", {**base, "PATH": wrong, "SWARMAI_SIGNING_IDENTITY": "SwarmAI Release"})
    assert out.startswith("FAIL C6") and "not com.swarmai.backend" in out, out


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_c7_deploys_into_active_on_macos(tmp_path):
    src = tmp_path / "installer" / "python-backend"
    src.mkdir(parents=True)
    (src / "SwarmAI-Agent").write_text("#!/bin/sh\n")
    (tmp_path / "installer" / "seed.db").write_text("seed")
    home = tmp_path / "home"
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    for tool, body in (("ditto", 'mkdir -p "$2" && cp -R "$1/." "$2/"'), ("xattr", ":")):
        (fakes / tool).write_text(f"#!/bin/sh\n{body}\n")
        (fakes / tool).chmod(0o755)
    env = {"OS": "macos", "TEST_HOME": str(home), "VERSION": "2.7.0", "BIN": f"{src}/SwarmAI-Agent",
           "BACKEND_SRC": str(src), "RES": str(tmp_path / "installer"), "EXE_SUFFIX": "",
           "PATH": f"{fakes}:/usr/bin:/bin"}
    out = _run_section("C7", env, setup="")
    assert out.startswith("PASS C7") and "runtime/active" in out, out
    rt = home / ".swarm-ai" / "runtime"
    assert (rt / "active" / "SwarmAI-Agent").is_file()
    assert (rt / "active" / "resources" / "seed.db").is_file()
    assert (rt / "current").read_text() == "2.7.0" and not (rt / "2.7.0").exists()
    # every later check starts the backend from $RT, which C7 set to runtime/active
    for later in ("C8", "C9", "C14", "C15"):
        assert "$RT_ROOT/$VERSION" not in _section(later)
    text = SCRIPT.read_text()
    assert 'RT="$STAGED"; [ "$OS" = macos ] && RT="$RT_ROOT/active"' in text


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
@pytest.mark.parametrize("name,suffix", [("SwarmAI-Agent", ""), ("python-backend", ""),
                                         ("SwarmAI-Agent", ".exe")])
def test_c4_finds_the_backend_under_either_name(tmp_path, name, suffix):
    """C4 takes the installer's executable under its name (SwarmAI-Agent, or python-backend
    in a release from before the rename), and every later check starts that file."""
    res = tmp_path / "Resources"
    (res / "python-backend").mkdir(parents=True)
    (res / "python-backend" / f"{name}{suffix}").write_text("exe")
    text = SCRIPT.read_text()
    helper = text[text.index("_swarm_backend_exe() {"):text.index("\n}\n", text.index("_swarm_backend_exe() {")) + 3]
    c4 = text[text.index('BACKEND_SRC=""'):text.index('host_arch="$(uname -m)"')]
    r = subprocess.run(["bash", "-c", _PRELUDE + helper + c4 + 'echo "BIN=$BIN"\n'],
                       env={"PATH": "/usr/bin:/bin", "RES": str(res), "EXE_SUFFIX": suffix,
                            "BACKEND_OVERRIDE": ""},
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("PASS C4"), r.stdout
    assert f"BIN={res}/python-backend/{name}{suffix}" in r.stdout
    (res / "python-backend" / f"{name}{suffix}").unlink()
    r = subprocess.run(["bash", "-c", _PRELUDE + helper + c4], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "RES": str(res), "EXE_SUFFIX": suffix,
                            "BACKEND_OVERRIDE": ""}, timeout=30)
    assert r.stdout.startswith("FAIL C4") and "SwarmAI-Agent" in r.stdout, r.stdout
    for later in ("C8", "C14", "C15"):
        assert "python-backend$EXE_SUFFIX" not in _section(later)
        assert '"$RT/${BIN##*/}"' in _section(later), later


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_c4_fails_a_backend_dir_override_without_an_executable(tmp_path):
    """--backend-dir (self-test) naming a dir with neither executable fails C4 instead of
    letting C5-C7 skip as if there were nothing to check."""
    text = SCRIPT.read_text()
    helper = text[text.index("_swarm_backend_exe() {"):text.index("\n}\n", text.index("_swarm_backend_exe() {")) + 3]
    c4 = text[text.index('BACKEND_SRC=""'):text.index('host_arch="$(uname -m)"')]
    override = tmp_path / "override"
    override.mkdir()
    (override / "_internal").mkdir()
    env = {"PATH": "/usr/bin:/bin", "RES": "", "EXE_SUFFIX": "", "BACKEND_OVERRIDE": str(override),
           "WORK": str(tmp_path / "work")}
    (tmp_path / "work").mkdir()
    prelude = _PRELUDE + "mark_downloaded() { :; }\n"
    r = subprocess.run(["bash", "-c", prelude + helper + c4 + 'echo "BIN=$BIN"\n'], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.stdout.startswith("FAIL C4") and "SwarmAI-Agent" in r.stdout, r.stdout
    assert "BIN=\n" in r.stdout + "\n"
    (override / "SwarmAI-Agent").write_text("exe")
    import shutil
    shutil.rmtree(tmp_path / "work" / "backend-override")
    r = subprocess.run(["bash", "-c", prelude + helper + c4 + 'echo "BIN=$BIN"\n'], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.stdout.startswith("SKIP C4"), r.stdout
    assert f"BIN={tmp_path}/work/backend-override/SwarmAI-Agent" in r.stdout
