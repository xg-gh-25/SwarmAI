#!/bin/bash
# SwarmAI Hive — the package smoke test (hive/smoke_package.sh) on Amazon Linux 2023
#
# Every EC2 Hive and the Elastic Workers image (hive/agentcore/Dockerfile) run Amazon Linux
# 2023, and get the pinned Chromium's system libraries and fonts from hive/replay-host.sh, not
# from Playwright's own `install-deps` (which knows Debian and Ubuntu only). This runs the same
# smoke in a fresh Amazon Linux 2023 container with the libraries installed that way, so a
# library or font missing from replay-host.sh's list fails the release here, before a Hive
# reports its walks `not_run: runtime unavailable`.
#
# In the container, as root:
#   1. the system packages of a Hive's first boot (backend/hive/user_data.py step 1) and what
#      the container lacks that an EC2 AMI has (as the Elastic image adds them); none of the
#      browser's libraries or fonts: those come only from step 3;
#   2. the Hive user (swarm);
#   3. hive/replay-host.sh taken from the package itself into a folder only root can enter, run
#      in its image mode (the browser's libraries and fonts, the replay user, the shared
#      location, sudoers; no firewall, which needs systemd): a failure fails the smoke;
#   4. hive/ensure-node.sh from the package (the Node a Hive runs);
#   5. hive/smoke_package.sh (from this checkout: the package does not ship it) as the Hive
#      user, against a copy of the package that user can read. Its launch check installs the
#      pinned runtime into the shared location step 3 made, as on a Hive, not into its temp
#      data folder (the container is thrown away).
#
# Usage: hive/smoke_al2023.sh <archive>            run it in a container (docker or finch,
#                                                  docker first; the archive's folder and this
#                                                  script's folder are mounted read-only; an init
#                                                  process reaps and stops what the smoke starts)
#        hive/smoke_al2023.sh --inside <archive>   the steps above, in the container, as root
# Environment: SMOKE_AL2023_IMAGE (default public.ecr.aws/amazonlinux/amazonlinux:2023, the
# Elastic image's base); SMOKE_AL2023_DNF_DEADLINE_S (default 600, each dnf of steps 1 and 3).
# Exit codes: 0 the smoke passed; 1 a step or a check failed; 2 usage.

set -euo pipefail

IMAGE="${SMOKE_AL2023_IMAGE:-public.ecr.aws/amazonlinux/amazonlinux:2023}"
DNF_DEADLINE_S="${SMOKE_AL2023_DNF_DEADLINE_S:-600}"
HIVE_USER="swarm"
# Step 1: user_data.py's set, then the container's gaps (tar, gzip, shadow-utils, procps-ng,
# util-linux, sudo and acl as in hive/agentcore/Dockerfile; findutils: replay-host.sh and the
# smoke walk folders with find; which, hostname and iproute, as an AMI has them and the SSH
# machine's image adds them). curl comes as the image's curl-minimal (the full curl conflicts).
BASE_PACKAGES="python3.12 python3.12-pip python3.12-devel nodejs20 npm git gcc make tar gzip shadow-utils procps-ng util-linux sudo acl findutils which hostname iproute"

usage() { echo "usage: $0 [--inside] <archive>" >&2; exit 2; }
step() { echo "[smoke-al2023] $*"; }
fail() { echo "[smoke-al2023] FAIL: $*" >&2; exit 1; }

inside() {
    local archive="$1" work pkg tool
    [ "$(id -u)" = 0 ] || fail "--inside runs as root (in the container)"
    [ -f "${archive}" ] || fail "${archive} not found"

    step "1. system packages of a Hive's first boot (no browser libraries)"
    # shellcheck disable=SC2086
    timeout "${DNF_DEADLINE_S}" dnf install -y -q ${BASE_PACKAGES} || fail "dnf install of the base packages"
    command -v curl >/dev/null 2>&1 || timeout "${DNF_DEADLINE_S}" dnf install -y -q curl-minimal \
        || fail "dnf install of curl-minimal"

    step "2. the Hive user ${HIVE_USER}"
    id -u "${HIVE_USER}" >/dev/null 2>&1 || useradd -m -s /bin/bash "${HIVE_USER}" \
        || fail "useradd ${HIVE_USER}"

    work="$(mktemp -d)"                  # root's, 0700: the Hive user has no way in
    step "3. the browser's libraries and fonts from the package's hive/replay-host.sh (image mode)"
    tar xzf "${archive}" --wildcards --no-wildcards-match-slash -O '*/hive/replay-host.sh' \
        > "${work}/replay-host.sh" || fail "the package holds no hive/replay-host.sh"
    [ -s "${work}/replay-host.sh" ] || fail "the package's hive/replay-host.sh is empty"
    SWARM_USER="${HIVE_USER}" REPLAY_HOST_DNF_DEADLINE_S="${DNF_DEADLINE_S}" \
        bash "${work}/replay-host.sh" image \
        || fail "hive/replay-host.sh image failed"

    step "4. the Hive's Node (the package's hive/ensure-node.sh)"
    mkdir "${work}/pkg"
    tar xzf "${archive}" --strip-components=1 -C "${work}/pkg"
    bash "${work}/pkg/hive/ensure-node.sh" || fail "hive/ensure-node.sh failed"

    step "5. hive/smoke_package.sh as ${HIVE_USER}"
    tool="$(runuser -u "${HIVE_USER}" -- mktemp -d)"
    pkg="${tool}/$(basename "${archive}")"
    install -o "${HIVE_USER}" -m 0644 "${archive}" "${pkg}"
    install -o "${HIVE_USER}" -m 0755 "$(dirname "$0")/smoke_package.sh" "${tool}/smoke_package.sh"
    runuser -u "${HIVE_USER}" -- env PYTHON=python3.12 bash "${tool}/smoke_package.sh" "${pkg}" \
        || fail "hive/smoke_package.sh failed on Amazon Linux 2023"
    step "all checks passed on Amazon Linux 2023"
}

case "${1:-}" in
    --inside) [ $# -eq 2 ] || usage; inside "$2"; exit 0 ;;
    ''|-*) usage ;;
esac
[ $# -eq 1 ] || usage

ARCHIVE="$1"
[ -f "${ARCHIVE}" ] || fail "${ARCHIVE} not found"
DIR="$(cd "$(dirname "${ARCHIVE}")" && pwd)"
NAME="$(basename "${ARCHIVE}")"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

if command -v docker >/dev/null 2>&1; then
    TOOL=docker
elif command -v finch >/dev/null 2>&1; then
    TOOL=finch
else
    fail "neither docker nor finch is installed"
fi

step "running the smoke of ${NAME} in ${IMAGE} with ${TOOL}"
"${TOOL}" run --rm --init -v "${DIR}:/pkg:ro" -v "${SCRIPT_DIR}:/smoke:ro" "${IMAGE}" \
    bash /smoke/smoke_al2023.sh --inside "/pkg/${NAME}"
