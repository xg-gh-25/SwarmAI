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


# ── D3: both build copies carry the signature (design 2026-11-30-macos-backend-identity) ──

BUILD = ROOT / "desktop" / "scripts" / "build-backend.sh"


def _fake_codesign(tmp_path, ident="com.swarmai.backend", req='identifier "com.swarmai.backend" and certificate leaf = H"ab"', valid=True):
    """A `codesign` that answers --verify, -dv and -d -r- like the real one (to stderr)."""
    bin_dir = tmp_path / "cs"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "codesign"
    fake.write_text(f"""#!/bin/sh
case "$1" in
  --verify) exit {0 if valid else 1} ;;
  -dv) echo "Executable=$2" >&2; echo "Identifier={ident}" >&2 ;;
  -d) echo "Executable=$3" >&2; cat <<'REQ'
# designated => {req}
REQ
  ;;
esac
""")
    fake.chmod(0o755)
    return bin_dir


def _verify(tmp_path, identity, keychain="", **kw):
    bin_dir = _fake_codesign(tmp_path, **kw)
    sec = bin_dir / "security"
    sec.write_text("#!/bin/sh\ncat <<'OUT'\n" + keychain + "OUT\n")
    sec.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", "-c", f'. "{PICKER}"; swarmai_verify_backend_signature /x/SwarmAI-Agent "{identity}"'],
                       env=env, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stderr


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_the_signature_check_wants_the_identifier_and_a_real_requirement(tmp_path):
    assert _verify(tmp_path, "SwarmAI Local Signing")[0] == 0
    # ad-hoc build: a cdhash requirement is all there is, and that is fine
    assert _verify(tmp_path, "-", req='cdhash H"0123"')[0] == 0
    # an identity was picked but the copy is ad-hoc (a later step re-signed or dropped it)
    code, err = _verify(tmp_path, "SwarmAI Local Signing", req='cdhash H"0123"')
    assert code == 1 and "designated requirement" in err
    # signed under another identifier (codesign's default: the file name)
    code, err = _verify(tmp_path, "-", ident="SwarmAI-Agent")
    assert code == 1 and "not com.swarmai.backend" in err
    assert _verify(tmp_path, "-", valid=False)[0] == 1


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_the_signature_check_wants_the_picked_certificate(tmp_path):
    sha = "3C" * 20                                      # a certificate SHA-1
    pinned = f'identifier "com.swarmai.backend" and certificate leaf = H"{sha.lower()}"'
    keychain = f'  1) {sha} "SwarmAI Local Signing"\n     1 valid identities found\n'
    assert _verify(tmp_path, "SwarmAI Local Signing", keychain=keychain, req=pinned)[0] == 0
    assert _verify(tmp_path, sha, req=pinned)[0] == 0                 # identity given as its hash
    other = f'  1) {"A" * 40} "SwarmAI Local Signing"\n     1 valid identities found\n'
    code, err = _verify(tmp_path, "SwarmAI Local Signing", keychain=other, req=pinned)
    assert code == 1 and "not 'SwarmAI Local Signing'" in err
    # a Developer ID requirement names the team, not a leaf hash: nothing to compare
    team = 'anchor apple generic and identifier "com.swarmai.backend" and certificate leaf[subject.OU] = T'
    assert _verify(tmp_path, "Developer ID Application: X (T)", keychain=other, req=team)[0] == 0


def test_both_build_copies_are_checked():
    """build-backend.sh signs dist/python-backend/SwarmAI-Agent once, copies it to the onedir output (what
    daemon-lib.sh / dev.sh / install_backend_daemon.py deploy) and to the installer's stage,
    then checks each copy."""
    text = BUILD.read_text()
    sign = text.index('codesign --force --sign "$SIGN_ID" --identifier "$SWARMAI_BACKEND_IDENTIFIER"')
    onedir = text.index('cp -r "$SOURCE_DIR" "$OUTPUT_BINARY_DIR"')
    staged = text.index('cp -R "$SOURCE_DIR" "$STAGE_DIR/python-backend"')
    check = text.index('swarmai_verify_backend_signature "$_copy" "$SIGN_ID"')
    copies = text.index('for _copy in "$OUTPUT_BINARY_DIR/$BACKEND_EXE" "$STAGE_DIR/python-backend/$BACKEND_EXE"')
    assert sign < onedir and sign < staged and onedir < copies and staged < copies < check
    # no other copy of the executable is made between the signing and the check
    between = text[sign:check]
    assert between.count('cp -') == 2, between


def test_the_renamed_executable_keeps_the_signing_identifier():
    """Renaming the executable to SwarmAI-Agent leaves the identifier com.swarmai.backend
    (codesign's default would be the file name, a new identifier and so a new program to
    macOS): the build signs the renamed file with the fixed identifier."""
    assert 'SWARMAI_BACKEND_IDENTIFIER="com.swarmai.backend"' in PICKER.read_text()
    text = BUILD.read_text()
    sign = text[text.index('codesign --force --sign "$SIGN_ID"'):]
    assert sign.startswith('codesign --force --sign "$SIGN_ID" --identifier "$SWARMAI_BACKEND_IDENTIFIER" \\\n'
                           '        "$SOURCE_DIR/$BACKEND_EXE"')
    assert 'BACKEND_EXE="SwarmAI-Agent${BINARY_EXT}"' in text
