#!/usr/bin/env bash
# Make the release signing identity available to one macOS CI job, then remove it.
#
#   macos-ci-keychain.sh import    before the first signing step
#   macos-ci-keychain.sh cleanup   last, in an always() step
#
# import reads SWARMAI_MACOS_CERT_P12 (the PKCS#12, base64) and SWARMAI_MACOS_CERT_PASSWORD.
# Without them (a fork, a PR, a repo that has no certificate) it does nothing, and the build
# signs ad-hoc as before. With them it creates a keychain of its own with a random password,
# imports the identity as non-extractable and usable by codesign without a dialog, puts the
# keychain on the search list, and sets SWARMAI_SIGNING_IDENTITY for the later steps (through
# $GITHUB_ENV when present), which desktop/scripts/macos-signing.sh reads. Why a fixed identity
# matters: docs/design/2026-11-30-macos-backend-identity.md.
#
# cleanup deletes that keychain and puts the search list back.
set -euo pipefail

KC_DIR="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"
KC="$KC_DIR/swarmai-signing.keychain-db"
LIST_FILE="$KC_DIR/swarmai-signing.search-list"
IDENTITY_NAME="${SWARMAI_MACOS_CERT_NAME:-SwarmAI Release}"

case "${1:-}" in
import)
    if [ -z "${SWARMAI_MACOS_CERT_P12:-}" ] || [ -z "${SWARMAI_MACOS_CERT_PASSWORD:-}" ]; then
        echo "No release certificate in this job: the build signs ad-hoc."
        exit 0
    fi
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    printf '%s' "$SWARMAI_MACOS_CERT_P12" | base64 --decode > "$work/identity.p12"
    kc_pass="$(openssl rand -hex 24)"
    security list-keychains -d user | sed 's/^ *"//; s/"$//' > "$LIST_FILE"
    security create-keychain -p "$kc_pass" "$KC"
    security set-keychain-settings -lut 21600 "$KC"
    security unlock-keychain -p "$kc_pass" "$KC"
    # -x: the private key cannot be exported again; -T: codesign may use it.
    security import "$work/identity.p12" -k "$KC" -P "$SWARMAI_MACOS_CERT_PASSWORD" -x \
        -T /usr/bin/codesign >/dev/null
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$kc_pass" "$KC" >/dev/null
    # shellcheck disable=SC2046
    security list-keychains -d user -s "$KC" $(tr '\n' ' ' < "$LIST_FILE")
    if ! security find-identity -p codesigning "$KC" | grep -Fq "\"$IDENTITY_NAME\""; then
        echo "The certificate does not hold a code-signing identity named \"$IDENTITY_NAME\"." >&2
        exit 1
    fi
    if [ -n "${GITHUB_ENV:-}" ]; then
        echo "SWARMAI_SIGNING_IDENTITY=$IDENTITY_NAME" >> "$GITHUB_ENV"
    fi
    echo "Signing identity \"$IDENTITY_NAME\" is ready in $KC."
    ;;
cleanup)
    if [ -f "$LIST_FILE" ]; then
        # shellcheck disable=SC2046
        security list-keychains -d user -s $(tr '\n' ' ' < "$LIST_FILE")
        rm -f "$LIST_FILE"
    fi
    if [ -e "$KC" ]; then
        security delete-keychain "$KC"
    fi
    echo "Signing keychain removed."
    ;;
*)
    echo "usage: $0 import|cleanup" >&2
    exit 2
    ;;
esac
