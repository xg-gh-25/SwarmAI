"""The installer carries the backend (design 2026-10-24-swarmai-usable-by-anyone §3.1, G2).

What is tested:
- write_install_manifest.py lists every staged backend file plus the desktop/resources
  files the bundle config maps, with sha256, paths relative to Tauri's resource dir, in exactly the
  format scripts/verify_installer.sh C3 checks (``sha256sum -c`` / ``shasum -a 256 -c``
  from Resources, whichever it picks on the machine);
  it refuses a stage without the backend executable;
- every build path bundles the staged backend: tauri.bundle.conf.json maps it to
  python-backend/ and the manifest to install-manifest.json, signs on macOS with ad-hoc
  as the config default (signingIdentity "-", the S1 finding C13; tauri-build.sh replaces
  it with a real identity when desktop/scripts/macos-signing.sh finds one), and tauri-build.sh passes that config in
  both branches; release.yml's macOS job builds through tauri-build.sh; prod.sh no
  longer injects the backend after the build;
- build-backend.sh stages to src-tauri/bundle-backend and writes the manifest; the stage
  dir is gitignored.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"


def _run_manifest(stage, resources, target="aarch64-apple-darwin"):
    return subprocess.run([sys.executable, str(DESKTOP / "scripts" / "write_install_manifest.py"),
                           str(stage), str(resources), "9.9.9", target],
                          capture_output=True, text=True, timeout=60)


def test_manifest_matches_what_verify_installer_checks(tmp_path):
    stage, res = tmp_path / "stage", tmp_path / "resources"
    (stage / "python-backend" / "_internal" / "lib").mkdir(parents=True)
    (stage / "python-backend" / "SwarmAI-Agent").write_bytes(b"\x7fELF exe")
    (stage / "python-backend" / "_internal" / "lib" / "a.so").write_bytes(b"lib")
    (res / "daemon").mkdir(parents=True)
    (res / "seed.db").write_bytes(b"seed")
    (res / "daemon" / "swarmai_backend.sh").write_text("#!/bin/sh\n")
    (res / ".DS_Store").write_bytes(b"x")
    (res / "user-mcp-servers.json").write_text("{}")  # gitignored local file: not bundled
    tauri = tmp_path / "src-tauri"
    tauri.mkdir()
    (tauri / "tauri.conf.json").write_text(json.dumps({"bundle": {"resources": {
        "../resources/daemon/swarmai_backend.sh": "daemon/swarmai_backend.sh"}}}))
    (tauri / "tauri.bundle.conf.json").write_text(json.dumps({"bundle": {"resources": {
        "../resources/seed.db": "seed.db", "bundle-backend/python-backend": "python-backend/"}}}))
    assert _run_manifest(stage, res).returncode == 0
    m = json.loads((stage / "install-manifest.json").read_text())
    paths = {f["path"] for f in m["files"]}
    assert paths == {"python-backend/SwarmAI-Agent", "python-backend/_internal/lib/a.so",
                     "seed.db", "daemon/swarmai_backend.sh"}
    assert m["executable"] == "python-backend/SwarmAI-Agent" and m["version"] == "9.9.9"
    # lay the files out the way the installer does and check them the way G2 does
    app_res = tmp_path / "installed" / "Resources"
    shutil.copytree(stage / "python-backend", app_res / "python-backend")
    shutil.copytree(res / "daemon", app_res / "daemon")
    shutil.copy(res / "seed.db", app_res / "seed.db")
    lines = "".join(f"{f['sha256']}  {f['path']}\n" for f in m["files"])
    check = _verify_installer_checker()
    if check is None:
        pytest.skip("neither GNU sha256sum nor shasum here, the two checkers verify_installer.sh uses")
    r = subprocess.run(check, input=lines, text=True, cwd=app_res, capture_output=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _verify_installer_checker() -> list[str] | None:
    """The command scripts/verify_installer.sh C3 checks the manifest with on this machine:
    GNU sha256sum (Linux), else shasum (macOS, whose own sha256sum has no --quiet)."""
    gnu = shutil.which("sha256sum")
    if gnu and "GNU" in subprocess.run([gnu, "--version"], capture_output=True, text=True).stdout:
        return [gnu, "-c", "--quiet"]
    if shutil.which("shasum"):
        return ["shasum", "-a", "256", "-c", "--quiet"]
    return None


def test_manifest_refuses_a_stage_without_the_backend(tmp_path):
    (tmp_path / "stage" / "python-backend").mkdir(parents=True)
    (tmp_path / "res").mkdir()
    r = _run_manifest(tmp_path / "stage", tmp_path / "res")
    assert r.returncode != 0 and "missing" in (r.stdout + r.stderr)
    # a stage whose executable still has the old name is not a build of this version
    (tmp_path / "stage" / "python-backend" / "python-backend").write_bytes(b"exe")
    r = _run_manifest(tmp_path / "stage", tmp_path / "res")
    assert r.returncode != 0 and "SwarmAI-Agent missing" in (r.stdout + r.stderr)


def test_the_build_names_the_executable_swarmai_agent_on_every_platform(tmp_path):
    """The PyInstaller EXE is SwarmAI-Agent (macOS lists a bare executable's privacy grants
    under its file name); the onedir directory keeps the name python-backend; the Windows
    manifest names the .exe."""
    bb = (DESKTOP / "scripts" / "build-backend.sh").read_text()
    exe_block = bb[bb.index("exe = EXE("):bb.index("coll = COLLECT(")]
    coll_block = bb[bb.index("coll = COLLECT("):bb.index("EOF", bb.index("coll = COLLECT("))]
    assert "name='SwarmAI-Agent'," in exe_block and "python-backend" not in exe_block.split("name=")[1].split(",")[0]
    assert "name='python-backend'," in coll_block
    assert 'BACKEND_EXE="SwarmAI-Agent${BINARY_EXT}"' in bb
    for line in ('"$SOURCE_DIR/$BACKEND_EXE"', 'chmod +x "$OUTPUT_BINARY_DIR/$BACKEND_EXE"',
                 'OUTPUT_EXECUTABLE="$OUTPUT_BINARY_DIR/$BACKEND_EXE"'):
        assert line in bb, line
    stage = tmp_path / "stage"
    (stage / "python-backend").mkdir(parents=True)
    (stage / "python-backend" / "SwarmAI-Agent.exe").write_bytes(b"MZ")
    (tmp_path / "res").mkdir()
    assert _run_manifest(stage, tmp_path / "res", target="x86_64-pc-windows-msvc").returncode == 0
    m = json.loads((stage / "install-manifest.json").read_text())
    assert m["executable"] == "python-backend/SwarmAI-Agent.exe"


def test_every_build_path_bundles_the_staged_backend():
    conf = json.loads((DESKTOP / "src-tauri" / "tauri.bundle.conf.json").read_text())
    res = conf["bundle"]["resources"]
    assert res["bundle-backend/python-backend"] == "python-backend/"
    assert res["bundle-backend/install-manifest.json"] == "install-manifest.json"
    base = json.loads((DESKTOP / "src-tauri" / "tauri.conf.json").read_text())["bundle"]["resources"]
    assert all(res.get(k) == v for k, v in base.items())      # the overlay keeps the base map
    assert conf["bundle"]["macOS"]["signingIdentity"] == "-"
    tb = (DESKTOP / "scripts" / "tauri-build.sh").read_text()
    builds = [l for l in tb.splitlines() if "npm run tauri build" in l]
    assert len(builds) == 2 and all("--config src-tauri/tauri.bundle.conf.json" in l for l in builds)
    rel = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "npm run tauri build" not in rel and "scripts/tauri-build.sh" in rel
    prod = (ROOT / "prod.sh").read_text()
    assert "rsync -a --delete \"$backend_src/\"" not in prod
    bb = (DESKTOP / "scripts" / "build-backend.sh").read_text()
    assert "bundle-backend" in bb and "write_install_manifest.py" in bb
    ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q",
                              "desktop/src-tauri/bundle-backend/x"])
    assert ignored.returncode == 0
