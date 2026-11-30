"""Which identity macOS builds sign with (desktop/scripts/macos-signing.sh).

An ad-hoc signature's designated requirement is its cdhash, so every new build loses the
user's macOS privacy grants (the Desktop folder: every git call into a checkout there waits
on the dialog). The picker prefers an explicit identity, then this machine's local identity,
then ad-hoc, so a machine without either still builds. Run with a fake ``security`` on PATH.
"""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PICKER = ROOT / "desktop" / "scripts" / "macos-signing.sh"


def _pick(tmp_path, env_identity=None, keychain_lines=""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "security"
    fake.write_text("#!/bin/sh\ncat <<'OUT'\n" + keychain_lines + "OUT\n")
    fake.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}
    if env_identity is not None:
        env["SWARMAI_SIGNING_IDENTITY"] = env_identity
    r = subprocess.run(["bash", "-c", f'. "{PICKER}"; swarmai_signing_identity'],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


LOCAL = '  1) 3C29482FFBF865DC42DDABAB30C65F44143B6D87 "SwarmAI Local Signing"\n     1 valid identities found\n'


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_an_explicit_identity_wins(tmp_path):
    assert _pick(tmp_path, "Developer ID Application: X (T)", LOCAL) == "Developer ID Application: X (T)"
    assert _pick(tmp_path, "-", LOCAL) == "-"


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_the_local_identity_is_used_when_the_keychain_has_it(tmp_path):
    assert _pick(tmp_path, None, LOCAL) == "SwarmAI Local Signing"


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_ad_hoc_without_any_identity(tmp_path):
    assert _pick(tmp_path, None, "     0 valid identities found\n") == "-"
    other = '  1) ABC "SwarmAI Local Signing Old"\n     1 valid identities found\n'
    assert _pick(tmp_path, None, other) == "-"
