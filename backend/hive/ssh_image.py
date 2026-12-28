"""The SSH-machine Hive image and the scripts the Host runs on the machine (design
docs/design/2026-11-24-swarm-out-ssh-machine.md §5, decision D2). Kept as text here, as
hive/user_data.py keeps a Hive's first-boot script: the Host's daemon is a packaged binary
that carries Python modules, not repository files, and it sends these to the machine over
SSH (hive/ssh_provisioner).
"""
from __future__ import annotations

#: the image, built on the machine from a context of this file and the checked package. Feature
#: Map replay runs in its container in a private namespace (core/feature_map/replay_ns): the
#: image has bubblewrap and the pinned Chromium's libraries and fonts, the container is started
#: with what bubblewrap needs of docker (hive/ssh_provisioner _RUN_HIVE), and the browser itself
#: is downloaded at the first replay, into the volume that outlives the container.
DOCKERFILE = r"""# The SSH-machine Hive image (design docs/design/2026-11-24-swarm-out-ssh-machine.md §5.1, D2):
# the Hive release package installed the way hive/agentcore/Dockerfile installs it, on
# Amazon Linux 2023, so it runs on a machine whose own system is too old for the Hive's
# dependencies (an Amazon Linux 2 Cloud Desktop: glibc 2.26). Differences from the
# AgentCore image:
#
# - the package stays root's in the image (/opt/swarmai): the Hive runs as the person's own
#   uid, the same uid as the tasks it runs, so inside the container a task cannot edit the
#   Hive's own gate code (no docker socket in the container either). This is not a wall
#   around the machine: the person's home is mounted writable, so a task can leave code
#   there that runs later outside the container (a shell start-up file run at the person's
#   next login or a Host command over ssh), as the person, who can use docker. A task on
#   this machine acts as the person (design §7); `general_tasks` decides which tasks come;
# - a user with the person's uid, gid, name and home (build arguments): ssh refuses to run
#   for a uid with no passwd entry ("No user exists for uid"), and the person's $HOME is
#   mounted at the same path;
# - openssh-clients (git over SSH) and libxcrypt-compat (libcrypt.so.1, which tools mounted
#   from the machine often need), iproute (ss);
# - Node 22 (nodejs22; hive/ensure-node.sh makes the newest Node the default): the MCP
#   servers aligned from the machine's own config run in this container, and some need
#   Node 22 (design docs/design/2026-12-18-ssh-hive-parity.md V1);
# - Ruby: tools the person's machine mounts into the container may be Ruby programs (a
#   code-review client that delivers a task's change, design docs/design/2026-12-18-ssh-hive-parity.md V5);
# - the AWS CLI (awscli-2): a task uses the person's named AWS profiles as on the desktop
#   (design docs/design/2026-12-18-ssh-hive-parity.md V4); the machine's own CLI is not
#   mounted, its home (with ~/.aws/config) is;
# - no supervisor and no exposed port: the container runs on the machine's network and the
#   Hive binds 127.0.0.1, reached by the Host through its SSH tunnel (core/carriers/ssh_tunnel);
#   PID 1 is the package's reaping init (hive/init.py), as in the AgentCore image.
#
# - the official IAM Roles Anywhere credential helper (/opt/swarmai/bin/aws_signing_helper, root's):
#   the Hive's AWS profile turns the machine's own certificate into its role's credentials
#   (design docs/design/2026-11-24-ssh-machine-roles-anywhere.md §4.2).
#
# Built by hive/ssh_provisioner on the machine, from a context holding only this file and
#   swarmai-hive.tar.gz  the release package, checked against its checksums.txt by the Host;
#   aws_signing_helper   the helper, checked by the Host against the SHA256 in hive/ssh_identity.
# COPY rather than a BuildKit bind mount: the machine's docker may not run BuildKit, and the
# image is built with the classic builder, which keeps no build cache (hive/ssh_provisioner
# BUILD_SH).
FROM public.ecr.aws/amazonlinux/amazonlinux:2023

# Every step's image carries it, so the finished steps a failed build leaves can be told from
# anyone else's images and removed (hive/ssh_provisioner IMAGE_LABEL, _CACHE_SH).
LABEL swarmai.hive-image=1

RUN dnf install -y python3.12 python3.12-pip python3.12-devel nodejs22 npm git gcc make \
        tar gzip shadow-utils procps-ng util-linux iproute findutils which hostname \
        openssh-clients libxcrypt-compat awscli-2 ruby \
    && dnf clean all && rm -rf /var/cache/dnf

ARG HIVE_UID
ARG HIVE_GID
ARG HIVE_USER
ARG HIVE_HOME
RUN (getent group "${HIVE_GID}" >/dev/null || groupadd -g "${HIVE_GID}" hive) \
    && useradd -M -u "${HIVE_UID}" -g "${HIVE_GID}" -d "${HIVE_HOME}" -s /bin/bash "${HIVE_USER}"
# docker sets no USER or LOGNAME for a USER directive; tools the person's machine mounts
# (a code-review client) read the login name from them and refuse to run without it
ENV USER=${HIVE_USER} LOGNAME=${HIVE_USER}

COPY aws_signing_helper /opt/swarmai/bin/aws_signing_helper
RUN chown root:root /opt/swarmai/bin/aws_signing_helper && chmod 0755 /opt/swarmai/bin/aws_signing_helper

COPY swarmai-hive.tar.gz /tmp/hive.tar.gz
RUN mkdir -p /opt/swarmai \
    && tar xzf /tmp/hive.tar.gz --strip-components=1 -C /opt/swarmai \
    && rm -f /tmp/hive.tar.gz \
    && test -s /opt/swarmai/hive/init.py \
    && bash /opt/swarmai/hive/ensure-node.sh

# What the product's own checks need on this machine (hive/replay-host.sh namespace, as root,
# from the package just unpacked into root's /opt/swarmai): for Feature Map replay bubblewrap,
# the pinned Chromium's libraries and fonts, and the folder outside the home for the browser and
# the task tools (/var/lib/swarmai/replay, the Hive user's; the container's volume there takes
# its owner from it); the pinned uv in /usr/local/bin; git's fallback identity for SwarmAI's
# commits in the image's system config (the person's own ~/.gitconfig, mounted with their home,
# still wins). Warn-only: an update without these still builds, and replay says what is missing.
RUN (SWARM_USER="${HIVE_USER}" REPLAY_HOST_DNF_DEADLINE_S=600 bash /opt/swarmai/hive/replay-host.sh namespace \
        || echo "WARN: Feature Map replay or the Hive's tools (uv, git identity) not fully set up; the next update tries again") \
    && dnf clean all && rm -rf /var/cache/dnf

# The backend's dependencies at exactly the versions its uv.lock locks (hive/install-backend.sh)
WORKDIR /opt/swarmai/backend
RUN bash /opt/swarmai/hive/install-backend.sh install /opt/swarmai/backend python3.12 \
    && (.venv/bin/python scripts/bundle_tree_sitter_grammars.py generated/tree_sitter_grammars --deadline 120 \
        || echo "WARN: tree-sitter grammars not bundled; code intel uses its regex path") \
    && rm -rf /root/.cache/pip

USER ${HIVE_UID}:${HIVE_GID}
# The environment file (hive/ssh_provisioner) sets SWARMAI_MODE=hive, SWARMAI_CARRIER=ssh,
# SWARMAI_PORT, SWARM_DATA_DIR, the bridge identity, AWS_PROFILE (the machine's own identity,
# through the helper above) and the Hive's credential.
# PID 1 is the package's reaping init (hive/init.py, root's like the rest of the package): a
# process whose parent exits is reparented to PID 1 and stays a zombie until PID 1 waits for
# it, which the backend never does for processes it did not start (a Hive collected thousands
# a day). It passes docker stop's SIGTERM on to the backend and exits with the backend's code.
# -I: no PYTHON* variable of the environment file and no script folder on its path.
CMD ["python3.12", "-I", "/opt/swarmai/hive/init.py", "--", "sh", "-c", "exec /opt/swarmai/backend/.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port \"${SWARMAI_PORT:-18321}\" --log-level info"]
"""
