"""`scripts/sync-version.sh check` refuses a VERSION with no CHANGELOG.md section.

CHANGELOG.md once stayed at 2.1.0 while VERSION reached 2.10.1. CI's version-check job runs
this command on every push and on the tagged commit of a release.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TARGETS = {
    "backend/pyproject.toml": 'version = "2.1.0"\n',
    "desktop/package.json": '{"version": "2.1.0"}\n',
    "desktop/src-tauri/tauri.conf.json": '{"version": "2.1.0"}\n',
    "desktop/src-tauri/Cargo.toml": 'version = "2.1.0"\n',
}


def _check(root: Path, changelog: str, ref_type: str = "branch") -> subprocess.CompletedProcess:
    (root / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "sync-version.sh", root / "scripts")
    (root / "VERSION").write_text("2.1.0\n")
    for name, text in TARGETS.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / "CHANGELOG.md").write_text(changelog)
    return subprocess.run(
        ["bash", str(root / "scripts" / "sync-version.sh"), "check"],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, "GITHUB_REF_TYPE": ref_type},
    )


def test_a_section_with_text_passes(tmp_path):
    r = _check(tmp_path, "## [Unreleased]\n\n## [2.1.0] - 2026-09-07\n\n### Fixed\n\n- A thing.\n")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("changelog", [
    "## [Unreleased]\n\n- A thing.\n\n## [2.0.2] - 2026-08-24\n\n- Older.\n",  # no section
    "## [2.1.0] - 2026-09-07\n\n### Fixed\n\n## [2.0.2] - 2026-08-24\n\n- Older.\n",  # headings only
    "## [2.1.0] - 2026-09-07\n\n[2.1.0]: https://example.com\n",  # only the link at the foot
    "## [2.1.0]\n\n- A thing.\n",  # no date
    "## [2.1.01] - 2026-09-07\n\n- A thing.\n",  # another version
    "## [2x1.0] - 2026-09-07\n\n- A thing.\n",  # the dot is a dot
])
def test_no_real_section_for_the_version_fails(tmp_path, changelog):
    r = _check(tmp_path, changelog)
    assert r.returncode == 1
    assert "CHANGELOG.md — no section for 2.1.0" in r.stdout


def test_a_release_tag_leaves_nothing_under_unreleased(tmp_path):
    left = "## [Unreleased]\n\n- Shipped, not moved.\n\n## [2.1.0] - 2026-09-07\n\n- A thing.\n"
    moved = "## [Unreleased]\n\n## [2.1.0] - 2026-09-07\n\n- A thing.\n"
    for name, text, ref, code in (("a", left, "tag", 1), ("b", moved, "tag", 0), ("c", left, "branch", 0)):
        (tmp_path / name).mkdir()
        r = _check(tmp_path / name, text, ref)
        assert r.returncode == code, r.stdout
        assert ("under Unreleased" in r.stdout) is (code == 1)
