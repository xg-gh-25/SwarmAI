#!/bin/bash
# SwarmAI Hive — the host side of Feature Map replay (design docs/design/2026-11-18-feature-map.md
# §6.3). Run as root by a Hive's first boot (backend/hive/user_data.py) and by every update (the
# provisioner's SSM update script), each under a deadline, from a root-owned copy
# (/usr/local/libexec/swarmai/replay-host.sh; an update takes it from the checked package, never
# from the install tree the Hive user owns); a failure only warns, and replay then
# reports its walks `not_run: runtime unavailable` (the engine checks all of this itself before
# it runs anything: backend/core/feature_map/replay_user.py).
#
#   1. The system packages the pinned Chromium headless shell needs on Amazon Linux 2023 (found
#      by `ldd` on the shell and a launch that renders text): its libraries, fontconfig and fonts
#      (without them it starts but every glyph is blank, so screenshots show nothing), and
#      nftables for step 4. dnf runs only when one of them is missing.
#   2. The replay user (swarm-replay): a system user with its own home (its package caches), the
#      user every process of a replay runs as. The code it runs is the repo under test, so it has
#      no way into the Hive user's home (the person's conversations, memory, stored secrets): the
#      home is 0700 with no ACL entry for it (an older version gave it traverse there, which
#      exposed everything world-readable below; that entry is removed). What a replay runs, the
#      pinned runtime and the task tools, lives in the shared location instead:
#      /var/lib/swarmai/replay, made here by root inside root's /var/lib/swarmai (so the Hive
#      user cannot swap it for a link), owned by the Hive user with the replay user's group, 0750:
#      the Hive user writes it, the replay user reads it, nobody else enters
#      (backend/core/feature_map/replay_user.py SHARED_DIR, hive/bin/task-tools).
#      Once (a marker in /var/lib/swarmai), the Hive user's existing ~/.swarm-ai and ~/.claude are
#      made private: group and other bits removed, the owner's kept, run as the Hive user so a
#      link in the tree can never make root change another file; the service's UMask=0077
#      (hive/swarmai-hive.service) keeps what it writes later private.
#   3. sudoers: the Hive user may run commands as swarm-replay (never as root), without a
#      password, without a pty or a PAM session (on sudo-rs, which has no pam_session setting,
#      sudo's PAM session opens no logind session on Ubuntu); the file is checked with visudo
#      before it is put in place.
#   4. The network boundary: an nftables table that rejects swarm-replay's traffic to the EC2
#      instance metadata service (169.254.169.254, fd00:ec2::254), loaded now and at every boot by
#      its own systemd unit, so a replayed app cannot read the instance role's credentials.
#
# Two more steps give the machine what the product's own checks need, so nobody sets a Hive up
# by hand (both idempotent, both after the firewall so a slow download never takes the
# boundary's share of the step's deadline):
#   5. uv: the pinned release (UV_VERSION, the dev tool backend/uv.lock pins), its static
#      archive for this architecture checked against the sha256 below, installed root-owned in
#      /usr/local/bin. A replay runs the app target's `uv` steps as the replay user, whose PATH
#      holds no folder inside the Hive user's home (core/feature_map/replay_user.replay_path), so
#      a uv in ~/.local/bin or in a clone's venv is never found there. Installed only when the
#      folder has none, or one older than the pin (a newer one is left as it is). To move to a
#      newer uv: its version and the two lines of its release's .sha256 files.
#   6. git's identity for SwarmAI's own commits on this machine: Swarm <swarm@swarmai.dev>
#      (core/repo_pipeline_config.SWARM_IDENTITY) in git's system config, for each key it has
#      no value for. It ranks below every global or repository identity, so a person's or a
#      repository's own always wins; the pipeline's landing (which reads the repository's
#      author with `git var`) and its rebases then work with nothing set by hand. The system
#      config is read whatever HOME a process has, and no GIT_CONFIG_* variable is needed
#      (the pipeline's own git drops those).
#
# A container has no systemd and no root at run time, so nothing could load step 4's rule in
# it: there each replay runs in a private network, process and file view of its own instead
# (backend/core/feature_map/replay_ns.py), which bubblewrap (bwrap) makes with no privilege.
# Step 1 then installs bubblewrap in place of nftables. Two images, both at build time as root:
# - the Elastic Workers image (hive/agentcore/Dockerfile) runs steps 1-3, 5 and 6
#   (`replay-host.sh image`). A failed step 1-3 fails the image build instead of only warning;
#   steps 5 and 6 only warn in every mode but `tools` (they need GitHub, the boundary does not);
# - the SSH-machine image (backend/hive/ssh_image.py), which runs as the person's own user, has
#   no replay user: `replay-host.sh namespace` makes the shared location for that user alone
#   (before the packages, so tools have their place also when dnf fails), then step 1 and steps
#   5 and 6.
# On a Hive every commit is SwarmAI's: a task's writable clone already carries this identity in
# its own config (core/hive_workspace), and the system fallback gives the same one to any other
# repository there, a test's temporary repo included.
#
# Usage: replay-host.sh                       the steps above (idempotent)
#        replay-host.sh image                 steps 1-3, 5, 6, for an image build (no firewall)
#        replay-host.sh namespace             the shared location, steps 1, 5 and 6, for an image
#                                       without a replay user
#        replay-host.sh tools                 steps 5 and 6 only
#        replay-host.sh render-nft <uid>        print the nftables ruleset for that uid
#        replay-host.sh render-sudoers <user> [classic|rs]   print the sudoers drop-in for the
#                                       Hive user (default: the dialect of the installed sudo)
#        replay-host.sh render-unit <nft>       print the systemd unit that loads the ruleset
#        replay-host.sh packages [image|namespace]   print the package set (default: a host's)
# Environment: SWARM_USER (the Hive user, default swarm), REPLAY_HOST_DNF_DEADLINE_S (default 200),
# REPLAY_HOST_STATE_DIR (root's state folder, default /var/lib/swarmai; the tests use a temp one),
# REPLAY_HOST_TOOL_DIR (where uv goes, default /usr/local/bin; the tests use a temp one).

set -uo pipefail

REPLAY_USER="swarm-replay"
REPLAY_HOME="/var/lib/swarm-replay"
OWNER="${SWARM_USER:-swarm}"
DNF_DEADLINE_S="${REPLAY_HOST_DNF_DEADLINE_S:-200}"
NFT_FILE="/etc/swarmai/replay-imds.nft"
NFT_UNIT="/etc/systemd/system/swarmai-replay-imds.service"
SUDOERS_FILE="/etc/sudoers.d/swarmai-replay"
STATE_DIR="${REPLAY_HOST_STATE_DIR:-/var/lib/swarmai}"
SHARED_DIR="$STATE_DIR/replay"
PRIVATE_MARK="$STATE_DIR/home-private.v1"
TOOL_DIR="${REPLAY_HOST_TOOL_DIR:-/usr/local/bin}"
# uv's static (musl) release archives: https://github.com/astral-sh/uv/releases/tag/<version>,
# the sha256 its uv-<target>.tar.gz.sha256 files publish
UV_VERSION="0.13.10"
UV_SHA256_AARCH64="68174084fe40b6300361c5b2038066120dc62c92920c22a0f31f6fc74b066b57"
UV_SHA256_X86_64="5597970380083a340b7983af05a84824b4db1c62b7059c796935b7fd6dc95fd2"
# the whole download: in setup mode one try, so dnf's share (REPLAY_HOST_DNF_DEADLINE_S, 200 s)
# and it fit the step's own deadline (backend/hive/user_data.py REPLAY_HOST_DEADLINE_S, 240 s;
# a test keeps the sum inside it). Only those two are budgeted: the other steps are best
# effort, and a tool step the deadline cuts only warns (the next update runs it again). An
# image build has no such deadline, so image and tools mode retry (UV_RETRY, set below).
UV_DOWNLOAD_DEADLINE_S=25
UV_RETRY=""
# SwarmAI's own commit identity (core/repo_pipeline_config.SWARM_IDENTITY; a test keeps them equal)
SWARM_GIT_NAME="Swarm"
SWARM_GIT_EMAIL="swarm@swarmai.dev"

# The shared libraries the headless shell itself declares (readelf -d, NEEDED), glibc's own left
# out. Asked of dnf by the library, never by a package: which package has one changes with the
# distribution's repository (libatk-bridge moved into a package of its own there), and a list of
# what ldd misses on one image leaves out what that image happens to have. Read it again when
# PLAYWRIGHT_VERSION (backend/core/feature_map/runtime.py) moves.
BROWSER_LIBRARIES=""
for lib in libasound.so.2 libatk-1.0.so.0 libatk-bridge-2.0.so.0 libatspi.so.0 libdbus-1.so.3 libexpat.so.1 \
           libgbm.so.1 libgcc_s.so.1 libgio-2.0.so.0 libglib-2.0.so.0 libgobject-2.0.so.0 libnspr4.so \
           libnss3.so libnssutil3.so libudev.so.1 libX11.so.6 libxcb.so.1 libXcomposite.so.1 libXdamage.so.1 \
           libXext.so.6 libXfixes.so.3 libxkbcommon.so.0 libXrandr.so.2; do
    BROWSER_LIBRARIES="$BROWSER_LIBRARIES $lib()(64bit)"
done
# Text in screenshots: fontconfig (the shell reads /etc/fonts) and fonts for Latin, CJK and emoji.
BROWSER_FONTS="fontconfig liberation-sans-fonts liberation-serif-fonts liberation-mono-fonts google-noto-sans-cjk-ttc-fonts google-noto-emoji-color-fonts"
# What the boundary itself needs: a host's firewall rule, or a container's private namespaces.
case "${1:-setup}${2:+ $2}" in
    image|namespace|"packages image"|"packages namespace") BOUNDARY_PACKAGES="bubblewrap" ;;
    *) BOUNDARY_PACKAGES="nftables" ;;
esac

render_nft() {
    # One transaction: declare (so the delete never fails), delete, define. Loading it again
    # replaces the table instead of adding the rules twice.
    local uid="$1"
    case "$uid" in
        ''|*[!0-9]*) echo "render-nft: not a uid: $uid" >&2; return 2 ;;
    esac
    cat <<EOF
table inet swarmai_replay
delete table inet swarmai_replay
table inet swarmai_replay {
    chain output {
        type filter hook output priority filter; policy accept;
        meta skuid $uid ip daddr 169.254.169.254 counter reject
        meta skuid $uid ip6 daddr fd00:ec2::254 counter reject
    }
}
EOF
}

# Which sudo this machine has: sudo-rs (the default sudo from Ubuntu 25.10 on) or the classic
# sudo. Their sudoers files differ in which Defaults they know.
sudo_dialect() {
    case "$(sudo --version 2>/dev/null | head -n 1)" in
        sudo-rs*) echo rs ;;
        *) echo classic ;;
    esac
}

render_sudoers() {
    local owner="$1" dialect="${2:-$(sudo_dialect)}" defaults
    case "$owner" in
        ''|*[!a-z0-9_-]*) echo "render-sudoers: not a user name: $owner" >&2; return 2 ;;
    esac
    # sudo-rs knows neither requiretty nor pam_session: it never asks for a tty, and its PAM
    # session on Ubuntu is common-session-noninteractive, which starts no logind session.
    case "$dialect" in
        classic) defaults='!use_pty, !requiretty, !pam_session' ;;
        rs) defaults='!use_pty' ;;
        *) echo "render-sudoers: not a sudo dialect: $dialect" >&2; return 2 ;;
    esac
    cat <<EOF
# SwarmAI Feature Map replay (hive/replay-host.sh): $owner starts a replay's processes as
# $REPLAY_USER, whose traffic to the instance metadata service the firewall rejects.
Defaults>$REPLAY_USER $defaults
$owner ALL=($REPLAY_USER) NOPASSWD: ALL
EOF
}

render_unit() {
    local nft="$1"
    cat <<EOF
[Unit]
Description=SwarmAI replay user: no instance metadata service (hive/replay-host.sh)
DefaultDependencies=no
Before=network-pre.target swarmai-hive.service
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$nft -f $NFT_FILE

[Install]
WantedBy=multi-user.target
EOF
}

warn() { echo "WARN: replay host: $*; Feature Map replay reports its walks not_run until this is fixed"; }
warn_tool() { echo "WARN: host tools: $*; the next update tries again"; }

# true when version $1 >= version $2 (dotted numbers)
version_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1)" = "$2" ]; }

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
    else python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"
    fi
}

install_uv() {
    local have asset want tmp got dir
    have="$("$TOOL_DIR/uv" --version 2>/dev/null | awk '{print $2}')"
    if [ -n "$have" ] && version_ge "$have" "$UV_VERSION"; then
        echo "host tools: uv $have in $TOOL_DIR"
        return 0
    fi
    case "$(uname -m)" in
        aarch64|arm64) asset="aarch64-unknown-linux-musl"; want="$UV_SHA256_AARCH64" ;;
        x86_64|amd64) asset="x86_64-unknown-linux-musl"; want="$UV_SHA256_X86_64" ;;
        *) warn_tool "no pinned uv for $(uname -m)"; return 1 ;;
    esac
    tmp="$(mktemp -d)" || { warn_tool "no temporary folder for the uv download"; return 1; }
    # shellcheck disable=SC2086
    if ! curl -fsSL $UV_RETRY --connect-timeout 10 --max-time "$UV_DOWNLOAD_DEADLINE_S" -o "$tmp/uv.tar.gz" \
            "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$asset.tar.gz"; then
        rm -rf "$tmp"
        warn_tool "uv $UV_VERSION could not be downloaded"
        return 1
    fi
    got="$(sha256_of "$tmp/uv.tar.gz")"
    if [ "$got" != "$want" ]; then
        rm -rf "$tmp"
        warn_tool "the uv $UV_VERSION archive has sha256 $got, expected $want; not installed"
        return 1
    fi
    dir="$tmp/uv-$asset"
    if ! tar xzf "$tmp/uv.tar.gz" -C "$tmp" --no-same-owner "uv-$asset/uv" "uv-$asset/uvx" \
            || [ "$("$dir/uv" --version 2>/dev/null | awk '{print $2}')" != "$UV_VERSION" ]; then
        rm -rf "$tmp"
        warn_tool "the uv $UV_VERSION archive did not unpack to a uv that runs"
        return 1
    fi
    # each file whole or not at all (a step ended by its deadline never leaves a cut uv): a
    # new name in the same folder, then a rename over the old one
    rm -f "$TOOL_DIR/.uv.new" "$TOOL_DIR/.uvx.new"        # what a run ended by its deadline left
    install -d -m 0755 "$TOOL_DIR" \
        && install -m 0755 -o root -g root "$dir/uv" "$TOOL_DIR/.uv.new" \
        && install -m 0755 -o root -g root "$dir/uvx" "$TOOL_DIR/.uvx.new" \
        && mv -f "$TOOL_DIR/.uvx.new" "$TOOL_DIR/uvx" \
        && mv -f "$TOOL_DIR/.uv.new" "$TOOL_DIR/uv" \
        || { rm -rf "$tmp" "$TOOL_DIR/.uv.new" "$TOOL_DIR/.uvx.new"; warn_tool "uv could not be installed in $TOOL_DIR"; return 1; }
    rm -rf "$tmp"
    echo "host tools: uv $UV_VERSION installed in $TOOL_DIR"
}

# Steps 5 and 6. Their failure is theirs: it never fails the boundary's setup or an image
# build (they need GitHub, the boundary does not), it prints its own WARN, and only the
# tools mode exits with it.
host_tools() {
    local s=0
    install_uv || s=1
    git_identity || s=1
    return "$s"
}

git_identity() {
    local key value
    command -v git >/dev/null 2>&1 || { warn_tool "git is not installed; SwarmAI's commits here have no identity"; return 1; }
    for key in user.name user.email; do
        if [ "$key" = user.name ]; then value="$SWARM_GIT_NAME"; else value="$SWARM_GIT_EMAIL"; fi
        [ -n "$(git config --system --get "$key" 2>/dev/null)" ] && continue
        git config --system "$key" "$value" \
            || { warn_tool "git's system $key could not be set"; return 1; }
    done
    echo "host tools: git's system identity is $(git config --system --get user.name) <$(git config --system --get user.email)>"
}

install_packages() {
    local pkgs="$BROWSER_LIBRARIES $BROWSER_FONTS $BOUNDARY_PACKAGES"
    # shellcheck disable=SC2086
    if rpm -q --whatprovides $pkgs >/dev/null 2>&1; then
        echo "replay host: browser libraries, fonts and $BOUNDARY_PACKAGES already installed"
        return 0
    fi
    # shellcheck disable=SC2086
    if timeout "$DNF_DEADLINE_S" dnf install -y -q $pkgs 2>&1 | tail -5; then
        # shellcheck disable=SC2086
        rpm -q --whatprovides $pkgs >/dev/null 2>&1 && { echo "replay host: browser libraries, fonts and $BOUNDARY_PACKAGES installed"; return 0; }
    fi
    warn "dnf could not install the browser packages within ${DNF_DEADLINE_S}s"
    return 1
}

ensure_user() {
    if ! id -u "$REPLAY_USER" >/dev/null 2>&1; then
        useradd --system --user-group --home-dir "$REPLAY_HOME" --create-home \
            --shell /sbin/nologin --comment "SwarmAI Feature Map replay" "$REPLAY_USER" \
            || { warn "useradd $REPLAY_USER failed"; return 1; }
    fi
    install -d -o "$REPLAY_USER" -g "$REPLAY_USER" -m 0700 "$REPLAY_HOME" \
        || { warn "$REPLAY_HOME could not be made"; return 1; }
    echo "replay host: user $REPLAY_USER ($(id -u "$REPLAY_USER"))"
}

owner_home() {
    # OWNER_HOME: the Hive user's home, a real folder (root never changes anything through a link)
    OWNER_HOME="$(getent passwd "$OWNER" | cut -d: -f6)"
    if [ -z "$OWNER_HOME" ] || [ ! -d "$OWNER_HOME" ]; then
        warn "the Hive user $OWNER has no home"
        return 1
    fi
    if [ -L "$OWNER_HOME" ]; then
        warn "the Hive user's home $OWNER_HOME is a symbolic link; nothing is changed through it"
        return 1
    fi
}

shared_location() {
    local group="$1"
    if [ -L "$STATE_DIR" ] || [ -L "$SHARED_DIR" ]; then
        warn "$STATE_DIR or $SHARED_DIR is a symbolic link; not used"
        return 1
    fi
    install -d -o root -g root -m 0755 "$STATE_DIR" \
        && install -d -o "$OWNER" -g "$group" -m 0750 "$SHARED_DIR" \
        || { warn "$SHARED_DIR could not be made (the runtime and the task tools stay out of the replay user's reach)"; return 1; }
    echo "replay host: $SHARED_DIR holds the pinned runtime and the task tools ($OWNER writes, group $group reads)"
}

private_home() {
    owner_home || return 1
    local home="$OWNER_HOME"
    if id -u "$REPLAY_USER" >/dev/null 2>&1 && command -v setfacl >/dev/null 2>&1; then
        setfacl -x "u:${REPLAY_USER}" "$home" \
            || { warn "the replay user's ACL entry on $home could not be removed"; return 1; }
    fi
    chmod 0700 "$home" || { warn "$home could not be made 0700"; return 1; }
    echo "replay host: $home is 0700, with no way in for $REPLAY_USER"
}

tighten_data() {
    # once: the Hive user's existing data, created before the service's UMask=0077. Every
    # folder is walked even when one chmod fails (a file removed meanwhile); what decides is
    # a second walk: the marker is written only when nothing of the Hive user's is left open.
    [ -f "$PRIVATE_MARK" ] && return 0
    owner_home || return 1
    local home="$OWNER_HOME" dir uid left=""
    uid="$(id -u "$OWNER")" || { warn "no uid for $OWNER"; return 1; }
    for dir in "$home/.swarm-ai" "$home/.claude"; do
        [ -d "$dir" ] && [ ! -L "$dir" ] || continue
        runuser -u "$OWNER" -- find -P "$dir" -xdev -ignore_readdir_race -uid "$uid" ! -type l \
            -perm /077 -exec chmod go= {} + 2>/dev/null
        left="$left$(runuser -u "$OWNER" -- find -P "$dir" -xdev -ignore_readdir_race -uid "$uid" \
            ! -type l -perm /077 -print -quit 2>/dev/null)"
    done
    if [ -n "$left" ]; then
        warn "$left (and maybe more) is still readable by others; tried again at the next update"
        return 1
    fi
    : > "$PRIVATE_MARK" || { warn "$PRIVATE_MARK could not be written"; return 1; }
    echo "replay host: $home/.swarm-ai and $home/.claude made private (once)"
}

install_sudoers() {
    local tmp
    tmp="$(mktemp)"
    render_sudoers "$OWNER" > "$tmp" || { rm -f "$tmp"; warn "no sudoers file for $OWNER"; return 1; }
    if visudo -cf "$tmp" >/dev/null 2>&1; then
        install -m 0440 -o root -g root "$tmp" "$SUDOERS_FILE"
        rm -f "$tmp"
        echo "replay host: $SUDOERS_FILE installed"
        return 0
    fi
    rm -f "$tmp"
    warn "visudo rejected the replay sudoers file; not installed"
    return 1
}

install_firewall() {
    local uid
    uid="$(id -u "$REPLAY_USER" 2>/dev/null)" || { warn "no user $REPLAY_USER for the firewall rule"; return 1; }
    command -v nft >/dev/null 2>&1 || { warn "nft is not installed"; return 1; }
    # /etc/swarmai holds the Hive's auth credential and is 0700 (user_data.py); made here only
    # when missing, never loosened. The ruleset in it is read by root only.
    [ -d /etc/swarmai ] || install -d -m 0700 /etc/swarmai
    render_nft "$uid" > "$NFT_FILE.new" && mv -f "$NFT_FILE.new" "$NFT_FILE"
    chmod 0644 "$NFT_FILE"
    render_unit "$(command -v nft)" > "$NFT_UNIT"
    systemctl daemon-reload
    systemctl enable swarmai-replay-imds.service >/dev/null 2>&1 || warn "the firewall unit could not be enabled"
    if systemctl restart swarmai-replay-imds.service; then
        echo "replay host: metadata service rejected for uid $uid (IPv4 and IPv6)"
        return 0
    fi
    warn "the firewall rule did not load (systemctl status swarmai-replay-imds)"
    return 1
}

case "${1:-setup}" in
    render-nft) render_nft "${2:-}"; exit $? ;;
    render-sudoers) render_sudoers "${2:-}" "${3:-}"; exit $? ;;
    render-unit) render_unit "${2:-/usr/sbin/nft}"; exit $? ;;
    packages) echo "$BROWSER_LIBRARIES $BROWSER_FONTS $BOUNDARY_PACKAGES"; exit 0 ;;
    setup|image|namespace|tools) ;;
    *) echo "usage: $0 [setup|image|namespace|tools|render-nft <uid>|render-sudoers <user> [classic|rs]|render-unit <nft>|packages]" >&2; exit 2 ;;
esac

if [ "$(id -u)" != 0 ]; then
    echo "replay-host.sh: run as root" >&2
    exit 1
fi

status=0
case "${1:-setup}" in image|namespace|tools) UV_RETRY="--retry 2" ;; esac
if [ "${1:-setup}" = tools ]; then
    host_tools
    exit $?
fi
if [ "${1:-setup}" = namespace ]; then
    shared_location "$(id -g "$OWNER")" || status=1
    install_packages || status=1
    host_tools || status=1
    exit "$status"
fi
install_packages || status=1
ensure_user || status=1
shared_location "$REPLAY_USER" || status=1
private_home || status=1
tighten_data || status=1
install_sudoers || status=1
if [ "${1:-setup}" = image ]; then
    echo "replay host: no firewall rule in an image (a container has no root at run time to load it: replay uses private namespaces there)"
else
    install_firewall || status=1
fi
host_tools || echo "host tools: incomplete (the WARN above); the replay boundary is not affected"
exit "$status"
