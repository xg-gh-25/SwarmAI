#!/bin/bash
# SwarmAI Hive — the backend's Python dependencies at exactly the versions backend/uv.lock locks,
# the versions every developer and CI run (`uv sync --locked`). Without it a Hive took the
# newest versions pyproject.toml's specifiers allow (`pip install -e .`), so it ran code no one
# had tested against them.
#
#   export <backend>   hive/release.sh, on the package it builds: <backend>/requirements.lock.txt
#                      from <backend>/uv.lock with `uv export --locked` (refused when the lock no
#                      longer matches pyproject.toml): every package pinned with its hashes,
#                      the build group's build backend (hatchling and what it needs) included,
#                      without the dev extra and without the project itself.
#   install <backend> [python]
#                      every Hive install: the EC2 first boot and the update and its rollback
#                      (backend/hive/user_data.py install_backend), the Elastic image
#                      (hive/agentcore/Dockerfile), the SSH-machine image (backend/hive/
#                      ssh_image.py) and the release smoke (hive/smoke_package.sh). Makes
#                      <backend>/.venv with <python> (default python3.12) when it has none, then
#                      installs that file with --require-hashes --no-deps (exactly those
#                      packages, each checked against its hash), then the project itself with
#                      --no-deps --no-build-isolation --no-index: built by the hatchling that
#                      set just installed, with no package index to fetch anything from, so
#                      no install step takes a package that is not pinned with its hash. A
#                      backend folder without the file is refused, never installed with the
#                      newest versions instead.
#
# Run as the user who owns the install (the Hive user; root only inside an image build).
# Environment: UV, the uv `export` runs (default: the uv on PATH, else <backend>/.venv/bin/uv).

set -euo pipefail

LOCKED_SET="requirements.lock.txt"

usage() {
    echo "usage: $0 export <backend-dir> | install <backend-dir> [python]" >&2
    exit 2
}

[ $# -ge 2 ] || usage
mode="$1"
backend="$2"
[ -f "$backend/pyproject.toml" ] || { echo "install-backend: $backend has no pyproject.toml" >&2; exit 1; }

case "$mode" in
    export)
        uv="${UV:-$(command -v uv || true)}"
        [ -n "$uv" ] || uv="$backend/.venv/bin/uv"
        [ -x "$uv" ] || { echo "install-backend: no uv to export $backend/uv.lock (set UV, or put uv on PATH)" >&2; exit 1; }
        [ -f "$backend/uv.lock" ] || { echo "install-backend: $backend has no uv.lock" >&2; exit 1; }
        tmp="$backend/.$LOCKED_SET.new"
        rm -f "$tmp"
        "$uv" export --locked --no-dev --group build --no-emit-project --format requirements.txt \
            --project "$backend" --quiet --output-file "$tmp"
        [ -s "$tmp" ] || { rm -f "$tmp"; echo "install-backend: uv export wrote nothing" >&2; exit 1; }
        mv -f "$tmp" "$backend/$LOCKED_SET"
        echo "install-backend: $backend/$LOCKED_SET from uv.lock ($(grep -c '==' "$backend/$LOCKED_SET") packages)"
        ;;
    install)
        python="${3:-python3.12}"
        if [ ! -s "$backend/$LOCKED_SET" ]; then
            echo "install-backend: $backend has no $LOCKED_SET (hive/release.sh writes it from uv.lock); nothing installed" >&2
            exit 1
        fi
        cd "$backend"
        [ -x .venv/bin/python ] || "$python" -m venv .venv
        .venv/bin/python -m pip install --quiet --disable-pip-version-check --no-input \
            --require-hashes --no-deps -r "$LOCKED_SET"
        .venv/bin/python -m pip install --quiet --disable-pip-version-check --no-input \
            --no-deps --no-build-isolation --no-index -e .
        echo "install-backend: $backend/.venv holds the versions uv.lock locks"
        ;;
    *) usage ;;
esac
