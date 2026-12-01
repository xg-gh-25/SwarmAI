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

# Check one copy of the backend executable: a valid signature with the fixed identifier,
# and, when a real identity was picked ($2 other than "-"), a designated requirement that
# is not a bare cdhash (that one changes with every build, and so does the grant) and,
# when the requirement pins a certificate leaf hash (a self-signed identity's does), the
# picked identity's certificate: a copy re-signed with another certificate would ask for
# every grant again.
# build-backend.sh signs dist/python-backend/SwarmAI-Agent once and copies it twice (the
# onedir binaries/python-backend-<target> the dev deploys use, the installer's staged copy); a
# Mach-O signature lives in the file's bytes, so both copies carry it, and this says so.
swarmai_verify_backend_signature() {
    local exe="$1" identity="${2:--}" ident req
    if ! codesign --verify --strict "$exe" >/dev/null 2>&1; then
        echo "Error: $exe has no valid code signature" >&2
        return 1
    fi
    ident="$(codesign -dv "$exe" 2>&1 | sed -n 's/^Identifier=//p' | head -n 1)"
    if [ "$ident" != "$SWARMAI_BACKEND_IDENTIFIER" ]; then
        echo "Error: $exe is signed as '$ident', not $SWARMAI_BACKEND_IDENTIFIER" >&2
        return 1
    fi
    if [ "$identity" != "-" ]; then
        req="$(codesign -d -r- "$exe" 2>&1 | sed -n 's/^#* *designated => //p' | head -n 1)"
        case "$req" in
            ""|cdhash*)
                echo "Error: $exe was to be signed with '$identity' but its designated requirement is '${req:-none}'" >&2
                return 1 ;;
        esac
        local leaf want
        leaf="$(printf '%s\n' "$req" | sed -n 's/.*certificate leaf = H"\([0-9A-Fa-f]*\)".*/\1/p' | tr 'a-f' 'A-F')"
        if printf '%s' "$identity" | grep -Eq '^[0-9A-Fa-f]{40}$'; then
            want="$(printf '%s' "$identity" | tr 'a-f' 'A-F')"
        elif command -v security >/dev/null 2>&1; then
            want="$(security find-identity -v -p codesigning 2>/dev/null \
                | grep -F "\"$identity\"" | awk '{print $2}' | head -n 1 | tr 'a-f' 'A-F')"
        fi
        if [ -n "$leaf" ] && [ -n "${want:-}" ] && [ "$leaf" != "$want" ]; then
            echo "Error: $exe is signed by certificate $leaf, not '$identity' ($want)" >&2
            return 1
        fi
    fi
    return 0
}
