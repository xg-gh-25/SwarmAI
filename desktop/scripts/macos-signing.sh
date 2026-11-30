# Which identity macOS builds sign the app and the backend with (sourced, never run).
#
# Why a real identity matters: macOS remembers a privacy grant (Desktop, Documents, ...) by
# the program's designated requirement. An ad-hoc signature's requirement is only its cdhash,
# which every build changes, so every new build asks for the grant again and every git call
# into ~/Desktop waits on that dialog until it times out. Signed with one certificate and a
# fixed identifier, the requirement stays the same across builds and the grant holds.
#
# Order:
#   1. $SWARMAI_SIGNING_IDENTITY, when set (a Developer ID on a release machine; "-" forces
#      ad-hoc);
#   2. the local identity scripts/create-macos-signing-identity.sh makes
#      ("SwarmAI Local Signing"), when this machine's keychain has it;
#   3. "-": ad-hoc, what every build did before, so a machine without either still builds.
#
# A local identity is self-signed: it keeps the grants on the machine that made it and does
# nothing for Gatekeeper on another machine (that needs a Developer ID and notarization).

SWARMAI_LOCAL_SIGNING_NAME="SwarmAI Local Signing"
SWARMAI_BACKEND_IDENTIFIER="com.swarmai.backend"

swarmai_signing_identity() {
    if [ -n "${SWARMAI_SIGNING_IDENTITY:-}" ]; then
        printf '%s\n' "$SWARMAI_SIGNING_IDENTITY"
        return 0
    fi
    if command -v security >/dev/null 2>&1 \
        && security find-identity -v -p codesigning 2>/dev/null | grep -Fq "\"$SWARMAI_LOCAL_SIGNING_NAME\""; then
        printf '%s\n' "$SWARMAI_LOCAL_SIGNING_NAME"
        return 0
    fi
    printf '%s\n' "-"
}
