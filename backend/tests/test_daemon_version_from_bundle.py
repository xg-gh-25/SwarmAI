"""The deploy's .version names the commit the bundle was BUILT from, not HEAD at deploy time.

A build takes minutes; a commit landed on the checkout while it ran is not in the binary.
``_deploy_daemon_binary`` used to write ``git rev-parse --short HEAD`` at its end, so the
daemon's .version could name a commit the binary does not contain (seen: .version said a
commit landed three minutes into the build, BUILD.json said the build's real commit).

Questions answered (execution tests of scripts/daemon-lib.sh ``_bundle_commit``):
- a bundle whose ``_internal/BUILD.json`` names a commit of the checkout gives that commit
  (short), even when HEAD has moved past it;
- a bundle without BUILD.json, or naming a commit the checkout does not have, gives none
  (the caller then falls back to HEAD and says so);
- the deploy step reads the helper, not HEAD.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
DAEMON_LIB = PROJECT_ROOT / "scripts" / "daemon-lib.sh"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for n in ("one", "two"):
        (repo / f"{n}.txt").write_text(n)
        _git(repo, "add", ".")
        _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "-m", n)
    head = _git(repo, "rev-parse", "HEAD")
    first = _git(repo, "rev-parse", "HEAD~1")
    return repo, first, head


def _bundle_commit(repo: Path, bundle: Path) -> tuple[int, str]:
    script = (f'source "{DAEMON_LIB}" >/dev/null 2>&1; PROJECT_ROOT="{repo}"; '
              f'BACKEND_BUNDLE_DIR="{bundle}"; _bundle_commit')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    return out.returncode, out.stdout.strip()


def test_the_bundle_names_the_commit_it_was_built_from_not_head(tmp_path):
    repo, first, head = _repo(tmp_path)
    bundle = tmp_path / "bundle"
    (bundle / "_internal").mkdir(parents=True)
    (bundle / "_internal" / "BUILD.json").write_text(
        json.dumps({"commit": first, "id": "0" * 16, "version": "9.9.9"}, indent=2))
    rc, got = _bundle_commit(repo, bundle)
    assert rc == 0 and got == _git(repo, "rev-parse", "--short", first)
    assert got != _git(repo, "rev-parse", "--short", head)


def test_no_build_json_or_an_unknown_commit_gives_none(tmp_path):
    repo, _first, _head = _repo(tmp_path)
    bundle = tmp_path / "bundle"
    (bundle / "_internal").mkdir(parents=True)
    assert _bundle_commit(repo, bundle) == (1, "")
    (bundle / "_internal" / "BUILD.json").write_text(json.dumps({"commit": "deadbeef" * 5}))
    assert _bundle_commit(repo, bundle) == (1, "")
    (bundle / "_internal" / "BUILD.json").write_text("not json")
    assert _bundle_commit(repo, bundle) == (1, "")


def test_the_deploy_writes_the_bundle_commit_into_version():
    text = DAEMON_LIB.read_text(encoding="utf-8")
    body = text[text.index("_deploy_daemon_binary() {"):]
    version_write = body[:body.index('> "$DAEMON_VERSION_FILE"')]
    assert "git_hash=$(_bundle_commit)" in version_write
