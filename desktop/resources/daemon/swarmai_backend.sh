#!/bin/bash
# SwarmAI Backend Daemon — wrapper script for launchd
#
# Runs the backend at the one fixed path ~/.swarm-ai/runtime/active/SwarmAI-Agent
# (design 2026-11-30-macos-backend-identity D1: macOS keeps a privacy grant under the
# executable's path, so the path must not change with each release). The Tauri app
# deploys it there from the installer (src-tauri/src/runtime_deploy.rs). Fallbacks, in
# order: ~/.swarm-ai/runtime/<version>/ for the version ~/.swarm-ai/runtime/current names
# (an install not yet moved into active/), then the legacy ~/.swarm-ai/daemon/. In each
# dir the executable is SwarmAI-Agent, or python-backend in a copy from a build before
# the rename (an install not yet updated, the previous/ a rollback swaps back).
#
# Port conflict: if 18321 is already bound, exits 0 (launchd won't retry).

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DAEMON_PORT=18321
# The backend executable in dir $1: SwarmAI-Agent, else python-backend (a build before the
# rename); prints it, or fails when neither is executable. scripts/daemon-lib.sh and
# scripts/verify_installer.sh carry the same names in the same order.
_swarm_backend_exe() {
    local _n
    for _n in SwarmAI-Agent python-backend; do
        if [ -x "$1/${_n}" ] && [ ! -d "$1/${_n}" ]; then printf '%s\n' "$1/${_n}"; return 0; fi
    done
    return 1
}
RUNTIME_ROOT="${HOME}/.swarm-ai/runtime"
DAEMON_HOME="${HOME}/.swarm-ai/daemon"
DAEMON_BINARY=""
if DAEMON_BINARY="$(_swarm_backend_exe "${RUNTIME_ROOT}/active")"; then
    DAEMON_HOME="${RUNTIME_ROOT}/active"
elif [ -f "${RUNTIME_ROOT}/current" ]; then
    _current="$(head -n 1 "${RUNTIME_ROOT}/current" | tr -d '[:space:]')"
    case "${_current}" in
        ""|.*|*/*|active|previous|current|failed) ;;   # not versions (runtime_deploy.rs)
        *) if DAEMON_BINARY="$(_swarm_backend_exe "${RUNTIME_ROOT}/${_current}")"; then
               DAEMON_HOME="${RUNTIME_ROOT}/${_current}"
           fi ;;
    esac
fi
if [ "${DAEMON_HOME}" = "${HOME}/.swarm-ai/daemon" ]; then
    DAEMON_BINARY="$(_swarm_backend_exe "${DAEMON_HOME}")" || DAEMON_BINARY="${DAEMON_HOME}/SwarmAI-Agent"
fi
LOG_DIR="${HOME}/.swarm-ai/logs"

# ---------------------------------------------------------------------------
# Log rotation — launchd has NO built-in rotation for StandardOut/ErrorPath,
# so backend-stdout.log / backend-stderr.log grow unbounded (observed 132MB,
# mixing months of bundled-CLI stderr + raw tracebacks that bypass Python's
# RotatingFileHandler). launchd opens these in APPEND mode, so truncate-in-
# place is safe: the kernel re-seeks to EOF on every write, so the inherited
# fd resumes writing at offset 0 with no sparse-file hole. Runs at every launch
# (RunAtLoad + each KeepAlive restart) → keeps these logs bounded over time.
# ---------------------------------------------------------------------------

_LOG_MAX_BYTES=$((20 * 1024 * 1024))   # rotate when a log exceeds 20MB
_LOG_KEEP_BYTES=$((4 * 1024 * 1024))   # keep last 4MB as the .1 backup

_rotate_log() {
    local f="$1"
    [ -f "$f" ] || return 0
    local size
    size="$(stat -f%z "$f" 2>/dev/null || echo 0)"
    if [ "$size" -gt "$_LOG_MAX_BYTES" ]; then
        # Keep two bounded backups (.1/.2). Use `tail -c` rather than `cp` so a
        # huge live file (132MB observed) never needs a transient 2x-disk copy —
        # and the recent tail is the useful part anyway. .1/.2 are not held open
        # by launchd, so mv is safe for them.
        [ -f "${f}.1" ] && mv -f "${f}.1" "${f}.2" 2>/dev/null || true
        tail -c "$_LOG_KEEP_BYTES" "$f" > "${f}.1" 2>/dev/null || true
        # Truncate the LIVE inode in place — never mv it, or launchd's open
        # append fd would follow the inode and keep writing to the backup.
        : > "$f" 2>/dev/null || true
        echo "[swarmai-backend] Rotated $(basename "$f") (was ${size} bytes)"
    fi
    return 0
}

mkdir -p "${LOG_DIR}"
_rotate_log "${LOG_DIR}/backend-stderr.log"
_rotate_log "${LOG_DIR}/backend-stdout.log"

# ---------------------------------------------------------------------------
# Port conflict check — uses nc -z (instant, no hang unlike lsof on macOS)
# ---------------------------------------------------------------------------

FAIL_STAMP="${HOME}/.swarm-ai/.daemon-port-fail"
if nc -z 127.0.0.1 "${DAEMON_PORT}" 2>/dev/null; then
    FAIL_COUNT=$(cat "$FAIL_STAMP" 2>/dev/null || echo 0)
    FAIL_COUNT=$((FAIL_COUNT + 1))
    echo "$FAIL_COUNT" > "$FAIL_STAMP"
    if [ "$FAIL_COUNT" -ge 3 ]; then
        echo "[swarmai-backend] Port ${DAEMON_PORT} occupied ${FAIL_COUNT}x — giving up (exit 0)"
        rm -f "$FAIL_STAMP"
        exit 0  # Stop retrying — something else genuinely owns this port
    fi
    echo "[swarmai-backend] Port ${DAEMON_PORT} in use (attempt ${FAIL_COUNT}/3) — retrying via launchd"
    exit 1  # Non-zero → launchd KeepAlive triggers retry after ThrottleInterval
fi
rm -f "$FAIL_STAMP"  # Port is free — reset failure counter

# ---------------------------------------------------------------------------
# Environment — inherit user's login shell PATH
# ---------------------------------------------------------------------------

_login_shell="$(dscl . -read /Users/"$(whoami)" UserShell 2>/dev/null | awk '{print $2}')"
_login_shell="${_login_shell:-/bin/zsh}"
if _full_path="$("${_login_shell}" -l -c 'echo $PATH' 2>/dev/null)"; then
    export PATH="${_full_path}"
fi

# Fallback: ensure common tool directories are on PATH
for _dir in \
    "${HOME}/.toolbox/bin" \
    "${HOME}/.local/bin" \
    "${HOME}/.local/share/mise/shims" \
    "/opt/homebrew/bin" \
    "/usr/local/bin"; do
    case ":${PATH}:" in
        *":${_dir}:"*) ;;
        *) [ -d "${_dir}" ] && export PATH="${_dir}:${PATH}" ;;
    esac
done

mkdir -p "${LOG_DIR}"

# Fixed port for daemon mode
export SWARMAI_PORT="${DAEMON_PORT}"
export SWARMAI_MODE="daemon"
export HOME="${HOME}"

# Desktop tab cold-start prewarm — DISABLED (run_824c437e, 2026-08-18).
# The two flags are ORTHOGONAL, not co-dependent — one is OFF, one stays ON:
#   - DESKTOP_PREWARM=0 (OFF): fill-once pool was net-negative in practice —
#     no replenish (warmed once at daemon start, then drains one-per-adopt to
#     empty), 60s TTL + ctx_hash invalidation made it near-unhittable at real
#     open-tab cadence, and stale-eviction only killed the slot it hit, leaking
#     ~405MB/unit. A maintained-warm-pool redesign (v3 design, DEFERRED) is the
#     right fix but the ROI didn't justify it now. OFF = all three prewarm
#     entrypoints (warm_desktop_pool / _try_adopt / adopt-intercept, all gated
#     on _desktop_prewarm_enabled) short-circuit → byte-identical cold-start,
#     the default path on every machine that never enabled it.
#   - RESUME_VIA_QUERY=true (ON, kept): decoupled from prewarm — an independent
#     resume improvement. On the cold/--resume path the prior-conversation block
#     rides query() instead of a rebuilt system_prompt (so a warm subprocess
#     reuse can't drop it), keeping system_prompt cacheable. Not affected by
#     prewarm being off.
export SWARM_DESKTOP_PREWARM="0"
export SWARM_RESUME_VIA_QUERY="true"

# Strip proxy vars — daemon manages its own networking
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy NO_PROXY no_proxy 2>/dev/null || true

# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------

if [ -x "${DAEMON_BINARY}" ]; then
    echo "[swarmai-backend] Starting on port ${DAEMON_PORT} at $(date '+%Y-%m-%d %H:%M:%S')"
    echo "[swarmai-backend] Binary: ${DAEMON_BINARY}"
    VERSION_FILE="${DAEMON_HOME}/.version"
    if [ -f "${VERSION_FILE}" ]; then
        echo "[swarmai-backend] Version: $(cat "${VERSION_FILE}")"
    fi

    # caffeinate -i: prevent idle sleep only (allow lid-close/system sleep to save battery)
    exec caffeinate -i "${DAEMON_BINARY}" \
        --host 127.0.0.1 \
        --port "${DAEMON_PORT}"
else
    echo "[swarmai-backend] ERROR: No backend binary at ${DAEMON_BINARY}" >&2
    echo "[swarmai-backend] The Tauri app should have deployed this on first launch." >&2
    exit 1
fi
