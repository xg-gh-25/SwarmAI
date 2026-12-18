"""`./prod.sh build` deploys only the daemon: it says when the installed app is now older.

An app older than its daemon keeps the daemon (desktop/src-tauri/src/runtime_deploy.rs
``newer_installed``) and shows a notice, but its own frontend stays older; installing the
app is a manual step the scripts never take. So the build names both versions.

Questions answered (execution tests of scripts/daemon-lib.sh):
- an installed app older than the deployed daemon is named, with both versions and the
  way to get one version (numeric order: 2.10.0 is newer than 2.9.0);
- the same or a newer installed app, or no installed app, prints nothing;
- the order is the app's own: a prerelease ranks below its release, +build is ignored;
- the version is read from the app's Info.plist;
- cmd_build calls the warning after its deploy.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
DAEMON_LIB = PROJECT_ROOT / "scripts" / "daemon-lib.sh"
PROD_SH = PROJECT_ROOT / "prod.sh"

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>SwarmAI</string>
  <key>CFBundleShortVersionString</key>
  <string>{version}</string>
</dict>
</plist>
"""


def _app(tmp_path: Path, version: str) -> Path:
    app = tmp_path / f"SwarmAI-{version}.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text(PLIST.format(version=version))
    return app


def _warn(app: Path, daemon: str) -> str:
    script = (f'source "{DAEMON_LIB}" >/dev/null 2>&1; _warn() {{ echo "WARN $*"; }}; '
              f'_warn_if_installed_app_older "{app}" "{daemon}"')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_an_older_installed_app_is_named(tmp_path):
    out = _warn(_app(tmp_path, "2.7.0"), "2.8.0")
    assert "v2.7.0" in out and "v2.8.0" in out
    assert "./prod.sh deploy --all" in out
    # numeric order, not string order
    assert "v2.9.0" in _warn(_app(tmp_path, "2.9.0"), "2.10.0")


def test_the_same_a_newer_or_no_app_prints_nothing(tmp_path):
    assert _warn(_app(tmp_path, "2.8.0"), "2.8.0") == ""
    assert _warn(_app(tmp_path, "2.9.0"), "2.8.0") == ""
    assert _warn(tmp_path / "missing.app", "2.8.0") == ""


def test_a_prerelease_is_older_than_its_release(tmp_path):
    assert "v2.8.0-beta.1" in _warn(_app(tmp_path, "2.8.0-beta.1"), "2.8.0")
    assert "v2.8.0-beta.2" in _warn(_app(tmp_path, "2.8.0-beta.2"), "2.8.0-beta.10")
    assert _warn(_app(tmp_path, "2.8.0"), "2.8.0-beta.1") == ""
    assert _warn(_app(tmp_path, "2.8.0+other"), "2.8.0") == ""


def test_the_version_comes_from_the_info_plist(tmp_path):
    script = f'source "{DAEMON_LIB}" >/dev/null 2>&1; _installed_app_version "{_app(tmp_path, "2.7.1")}"'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and out.stdout.strip() == "2.7.1"


def test_cmd_build_warns_after_its_deploy():
    body = PROD_SH.read_text().split("cmd_build() {", 1)[1].split("\n}\n", 1)[0]
    deploy = body.index("_deploy_daemon_binary ||")
    warn = body.index('_warn_if_installed_app_older "$INSTALLED_APP" "$_APP_VERSION"')
    assert deploy < warn
