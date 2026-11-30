#!/usr/bin/env bash
# Make a local code-signing identity for macOS builds of SwarmAI (once per machine).
#
# Builds signed with it keep macOS privacy grants (Desktop folder and others) from one build
# to the next; ad-hoc builds lose them on every build (desktop/scripts/macos-signing.sh says
# why). The identity is a self-signed certificate named "SwarmAI Local Signing" with the code
# signing usage, its private key in the login keychain, trusted for code signing only. It does
# not make the app pass Gatekeeper on other machines: that needs an Apple Developer ID.
#
# Usage: scripts/create-macos-signing-identity.sh
#   Does nothing when the identity is already there. macOS asks for your password once to
#   trust the certificate for code signing; the first build that signs may ask once more to
#   let codesign use the key (choose "Always Allow").
# Remove it again: Keychain Access → login → My Certificates → "SwarmAI Local Signing" → Delete.
set -euo pipefail

[ "$(uname -s)" = Darwin ] || { echo "macOS only"; exit 1; }
NAME="SwarmAI Local Signing"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if security find-identity -v -p codesigning 2>/dev/null | grep -Fq "\"$NAME\""; then
    echo "\"$NAME\" is already a valid code-signing identity; nothing to do."
    exit 0
fi

# The system LibreSSL writes a PKCS#12 that `security import` reads; OpenSSL 3 defaults to an
# encryption it does not.
OPENSSL=/usr/bin/openssl
[ -x "$OPENSSL" ] || { echo "no $OPENSSL"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
chmod 700 "$WORK"
PASS="$("$OPENSSL" rand -hex 16)"

cat > "$WORK/cert.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $NAME
[ext]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
EOF

"$OPENSSL" req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$WORK/cert.cnf" \
    -keyout "$WORK/key.pem" -out "$WORK/cert.pem" 2>/dev/null
"$OPENSSL" pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" -name "$NAME" \
    -passout "pass:$PASS" -out "$WORK/identity.p12"

# -T lets codesign use the key; the key never leaves the keychain after this.
security import "$WORK/identity.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign >/dev/null
echo "Imported \"$NAME\" into the login keychain."

echo "Trusting it for code signing (macOS asks for your password)..."
security add-trusted-cert -r trustRoot -p codeSign -k "$KEYCHAIN" "$WORK/cert.pem"

if security find-identity -v -p codesigning | grep -Fq "\"$NAME\""; then
    echo "Done: builds now sign with \"$NAME\" (desktop/scripts/macos-signing.sh)."
else
    echo "The certificate is in the keychain but is not a valid code-signing identity yet." >&2
    exit 1
fi
